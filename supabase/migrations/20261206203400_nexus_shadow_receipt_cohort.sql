-- Dark synthetic-only cohort read. No routing ingress, enrolment, profile state,
-- or publisher. Use the existing governed receipt/measurement/consent guard.
CREATE OR REPLACE FUNCTION public.read_nexus_shadow_receipt_cohort(
 p_org_id uuid,p_environment_id uuid,p_environment text,p_policy_version text,
 p_segment_key text,p_cutoff timestamptz,p_train uuid[],p_holdout uuid[]
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE v_id uuid;
DECLARE v_row record;
DECLARE v_ends timestamptz;
DECLARE earliest_expiry timestamptz := 'infinity'::timestamptz;
DECLARE v_strategy integer;
DECLARE v_subject text;
DECLARE v_subjects text[] := ARRAY[]::text[];
DECLARE v_proofs text[] := ARRAY[]::text[];
DECLARE wins integer[] := ARRAY[0,0,0];
DECLARE losses integer[] := ARRAY[0,0,0];
DECLARE strategies text[] := ARRAY['llm:fast','llm:standard','llm:reasoning'];
BEGIN
 IF auth.role() IS DISTINCT FROM 'service_role' OR p_environment IS DISTINCT FROM 'synthetic'
    OR p_cutoff IS NULL OR p_cutoff > statement_timestamp()
    OR p_train IS NULL OR p_holdout IS NULL
    OR cardinality(p_train) NOT BETWEEN 1 AND 200 OR cardinality(p_holdout) NOT BETWEEN 1 AND 200
    OR p_policy_version IS NULL OR p_segment_key IS NULL
    OR length(p_policy_version) NOT BETWEEN 1 AND 128 OR length(p_segment_key) NOT BETWEEN 1 AND 128
    OR p_train && p_holdout
    OR (SELECT count(DISTINCT x) FROM unnest(p_train) x)<>cardinality(p_train)
    OR (SELECT count(DISTINCT x) FROM unnest(p_holdout) x)<>cardinality(p_holdout)
 THEN RETURN NULL; END IF;
 IF NOT EXISTS (SELECT 1 FROM public.environments WHERE org_id=p_org_id AND id=p_environment_id
                AND name COLLATE "C"=p_environment AND is_active IS TRUE) THEN RETURN NULL; END IF;

 -- Only the training array appears in a table lookup. Sorted IDs give the
 -- underlying governed receipt locks a stable order across shadow reads.
 FOR v_id IN SELECT unnest(p_train) ORDER BY 1 LOOP
    -- Never ask the underlying canonical validator to admit a new receipt.
    -- Only already-admitted rows with a recorder-owned replay claim qualify.
    IF NOT EXISTS (SELECT 1 FROM public.nexus_pending_verified_receipt_evidence e
        JOIN public.nexus_measured_evidence_receipt_claims c ON c.receipt_id=e.receipt_id
        WHERE e.receipt_id=v_id AND e.org_id=p_org_id AND e.environment_id=p_environment_id
          AND e.consumer='model-selector' AND e.policy_version=p_policy_version
          AND e.segment_key=p_segment_key AND e.admitted_at<p_cutoff) THEN RETURN NULL; END IF;

    v_ends := public.lock_nexus_learning_eligibility(p_org_id,p_environment_id,p_environment,v_id);
    IF v_ends IS NULL THEN RETURN NULL; END IF;
    earliest_expiry := least(earliest_expiry,v_ends);
    SELECT e.selected_key,e.admitted_at,e.decision_id,e.actioned_id,e.measured_id,
           m.measured_at,m.created_at,m.entity_type,m.entity_id,m.before_value,m.after_value,
           m.metadata->>'verification_state' AS verdict,
           m.metadata->>'claim_key' AS metric_claim,
           m.metadata->>'verification_method' AS verification_method
      INTO v_row
      FROM public.nexus_pending_verified_receipt_evidence e
      JOIN public.intelligence_outcome_events m ON m.id=e.measured_id AND m.org_id=e.org_id
     WHERE e.receipt_id=v_id AND e.org_id=p_org_id AND e.environment_id=p_environment_id
       AND e.consumer='model-selector' AND e.policy_version=p_policy_version AND e.segment_key=p_segment_key;
    IF NOT FOUND OR v_row.measured_at IS NULL OR v_row.created_at IS NULL OR v_row.admitted_at IS NULL
       OR greatest(v_row.measured_at,v_row.created_at,v_row.admitted_at)>=p_cutoff
       OR nullif(v_row.entity_id,'') IS NULL OR nullif(v_row.entity_type,'') IS NULL
       OR v_row.verdict IS NULL OR v_row.verdict NOT IN ('VERIFIED SUCCESS','VERIFIED FAILURE')
     THEN RETURN NULL; END IF;
    -- A repeated business subject is correlated evidence, not another vote.
    v_subject := jsonb_build_array(v_row.entity_type,v_row.entity_id)::text;
    IF v_subject=ANY(v_subjects) THEN RETURN NULL; END IF;
    v_subjects := array_append(v_subjects,v_subject);
    v_strategy := array_position(strategies,v_row.selected_key);
    IF v_strategy IS NULL THEN RETURN NULL; END IF;
    -- Persist nothing and expose no row details. Commit to each canonical
    -- observation, not just the totals: replacement or correction must
    -- invalidate an already approved comparison even if the tier still wins.
    -- Epoch values make the proof independent of the caller's time zone.
    v_proofs := array_append(v_proofs,encode(sha256(convert_to(jsonb_build_array(
      'gravitre.nexus.shadow-receipt-observation.v1',v_id,v_row.decision_id,v_row.actioned_id,
      v_row.measured_id,v_subject,v_row.metric_claim,v_row.verification_method,v_row.selected_key,
      v_row.verdict,v_row.before_value,v_row.after_value,extract(epoch from v_row.admitted_at),
      extract(epoch from v_row.measured_at),extract(epoch from v_row.created_at),extract(epoch from v_ends)
    )::text,'UTF8')),'hex'));
    IF v_row.verdict='VERIFIED SUCCESS' THEN
      wins[v_strategy] := wins[v_strategy]+1;
    ELSE
      losses[v_strategy] := losses[v_strategy]+1;
    END IF;
 END LOOP;
 IF earliest_expiry<=clock_timestamp() THEN RETURN NULL; END IF;
 RETURN jsonb_build_object('org_id',p_org_id,'environment_id',p_environment_id,
      'policy_version',p_policy_version,'segment_key',p_segment_key,'eligible_count',cardinality(p_train),
      'receipt_observations_sha256',encode(sha256(convert_to(jsonb_build_array(
        'gravitre.nexus.shadow-receipt-snapshot.v1',v_proofs)::text,'UTF8')),'hex'),
      'counts',(SELECT jsonb_agg(jsonb_build_object('strategy_key',strategies[i],'wins',wins[i],'losses',losses[i])
                                ORDER BY i) FROM generate_subscripts(strategies,1) i));
END;
$$;
REVOKE ALL ON FUNCTION public.read_nexus_shadow_receipt_cohort(uuid,uuid,text,text,text,timestamptz,uuid[],uuid[])
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.read_nexus_shadow_receipt_cohort(uuid,uuid,text,text,text,timestamptz,uuid[],uuid[])
  TO service_role;
