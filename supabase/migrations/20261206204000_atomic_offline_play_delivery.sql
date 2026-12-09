-- Synthetic-only coordination over the existing canonical Play writer.
-- A second receipt failure retracts all writes made by this delivery attempt.
CREATE OR REPLACE FUNCTION public.record_core_offline_play_delivery(
 p_org uuid,p_run uuid,p_environment_id uuid,p_items jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE v_ids uuid[];
DECLARE v_plan jsonb;
DECLARE v_parameters jsonb;
DECLARE v_item jsonb;
DECLARE v_receipt uuid;
DECLARE v_outcome uuid;
DECLARE v_outcomes jsonb := '{}'::jsonb;
BEGIN
 IF auth.role() IS DISTINCT FROM 'service_role' THEN RETURN NULL; END IF;
 IF jsonb_typeof(p_items) IS DISTINCT FROM 'array' THEN RETURN NULL; END IF;
 IF jsonb_array_length(p_items) NOT BETWEEN 1 AND 64 OR EXISTS (
   SELECT 1 FROM jsonb_array_elements(p_items) i
   WHERE jsonb_typeof(i) IS DISTINCT FROM 'object'
      OR coalesce(i->>'receiptId','') !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
      OR nullif(btrim(i->>'action'),'') IS NULL
      OR jsonb_typeof(i->'candidates') IS DISTINCT FROM 'array'
 ) THEN RETURN NULL; END IF;
 SELECT array_agg((i->>'receiptId')::uuid ORDER BY i->>'receiptId') INTO v_ids FROM jsonb_array_elements(p_items) i;
 IF (SELECT count(DISTINCT u) FROM unnest(v_ids) u)<>cardinality(v_ids) THEN RETURN NULL; END IF;

 -- Lock original receipts in the same order for all workers, before entering
 -- per-receipt environment / lineage guards owned by the canonical writer.
 PERFORM 1 FROM public.write_invoke_idempotency w
   WHERE w.id=ANY(v_ids) AND w.org_id=p_org AND w.authority_run_id=p_run ORDER BY w.id FOR UPDATE;
 IF (SELECT count(*) FROM public.write_invoke_idempotency w
      WHERE w.id=ANY(v_ids) AND w.org_id=p_org AND w.authority_run_id=p_run)<>cardinality(v_ids) THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.environments e WHERE e.id=p_environment_id AND e.org_id=p_org
     AND e.name COLLATE "C"='synthetic' AND e.is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT r.parameters INTO v_parameters FROM public.workflow_runs r
     WHERE r.id=p_run AND r.org_id=p_org AND r.environment_id=p_environment_id FOR SHARE;
 IF NOT FOUND OR v_parameters->'terminal_outcome_version' IS DISTINCT FROM '2'::jsonb
    OR v_parameters #>> '{outcome_rollup,status}' IS DISTINCT FROM 'completed'
    OR v_parameters #> '{outcome_rollup,consequential}' IS DISTINCT FROM to_jsonb(cardinality(v_ids))
    OR v_parameters #> '{outcome_rollup,verified}' IS DISTINCT FROM to_jsonb(cardinality(v_ids))
 THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.play_runs p WHERE p.org_id=p_org
     AND p.id::text=v_parameters #>> '{_offline_play_reservation,play_run_id}' FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.core_governed_decision_links l
      JOIN public.workflow_steps s ON s.id=l.step_row_id AND s.org_id=p_org AND s.run_id=p_run
     WHERE l.org_id=p_org AND l.run_id=p_run AND l.environment_id=p_environment_id AND l.receipt_id=ANY(v_ids)
     ORDER BY l.receipt_id FOR SHARE OF l,s;
 v_plan := public.read_core_offline_play_delivery(p_org,p_run);
 IF v_plan->>'environmentId' IS DISTINCT FROM p_environment_id::text
    OR v_plan->'receipts' IS DISTINCT FROM to_jsonb(v_ids) THEN RETURN NULL; END IF;

 FOR v_item IN SELECT value FROM jsonb_array_elements(p_items) ORDER BY value->>'receiptId' LOOP
   v_receipt := (v_item->>'receiptId')::uuid;
   v_outcome := public.record_nexus_trusted_play_action(
      p_org,p_environment_id,'synthetic',v_receipt,v_item->>'action',v_item->'candidates');
   IF v_outcome IS NULL THEN
     RAISE EXCEPTION 'Sealed receipt failed canonical Play recording' USING ERRCODE='23514';
   END IF;
   v_outcomes := v_outcomes || jsonb_build_object(v_receipt::text,v_outcome);
 END LOOP;
 RETURN v_outcomes;
END
$$;
REVOKE ALL ON FUNCTION public.record_core_offline_play_delivery(uuid,uuid,uuid,jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.record_core_offline_play_delivery(uuid,uuid,uuid,jsonb) TO service_role;
