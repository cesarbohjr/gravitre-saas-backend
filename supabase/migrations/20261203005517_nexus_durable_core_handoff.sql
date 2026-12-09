-- Dark lineage only. No learning, backfill, or new dispatch authority.
ALTER TABLE public.core_governed_decision_links ADD COLUMN environment_id uuid;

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
  SELECT id,workflow_version_id,run_hash INTO r FROM public.workflow_runs
    WHERE id=p_run_id AND org_id=p_org_id AND environment COLLATE "C"=p_environment
      AND run_type='execute' AND status='pending_approval' AND workflow_version_id IS NOT NULL
      AND run_hash<>'' FOR UPDATE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  PERFORM 1 FROM public.environments
    WHERE id=p_environment_id AND org_id=p_org_id AND name COLLATE "C"=p_environment AND is_active IS TRUE
    FOR SHARE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  SELECT id,step_id INTO s FROM public.workflow_steps
    WHERE id=p_step_row_id AND run_id=p_run_id AND org_id=p_org_id
      AND step_type='invoke_tool' AND status='pending';
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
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

CREATE FUNCTION public.stage_durable_core_handoff(
  p_org_id uuid,p_environment text,p_run_id uuid,p_step_key text,p_action_key text,p_write_key text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  r record;
  h public.core_planner_step_handoffs%ROWTYPE;
  verdict text;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' THEN RETURN 'rejected'; END IF;
  SELECT * INTO h FROM public.core_planner_step_handoffs
    WHERE org_id=p_org_id AND run_id=p_run_id AND step_key=p_step_key;
  IF NOT FOUND THEN RETURN 'absent'; END IF;
  IF h.environment IS DISTINCT FROM p_environment OR h.action_key IS DISTINCT FROM p_action_key THEN
    RETURN 'rejected';
  END IF;
  -- Keep registry check and receipt-lineage insert in one transaction. Lock
  -- order is run then environment, consistent across writer and dispatcher.
  SELECT id INTO r FROM public.workflow_runs
    WHERE id=h.run_id AND org_id=h.org_id AND environment=h.environment
      AND workflow_version_id=h.workflow_version_id AND run_hash=h.run_hash
      AND status='running' FOR UPDATE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  PERFORM 1 FROM public.environments
    WHERE id=h.environment_id AND org_id=h.org_id AND name=h.environment AND is_active IS TRUE
    FOR SHARE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  PERFORM 1 FROM public.workflow_steps
    WHERE id=h.step_row_id AND run_id=h.run_id AND org_id=h.org_id AND step_id=h.step_key
      AND step_type='invoke_tool' AND status='running';
  IF NOT FOUND THEN RETURN 'rejected'; END IF;

  verdict := public.stage_core_governed_decision(
    h.org_id,h.environment,h.run_id,h.step_row_id,p_write_key,h.action_key,h.decision_id,
    h.consumer,h.policy_version,h.segment_key,h.selected_key
  );
  IF verdict='staged' THEN
    UPDATE public.core_governed_decision_links SET environment_id=h.environment_id
      WHERE org_id=h.org_id AND write_key=p_write_key AND step_row_id=h.step_row_id;
  ELSIF verdict='duplicate' AND NOT EXISTS (
    SELECT 1 FROM public.core_governed_decision_links
      WHERE org_id=h.org_id AND write_key=p_write_key AND step_row_id=h.step_row_id
        AND environment_id=h.environment_id
  ) THEN
    -- Never upgrade earlier name-only lineage on replay.
    RETURN 'conflict';
  END IF;
  RETURN verdict;
END
$$;

-- Protect the same UUID again in the transaction that seals provider dispatch.
CREATE FUNCTION public.fence_durable_core_handoff_environment()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE h record;
BEGIN
  IF NEW.authority_run_id IS NOT NULL AND NEW.dispatch_committed_at IS NOT NULL
    AND NEW.dispatch_claim_generation=NEW.claim_generation
    AND NEW.dispatch_claim_generation IS DISTINCT FROM OLD.dispatch_claim_generation THEN
    SELECT environment_id,environment INTO h FROM public.core_governed_decision_links
      WHERE org_id=NEW.org_id AND write_key=NEW.idempotency_key AND run_id=NEW.authority_run_id
        AND action_key=NEW.invoke_action AND environment_id IS NOT NULL;
    IF FOUND THEN
      PERFORM 1 FROM public.environments
        WHERE id=h.environment_id AND org_id=NEW.org_id AND name=h.environment AND is_active IS TRUE
        FOR SHARE;
      IF NOT FOUND THEN
        RAISE EXCEPTION 'durable planner environment is no longer active' USING ERRCODE='23514';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER fence_durable_core_handoff_environment
  BEFORE UPDATE OF dispatch_claim_generation ON public.write_invoke_idempotency
  FOR EACH ROW EXECUTE FUNCTION public.fence_durable_core_handoff_environment();

REVOKE ALL ON FUNCTION public.register_core_planner_handoff(uuid,uuid,text,uuid,uuid,text,uuid,text,text,text,text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.register_core_planner_handoff(uuid,uuid,text,uuid,uuid,text,uuid,text,text,text,text)
  TO service_role;
REVOKE ALL ON FUNCTION public.stage_durable_core_handoff(uuid,text,uuid,text,text,text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.stage_durable_core_handoff(uuid,text,uuid,text,text,text)
  TO service_role;
REVOKE ALL ON FUNCTION public.fence_durable_core_handoff_environment() FROM PUBLIC, anon, authenticated, service_role;

-- The old environment-name reader cannot surface durable UUID-scoped lineage.
CREATE FUNCTION public.read_core_governed_decision_exact(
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
    AND (p_environment_id IS NULL OR EXISTS (
      SELECT 1 FROM public.environments e WHERE e.id=p_environment_id AND e.org_id=p_org_id
        AND e.name=l.environment AND e.is_active IS TRUE
    ))
    AND l.environment=p_environment AND l.consumer=p_consumer
    AND l.policy_version=p_policy_version AND l.segment_key=p_segment_key
    AND l.selected_key=p_selected_key
    AND w.status='completed' AND w.dispatch_committed_at IS NOT NULL
    AND w.claim_generation > 0 AND w.dispatch_claim_generation=w.claim_generation
    AND w.result->'success'='true'::jsonb
    AND s.status='completed' AND r.status='completed'
$$;

REVOKE ALL ON FUNCTION public.read_core_governed_decision_exact(uuid,uuid,text,text,text,text,text,uuid)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.read_core_governed_decision_exact(uuid,uuid,text,text,text,text,text,uuid)
  TO service_role;

CREATE OR REPLACE FUNCTION public.read_core_governed_decision(
  p_org_id uuid, p_environment text, p_consumer text, p_policy_version text,
  p_segment_key text, p_selected_key text, p_receipt_id uuid
) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
  SELECT public.read_core_governed_decision_exact(
    p_org_id,NULL::uuid,p_environment,p_consumer,p_policy_version,p_segment_key,p_selected_key,p_receipt_id
  )
$$;
