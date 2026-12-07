-- Preserve the environment UUID chosen at creation. Do not infer an identity
-- for historical runs whose original environment may have been replaced.
CREATE OR REPLACE FUNCTION public.bind_workflow_run_environment_at_insert()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE bound_id uuid;
BEGIN
  SELECT e.id INTO bound_id
    FROM public.environments e
    WHERE e.org_id = NEW.org_id AND e.name = NEW.environment AND e.is_active IS TRUE
    FOR SHARE;
  IF NEW.parameters ? '_core_objective_environment'
     AND (bound_id IS NULL OR NEW.environment_id IS DISTINCT FROM bound_id
          OR NEW.parameters->>'_core_objective_environment' IS DISTINCT FROM bound_id::text
          OR NEW.status IS DISTINCT FROM 'pending_approval')
  THEN
    RAISE EXCEPTION 'objective workflow environment or approval changed' USING ERRCODE='23514';
  END IF;
  NEW.environment_id := bound_id;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.bind_workflow_run_environment_at_insert() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.bind_workflow_run_environment_at_insert() TO service_role;
DROP TRIGGER IF EXISTS bind_workflow_run_environment_at_insert ON public.workflow_runs;
CREATE TRIGGER bind_workflow_run_environment_at_insert BEFORE INSERT ON public.workflow_runs
FOR EACH ROW EXECUTE FUNCTION public.bind_workflow_run_environment_at_insert();
