-- Preserve the environment UUID chosen at creation. Do not infer an identity
-- for historical runs whose original environment may have been replaced.
CREATE OR REPLACE FUNCTION public.bind_workflow_run_environment_at_insert()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
  SELECT e.id INTO NEW.environment_id
    FROM public.environments e
    WHERE e.org_id = NEW.org_id AND e.name = NEW.environment AND e.is_active IS TRUE
    FOR SHARE;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.bind_workflow_run_environment_at_insert() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.bind_workflow_run_environment_at_insert() TO service_role;
DROP TRIGGER IF EXISTS bind_workflow_run_environment_at_insert ON public.workflow_runs;
CREATE TRIGGER bind_workflow_run_environment_at_insert BEFORE INSERT ON public.workflow_runs
FOR EACH ROW EXECUTE FUNCTION public.bind_workflow_run_environment_at_insert();
