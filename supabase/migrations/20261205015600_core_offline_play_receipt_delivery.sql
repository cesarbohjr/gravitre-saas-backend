-- Internal disposable-only relay discovery. Do not grant access to sealed link
-- tables, widen measurement eligibility, or infer scope from an outbox payload.
CREATE FUNCTION public.read_core_offline_play_delivery(p_org uuid,p_run uuid)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path='' AS $$
DECLARE
  r public.workflow_runs%ROWTYPE;
  receipts jsonb;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' THEN RETURN NULL; END IF;
  SELECT * INTO r FROM public.workflow_runs WHERE org_id=p_org AND id=p_run;
  IF NOT FOUND OR r.parameters->>'_core_trusted_play_delivery' IS DISTINCT FROM 'receipt-outbox-v1'
    THEN RETURN NULL; END IF;
  IF r.status IS DISTINCT FROM 'completed' OR r.run_type IS DISTINCT FROM 'execute'
    OR r.approval_status IS DISTINCT FROM 'approved' OR coalesce(r.required_approvals,0)<1
    OR r.environment COLLATE "C" IS DISTINCT FROM 'synthetic'
    OR r.parameters->'_offline_play_approval_ready' IS DISTINCT FROM 'true'::jsonb
    OR r.parameters #>> '{_offline_play_reservation,environment_id}' IS DISTINCT FROM r.environment_id::text
    OR r.parameters #>> '{_offline_play_reservation,org_id}' IS DISTINCT FROM p_org::text
    OR r.parameters #>> '{_offline_play_reservation,workflow_id}' IS DISTINCT FROM r.workflow_id::text
    OR nullif(r.parameters #>> '{play,run_id}','') IS NULL
    OR r.parameters #>> '{_offline_play_reservation,play_run_id}' IS DISTINCT FROM (r.parameters #>> '{play,run_id}')
    OR r.parameters #>> '{play,execution_authority}' IS DISTINCT FROM 'canonical_workflow_runtime'
    OR NOT EXISTS (
      SELECT 1 FROM public.play_runs p WHERE p.org_id=p_org
        AND p.id::text=r.parameters #>> '{_offline_play_reservation,play_run_id}'
        AND to_jsonb(p.workflow_run_ids) @> jsonb_build_array(r.id)
    )
    OR r.environment_id IS NULL OR NOT EXISTS (
      SELECT 1 FROM public.environments e WHERE e.id=r.environment_id AND e.org_id=p_org
        AND e.name COLLATE "C"='synthetic' AND e.is_active IS TRUE
    ) THEN RAISE EXCEPTION 'Opted-in run does not match its Core delivery context' USING ERRCODE='23514';
  END IF;
  SELECT coalesce(jsonb_agg(candidate.receipt_id ORDER BY candidate.receipt_id),'[]'::jsonb)
  INTO receipts FROM (
    SELECT l.receipt_id FROM public.core_governed_decision_links l
    JOIN public.workflow_steps s ON s.id=l.step_row_id AND s.org_id=p_org AND s.run_id=r.id
    WHERE l.org_id=p_org AND l.run_id=r.id AND l.environment_id=r.environment_id
      AND l.environment COLLATE "C"='synthetic' AND l.receipt_id IS NOT NULL
      AND s.step_type='invoke_tool' AND s.output_snapshot->'outcome_verified'='true'::jsonb
      AND s.output_snapshot->'already_existed' IS DISTINCT FROM 'true'::jsonb
      AND s.output_snapshot->>'outcome_effect' IN ('created','updated','deleted')
      AND public.read_core_governed_decision_exact(
        p_org,r.environment_id,'synthetic',l.consumer,l.policy_version,l.segment_key,l.selected_key,l.receipt_id
      )->>'run_id'=p_run::text
    ORDER BY l.receipt_id LIMIT 65
  ) candidate;
  RETURN jsonb_build_object('environmentId',r.environment_id,'receipts',receipts);
END
$$;
REVOKE ALL ON FUNCTION public.read_core_offline_play_delivery(uuid,uuid) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.read_core_offline_play_delivery(uuid,uuid) TO service_role;
