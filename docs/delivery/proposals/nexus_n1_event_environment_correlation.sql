-- PROPOSAL ONLY (Nexus N1, 2026-12-13). NOT a migration and NOT applied anywhere.
-- Moving it into supabase/migrations and applying it to any managed database needs explicit owner approval.
--
-- Closes two recorded N1 gaps for execution.outcome_finalized without a schema change:
--   environment_not_carried -> payload.environment / payload.environment_id (from the run row,
--                              bound at insert by bind_workflow_run_environment_at_insert)
--   no_correlation_id       -> payload.correlation_id = the run id (a run is the correlation root;
--                              causation stays an open gap: no producer records a cause today)
-- The idempotency key, event type, and trigger condition are unchanged.
-- Rollback: re-run CREATE OR REPLACE FUNCTION public.emit_workflow_run_terminal_event() from
-- 20261012024141_domain_event_outbox.sql (payload loses the three keys; nothing else changes).
-- Tested on a throwaway cluster: backend/tests/db/test_nexus_n1_event_proposal_pg.py

CREATE OR REPLACE FUNCTION public.emit_workflow_run_terminal_event()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  terminal constant text[] := ARRAY[
    'completed', 'failed', 'cancelled', 'partial_success',
    'flagged_for_review', 'verification_inconclusive'
  ];
BEGIN
  IF NEW.status IS NULL OR NOT (NEW.status = ANY (terminal)) THEN
    RETURN NULL;
  END IF;
  IF TG_OP = 'UPDATE' AND OLD.status IS NOT DISTINCT FROM NEW.status THEN
    RETURN NULL;  -- parameter/metadata edits on an already-terminal run emit nothing
  END IF;

  INSERT INTO public.domain_event_outbox
    (org_id, event_type, aggregate_type, aggregate_id, idempotency_key, payload)
  VALUES (
    NEW.org_id,
    'execution.outcome_finalized',
    'workflow_run',
    NEW.id::text,
    NEW.id::text || ':' || NEW.status,
    jsonb_build_object(
      'run_id', NEW.id,
      'workflow_id', NEW.workflow_id,
      'status', NEW.status,
      'previous_status', CASE WHEN TG_OP = 'UPDATE' THEN OLD.status END,
      'completed_at', NEW.completed_at,
      -- N1: tenant environment and correlation travel with the event (payload only, schema_version 1 stays
      -- compatible: consumers that ignore unknown keys are unaffected).
      'environment', NEW.environment,
      'environment_id', NEW.environment_id,
      'correlation_id', NEW.id
    )
  )
  ON CONFLICT ON CONSTRAINT domain_event_outbox_idempotency DO NOTHING;
  RETURN NULL;
END;
$$;
