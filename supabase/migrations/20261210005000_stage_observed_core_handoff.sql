-- Core lineage storage. No backfill, approval change, or learning activation.
CREATE TABLE public.core_governed_decision_links (
  org_id uuid NOT NULL,
  environment_id uuid NOT NULL,
  environment text COLLATE "C" NOT NULL,
  run_id uuid NOT NULL REFERENCES public.workflow_runs(id) ON DELETE CASCADE,
  step_row_id uuid NOT NULL REFERENCES public.workflow_steps(id) ON DELETE CASCADE,
  workflow_id uuid NOT NULL,
  workflow_version_id uuid NOT NULL,
  run_hash text NOT NULL,
  step_key text COLLATE "C" NOT NULL,
  write_key text COLLATE "C" NOT NULL,
  action_key text COLLATE "C" NOT NULL,
  decision_id uuid NOT NULL,
  consumer text COLLATE "C" NOT NULL,
  policy_version text COLLATE "C" NOT NULL,
  segment_key text COLLATE "C" NOT NULL,
  selected_key text COLLATE "C" NOT NULL,
  receipt_id uuid UNIQUE,
  dispatched_generation bigint,
  CHECK ((receipt_id IS NULL) = (dispatched_generation IS NULL)),
  PRIMARY KEY (org_id, write_key),
  UNIQUE (org_id, environment, decision_id),
  UNIQUE (step_row_id)
);
CREATE INDEX core_governed_decision_links_run_idx ON public.core_governed_decision_links (run_id);
ALTER TABLE public.core_governed_decision_links ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.core_governed_decision_links FROM PUBLIC, anon, authenticated, service_role;

-- Staging records lineage before reservation. It does not dispatch or grant consent.
CREATE FUNCTION public.stage_durable_core_handoff(
  p_org_id uuid, p_environment text, p_run_id uuid, p_step_key text, p_action_key text, p_write_key text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  h public.core_planner_step_handoffs%ROWTYPE;
  r public.workflow_runs%ROWTYPE;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_write_key IS NULL
     OR p_write_key='' OR p_write_key<>btrim(p_write_key) THEN RETURN 'rejected'; END IF;
  SELECT * INTO r FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id FOR UPDATE;
  IF NOT FOUND THEN RETURN 'absent'; END IF;
  SELECT * INTO h FROM public.core_planner_step_handoffs
    WHERE org_id=p_org_id AND run_id=p_run_id AND step_key=p_step_key FOR SHARE;
  IF NOT FOUND THEN RETURN 'absent'; END IF;
  IF r.run_type IS DISTINCT FROM 'execute' OR r.status IS DISTINCT FROM 'running'
     OR r.approval_status IS DISTINCT FROM 'approved' OR r.workflow_id IS NULL
     OR (r.environment_id,r.environment,r.workflow_version_id,r.run_hash)
        IS DISTINCT FROM (h.environment_id,h.environment,h.workflow_version_id,h.run_hash)
     OR (p_environment,p_action_key) IS DISTINCT FROM (h.environment,h.action_key)
     OR jsonb_typeof(r.definition_snapshot->'steps') IS DISTINCT FROM 'array'
  THEN RETURN 'rejected'; END IF;
  IF (SELECT count(*) FROM jsonb_array_elements(r.definition_snapshot->'steps') d
      WHERE d->>'id'=h.step_key) <> 1 OR NOT EXISTS (
      SELECT FROM jsonb_array_elements(r.definition_snapshot->'steps') d
      WHERE d->>'id'=h.step_key AND d->>'type'='invoke_tool' AND d->'config'->>'action'=h.action_key)
  THEN RETURN 'rejected'; END IF;
  PERFORM 1 FROM public.environments WHERE id=h.environment_id AND org_id=h.org_id
    AND name=h.environment AND is_active IS TRUE FOR SHARE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  PERFORM 1 FROM public.workflow_steps WHERE id=h.step_row_id AND run_id=h.run_id AND org_id=h.org_id
    AND step_id=h.step_key AND step_type='invoke_tool' AND status='running' FOR SHARE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  PERFORM 1 FROM public.nexus_model_call_attestations a
    WHERE a.model_call_id=h.observed_model_call_id AND a.org_id=h.org_id
      AND a.environment_id=h.environment_id AND a.decision_id=h.decision_id
      AND a.recommendation_id=h.observed_recommendation_id AND a.action_key=h.action_key FOR SHARE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;

  IF EXISTS (SELECT FROM public.core_governed_decision_links l
    WHERE (l.org_id,l.environment_id,l.environment,l.run_id,l.step_row_id,l.workflow_id,
           l.workflow_version_id,l.run_hash,l.step_key,l.write_key,l.action_key,l.decision_id,
           l.consumer,l.policy_version,l.segment_key,l.selected_key)
        = (h.org_id,h.environment_id,h.environment,h.run_id,h.step_row_id,r.workflow_id,
           h.workflow_version_id,h.run_hash,h.step_key,p_write_key,h.action_key,h.decision_id,
           h.consumer,h.policy_version,h.segment_key,h.selected_key))
  THEN RETURN 'duplicate'; END IF;
  IF EXISTS (SELECT FROM public.write_invoke_idempotency WHERE org_id=h.org_id AND idempotency_key=p_write_key)
  THEN RETURN 'rejected'; END IF;

  INSERT INTO public.core_governed_decision_links
    (org_id,environment_id,environment,run_id,step_row_id,workflow_id,workflow_version_id,run_hash,
     step_key,write_key,action_key,decision_id,consumer,policy_version,segment_key,selected_key)
    VALUES (h.org_id,h.environment_id,h.environment,h.run_id,h.step_row_id,r.workflow_id,h.workflow_version_id,
            h.run_hash,h.step_key,p_write_key,h.action_key,h.decision_id,h.consumer,h.policy_version,h.segment_key,h.selected_key)
    ON CONFLICT DO NOTHING;
  IF FOUND THEN RETURN 'staged'; END IF;
  RETURN 'conflict';
END
$$;
REVOKE ALL ON FUNCTION public.stage_durable_core_handoff(uuid,text,uuid,text,text,text)
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.stage_durable_core_handoff(uuid,text,uuid,text,text,text) TO service_role;
