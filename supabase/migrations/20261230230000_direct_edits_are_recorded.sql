-- The website saves some agent and workflow edits straight to the database with the person's own login, so the server never sees them.
-- Each one leaves the same record a server edit does: who, what and which values changed. Of the values, only its name and
-- status are copied. Safe to run again. Rollback: drop both triggers and the function.

CREATE OR REPLACE FUNCTION public.record_direct_edit()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  before jsonb := CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END;
  after jsonb := CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END;
  target jsonb := coalesce(after, before);
  fields text[] := '{}';
BEGIN
  IF TG_OP = 'UPDATE' THEN
    fields := array_remove(public.changed_columns(before, after), 'updated_at');
    IF cardinality(fields) = 0 THEN
      RETURN NULL;
    END IF;
  END IF;
  INSERT INTO public.audit_logs (org_id, action, actor_id, actor, resource_type, resource_id, details)
  VALUES (
    (target ->> 'org_id')::uuid,
    TG_ARGV[0] || CASE TG_OP WHEN 'INSERT' THEN '.created' WHEN 'UPDATE' THEN '.updated' ELSE '.deleted' END,
    (SELECT id FROM auth.users WHERE id = auth.uid()),
    auth.uid()::text,
    TG_ARGV[0],
    (target ->> 'id')::uuid,
    jsonb_strip_nulls(jsonb_build_object('name', target ->> 'name', 'status', target ->> 'status', 'from', 'website'))
      || CASE WHEN TG_OP = 'UPDATE' THEN jsonb_build_object('fields', to_jsonb(fields)) ELSE '{}'::jsonb END
  );
  RETURN NULL;
END;
$$;

REVOKE ALL ON FUNCTION public.record_direct_edit() FROM PUBLIC, anon, authenticated;

-- Only a person's own login: the server records its own edits.
DROP TRIGGER IF EXISTS agents_direct_edit_recorded ON public.agents;
CREATE TRIGGER agents_direct_edit_recorded
  AFTER INSERT OR UPDATE OR DELETE ON public.agents
  FOR EACH ROW WHEN (current_user = 'authenticated')
  EXECUTE FUNCTION public.record_direct_edit('agent');

DROP TRIGGER IF EXISTS workflows_direct_edit_recorded ON public.workflows;
CREATE TRIGGER workflows_direct_edit_recorded
  AFTER INSERT OR UPDATE OR DELETE ON public.workflows
  FOR EACH ROW WHEN (current_user = 'authenticated')
  EXECUTE FUNCTION public.record_direct_edit('workflow');
