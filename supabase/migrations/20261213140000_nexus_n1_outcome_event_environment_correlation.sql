-- Nexus N1 (owner-approved for review 2026-12-13): carry tenant environment and correlation on
-- execution.outcome_finalized, in the payload only. Event identity, type, idempotency key and
-- schema_version are unchanged; consumers that ignore unknown keys are unaffected.
--   payload.environment / payload.environment_id: from the run row (bound at insert)
--   payload.correlation_id: the run id (a run is the correlation root; causation remains an open gap)
-- Rollback: re-run emit_workflow_run_terminal_event from 20261012024141_domain_event_outbox.sql.
-- Proof: backend/tests/db/test_nexus_n1_event_proposal_pg.py (throwaway PostgreSQL, includes rollback).
-- Status: REVIEW ONLY. Not applied to any managed database. Applying it to staging or production
-- needs explicit owner approval and the repo's migration governance runbook; do not merge it to
-- development or main without that approval.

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
