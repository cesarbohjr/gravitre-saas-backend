-- Disposable prototype only. This file is deliberately not a product migration.
-- Pin ownership before the existing Core dispatch trigger seals the receipt.
ALTER TABLE public.core_governed_decision_links
  ADD COLUMN qa_actioned_recorder text CHECK (qa_actioned_recorder IN ('legacy', 'receipt'));

CREATE FUNCTION public.qa_pin_actioned_recorder(
  p_org uuid, p_environment_id uuid, p_run uuid, p_step uuid, p_key text, p_owner text
) RETURNS text LANGUAGE plpgsql SET search_path='' AS $$
DECLARE
  l public.core_governed_decision_links%ROWTYPE;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role'
     OR p_owner IS NULL OR p_owner NOT IN ('legacy', 'receipt') THEN RETURN 'deferred'; END IF;
  SELECT * INTO l FROM public.core_governed_decision_links
    WHERE org_id=p_org AND environment_id=p_environment_id
      AND run_id=p_run AND step_row_id=p_step AND write_key=p_key FOR UPDATE;
  IF NOT FOUND THEN RETURN 'deferred'; END IF;
  IF l.qa_actioned_recorder IS NOT NULL THEN
    RETURN CASE WHEN l.qa_actioned_recorder=p_owner THEN 'unchanged' ELSE 'conflict' END;
  END IF;
  IF l.receipt_id IS NOT NULL OR l.dispatched_generation IS NOT NULL THEN RETURN 'deferred'; END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.workflow_runs r JOIN public.workflow_steps s
      ON s.run_id=r.id AND s.org_id=r.org_id
    JOIN public.environments e ON e.org_id=r.org_id AND e.id=p_environment_id
    WHERE r.id=l.run_id AND r.org_id=l.org_id AND r.run_hash=l.run_hash
      AND r.environment=l.environment AND e.name=l.environment AND e.is_active
      AND r.workflow_version_id=l.workflow_version_id AND r.status='running'
      AND s.id=l.step_row_id AND s.step_id=l.step_key AND s.status='running'
  ) THEN RETURN 'deferred'; END IF;
  IF p_owner='receipt' AND NOT EXISTS (
    SELECT 1 FROM public.nexus_step_consent_pins p
    JOIN public.core_planner_step_handoffs h ON h.step_row_id=p.step_row_id
    JOIN public.nexus_exact_learning_consent g ON g.grant_id=p.grant_id
    WHERE p.step_row_id=l.step_row_id AND h.run_id=l.run_id AND h.org_id=l.org_id
      AND h.environment_id=l.environment_id AND h.decision_id=l.decision_id
      AND h.consumer=l.consumer AND h.policy_version=l.policy_version
      AND h.segment_key=l.segment_key AND h.selected_key=l.selected_key
      AND g.org_id=l.org_id AND g.environment_id=l.environment_id
      AND g.consumer=l.consumer AND g.policy_version=l.policy_version
      AND g.segment_key=l.segment_key AND g.revoked_at IS NULL
      AND g.granted_at<=p.pinned_at AND g.expires_at>clock_timestamp()
  ) THEN RETURN 'deferred'; END IF;
  UPDATE public.core_governed_decision_links SET qa_actioned_recorder=p_owner
    WHERE org_id=l.org_id AND write_key=l.write_key;
  RETURN 'pinned';
END $$;

