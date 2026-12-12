-- O1: the ACTIONED bridge may read the attested recommendation behind a run's receipted write.
--
-- core_planner_step_handoffs and nexus_model_call_attestations stay revoked from
-- service_role. This definer read returns one text value, and only when every
-- link holds:
--   * the receipt is the run's one committed, completed receipt for its action
--     (the rule committed_run_receipt applies in the backend);
--   * that run has exactly one Core handoff for the same action;
--   * the handoff carries an observed model call whose attestation matches it
--     on org, environment, decision, recommendation and action.
-- Anything else returns NULL: no recommendation is inferred, and existing rows
-- are not backfilled. Forward-only; reads only.
CREATE FUNCTION public.observed_recommendation_for_receipt(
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
REVOKE ALL ON FUNCTION public.observed_recommendation_for_receipt(uuid, uuid, uuid)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.observed_recommendation_for_receipt(uuid, uuid, uuid)
  TO service_role;
