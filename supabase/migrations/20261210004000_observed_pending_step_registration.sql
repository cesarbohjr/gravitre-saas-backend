-- Forward-only registration prerequisites. Existing rows receive no inferred observation or consent.
CREATE TABLE public.core_planner_step_handoffs (
  step_row_id uuid PRIMARY KEY REFERENCES public.workflow_steps(id) ON DELETE CASCADE,
  run_id uuid NOT NULL REFERENCES public.workflow_runs(id) ON DELETE CASCADE,
  org_id uuid NOT NULL,
  environment_id uuid NOT NULL,
  environment text COLLATE "C" NOT NULL,
  workflow_version_id uuid NOT NULL,
  run_hash text NOT NULL,
  step_key text COLLATE "C" NOT NULL,
  action_key text COLLATE "C" NOT NULL,
  decision_id uuid NOT NULL,
  consumer text COLLATE "C" NOT NULL CHECK (consumer='model-selector'),
  policy_version text COLLATE "C" NOT NULL,
  segment_key text COLLATE "C" NOT NULL,
  selected_key text COLLATE "C" NOT NULL CHECK (selected_key IN ('llm:fast','llm:standard','llm:reasoning')),
  UNIQUE (org_id,environment_id,decision_id),
  UNIQUE (org_id,run_id,step_key)
);
CREATE INDEX core_planner_step_handoffs_run_idx ON public.core_planner_step_handoffs(run_id);
ALTER TABLE public.core_planner_step_handoffs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.core_planner_step_handoffs FROM PUBLIC, anon, authenticated, service_role;