CREATE FUNCTION public.qa_guard_actioned_recorder(
  p_org uuid, p_environment_id uuid, p_environment text, p_run uuid, p_step uuid,
  p_receipt uuid, p_owner text
) RETURNS text LANGUAGE plpgsql SET search_path='' AS $$
DECLARE
  l public.core_governed_decision_links%ROWTYPE;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_owner IS NULL
     OR p_owner NOT IN ('legacy','receipt') THEN RETURN 'deferred'; END IF;
  -- Follow existing receipt -> decision link order, not its inverse.
  PERFORM 1 FROM public.write_invoke_idempotency
    WHERE id=p_receipt AND org_id=p_org AND authority_run_id=p_run
      AND status='completed' AND dispatch_committed_at IS NOT NULL FOR SHARE;
  IF NOT FOUND THEN RETURN 'deferred'; END IF;
  SELECT * INTO l FROM public.core_governed_decision_links
    WHERE org_id=p_org AND environment_id=p_environment_id AND environment=p_environment
      AND run_id=p_run AND step_row_id=p_step AND receipt_id=p_receipt FOR SHARE;
  IF NOT FOUND OR l.qa_actioned_recorder IS NULL THEN RETURN 'deferred'; END IF;
  IF l.qa_actioned_recorder<>p_owner THEN RETURN 'excluded'; END IF;
  IF public.read_core_governed_decision_exact(p_org,p_environment_id,p_environment,
      l.consumer,l.policy_version,l.segment_key,l.selected_key,p_receipt) IS NULL
    THEN RETURN 'deferred'; END IF;
  -- This prototype intentionally supports only settled writes with an
  -- explicit independently read resource ID matching the sealed receipt.
  PERFORM 1 FROM public.workflow_steps s
    JOIN public.write_invoke_idempotency w ON w.id=p_receipt AND w.org_id=l.org_id
    WHERE s.id=l.step_row_id AND s.org_id=l.org_id AND s.run_id=l.run_id
      AND s.output_snapshot->'outcome_verified'='true'::jsonb
      AND nullif(s.output_snapshot#>>'{verification,resource_id}','')=w.result#>>'{data,id}'
    FOR SHARE OF s;
  IF NOT FOUND THEN RETURN 'deferred'; END IF;
  -- Eligibility may be withdrawn; ownership may never fall back to legacy.
  IF p_owner='receipt' AND NOT EXISTS (
    SELECT 1 FROM public.nexus_step_consent_pins p
      JOIN public.nexus_exact_learning_consent g ON g.grant_id=p.grant_id
    WHERE p.step_row_id=l.step_row_id AND g.org_id=l.org_id
      AND g.environment_id=l.environment_id AND g.consumer=l.consumer
      AND g.policy_version=l.policy_version AND g.segment_key=l.segment_key
      AND g.revoked_at IS NULL AND g.granted_at<=p.pinned_at AND g.expires_at>clock_timestamp()
  ) THEN RETURN 'deferred'; END IF;
  RETURN 'owned';
END $$;

REVOKE ALL ON FUNCTION public.qa_pin_actioned_recorder(uuid,uuid,uuid,uuid,text,text)
  FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON FUNCTION public.qa_guard_actioned_recorder(uuid,uuid,text,uuid,uuid,uuid,text)
  FROM PUBLIC, anon, authenticated, service_role;

-- Resolve from the persisted step row, not from the terminal summary's
-- provider/record aliases. Ownership is distinct from eligibility to record.
CREATE FUNCTION public.qa_resolve_step_actioned_owner(
  p_org uuid, p_environment_id uuid, p_environment text, p_run uuid, p_step uuid
) RETURNS jsonb LANGUAGE sql STABLE SET search_path='' AS $$
  SELECT jsonb_build_object('receipt_id',w.id,'owner',l.qa_actioned_recorder)
  FROM public.core_governed_decision_links l
  JOIN public.environments e ON e.id=l.environment_id AND e.org_id=l.org_id
    AND e.name COLLATE "C"=l.environment AND e.is_active
  JOIN public.workflow_runs r ON r.id=l.run_id AND r.org_id=l.org_id
    AND r.environment COLLATE "C"=l.environment AND r.workflow_id=l.workflow_id
    AND r.workflow_version_id=l.workflow_version_id AND r.run_hash=l.run_hash
  JOIN public.workflow_steps s ON s.id=l.step_row_id AND s.run_id=r.id AND s.org_id=l.org_id
    AND s.step_id COLLATE "C"=l.step_key AND s.step_type='invoke_tool'
  JOIN public.write_invoke_idempotency w ON w.id=l.receipt_id AND w.org_id=l.org_id
    AND w.authority_run_id=l.run_id AND w.idempotency_key COLLATE "C"=l.write_key
    AND w.invoke_action COLLATE "C"=l.action_key AND w.dispatch_claim_generation=l.dispatched_generation
    AND w.claim_generation=l.dispatched_generation AND w.dispatch_committed_at IS NOT NULL
  WHERE auth.role()='service_role' AND l.org_id=p_org AND l.environment_id=p_environment_id
    AND l.environment=p_environment AND l.run_id=p_run AND l.step_row_id=p_step
    AND l.qa_actioned_recorder IS NOT NULL
$$;
REVOKE ALL ON FUNCTION public.qa_resolve_step_actioned_owner(uuid,uuid,text,uuid,uuid)
  FROM PUBLIC, anon, authenticated, service_role;

-- Fixture acknowledgement shares the existing Core write identity and is
-- deliberately not an eligible Nexus receipt link or a product migration.
ALTER TABLE public.core_governed_decision_links
  ADD COLUMN qa_legacy_actioned_id uuid UNIQUE REFERENCES public.intelligence_outcome_events(id);
