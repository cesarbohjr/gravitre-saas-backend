-- Dark evidence only. No production invocation, historical tagging or learner.
ALTER TABLE public.model_calls
  ADD COLUMN nexus_decision_id uuid,
  ADD COLUMN nexus_environment_id uuid,
  ADD COLUMN nexus_requested_model text;

ALTER TABLE public.core_planner_step_handoffs
  ADD COLUMN observed_model_call_id uuid UNIQUE REFERENCES public.model_calls(id) ON DELETE SET NULL,
  ADD COLUMN observed_recommendation_id text;

-- Cost rows are written even for rejected output. The central model router
-- calls this only after successful moderation in the dark recommendation scope.
CREATE FUNCTION public.attest_nexus_moderated_model_call(
    p_model_call_id uuid,p_org_id uuid,p_environment_id uuid,p_decision_id uuid,p_model text,p_provider text
) RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
BEGIN
  IF p_environment_id IS NULL OR p_decision_id IS NULL THEN RETURN false; END IF;
  UPDATE public.model_calls c SET nexus_decision_id=p_decision_id,
    nexus_environment_id=p_environment_id,nexus_requested_model=p_model
    WHERE c.id=p_model_call_id AND c.org_id=p_org_id AND c.task_type='decision_reasoning'
      AND c.cache_hit IS FALSE AND c.used_fallback IS FALSE
      AND c.provider COLLATE "C"=p_provider AND c.model_name COLLATE "C"=p_model
      AND c.nexus_decision_id IS NULL AND c.nexus_environment_id IS NULL AND c.nexus_requested_model IS NULL;
  RETURN FOUND;
END
$$;
REVOKE ALL ON FUNCTION public.attest_nexus_moderated_model_call(uuid,uuid,uuid,uuid,text,text)
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.attest_nexus_moderated_model_call(uuid,uuid,uuid,uuid,text,text)
  TO service_role;

CREATE FUNCTION public.register_nexus_observed_handoff(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_run_id uuid,p_step_row_id uuid,
  p_action_key text,p_decision_id uuid,p_consumer text,p_policy_version text,p_segment_key text,p_selected_key text,
  p_model_call_id uuid,p_model text,p_provider text,p_recommendation_id text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  prior public.core_planner_step_handoffs%ROWTYPE;
  verdict text;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_model_call_id IS NULL
    OR nullif(btrim(p_model),'') IS NULL OR nullif(btrim(p_provider),'') IS NULL
    OR p_recommendation_id IS NULL OR length(p_recommendation_id) NOT BETWEEN 1 AND 120
    OR p_recommendation_id <> btrim(p_recommendation_id)
    THEN RETURN 'unobserved'; END IF;
  -- One provider call may attest one handoff. Lock it before Core
  -- registration so parallel claims cannot attach it to two different steps.
  PERFORM 1 FROM public.model_calls c
    WHERE c.id=p_model_call_id AND c.org_id=p_org_id
      AND c.nexus_decision_id=p_decision_id AND c.nexus_environment_id=p_environment_id
      AND c.task_type='decision_reasoning' AND c.cache_hit IS FALSE AND c.used_fallback IS FALSE
      AND c.model_name COLLATE "C"=p_model AND c.nexus_requested_model COLLATE "C"=p_model
      AND c.provider COLLATE "C"=p_provider
    FOR UPDATE;
  IF NOT FOUND THEN RETURN 'unobserved'; END IF;
  SELECT * INTO prior FROM public.core_planner_step_handoffs WHERE observed_model_call_id=p_model_call_id;
  IF FOUND AND prior.step_row_id<>p_step_row_id THEN RETURN 'conflict'; END IF;
  SELECT * INTO prior FROM public.core_planner_step_handoffs WHERE step_row_id=p_step_row_id;
  IF FOUND AND (prior.observed_model_call_id,prior.observed_recommendation_id)
      IS DISTINCT FROM (p_model_call_id,p_recommendation_id) THEN RETURN 'conflict'; END IF;

  verdict := public.register_nexus_consented_handoff(
    p_org_id,p_environment_id,p_environment,p_run_id,p_step_row_id,p_action_key,p_decision_id,
    p_consumer,p_policy_version,p_segment_key,p_selected_key);
  IF verdict NOT IN ('pinned','duplicate','unconsented') THEN RETURN verdict; END IF;
  -- A race with another call may have registered the same semantic handoff
  -- while this request waited for the Core run lock. Never replace its evidence.
  UPDATE public.core_planner_step_handoffs SET observed_model_call_id=p_model_call_id,
     observed_recommendation_id=p_recommendation_id
    WHERE step_row_id=p_step_row_id
      AND (observed_model_call_id IS NULL OR
          (observed_model_call_id=p_model_call_id AND observed_recommendation_id=p_recommendation_id));
  IF NOT FOUND THEN RETURN 'conflict'; END IF;
  RETURN verdict;
END
$$;
REVOKE ALL ON FUNCTION public.register_nexus_observed_handoff(
    uuid,uuid,text,uuid,uuid,text,uuid,text,text,text,text,uuid,text,text,text)
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.register_nexus_observed_handoff(
    uuid,uuid,text,uuid,uuid,text,uuid,text,text,text,text,uuid,text,text,text)
  TO service_role;
-- A service caller must use the observed wrapper; old consent pins with no
-- stored observation aren't retrofitted. The definer wrapper can still call it.
REVOKE EXECUTE ON FUNCTION public.register_nexus_consented_handoff(uuid,uuid,text,uuid,uuid,text,uuid,text,text,text,text)
  FROM service_role;

ALTER FUNCTION public.lock_nexus_learning_eligibility(uuid,uuid,text,uuid)
  RENAME TO lock_nexus_learning_eligibility_with_pin;

CREATE FUNCTION public.lock_nexus_learning_eligibility(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_receipt_id uuid
) RETURNS timestamptz LANGUAGE plpgsql SET search_path='' AS $$
DECLARE
  expiry timestamptz;
BEGIN
  expiry := public.lock_nexus_learning_eligibility_with_pin(p_org_id,p_environment_id,p_environment,p_receipt_id);
  IF expiry IS NULL THEN RETURN NULL; END IF;
  PERFORM 1 FROM public.core_governed_decision_links l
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
  RETURN expiry;
END
$$;
REVOKE ALL ON FUNCTION public.lock_nexus_learning_eligibility(uuid,uuid,text,uuid)
  FROM PUBLIC,anon,authenticated,service_role;
