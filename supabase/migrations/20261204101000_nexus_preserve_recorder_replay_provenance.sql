-- Preserve receipt-owned provenance on replay without replacing any ledger row.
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
