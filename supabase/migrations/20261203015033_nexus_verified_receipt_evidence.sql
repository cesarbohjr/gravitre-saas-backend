-- Dark admission only: store lineage for a separately authorized publisher.
-- No live caller, consent inference, state writes, backfill, or activation.
CREATE TABLE public.nexus_pending_verified_receipt_evidence (
  receipt_id uuid PRIMARY KEY REFERENCES public.write_invoke_idempotency(id) ON DELETE CASCADE,
  measured_id uuid NOT NULL UNIQUE REFERENCES public.intelligence_outcome_events(id) ON DELETE CASCADE,
  actioned_id uuid NOT NULL REFERENCES public.intelligence_outcome_events(id) ON DELETE CASCADE,
  org_id uuid NOT NULL,
  environment_id uuid NOT NULL REFERENCES public.environments(id) ON DELETE CASCADE,
  decision_id uuid NOT NULL,
  consumer text COLLATE "C" NOT NULL,
  policy_version text COLLATE "C" NOT NULL,
  segment_key text COLLATE "C" NOT NULL,
  selected_key text COLLATE "C" NOT NULL,
  admitted_at timestamptz NOT NULL DEFAULT statement_timestamp()
);
ALTER TABLE public.nexus_pending_verified_receipt_evidence ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_pending_verified_receipt_evidence FROM PUBLIC, anon, authenticated, service_role;
CREATE INDEX nexus_pending_evidence_environment_idx ON public.nexus_pending_verified_receipt_evidence(environment_id);
CREATE INDEX nexus_pending_evidence_actioned_idx ON public.nexus_pending_verified_receipt_evidence(actioned_id);

CREATE FUNCTION public.admit_nexus_verified_receipt_evidence(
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
    OR (m.metadata->>'verification_state'='VERIFIED SUCCESS' AND m.metadata ? 'counted_in_total'
        AND m.metadata->'counted_in_total' IS DISTINCT FROM 'true'::jsonb)
    OR nullif(btrim(m.metadata->>'verification_method'),'') IS NULL
    OR nullif(btrim(m.metadata->>'metric_key'),'') IS NULL
    OR m.measurement_status IS DISTINCT FROM 'recorded'
    OR m.measured_at IS NULL OR m.measured_at < r.dispatch_committed_at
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
  source_id := r.result #>> '{data,id}';
  system_key := split_part(r.invoke_action,'.',1);
  IF nullif(source_id,'') IS NULL OR nullif(system_key,'') IS NULL OR a.entity_id IS DISTINCT FROM source_id
    OR nullif(a.entity_type,'') IS NULL
    OR NOT ((coalesce(a.metadata->'source_record_candidates','[]'::jsonb)) @>
       jsonb_build_array(jsonb_build_object('system',system_key,'record_type',a.entity_type,'record_id',source_id)))
    OR m.metadata->'source_records' IS DISTINCT FROM
       jsonb_build_array(jsonb_build_object('system',system_key,'record_type',a.entity_type,'record_id',source_id)) THEN
    RETURN 'rejected';
  END IF;

  INSERT INTO public.nexus_pending_verified_receipt_evidence
    (receipt_id,measured_id,actioned_id,org_id,environment_id,decision_id,consumer,policy_version,segment_key,selected_key)
  VALUES (p_receipt_id,p_measured_id,a.id,p_org_id,p_environment_id,(decision->>'decision_id')::uuid,
          p_consumer,p_policy_version,p_segment_key,p_selected_key)
  ON CONFLICT DO NOTHING;
  IF FOUND THEN RETURN 'admitted'; END IF;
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
REVOKE ALL ON FUNCTION public.admit_nexus_verified_receipt_evidence(uuid,uuid,text,text,text,text,text,uuid,uuid)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.admit_nexus_verified_receipt_evidence(uuid,uuid,text,text,text,text,text,uuid,uuid)
  TO service_role;
