-- What is left of a deleted workspace: who did what and when, for 90 days, and nothing it contained.
--
-- PROPOSED DEFAULT, for development only (founder decision, 2026-12-28). Not a production policy until contractual
-- requirements, scoped legal holds and separate billing-record rules are confirmed. Billing rows still go with the
-- workspace here, as before.
--
-- Deleting an organization, by any route, now does this in one transaction:
--   * refuses while it has an unreleased legal hold;
--   * keeps each audit entry's action, person, resource and time. Its details are never copied, and an action or
--     resource type that isn't a plain code is kept as 'other';
--   * keeps the profile of anyone who also belongs to another workspace. It used to be deleted with this one;
--   * removes its name and details where a row stays without it: creation requests, promotion code and partner records;
--   * clears tables that name the workspace without being linked to it. Before, those rows stayed for good.
--
-- expire_deleted_workspace_audit() removes what is past its date; the API runs it daily. After restoring a backup, give
-- replay_workspace_deletions() the list of deletions made since: they are carried out again with their original dates.
-- That list must come from outside the restored database (deleted_workspaces of the live one, or the API's
-- workspace_deleted log lines), and no backup may be kept longer than these 90 days, since the list expires too.
--
-- Additive. Preflight: 20261020081535 is applied. To undo, drop the two triggers; keep the tables until they are empty.

CREATE TABLE public.deleted_workspaces (
  org_id uuid PRIMARY KEY,  -- No link to organizations: this has to outlive it.
  deleted_by uuid,
  deleted_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  CONSTRAINT deleted_workspaces_kept_90_days CHECK (expires_at = deleted_at + interval '90 days')
);
CREATE TABLE public.deleted_workspace_audit (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id uuid NOT NULL REFERENCES public.deleted_workspaces(org_id) ON DELETE CASCADE,
  source text NOT NULL CHECK (source IN ('audit_events', 'audit_logs')),
  action text NOT NULL,
  actor_id uuid,
  resource_type text,
  resource_id uuid,
  happened_at timestamptz NOT NULL
);
CREATE INDEX idx_deleted_workspace_audit_org ON public.deleted_workspace_audit (org_id, happened_at DESC);
CREATE INDEX idx_deleted_workspaces_expiry ON public.deleted_workspaces (expires_at);
ALTER TABLE public.deleted_workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.deleted_workspace_audit ENABLE ROW LEVEL SECURITY;
-- Nobody signed in can read these, and the API can only read them: rows are made and removed by the functions below.
REVOKE ALL ON public.deleted_workspaces, public.deleted_workspace_audit FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.deleted_workspaces, public.deleted_workspace_audit TO service_role;

CREATE FUNCTION public.plain_audit_code(p_text text) RETURNS text
LANGUAGE sql IMMUTABLE SET search_path = ''
AS $$ SELECT CASE WHEN p_text IS NULL THEN NULL WHEN p_text ~ '^[A-Za-z][A-Za-z0-9_.:-]{0,79}$' THEN p_text ELSE 'other' END $$;