-- Preserve a stale UUID rather than deleting the handoff when its environment
-- goes away: a replacement environment with the same name must never inherit it.
CREATE FUNCTION public.register_core_planner_handoff(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_run_id uuid,p_step_row_id uuid,
  p_action_key text,p_decision_id uuid,p_consumer text,p_policy_version text,p_segment_key text,p_selected_key text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  r record;
  s record;
  h public.core_planner_step_handoffs%ROWTYPE;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_environment_id IS NULL OR p_decision_id IS NULL
    OR p_consumer IS DISTINCT FROM 'model-selector' OR p_selected_key IS NULL
    OR p_selected_key NOT IN ('llm:fast','llm:standard','llm:reasoning')
    OR EXISTS (SELECT 1 FROM unnest(ARRAY[p_environment,p_action_key,p_policy_version,p_segment_key])
               AS val(value) WHERE value IS NULL OR value='' OR value<>btrim(value)) THEN
    RETURN 'rejected';
  END IF;
  SELECT id,workflow_version_id,run_hash,definition_snapshot INTO r FROM public.workflow_runs
    WHERE id=p_run_id AND org_id=p_org_id AND environment COLLATE "C"=p_environment
      AND environment_id=p_environment_id
      AND run_type='execute' AND status='pending_approval' AND approval_status='pending_approval' AND workflow_version_id IS NOT NULL
      AND run_hash<>'' FOR UPDATE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  PERFORM 1 FROM public.environments
    WHERE id=p_environment_id AND org_id=p_org_id AND name COLLATE "C"=p_environment AND is_active IS TRUE
    FOR SHARE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  SELECT id,step_id INTO s FROM public.workflow_steps
    WHERE id=p_step_row_id AND run_id=p_run_id AND org_id=p_org_id
      AND step_type='invoke_tool' AND status='pending' FOR UPDATE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  -- A step key must resolve uniquely within the original frozen definition.
  IF jsonb_typeof(r.definition_snapshot->'steps') IS DISTINCT FROM 'array' THEN RETURN 'rejected'; END IF;
  IF (SELECT count(*) FROM jsonb_array_elements(r.definition_snapshot->'steps') d
        WHERE d->>'id'=s.step_id) <> 1 OR NOT EXISTS (
      SELECT 1 FROM jsonb_array_elements(r.definition_snapshot->'steps') d
       WHERE d->>'id'=s.step_id AND d->>'type'='invoke_tool'
         AND (d->'config'->>'action') COLLATE "C"=p_action_key)
  THEN RETURN 'rejected'; END IF;
  SELECT * INTO h FROM public.core_planner_step_handoffs WHERE step_row_id=p_step_row_id;
  IF FOUND THEN
    IF (h.org_id,h.environment_id,h.environment,h.run_id,h.workflow_version_id,h.run_hash,h.step_key,
        h.action_key,h.decision_id,h.consumer,h.policy_version,h.segment_key,h.selected_key)
       IS NOT DISTINCT FROM
       (p_org_id,p_environment_id,p_environment,p_run_id,r.workflow_version_id,r.run_hash,s.step_id,
        p_action_key,p_decision_id,p_consumer,p_policy_version,p_segment_key,p_selected_key) THEN
      RETURN 'duplicate';
    END IF;
    RETURN 'conflict';
  END IF;
  INSERT INTO public.core_planner_step_handoffs
    (step_row_id,run_id,org_id,environment_id,environment,workflow_version_id,run_hash,step_key,action_key,
     decision_id,consumer,policy_version,segment_key,selected_key)
  VALUES (p_step_row_id,p_run_id,p_org_id,p_environment_id,p_environment,r.workflow_version_id,r.run_hash,
          s.step_id,p_action_key,p_decision_id,p_consumer,p_policy_version,p_segment_key,p_selected_key)
  ON CONFLICT DO NOTHING;
  IF FOUND THEN RETURN 'registered'; END IF;
  RETURN 'conflict';
END
$$;

REVOKE ALL ON FUNCTION public.register_core_planner_handoff(uuid,uuid,text,uuid,uuid,text,uuid,text,text,text,text)
  FROM PUBLIC,anon,authenticated,service_role;

CREATE TABLE public.nexus_exact_learning_consent (
  grant_id uuid PRIMARY KEY,
  org_id uuid NOT NULL,
  environment_id uuid NOT NULL REFERENCES public.environments(id) ON DELETE CASCADE,
  consumer text COLLATE "C" NOT NULL CHECK (consumer='model-selector'),
  policy_version text COLLATE "C" NOT NULL CHECK (policy_version<>'' AND policy_version=btrim(policy_version)),
  segment_key text COLLATE "C" NOT NULL CHECK (segment_key<>'' AND segment_key=btrim(segment_key)),
  granted_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  CHECK (isfinite(granted_at) AND isfinite(expires_at) AND expires_at > granted_at),
  CHECK (revoked_at IS NULL OR (isfinite(revoked_at) AND revoked_at >= granted_at))
);
ALTER TABLE public.nexus_exact_learning_consent ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_exact_learning_consent FROM PUBLIC, anon, authenticated, service_role;
CREATE INDEX nexus_exact_learning_consent_scope_idx ON public.nexus_exact_learning_consent
  (environment_id,org_id,consumer,policy_version,segment_key,granted_at);

CREATE TABLE public.nexus_step_consent_pins (
  step_row_id uuid PRIMARY KEY REFERENCES public.core_planner_step_handoffs(step_row_id) ON DELETE CASCADE,
  grant_id uuid NOT NULL REFERENCES public.nexus_exact_learning_consent(grant_id) ON DELETE CASCADE,
  pinned_at timestamptz NOT NULL
);
ALTER TABLE public.nexus_step_consent_pins ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_step_consent_pins FROM PUBLIC, anon, authenticated, service_role;
CREATE INDEX nexus_step_consent_pins_grant_idx ON public.nexus_step_consent_pins(grant_id);

CREATE FUNCTION public.register_nexus_consented_handoff(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_run_id uuid,p_step_row_id uuid,
  p_action_key text,p_decision_id uuid,p_consumer text,p_policy_version text,p_segment_key text,p_selected_key text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  registration text;
  granted uuid[] := ARRAY[]::uuid[];
  grant_row record;
  pin_time timestamptz;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' THEN RETURN 'rejected'; END IF;

  -- The canonical registration owns the pending run lock and validates
  -- the immutable step and exact environment. No second authority.
  registration := public.register_core_planner_handoff(p_org_id,p_environment_id,p_environment,p_run_id,
    p_step_row_id,p_action_key,p_decision_id,p_consumer,p_policy_version,p_segment_key,p_selected_key);
  IF registration='duplicate' THEN
    -- Never retrofit a previously unconsented decision or substitute a later grant.
    IF EXISTS (SELECT 1 FROM public.nexus_step_consent_pins x WHERE x.step_row_id=p_step_row_id) THEN
      RETURN 'duplicate';
    END IF;
    RETURN 'unconsented';
  END IF;
  IF registration IS DISTINCT FROM 'registered' THEN RETURN registration; END IF;

  pin_time := clock_timestamp();
  FOR grant_row IN
    SELECT c.grant_id FROM public.nexus_exact_learning_consent c
    WHERE c.org_id=p_org_id AND c.environment_id=p_environment_id AND c.consumer=p_consumer
      AND c.policy_version=p_policy_version AND c.segment_key=p_segment_key
      AND c.granted_at<=pin_time AND c.expires_at>pin_time AND c.revoked_at IS NULL
    ORDER BY c.grant_id LIMIT 2 FOR SHARE
  LOOP
    granted := array_append(granted,grant_row.grant_id);
  END LOOP;
  IF cardinality(granted)<>1 THEN RETURN 'unconsented'; END IF;

  INSERT INTO public.nexus_step_consent_pins VALUES (p_step_row_id,granted[1],pin_time);
  RETURN 'pinned';
END
$$;
REVOKE ALL ON FUNCTION public.register_nexus_consented_handoff(uuid,uuid,text,uuid,uuid,text,uuid,text,text,text,text)
  FROM PUBLIC, anon, authenticated;

-- No membership is provisioned here. The producer requires separately authorized role mapping.
CREATE ROLE gravitre_model_attestor NOLOGIN NOINHERIT;
CREATE TABLE public.nexus_model_call_attestations (
  model_call_id uuid PRIMARY KEY REFERENCES public.model_calls(id) ON DELETE RESTRICT,
  org_id uuid NOT NULL,
  environment_id uuid NOT NULL,
  decision_id uuid NOT NULL,
  requested_model text COLLATE "C" NOT NULL,
  provider text COLLATE "C" NOT NULL,
  recommendation_id text COLLATE "C" NOT NULL,
  action_key text COLLATE "C" NOT NULL
);
ALTER TABLE public.nexus_model_call_attestations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_model_call_attestations FROM PUBLIC,anon,authenticated,service_role,gravitre_model_attestor;

ALTER TABLE public.core_planner_step_handoffs
  ADD COLUMN observed_model_call_id uuid UNIQUE REFERENCES public.model_calls(id) ON DELETE SET NULL,
  ADD COLUMN observed_recommendation_id text;

-- Cost rows are written even for rejected output. The central model router
-- calls this only after successful moderation in the dark recommendation scope.
CREATE FUNCTION public.attest_nexus_moderated_model_call(
    p_model_call_id uuid,p_org_id uuid,p_environment_id uuid,p_decision_id uuid,p_model text,p_provider text,
    p_recommendation_id text,p_action_key text
) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
  IF p_environment_id IS NULL OR p_decision_id IS NULL OR EXISTS (
      SELECT 1 FROM unnest(ARRAY[p_recommendation_id,p_action_key]) v
       WHERE v IS NULL OR length(v) NOT BETWEEN 1 AND 120 OR v<>btrim(v))
  THEN RETURN false; END IF;
  INSERT INTO public.nexus_model_call_attestations
    (model_call_id,org_id,environment_id,decision_id,requested_model,provider,recommendation_id,action_key)
    SELECT c.id,c.org_id,p_environment_id,p_decision_id,c.model_name,c.provider,p_recommendation_id,p_action_key
      FROM public.model_calls c
     WHERE c.id=p_model_call_id AND c.org_id=p_org_id AND c.task_type='decision_reasoning'
       AND c.cache_hit IS FALSE AND c.used_fallback IS FALSE
       AND c.provider COLLATE "C"=p_provider AND c.model_name COLLATE "C"=p_model
    ON CONFLICT (model_call_id) DO NOTHING;
  RETURN FOUND;
END
$$;
REVOKE ALL ON FUNCTION public.attest_nexus_moderated_model_call(uuid,uuid,uuid,uuid,text,text,text,text)
  FROM PUBLIC,anon,authenticated,service_role;
GRANT USAGE ON SCHEMA public TO gravitre_model_attestor;
GRANT EXECUTE ON FUNCTION public.attest_nexus_moderated_model_call(uuid,uuid,uuid,uuid,text,text,text,text)
  TO gravitre_model_attestor;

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
    JOIN public.nexus_model_call_attestations a ON a.model_call_id=c.id AND a.org_id=c.org_id
    WHERE c.id=p_model_call_id AND c.org_id=p_org_id
      AND a.decision_id=p_decision_id AND a.environment_id=p_environment_id
      AND a.recommendation_id=p_recommendation_id AND a.action_key=p_action_key AND a.provider=p_provider
      AND c.task_type='decision_reasoning' AND c.cache_hit IS FALSE AND c.used_fallback IS FALSE
      AND c.model_name COLLATE "C"=p_model AND a.requested_model=p_model
      AND c.provider COLLATE "C"=p_provider
    FOR UPDATE OF c;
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
