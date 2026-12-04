-- Receipt-only replay protection. The markers contain no result/measurement fields,
-- and the Core receipt FK (itself under organization CASCADE) bounds retention.
-- Child outcome cleanup must not authorize a replacement for the same retained write.
CREATE TABLE public.nexus_trusted_action_receipt_claims (
  receipt_id uuid PRIMARY KEY REFERENCES public.write_invoke_idempotency(id) ON DELETE CASCADE
);
CREATE TABLE public.nexus_measured_evidence_receipt_claims (
  receipt_id uuid PRIMARY KEY REFERENCES public.write_invoke_idempotency(id) ON DELETE CASCADE
);
ALTER TABLE public.nexus_trusted_action_receipt_claims ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.nexus_measured_evidence_receipt_claims ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_trusted_action_receipt_claims FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON public.nexus_measured_evidence_receipt_claims FROM PUBLIC, anon, authenticated, service_role;

-- Preserve ownership only for existing exact records. No publication or metric payload backfill.
INSERT INTO public.nexus_trusted_action_receipt_claims(receipt_id)
  SELECT receipt_id FROM public.nexus_trusted_play_outcome_links ON CONFLICT DO NOTHING;
INSERT INTO public.nexus_measured_evidence_receipt_claims(receipt_id)
  SELECT receipt_id FROM public.nexus_pending_verified_receipt_evidence ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION public.record_nexus_trusted_play_action(
  p_org_id uuid, p_environment_id uuid, p_environment text, p_receipt_id uuid,
  p_action text, p_candidates jsonb
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  r public.write_invoke_idempotency%ROWTYPE;
  l public.core_governed_decision_links%ROWTYPE;
  play jsonb;
  observed jsonb;
  source_id text;
  system_key text;
  record_type text;
  actioned_id uuid;
  original_candidates jsonb;
  t timestamptz;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_environment_id IS NULL THEN RETURN NULL; END IF;
  -- Serialize retries on the durable receipt, not run or entity aliases.
  SELECT * INTO r FROM public.write_invoke_idempotency WHERE id=p_receipt_id AND org_id=p_org_id FOR UPDATE;
  IF NOT FOUND OR r.invoke_action IS DISTINCT FROM p_action THEN RETURN NULL; END IF;
  PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name COLLATE "C"=p_environment AND is_active IS TRUE FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT * INTO l FROM public.core_governed_decision_links WHERE receipt_id=r.id AND org_id=p_org_id
    AND environment_id=p_environment_id AND environment COLLATE "C"=p_environment FOR SHARE;
  IF NOT FOUND OR public.read_core_governed_decision_exact(p_org_id,p_environment_id,p_environment,
      l.consumer,l.policy_version,l.segment_key,l.selected_key,r.id) IS NULL THEN RETURN NULL; END IF;
  SELECT parameters->'play' INTO play FROM public.workflow_runs
    WHERE id=l.run_id AND org_id=p_org_id FOR SHARE;
  SELECT output_snapshot INTO observed FROM public.workflow_steps
    WHERE id=l.step_row_id AND run_id=l.run_id AND org_id=p_org_id FOR SHARE;
  source_id := r.result #>> '{data,id}';
  system_key := split_part(r.invoke_action,'.',1);
  IF nullif(btrim(source_id),'') IS NULL OR nullif(system_key,'') IS NULL
    OR observed->'outcome_verified' IS DISTINCT FROM 'true'::jsonb
    OR observed #>> '{verification,resource_id}' IS DISTINCT FROM source_id
    OR nullif(btrim(observed #>> '{verification,read_action}'),'') IS NULL
    OR observed #>> '{verification,read_action}' = r.invoke_action
    OR nullif(btrim(play->>'key'),'') IS NULL
    OR nullif(btrim(play->>'version'),'') IS NULL
    OR jsonb_typeof(p_candidates) IS DISTINCT FROM 'array'
    THEN RETURN NULL;
  END IF;
  IF jsonb_array_length(p_candidates) NOT BETWEEN 1 AND 32 THEN RETURN NULL; END IF;
  record_type := p_candidates #>> '{0,record_type}';
  IF nullif(btrim(record_type),'') IS NULL OR EXISTS (
      SELECT 1 FROM jsonb_array_elements(p_candidates) AS c
      WHERE c->>'system' IS DISTINCT FROM system_key OR c->>'record_id' IS DISTINCT FROM source_id
        OR c->>'record_type' IS DISTINCT FROM record_type
        OR nullif(btrim(c->>'recipe_key'),'') IS NULL OR nullif(btrim(c->>'pack_id'),'') IS NULL
  ) THEN RETURN NULL; END IF;
  SELECT x.actioned_id INTO actioned_id FROM public.nexus_trusted_play_outcome_links x
    WHERE x.receipt_id=r.id FOR SHARE OF x;
  IF FOUND THEN
    SELECT e.metadata->'source_record_candidates' INTO original_candidates
      FROM public.intelligence_outcome_events e WHERE e.id=actioned_id AND e.org_id=p_org_id
        AND e.outcome_event='play_business_result' FOR SHARE OF e;
    IF NOT FOUND OR jsonb_typeof(original_candidates) IS DISTINCT FROM 'array' THEN RETURN NULL; END IF;
    -- Input order is immaterial, but a retry must preserve the recorded
    -- recipe/pack multiset and cannot adopt a different measurement route.
    IF (SELECT jsonb_agg(candidate ORDER BY candidate) FROM jsonb_array_elements(original_candidates) candidate)
      IS DISTINCT FROM
       (SELECT jsonb_agg(candidate ORDER BY candidate) FROM jsonb_array_elements(p_candidates) candidate) THEN
      RETURN NULL;
    END IF;
    RETURN actioned_id;
  END IF;

  -- A concurrent or cleaned-up projection must not reopen a retained receipt.
  INSERT INTO public.nexus_trusted_action_receipt_claims(receipt_id)
    VALUES (r.id) ON CONFLICT DO NOTHING;
  IF NOT FOUND THEN RETURN NULL; END IF;

  actioned_id := gen_random_uuid();
  t := clock_timestamp();
  INSERT INTO public.intelligence_outcome_events
    (id,org_id,outcome_event,entity_type,entity_id,workflow_id,workflow_run_id,measurement_status,metadata,created_at)
  VALUES (actioned_id,p_org_id,'play_business_result',record_type,source_id,l.workflow_id,l.run_id,
    'actioned',jsonb_build_object(
      'contract','play_business_result/v1','play_key',play->>'key','play_version',play->>'version',
      'play_instance_id',l.run_id,'objective_id',play->'objective_id','outcome_type','action_execution',
      'verification_state','ACTIONED','verified',false,'write_verified',true,
      'provider_acceptance_is_business_verification',false,'attribution_type','none',
      'action_tools',jsonb_build_array(r.invoke_action),'source_records','[]'::jsonb,
      'source_record_candidates',p_candidates,'source_record_keys',
      jsonb_build_array(lower(system_key || '|' || record_type || '|' || source_id)),
      'nexus_core_receipt_id',r.id,'nexus_environment_id',p_environment_id,'occurred_at',t,'recorded_at',t),t);
  INSERT INTO public.nexus_trusted_play_outcome_links VALUES(r.id,actioned_id);
  RETURN actioned_id;
END
$$;

CREATE OR REPLACE FUNCTION public.admit_nexus_verified_receipt_evidence(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_consumer text,
  p_policy_version text,p_segment_key text,p_selected_key text,p_receipt_id uuid,p_measured_id uuid
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  decision jsonb;
  r public.write_invoke_idempotency%ROWTYPE;
  a public.intelligence_outcome_events%ROWTYPE;
  m public.intelligence_outcome_events%ROWTYPE;
  source_id text;
  system_key text;
  expected_claim_key text;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_environment_id IS NULL
    OR p_measured_id IS NULL OR p_receipt_id IS NULL THEN
    RETURN 'rejected';
  END IF;
  SELECT * INTO r FROM public.write_invoke_idempotency WHERE id=p_receipt_id AND org_id=p_org_id FOR SHARE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name COLLATE "C"=p_environment AND is_active IS TRUE FOR SHARE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
  decision := public.read_core_governed_decision_exact(
    p_org_id,p_environment_id,p_environment,p_consumer,p_policy_version,p_segment_key,p_selected_key,p_receipt_id);
  IF decision IS NULL THEN RETURN 'rejected'; END IF;
  SELECT * INTO m FROM public.intelligence_outcome_events WHERE id=p_measured_id AND org_id=p_org_id
    AND outcome_event='play_business_result' FOR SHARE;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;

  IF m.workflow_run_id::text IS DISTINCT FROM decision->>'run_id'
    OR m.workflow_id::text IS DISTINCT FROM decision->>'workflow_id'
    OR m.metadata->>'verification_state' IS NULL
    OR m.metadata->>'verification_state' NOT IN ('VERIFIED SUCCESS','VERIFIED FAILURE')
    OR m.metadata->'verified' IS DISTINCT FROM 'true'::jsonb
    OR m.metadata->'source_of_record_verified' IS DISTINCT FROM 'true'::jsonb
    OR m.metadata->'provider_acceptance_is_business_verification' IS DISTINCT FROM 'false'::jsonb
    OR m.metadata->>'outcome_type' IS DISTINCT FROM 'business_metric'
    -- This slot carries one accounted observation, not assisted success
    -- or an outcome whose counted decision cannot be established.
    OR (m.metadata->>'verification_state'='VERIFIED SUCCESS'
        AND m.metadata->'counted_in_total' IS DISTINCT FROM 'true'::jsonb)
    OR (m.metadata->>'verification_state'='VERIFIED FAILURE'
        AND m.metadata->'counted_in_total' IS DISTINCT FROM 'false'::jsonb)
    OR nullif(btrim(m.metadata->>'verification_method'),'') IS NULL
    OR nullif(btrim(m.metadata->>'metric_key'),'') IS NULL
    OR m.measurement_status IS DISTINCT FROM 'recorded'
    OR m.measured_at IS NULL OR m.measured_at < r.dispatch_committed_at
    -- Future evidence must not reserve the receipt before a result is observable.
    OR m.measured_at > clock_timestamp()
    OR m.before_value IS NULL OR m.after_value IS NULL
    OR m.before_value::text IN ('NaN','Infinity','-Infinity')
    OR m.after_value::text IN ('NaN','Infinity','-Infinity') THEN
    RETURN 'rejected';
  END IF;

  -- An explicitly persisted linkage is required. Do not infer it from a
  -- run, matching time, mutable event payload supplied by a queue, or entity.
  IF coalesce(m.metadata->>'verified_from_actioned_outcome_id','') !~ '^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$' THEN
    RETURN 'rejected';
  END IF;
  SELECT * INTO a FROM public.intelligence_outcome_events
    WHERE id=(m.metadata->>'verified_from_actioned_outcome_id')::uuid
      AND org_id=p_org_id AND outcome_event='play_business_result' FOR SHARE;
  IF NOT FOUND OR a.id=m.id OR m.created_at < a.created_at
    OR a.created_at IS NULL OR m.measured_at < a.created_at
    OR a.metadata->>'verification_state' IS DISTINCT FROM 'ACTIONED'
    OR a.metadata->'write_verified' IS DISTINCT FROM 'true'::jsonb
    OR a.metadata->>'nexus_core_receipt_id' IS DISTINCT FROM p_receipt_id::text
    OR a.metadata->>'nexus_environment_id' IS DISTINCT FROM p_environment_id::text
    OR a.workflow_run_id::text IS DISTINCT FROM m.workflow_run_id::text
    OR a.workflow_id::text IS DISTINCT FROM m.workflow_id::text
    OR nullif(a.metadata->>'play_key','') IS NULL
    OR nullif(a.metadata->>'play_version','') IS NULL
    OR a.metadata->>'play_key' IS DISTINCT FROM m.metadata->>'play_key'
    OR a.metadata->>'play_version' IS DISTINCT FROM m.metadata->>'play_version'
    OR a.entity_id IS DISTINCT FROM m.entity_id OR a.entity_type IS DISTINCT FROM m.entity_type
    OR a.metadata->'action_tools' IS NULL
    OR NOT (a.metadata->'action_tools' @> jsonb_build_array(r.invoke_action)) THEN
    RETURN 'rejected';
  END IF;
  -- ACTIONED metadata establishes lineage, not recorder ownership. Hold the
  -- exact ownership row until admission commits so a concurrent removal is
  -- ordered before rejection or after a completed admission.
  PERFORM 1 FROM public.nexus_trusted_play_outcome_links x
    WHERE x.receipt_id=r.id AND x.actioned_id=a.id FOR SHARE OF x;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;

  source_id := r.result #>> '{data,id}';
  system_key := split_part(r.invoke_action,'.',1);
  IF nullif(source_id,'') IS NULL OR nullif(system_key,'') IS NULL OR a.entity_id IS DISTINCT FROM source_id
    OR nullif(a.entity_type,'') IS NULL
    -- Same record is necessary but not sufficient: the verified outcome
    -- must come from one exact recipe/pack candidate owned by this action.
    OR jsonb_typeof(m.metadata->'recipe_key') IS DISTINCT FROM 'string'
    OR nullif(btrim(m.metadata->>'recipe_key'),'') IS NULL
    OR jsonb_typeof(m.metadata->'pack_id') IS DISTINCT FROM 'string'
    OR nullif(btrim(m.metadata->>'pack_id'),'') IS NULL
    OR NOT ((coalesce(a.metadata->'source_record_candidates','[]'::jsonb)) @>
       jsonb_build_array(jsonb_build_object('system',system_key,'record_type',a.entity_type,'record_id',source_id,
          'recipe_key',m.metadata->'recipe_key','pack_id',m.metadata->'pack_id')))
    OR m.metadata->'source_records' IS DISTINCT FROM
       jsonb_build_array(jsonb_build_object('system',system_key,'record_type',a.entity_type,'record_id',source_id)) THEN
    RETURN 'rejected';
  END IF;

  -- Bind the observation to the exact metric/source claim and owning
  -- ACTIONED decision used by the canonical measurement ledger.
  expected_claim_key := (m.metadata->>'metric_key') || '|' ||
    lower(system_key || '|' || a.entity_type || '|' || source_id);
  IF (m.metadata->'claim_key') IS DISTINCT FROM to_jsonb(expected_claim_key)
    OR (m.metadata->'decision_key') IS DISTINCT FROM to_jsonb(a.id::text || '|' || expected_claim_key) THEN
    RETURN 'rejected';
  END IF;

  INSERT INTO public.nexus_measured_evidence_receipt_claims(receipt_id)
    VALUES (r.id) ON CONFLICT DO NOTHING;
  IF FOUND THEN
    INSERT INTO public.nexus_pending_verified_receipt_evidence
      (receipt_id,measured_id,actioned_id,org_id,environment_id,decision_id,consumer,policy_version,segment_key,selected_key)
    VALUES (p_receipt_id,p_measured_id,a.id,p_org_id,p_environment_id,(decision->>'decision_id')::uuid,
          p_consumer,p_policy_version,p_segment_key,p_selected_key)
    ON CONFLICT DO NOTHING;
    IF FOUND THEN RETURN 'admitted'; END IF;
    -- A different receipt owning the same measured row must not consume
    -- this receipt. Keep a marker only for an actual pending admission.
    IF NOT EXISTS (SELECT 1 FROM public.nexus_pending_verified_receipt_evidence WHERE receipt_id=r.id) THEN
      DELETE FROM public.nexus_measured_evidence_receipt_claims WHERE receipt_id=r.id;
    END IF;
  END IF;
  IF EXISTS(SELECT 1 FROM public.nexus_pending_verified_receipt_evidence e
    WHERE e.receipt_id=p_receipt_id AND e.measured_id=p_measured_id AND e.actioned_id=a.id
      AND e.org_id=p_org_id AND e.environment_id=p_environment_id AND e.decision_id=(decision->>'decision_id')::uuid
      AND e.consumer=p_consumer AND e.policy_version=p_policy_version AND e.segment_key=p_segment_key
      AND e.selected_key=p_selected_key) THEN
    RETURN 'duplicate';
  END IF;
  RETURN 'conflict';
END
$$;