-- A person has one profile, stored under the workspace they joined first. It goes with them to another of theirs.
CREATE FUNCTION public.keep_profiles_of_other_workspaces(p_org_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
  v_person record;
  v_there record;
  v_link record;
BEGIN
  FOR v_person IN
    SELECT u.id, u.auth_user_id, u.email, m.org_id AS other_org,
           CASE WHEN m.role IN ('owner', 'admin', 'member', 'viewer') THEN m.role ELSE 'member' END AS role
      FROM public.users u
      JOIN LATERAL (SELECT org_id, role FROM public.organization_members
                    WHERE user_id = u.auth_user_id AND org_id <> p_org_id ORDER BY created_at, org_id LIMIT 1) m ON true
      WHERE u.org_id = p_org_id
  LOOP
    SELECT id, auth_user_id INTO v_there FROM public.users
      WHERE org_id = v_person.other_org AND lower(email) = lower(v_person.email) ORDER BY (auth_user_id IS NULL) DESC, id LIMIT 1;
    IF NOT FOUND THEN
      -- What this workspace's directory said about them, turned off included, ends with it.
      UPDATE public.users SET org_id = v_person.other_org, role = v_person.role, status = 'active', is_active = true,
          external_id = NULL, provisioned_via = 'manual' WHERE id = v_person.id;
    ELSIF v_there.auth_user_id IS NULL THEN
      -- The other workspace's directory already has them, and turns them off by that row's ID. That row stays as it is,
      -- becomes their profile, and takes over what points at the old one.
      UPDATE public.users SET auth_user_id = NULL WHERE id = v_person.id;
      UPDATE public.users SET auth_user_id = v_person.auth_user_id, role = v_person.role WHERE id = v_there.id;
      -- Where only one row per person is allowed and both have one, the kept profile's stays.
      DELETE FROM public.scim_group_memberships m WHERE m.user_id = v_person.id
        AND EXISTS (SELECT 1 FROM public.scim_group_memberships k WHERE k.user_id = v_there.id AND k.group_id = m.group_id);
      DELETE FROM public.user_preferences p WHERE p.user_id = v_person.id
        AND EXISTS (SELECT 1 FROM public.user_preferences k WHERE k.user_id = v_there.id);
      FOR v_link IN
        SELECT f.conrelid::regclass AS tab, a.attname AS col
          FROM pg_catalog.pg_constraint f JOIN pg_catalog.pg_attribute a ON a.attrelid = f.conrelid AND a.attnum = f.conkey[1]
          WHERE f.contype = 'f' AND f.confrelid = 'public.users'::regclass AND pg_catalog.array_length(f.conkey, 1) = 1
      LOOP
        EXECUTE pg_catalog.format('UPDATE %s SET %I = $1 WHERE %I = $2', v_link.tab, v_link.col, v_link.col) USING v_there.id, v_person.id;
      END LOOP;
    END IF;  -- Otherwise that address is someone else's sign-in there, and this profile goes with its workspace.
  END LOOP;
END;
$$;

CREATE FUNCTION public.keep_deleted_workspace_audit() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
  v_at timestamptz := coalesce(nullif(pg_catalog.current_setting('gravitre.deleted_at', true), '')::timestamptz, now());
BEGIN
  IF EXISTS (SELECT 1 FROM public.org_legal_holds WHERE org_id = OLD.id AND released_at IS NULL) THEN
    RAISE EXCEPTION 'This workspace is under a legal hold' USING ERRCODE = '55000';
  END IF;
  INSERT INTO public.deleted_workspaces (org_id, deleted_by, deleted_at, expires_at)
    VALUES (OLD.id, nullif(pg_catalog.current_setting('gravitre.deleted_by', true), '')::uuid, v_at, v_at + interval '90 days')
    ON CONFLICT (org_id) DO NOTHING;
  IF NOT EXISTS (SELECT 1 FROM public.deleted_workspace_audit WHERE org_id = OLD.id) THEN
    INSERT INTO public.deleted_workspace_audit (org_id, source, action, actor_id, resource_type, resource_id, happened_at)
      SELECT org_id, 'audit_events', public.plain_audit_code(action), actor_id, public.plain_audit_code(resource_type), resource_id, created_at
        FROM public.audit_events WHERE org_id = OLD.id
      UNION ALL
      SELECT org_id, 'audit_logs', public.plain_audit_code(action), actor_id, public.plain_audit_code(resource_type), resource_id, created_at
        FROM public.audit_logs WHERE org_id = OLD.id;
  END IF;

  PERFORM public.keep_profiles_of_other_workspaces(OLD.id);

  -- Linked, but only cut loose when the workspace goes, so its name or details would stay.
  DELETE FROM public.workspace_creation_requests WHERE org_id = OLD.id;
  UPDATE public.promotion_code_events SET details = '{}'::jsonb WHERE org_id = OLD.id;
  -- Which partner could act for which customer belongs to both. It goes when the second of the two does.
  DELETE FROM public.msp_delegation_audit d WHERE OLD.id IN (d.provider_org_id, d.customer_org_id)
    AND NOT EXISTS (SELECT 1 FROM public.organizations o WHERE o.id IN (d.provider_org_id, d.customer_org_id) AND o.id <> OLD.id);
  UPDATE public.msp_delegation_audit SET metadata = '{}'::jsonb WHERE OLD.id IN (provider_org_id, customer_org_id);
  RETURN OLD;
END;
$$;
CREATE TRIGGER keep_deleted_workspace_audit BEFORE DELETE ON public.organizations
  FOR EACH ROW EXECUTE FUNCTION public.keep_deleted_workspace_audit();

CREATE FUNCTION public.clear_unlinked_workspace_rows() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
  v_table record;
BEGIN
  FOR v_table IN
    SELECT c.relname
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
      JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attname = 'org_id' AND NOT a.attisdropped
      WHERE c.relkind IN ('r', 'p') AND NOT c.relispartition
        AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint f WHERE f.conrelid = c.oid AND f.contype = 'f'
                        AND f.confrelid = 'public.organizations'::regclass AND a.attnum = ANY (f.conkey))
        -- Kept on purpose. They hold no content: proof of what was erased, and what is still to be erased elsewhere.
        AND c.relname NOT IN ('deleted_workspaces', 'deleted_workspace_audit', 'source_purge_receipts',
                              'memory_cache_generations', 'memory_cache_erasure_obligations')
      ORDER BY c.relname
  LOOP
    EXECUTE pg_catalog.format('DELETE FROM public.%I WHERE org_id::text = $1', v_table.relname)
      -- Which connected apps are still to be cleaned up after has to outlive the workspace. It holds IDs, a type and a date.
      || CASE WHEN v_table.relname = 'domain_event_outbox' THEN ' AND event_type <> ''source.disconnected''' ELSE '' END
      USING OLD.id::text;
  END LOOP;
  RETURN NULL;
