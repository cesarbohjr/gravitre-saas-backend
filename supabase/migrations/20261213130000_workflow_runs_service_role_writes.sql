-- GOV-Q1 F1(c): PROPOSAL. Do not apply to any managed database without explicit human approval.
--
-- workflow_runs carries run status, the approved definition_snapshot and the resume
-- checkpoint (parameters._graph_execution). The repo's org-scoped FOR ALL policies
-- (workflow_runs_org, workflow_runs_org_residency) let any org member's own session
-- INSERT or UPDATE those rows through the REST API. Only the backend (service_role)
-- writes runs and steps: the web app has no direct writes to either table. Client
-- sessions keep SELECT through the existing policies; nothing else changes.
--
-- workflow_steps is included because step retry rebuilds carried outputs from step
-- rows (_node_outputs_from_completed_steps).
-- Rollback: GRANT INSERT, UPDATE, DELETE ON public.workflow_runs, public.workflow_steps TO authenticated;
DO $$
BEGIN
  IF to_regclass('public.workflow_runs') IS NOT NULL THEN
    EXECUTE 'REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.workflow_runs FROM anon, authenticated';
  END IF;
  IF to_regclass('public.workflow_steps') IS NOT NULL THEN
    EXECUTE 'REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.workflow_steps FROM anon, authenticated';
  END IF;
END $$;
