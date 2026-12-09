-- The existing exact lineage reader must match the run's persisted environment
-- UUID as well as the link's UUID. A null run pin, an environment replacement,
-- or a mismatched pin is not upgraded by names, receipts, or caller metadata.
-- No backfill. Leave the older name-only reader and RPC grants unchanged.
-- This read returns dispatch lineage only, not independent business evidence.
CREATE OR REPLACE FUNCTION public.read_core_governed_decision_exact(
  p_org_id uuid, p_environment_id uuid, p_environment text, p_consumer text, p_policy_version text,
  p_segment_key text, p_selected_key text, p_receipt_id uuid
) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
  SELECT jsonb_build_object(
    'decision_id',l.decision_id,'run_id',l.run_id,'step_key',l.step_key,
    'workflow_id',l.workflow_id,'workflow_version_id',l.workflow_version_id,
    'selected_key',l.selected_key
  )
  FROM public.write_invoke_idempotency w
  JOIN public.core_governed_decision_links l
    ON l.org_id=w.org_id AND l.write_key=w.idempotency_key AND l.run_id=w.authority_run_id
    AND l.action_key=w.invoke_action AND l.receipt_id=w.id
    AND l.dispatched_generation=w.dispatch_claim_generation
  JOIN public.workflow_runs r ON r.id=l.run_id AND r.org_id=l.org_id
    AND r.environment=l.environment AND r.workflow_id=l.workflow_id
    AND r.workflow_version_id=l.workflow_version_id AND r.run_hash=l.run_hash
  JOIN public.workflow_steps s ON s.id=l.step_row_id AND s.run_id=l.run_id
    AND s.org_id=l.org_id AND s.step_id=l.step_key
  WHERE auth.role()='service_role' AND w.id=p_receipt_id AND l.org_id=p_org_id
    AND l.environment_id IS NOT DISTINCT FROM p_environment_id
    AND (p_environment_id IS NULL OR (
      r.environment_id=p_environment_id AND EXISTS (
        SELECT 1 FROM public.environments e WHERE e.id=p_environment_id AND e.org_id=p_org_id
          AND e.name=l.environment AND e.is_active IS TRUE
      )
    ))
    AND l.environment=p_environment AND l.consumer=p_consumer
    AND l.policy_version=p_policy_version AND l.segment_key=p_segment_key
    AND l.selected_key=p_selected_key
    AND w.status='completed' AND w.dispatch_committed_at IS NOT NULL
    AND w.claim_generation > 0 AND w.dispatch_claim_generation=w.claim_generation
    AND w.result->'success'='true'::jsonb
    AND s.status='completed' AND r.status='completed'
$$;
