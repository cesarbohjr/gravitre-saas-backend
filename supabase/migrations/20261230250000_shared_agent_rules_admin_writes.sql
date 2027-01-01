-- Only a workspace's owners and admins change what its shared agents are told, may use or may do. The server's routes ask for the
-- same role; this applies it to a write made straight to the database with a person's own login.
--
-- A member may still change how an agent looks and which voice it speaks with. What a person sets for themselves (preferences) is
-- kept apart from agents and isn't touched here. Viewers change nothing. The server's own writes are unaffected.
--
-- Needs caller_org_role, enforce_org_role_write_contract and changed_columns from earlier migrations. Safe to run again.
-- Rollback: restore agents_member_write_contract from 20261013040000, drop operators_member_write_contract and its trigger, and drop
-- the shared_agent_rules_admin_writes triggers.

CREATE OR REPLACE FUNCTION public.agents_member_write_contract()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  role_now text;
BEGIN
  IF current_user NOT IN ('anon', 'authenticated') THEN
    RETURN COALESCE(NEW, OLD);
  END IF;
  role_now := public.caller_org_role(CASE WHEN TG_OP = 'INSERT' THEN NEW.org_id ELSE OLD.org_id END);
  IF role_now NOT IN ('owner', 'admin', 'member') THEN
    RAISE EXCEPTION 'Viewers cannot create, edit or delete agents' USING ERRCODE = '42501';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF NEW.org_id IS DISTINCT FROM OLD.org_id OR NEW.created_by IS DISTINCT FROM OLD.created_by THEN
      RAISE EXCEPTION 'An agent''s organization and creator cannot change' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF role_now = 'member' AND (TG_OP <> 'UPDATE' OR NOT (public.changed_columns(to_jsonb(OLD), to_jsonb(NEW))
      <@ ARRAY['icon', 'avatar_color', 'avatar_url', 'personality', 'voice_profile', 'updated_at'])) THEN
    RAISE EXCEPTION 'Only an owner or admin can change a shared agent' USING ERRCODE = '42501';
  END IF;
  RETURN COALESCE(NEW, OLD);
END;
$$;
REVOKE ALL ON FUNCTION public.agents_member_write_contract() FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.operators_member_write_contract()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  role_now text;
BEGIN
  IF current_user NOT IN ('anon', 'authenticated') THEN
    RETURN COALESCE(NEW, OLD);
  END IF;
  role_now := public.caller_org_role(CASE WHEN TG_OP = 'INSERT' THEN NEW.org_id ELSE OLD.org_id END);
  IF TG_OP = 'UPDATE' AND NEW.org_id IS DISTINCT FROM OLD.org_id THEN
    RAISE EXCEPTION 'An agent''s organization cannot change' USING ERRCODE = '42501';
  END IF;
  IF role_now IN ('owner', 'admin') OR (role_now = 'member' AND TG_OP = 'UPDATE' AND public.changed_columns(to_jsonb(OLD), to_jsonb(NEW))
      <@ ARRAY['icon', 'avatar_color', 'avatar_url', 'updated_at']) THEN
    RETURN COALESCE(NEW, OLD);
  END IF;
  RAISE EXCEPTION 'Only an owner or admin can change a shared agent' USING ERRCODE = '42501';
END;
$$;
REVOKE ALL ON FUNCTION public.operators_member_write_contract() FROM PUBLIC, anon, authenticated;

DO $$
DECLARE
  target text;
BEGIN
  IF to_regclass('public.operators') IS NOT NULL THEN
    DROP TRIGGER IF EXISTS operators_member_write_contract ON public.operators;
    CREATE TRIGGER operators_member_write_contract
      BEFORE INSERT OR UPDATE OR DELETE ON public.operators
      FOR EACH ROW EXECUTE FUNCTION public.operators_member_write_contract();
    REVOKE TRUNCATE ON public.operators FROM anon, authenticated;
    REVOKE INSERT, UPDATE, DELETE ON public.operators FROM anon;
  END IF;
  FOREACH target IN ARRAY ARRAY['custom_instructions', 'agent_tool_permissions', 'agent_knowledge_assignments',
                                'operator_connector_bindings', 'operator_versions', 'operator_active_versions'] LOOP
    IF to_regclass('public.' || target) IS NULL THEN
      CONTINUE;
    END IF;
    EXECUTE format('DROP TRIGGER IF EXISTS shared_agent_rules_admin_writes ON public.%I', target);
    EXECUTE format('CREATE TRIGGER shared_agent_rules_admin_writes BEFORE INSERT OR UPDATE OR DELETE ON public.%I '
                   'FOR EACH ROW EXECUTE FUNCTION public.enforce_org_role_write_contract(%L)', target, 'owner,admin');
    EXECUTE format('REVOKE TRUNCATE ON public.%I FROM anon, authenticated', target);
    EXECUTE format('REVOKE INSERT, UPDATE, DELETE ON public.%I FROM anon', target);
  END LOOP;
END;
$$;
