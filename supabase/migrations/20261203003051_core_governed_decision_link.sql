-- Core lineage storage. No backfill, approval change, or learning activation.
CREATE TABLE public.core_governed_decision_links (
  org_id uuid NOT NULL,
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

-- Only called with explicit server-owned decision metadata and the exact key
-- made by the existing Core write identity builder. Never accept request,
-- workflow parameters, or outcome payload as the decision authority.
CREATE FUNCTION public.stage_core_governed_decision(
  p_org_id uuid, p_environment text, p_run_id uuid, p_step_row_id uuid,
  p_write_key text, p_action_key text, p_decision_id uuid,
  p_consumer text, p_policy_version text, p_segment_key text, p_selected_key text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  v_run record;
  v_step record;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_decision_id IS NULL
    OR EXISTS (SELECT 1 FROM unnest(ARRAY[p_environment,p_write_key,p_action_key,p_consumer,
                  p_policy_version,p_segment_key,p_selected_key]) AS key(value)
               WHERE value IS NULL OR value = '' OR value <> btrim(value)) THEN
    RETURN 'rejected';
  END IF;
  -- Same run lock as the DEC-012 reserve and dispatch RPCs. A writer
  -- cannot register an attribution after that logical write was claimed.
  SELECT id, workflow_id, workflow_version_id, run_hash INTO v_run
    FROM public.workflow_runs
    WHERE org_id=p_org_id AND id=p_run_id AND environment COLLATE "C"=p_environment
      AND run_type='execute' AND status IN ('running','pending_approval')
      AND workflow_version_id IS NOT NULL AND workflow_id IS NOT NULL AND run_hash <> ''
    FOR UPDATE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;

  SELECT id, step_id INTO v_step FROM public.workflow_steps
    WHERE id=p_step_row_id AND run_id=p_run_id AND org_id=p_org_id
      AND step_type='invoke_tool' AND status IN ('pending','running');
  IF NOT FOUND THEN RETURN 'rejected'; END IF;

  IF EXISTS (
    SELECT 1 FROM public.core_governed_decision_links l
    WHERE l.org_id=p_org_id AND l.environment=p_environment AND l.run_id=p_run_id
      AND l.step_row_id=p_step_row_id AND l.workflow_id=v_run.workflow_id
      AND l.workflow_version_id=v_run.workflow_version_id AND l.run_hash=v_run.run_hash
      AND l.step_key=v_step.step_id AND l.write_key=p_write_key AND l.action_key=p_action_key
      AND l.decision_id=p_decision_id AND l.consumer=p_consumer
      AND l.policy_version=p_policy_version AND l.segment_key=p_segment_key AND l.selected_key=p_selected_key
  ) THEN RETURN 'duplicate'; END IF;

  IF EXISTS (
    SELECT 1 FROM public.write_invoke_idempotency
      WHERE org_id=p_org_id AND idempotency_key=p_write_key
  ) THEN RETURN 'rejected'; END IF;

  INSERT INTO public.core_governed_decision_links (
    org_id,environment,run_id,step_row_id,workflow_id,workflow_version_id,run_hash,step_key,
    write_key,action_key,decision_id,consumer,policy_version,segment_key,selected_key
  ) VALUES (
    p_org_id,p_environment,p_run_id,p_step_row_id,v_run.workflow_id,v_run.workflow_version_id,
    v_run.run_hash,v_step.step_id,p_write_key,p_action_key,p_decision_id,p_consumer,
    p_policy_version,p_segment_key,p_selected_key
  ) ON CONFLICT DO NOTHING;
  IF FOUND THEN RETURN 'staged'; END IF;
  RETURN 'conflict';
END;
$$;

-- Seal the ledger row ID and committed generation in the same transaction as
-- the existing dispatch fence. This does not grant or change dispatch authority.
-- A missing link remains unattributable and is never inferred from the outcome.
CREATE FUNCTION public.seal_core_governed_decision_receipt()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
  IF NEW.authority_run_id IS NOT NULL AND NEW.dispatch_committed_at IS NOT NULL
     AND NEW.dispatch_claim_generation=NEW.claim_generation
     AND NEW.dispatch_claim_generation IS DISTINCT FROM OLD.dispatch_claim_generation THEN
    UPDATE public.core_governed_decision_links AS l
       SET receipt_id=NEW.id, dispatched_generation=NEW.dispatch_claim_generation
     WHERE org_id=NEW.org_id AND write_key=NEW.idempotency_key
       AND run_id=NEW.authority_run_id AND action_key=NEW.invoke_action AND receipt_id IS NULL
       AND EXISTS (
         SELECT 1 FROM public.workflow_runs r
         JOIN public.workflow_steps s ON s.run_id=r.id AND s.org_id=r.org_id
         WHERE r.id=l.run_id AND r.org_id=l.org_id AND r.environment=l.environment
           AND r.workflow_id=l.workflow_id AND r.workflow_version_id=l.workflow_version_id
           AND r.run_hash=l.run_hash AND s.id=l.step_row_id AND s.step_id=l.step_key
           AND s.step_type='invoke_tool' AND s.status='running'
       );
  END IF;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.seal_core_governed_decision_receipt() FROM PUBLIC, anon, authenticated, service_role;
CREATE TRIGGER seal_core_governed_decision_receipt
  AFTER UPDATE OF dispatch_claim_generation ON public.write_invoke_idempotency
  FOR EACH ROW EXECUTE FUNCTION public.seal_core_governed_decision_receipt();

-- Resolves only from a settled, run-bound receipt, equal start/final generation,
-- unchanged plan and exact scope. This is lineage, not independent evidence that
-- the outcome was successful, permission to learn, or permission to dispatch.
CREATE FUNCTION public.read_core_governed_decision(
  p_org_id uuid, p_environment text, p_consumer text, p_policy_version text,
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
    AND l.environment=p_environment AND l.consumer=p_consumer
    AND l.policy_version=p_policy_version AND l.segment_key=p_segment_key
    AND l.selected_key=p_selected_key
    AND w.status='completed' AND w.dispatch_committed_at IS NOT NULL
    AND w.claim_generation > 0 AND w.dispatch_claim_generation=w.claim_generation
    AND w.result->'success'='true'::jsonb
    AND s.status='completed' AND r.status='completed'
$$;

REVOKE ALL ON FUNCTION public.stage_core_governed_decision(uuid,text,uuid,uuid,text,text,uuid,text,text,text,text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.stage_core_governed_decision(uuid,text,uuid,uuid,text,text,uuid,text,text,text,text)
  TO service_role;
REVOKE ALL ON FUNCTION public.read_core_governed_decision(uuid,text,text,text,text,text,uuid)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.read_core_governed_decision(uuid,text,text,text,text,text,uuid)
  TO service_role;