END;
$$;
-- After the workspace's own linked rows. Triggers on those rows may still write later in the same deletion: today only
-- the connector one does, and its event is meant to stay.
CREATE TRIGGER zz_clear_unlinked_workspace_rows AFTER DELETE ON public.organizations
  FOR EACH ROW EXECUTE FUNCTION public.clear_unlinked_workspace_rows();

CREATE FUNCTION public.delete_workspace(p_org_id uuid, p_deleted_by uuid) RETURNS timestamptz
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
BEGIN
  PERFORM pg_catalog.set_config('gravitre.deleted_by', coalesce(p_deleted_by::text, ''), true);
  DELETE FROM public.organizations WHERE id = p_org_id;
  PERFORM pg_catalog.set_config('gravitre.deleted_by', '', true);
  RETURN (SELECT deleted_at FROM public.deleted_workspaces WHERE org_id = p_org_id);
END;
$$;

CREATE FUNCTION public.replay_workspace_deletions(p_deleted jsonb) RETURNS TABLE (org_id uuid, outcome text)
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE
  v_item record;
BEGIN
  FOR v_item IN SELECT * FROM pg_catalog.jsonb_to_recordset(p_deleted) AS x(org_id uuid, deleted_by uuid, deleted_at timestamptz)
  LOOP
    org_id := v_item.org_id;
    IF v_item.org_id IS NULL OR v_item.deleted_at IS NULL THEN
      RAISE EXCEPTION 'Each deletion needs its workspace and its date' USING ERRCODE = '22023';
    ELSIF NOT EXISTS (SELECT 1 FROM public.organizations o WHERE o.id = v_item.org_id) THEN
      outcome := 'already gone';
    ELSE
      BEGIN  -- Each on its own: one that can't be deleted doesn't stop the others, and must stay closed until someone looks.
        PERFORM pg_catalog.set_config('gravitre.deleted_at', v_item.deleted_at::text, true);
        PERFORM public.delete_workspace(v_item.org_id, v_item.deleted_by);
        outcome := 'deleted again';
      EXCEPTION WHEN OTHERS THEN
        outcome := CASE WHEN EXISTS (SELECT 1 FROM public.org_legal_holds h WHERE h.org_id = v_item.org_id AND h.released_at IS NULL)
                        THEN 'refused: legal hold' ELSE 'failed: ' || SQLSTATE END;
      END;
      PERFORM pg_catalog.set_config('gravitre.deleted_at', '', true);
    END IF;
    RETURN NEXT;
  END LOOP;
END;
$$;

CREATE FUNCTION public.expire_deleted_workspace_audit() RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
  v_gone int;
BEGIN
  DELETE FROM public.deleted_workspaces WHERE expires_at <= now();
  GET DIAGNOSTICS v_gone = ROW_COUNT;
  RETURN v_gone;
END;
$$;

REVOKE ALL ON FUNCTION public.plain_audit_code(text), public.keep_profiles_of_other_workspaces(uuid), public.keep_deleted_workspace_audit(), public.clear_unlinked_workspace_rows(),
  public.delete_workspace(uuid, uuid), public.replay_workspace_deletions(jsonb), public.expire_deleted_workspace_audit()
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.delete_workspace(uuid, uuid), public.replay_workspace_deletions(jsonb),
  public.expire_deleted_workspace_audit() TO service_role;
