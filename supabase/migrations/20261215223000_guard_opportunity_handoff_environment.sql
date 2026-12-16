-- Scope confirmed Opportunity Play handoffs without classifying them as Objectives.
-- Extend the existing insert fence; keep the Objective predicate unchanged.
CREATE OR REPLACE FUNCTION public.bind_workflow_run_environment_at_insert()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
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
  IF NEW.parameters ? '_core_opportunity_environment'
     AND (NEW.parameters ? '_core_objective_environment'
          OR bound_id IS NULL OR NEW.environment_id IS DISTINCT FROM bound_id
          OR NEW.parameters->>'_core_opportunity_environment' IS DISTINCT FROM bound_id::text
          OR NEW.status IS DISTINCT FROM 'pending_approval'
          OR NEW.approval_status IS DISTINCT FROM 'pending_approval'
          OR coalesce(NEW.required_approvals, 0) < 1)
  THEN
    RAISE EXCEPTION 'opportunity workflow environment or approval changed' USING ERRCODE='23514';
  END IF;
  NEW.environment_id := bound_id;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.bind_workflow_run_environment_at_insert() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.bind_workflow_run_environment_at_insert() TO service_role;

-- Only newly marked Opportunity runs are affected. An old run cannot be
-- retroactively granted the marker. Approval/dispatch after workspace replacement fails.
CREATE OR REPLACE FUNCTION public.guard_opportunity_handoff_environment_at_update()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE bound_id uuid;
BEGIN
  IF NOT coalesce(OLD.parameters ? '_core_opportunity_environment', false) THEN
    IF NEW.parameters ? '_core_opportunity_environment' THEN
      RAISE EXCEPTION 'opportunity workflow scope is immutable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.parameters->>'_core_opportunity_environment' IS DISTINCT FROM
       OLD.parameters->>'_core_opportunity_environment'
     OR NEW.org_id IS DISTINCT FROM OLD.org_id
     OR NEW.environment IS DISTINCT FROM OLD.environment
     OR NEW.environment_id IS DISTINCT FROM OLD.environment_id
     OR NEW.triggered_by IS DISTINCT FROM OLD.triggered_by
  THEN
    RAISE EXCEPTION 'opportunity workflow scope is immutable' USING ERRCODE='23514';
  END IF;
  IF (NEW.status = 'running' AND NEW.status IS DISTINCT FROM OLD.status)
     OR (NEW.approval_status = 'approved' AND NEW.approval_status IS DISTINCT FROM OLD.approval_status)
  THEN
    SELECT e.id INTO bound_id
      FROM public.environments e
      WHERE e.org_id = NEW.org_id AND e.name = NEW.environment AND e.is_active IS TRUE
      FOR SHARE;
    IF bound_id IS NULL OR NEW.environment_id IS DISTINCT FROM bound_id
       OR NEW.parameters->>'_core_opportunity_environment' IS DISTINCT FROM bound_id::text
       OR NEW.approval_status IS DISTINCT FROM 'approved'
       OR coalesce(NEW.required_approvals, 0) < 1
    THEN
      RAISE EXCEPTION 'opportunity workflow environment or approval changed' USING ERRCODE='23514';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.guard_opportunity_handoff_environment_at_update() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.guard_opportunity_handoff_environment_at_update() TO service_role;
DROP TRIGGER IF EXISTS guard_opportunity_handoff_environment_at_update ON public.workflow_runs;
CREATE TRIGGER guard_opportunity_handoff_environment_at_update BEFORE UPDATE ON public.workflow_runs
FOR EACH ROW EXECUTE FUNCTION public.guard_opportunity_handoff_environment_at_update();
