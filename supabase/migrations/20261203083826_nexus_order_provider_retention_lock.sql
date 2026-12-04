-- Dark eligibility only. Retention and registration already lock model_calls
-- before touching its handoff. Follow that order without changing grants.
CREATE OR REPLACE FUNCTION public.lock_nexus_learning_eligibility(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_receipt_id uuid
) RETURNS timestamptz LANGUAGE plpgsql SET search_path='' AS $$
DECLARE
  locked_call_id uuid;
  expiry timestamptz;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_environment_id IS NULL THEN RETURN NULL; END IF;

  -- This first read only finds and holds the exact provider row. It grants
  -- nothing. In particular, do not lock the handoff before the provider row:
  -- ON DELETE SET NULL needs to update the handoff after deleting the call.
  SELECT c.id INTO locked_call_id FROM public.core_governed_decision_links l
    JOIN public.core_planner_step_handoffs h ON h.step_row_id=l.step_row_id
      AND h.org_id=l.org_id AND h.environment_id=l.environment_id AND h.decision_id=l.decision_id
    JOIN public.model_calls c ON c.id=h.observed_model_call_id AND c.org_id=h.org_id
      AND c.nexus_environment_id=h.environment_id AND c.nexus_decision_id=h.decision_id
    WHERE l.org_id=p_org_id AND l.environment_id=p_environment_id AND l.environment COLLATE "C"=p_environment
      AND l.receipt_id=p_receipt_id AND h.observed_recommendation_id IS NOT NULL
      AND c.task_type='decision_reasoning' AND c.cache_hit IS FALSE AND c.used_fallback IS FALSE
      AND c.model_name COLLATE "C"=c.nexus_requested_model COLLATE "C"
    FOR SHARE OF c;
  IF NOT FOUND THEN RETURN NULL; END IF;

  expiry := public.lock_nexus_learning_eligibility_with_pin(p_org_id,p_environment_id,p_environment,p_receipt_id);
  IF expiry IS NULL OR expiry<=clock_timestamp() THEN RETURN NULL; END IF;

  -- Recheck the link after the canonical guard has locked the receipt,
  -- handoff, and exact consent. Never let an earlier read authorize a
  -- different handoff, or a relinked receipt after waiting.
  PERFORM 1 FROM public.core_governed_decision_links l
    JOIN public.core_planner_step_handoffs h ON h.step_row_id=l.step_row_id
      AND h.org_id=l.org_id AND h.environment_id=l.environment_id AND h.decision_id=l.decision_id
    JOIN public.model_calls c ON c.id=locked_call_id AND c.id=h.observed_model_call_id AND c.org_id=h.org_id
      AND c.nexus_environment_id=h.environment_id AND c.nexus_decision_id=h.decision_id
    WHERE l.org_id=p_org_id AND l.environment_id=p_environment_id AND l.environment COLLATE "C"=p_environment
      AND l.receipt_id=p_receipt_id AND h.observed_recommendation_id IS NOT NULL;
  IF NOT FOUND OR expiry<=clock_timestamp() THEN RETURN NULL; END IF;
  RETURN expiry;
END
$$;
REVOKE ALL ON FUNCTION public.lock_nexus_learning_eligibility(uuid,uuid,text,uuid)
  FROM PUBLIC,anon,authenticated,service_role;
