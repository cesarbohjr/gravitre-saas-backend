-- Core M1: create a workspace, its owner membership and its production
-- environment in one transaction.
--
-- POST /api/organizations (also used by MSP "Create client") wrote the
-- organization and the owner membership as two separate PostgREST requests
-- and never created an environment. A failure between them left a workspace
-- with no owner, and every route-created workspace had no production
-- environment, so environment-scoped routes refused it. Sign-up
-- (handle_new_user) already does all three inside its trigger transaction and
-- is not changed here.
--
-- create_workspace_with_owner:
--   * runs as one transaction: any failure leaves no organization, membership,
--     environment or request row behind;
--   * requires p_actor to be an existing auth user;
--   * with p_request_key, a replay (sequential or concurrent) by the same
--     actor returns the workspace the first call created, with created=false,
--     and never creates, updates or replaces a record. A concurrent replay
--     waits on the request row's primary key until the first call commits or
--     rolls back. Reusing a key for a different name/slug is refused
--     (GW409); a key whose workspace was deleted is refused (GW410), never
--     silently recreated;
--   * without p_request_key, every call creates a new workspace (unchanged
--     route behaviour).
--
-- Execution is restricted to service_role. SECURITY DEFINER with an empty
-- search_path; every object is schema-qualified.
--
-- Rollback (no data loss for existing workspaces):
--   DROP FUNCTION public.create_workspace_with_owner(uuid, text, text, uuid);
--   DROP TABLE public.workspace_creation_requests;

CREATE TABLE IF NOT EXISTS public.workspace_creation_requests (
  actor_user_id uuid NOT NULL,
  request_key uuid NOT NULL,
  name text NOT NULL,
  slug text NOT NULL,
  org_id uuid REFERENCES public.organizations(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (actor_user_id, request_key)
);

CREATE INDEX IF NOT EXISTS idx_workspace_creation_requests_org
  ON public.workspace_creation_requests(org_id);

ALTER TABLE public.workspace_creation_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.workspace_creation_requests FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.create_workspace_with_owner(
  p_actor uuid,
  p_name text,
  p_slug text,
  p_request_key uuid DEFAULT NULL
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
  v_name text := pg_catalog.btrim(coalesce(p_name, ''));
  v_slug text := pg_catalog.btrim(coalesce(p_slug, ''));
  v_request public.workspace_creation_requests%ROWTYPE;
  v_org public.organizations%ROWTYPE;
  v_env_id uuid;
BEGIN
  IF v_name = '' OR v_slug = '' THEN
    RAISE EXCEPTION 'Workspace name and slug are required' USING ERRCODE = '22023';
  END IF;
  IF p_actor IS NULL OR NOT EXISTS (SELECT 1 FROM auth.users u WHERE u.id = p_actor) THEN
    RAISE EXCEPTION 'Unknown workspace owner' USING ERRCODE = 'GW401';
  END IF;

  IF p_request_key IS NOT NULL THEN
    INSERT INTO public.workspace_creation_requests (actor_user_id, request_key, name, slug)
    VALUES (p_actor, p_request_key, v_name, v_slug)
    ON CONFLICT (actor_user_id, request_key) DO NOTHING;

    IF NOT FOUND THEN
      SELECT * INTO STRICT v_request
        FROM public.workspace_creation_requests r
       WHERE r.actor_user_id = p_actor AND r.request_key = p_request_key;
      IF v_request.name <> v_name OR v_request.slug <> v_slug THEN
        RAISE EXCEPTION 'This request key was already used for a different workspace'
          USING ERRCODE = 'GW409';
      END IF;
      IF v_request.org_id IS NOT NULL THEN
        SELECT * INTO v_org FROM public.organizations o WHERE o.id = v_request.org_id;
      END IF;
      IF v_org.id IS NULL THEN
        RAISE EXCEPTION 'The workspace created by this request no longer exists'
          USING ERRCODE = 'GW410';
      END IF;
      SELECT e.id INTO v_env_id
        FROM public.environments e
       WHERE e.org_id = v_org.id AND e.name = 'production';
      RETURN pg_catalog.jsonb_build_object(
        'created', false,
        'organization', pg_catalog.to_jsonb(v_org),
        'environment_id', v_env_id
      );
    END IF;
  END IF;

  INSERT INTO public.organizations (name, slug, status)
  VALUES (v_name, v_slug, 'active')
  RETURNING * INTO v_org;

  INSERT INTO public.organization_members (org_id, user_id, role)
  VALUES (v_org.id, p_actor, 'owner');

  INSERT INTO public.environments (org_id, name, is_active)
  VALUES (v_org.id, 'production', true)
  RETURNING id INTO v_env_id;

  IF p_request_key IS NOT NULL THEN
    UPDATE public.workspace_creation_requests r
       SET org_id = v_org.id
     WHERE r.actor_user_id = p_actor AND r.request_key = p_request_key;
  END IF;

  RETURN pg_catalog.jsonb_build_object(
    'created', true,
    'organization', pg_catalog.to_jsonb(v_org),
    'environment_id', v_env_id
  );
END;
$$;

REVOKE ALL ON FUNCTION public.create_workspace_with_owner(uuid, text, text, uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.create_workspace_with_owner(uuid, text, text, uuid) FROM anon, authenticated;
GRANT EXECUTE ON FUNCTION public.create_workspace_with_owner(uuid, text, text, uuid) TO service_role;
