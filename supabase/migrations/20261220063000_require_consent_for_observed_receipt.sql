-- NEXUS-DG-001. Preserve the original receipt and observation. Attribute only
-- through the grant pinned on that pending step and still valid at read time.
-- Replacement preserves the existing signature, owner and execution ACL.
-- Fail before creating a new function if the original restricted RPC is absent.
DO $$
BEGIN
  PERFORM 'public.observed_recommendation_for_receipt(uuid,uuid,uuid)'::regprocedure;
END
$$;

CREATE OR REPLACE FUNCTION public.observed_recommendation_for_receipt(
  p_org_id uuid, p_run_id uuid, p_receipt_id uuid
) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path='' AS $$
DECLARE
  v_action text;
  v_receipts int;
  v_handoffs int;
  v_recommendation text;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role'
     OR p_org_id IS NULL OR p_run_id IS NULL OR p_receipt_id IS NULL THEN
    RETURN NULL;
  END IF;

  SELECT w.invoke_action INTO v_action
    FROM public.write_invoke_idempotency w
   WHERE w.id = p_receipt_id AND w.org_id = p_org_id AND w.authority_run_id = p_run_id
     AND w.status = 'completed' AND w.dispatch_committed_at IS NOT NULL
     AND w.dispatch_claim_generation IS NOT NULL
     AND w.dispatch_claim_generation = w.claim_generation;
  IF NOT FOUND THEN RETURN NULL; END IF;

  SELECT count(*) INTO v_receipts
    FROM public.write_invoke_idempotency w
   WHERE w.org_id = p_org_id AND w.authority_run_id = p_run_id AND w.invoke_action = v_action
     AND w.status = 'completed' AND w.dispatch_committed_at IS NOT NULL
     AND w.dispatch_claim_generation IS NOT NULL
     AND w.dispatch_claim_generation = w.claim_generation;
  IF v_receipts <> 1 THEN RETURN NULL; END IF;

  SELECT count(*) INTO v_handoffs
    FROM public.core_planner_step_handoffs h
   WHERE h.org_id = p_org_id AND h.run_id = p_run_id AND h.action_key = v_action;
  IF v_handoffs <> 1 THEN RETURN NULL; END IF;

  SELECT h.observed_recommendation_id INTO v_recommendation
    FROM public.core_planner_step_handoffs h
    JOIN public.nexus_step_consent_pins pin ON pin.step_row_id = h.step_row_id
    JOIN public.nexus_exact_learning_consent c
      ON c.grant_id = pin.grant_id
     AND c.org_id = h.org_id AND c.environment_id = h.environment_id
     AND c.consumer = h.consumer AND c.policy_version = h.policy_version
     AND c.segment_key = h.segment_key
     AND c.granted_at <= pin.pinned_at AND pin.pinned_at < c.expires_at
     AND pin.pinned_at <= statement_timestamp() AND c.expires_at > statement_timestamp()
     AND c.revoked_at IS NULL
    JOIN public.nexus_model_call_attestations a
      ON a.model_call_id = h.observed_model_call_id
     AND a.org_id = h.org_id
     AND a.environment_id = h.environment_id
     AND a.decision_id = h.decision_id
     AND a.recommendation_id = h.observed_recommendation_id
     AND a.action_key = h.action_key
   WHERE h.org_id = p_org_id AND h.run_id = p_run_id AND h.action_key = v_action
     AND h.observed_model_call_id IS NOT NULL;
  RETURN v_recommendation;
END
$$;
