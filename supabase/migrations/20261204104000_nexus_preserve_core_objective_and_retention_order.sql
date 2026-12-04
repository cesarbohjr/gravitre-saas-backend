-- Preserve exact Core objective authority and parent-before-child eligibility lock order.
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
  canonical_objective_id jsonb;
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
  SELECT coalesce(w.parameters #> '{play,objective_id}', 'null'::jsonb) INTO canonical_objective_id
    FROM public.workflow_runs w WHERE w.org_id=p_org_id AND w.id=(decision->>'run_id')::uuid FOR SHARE OF w;
  IF NOT FOUND THEN RETURN 'rejected'; END IF;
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
    OR (m.metadata->'objective_id') IS DISTINCT FROM canonical_objective_id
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
    OR (a.metadata->'objective_id') IS DISTINCT FROM canonical_objective_id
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

CREATE OR REPLACE FUNCTION public.lock_nexus_learning_eligibility_against_grant(
  p_org_id uuid,p_environment_id uuid,p_environment text,p_receipt_id uuid,p_grant_id uuid
) RETURNS timestamptz LANGUAGE plpgsql SET search_path='' AS $$
DECLARE
  r public.write_invoke_idempotency%ROWTYPE;
  e public.nexus_pending_verified_receipt_evidence%ROWTYPE;
  g public.nexus_exact_learning_consent%ROWTYPE;
  measured_at timestamptz;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' OR p_environment_id IS NULL THEN RETURN NULL; END IF;
  SELECT * INTO r FROM public.write_invoke_idempotency WHERE id=p_receipt_id AND org_id=p_org_id FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name COLLATE "C"=p_environment AND is_active IS TRUE FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  -- This first read supplies only candidate identity. Retention locks the
  -- evidence rows before cascading to the pending child; use the same order.
  SELECT * INTO e FROM public.nexus_pending_verified_receipt_evidence
    WHERE receipt_id=r.id AND org_id=p_org_id AND environment_id=p_environment_id;
  IF NOT FOUND OR NOT EXISTS (
    SELECT 1 FROM public.nexus_trusted_play_outcome_links x WHERE x.receipt_id=r.id AND x.actioned_id=e.actioned_id
  ) THEN RETURN NULL; END IF;
  -- Revalidate the live Core/measurement join; a historical admission alone
  -- does not authorize learning after lineage, environment, or evidence changes.
  IF public.admit_nexus_verified_receipt_evidence(p_org_id,p_environment_id,p_environment,
    e.consumer,e.policy_version,e.segment_key,e.selected_key,r.id,e.measured_id) IS DISTINCT FROM 'duplicate'
    THEN RETURN NULL;
  END IF;
  -- Admission validated and locked the measurement and ACTIONED lineage.
  -- Now lock the exact unchanged pending child before relying on consent.
  PERFORM 1 FROM public.nexus_pending_verified_receipt_evidence x
    WHERE x.receipt_id=r.id AND to_jsonb(x)=to_jsonb(e) FOR SHARE OF x;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT * INTO g FROM public.nexus_exact_learning_consent WHERE grant_id=p_grant_id
    AND org_id=p_org_id AND environment_id=p_environment_id AND consumer=e.consumer
    AND policy_version=e.policy_version AND segment_key=e.segment_key FOR SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT m.measured_at INTO measured_at FROM public.intelligence_outcome_events m
    WHERE m.id=e.measured_id AND m.org_id=p_org_id FOR SHARE;
  IF NOT FOUND OR g.revoked_at IS NOT NULL OR measured_at IS NULL
    OR g.granted_at > r.dispatch_committed_at OR measured_at < g.granted_at
    OR measured_at > clock_timestamp() OR measured_at >= g.expires_at
    OR g.expires_at <= clock_timestamp() THEN RETURN NULL;
  END IF;
  -- Fail closed if a second grant could cover dispatch; retries may not
  -- substitute another consent version after revocation or renewal.
  PERFORM 1 FROM public.nexus_exact_learning_consent WHERE grant_id<>p_grant_id
    AND org_id=p_org_id AND environment_id=p_environment_id AND consumer=e.consumer
    AND policy_version=e.policy_version AND segment_key=e.segment_key
    AND granted_at<=r.dispatch_committed_at AND expires_at>r.dispatch_committed_at
    AND (revoked_at IS NULL OR revoked_at>=r.dispatch_committed_at)
    FOR SHARE;
  IF FOUND OR g.expires_at<=clock_timestamp() THEN RETURN NULL; END IF;
  RETURN g.expires_at;
END
$$;
