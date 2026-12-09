-- Only a readback under the current lease, on an explicitly reached and
-- snapshotted final traversal slot, can use this no-replay recovery path.
-- Existing verification, resume and terminal authorities are each reused;
-- a single transaction removes the crash gap between them.
CREATE OR REPLACE FUNCTION public.persist_scoped_batch_graph_tail_readback(
 p_org_id uuid,p_run_id uuid,p_environment_name text,p_environment_id uuid,p_actor_id uuid,p_lease uuid,
 p_checkpoint jsonb,p_step_id uuid,p_step_input jsonb,p_proof jsonb
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE v_snapshot jsonb;
DECLARE v_tail jsonb := p_checkpoint->'terminal_tail';
DECLARE v_node text := v_tail->>'node_id';
DECLARE v_write public.write_invoke_idempotency%ROWTYPE;
DECLARE v_proof jsonb;
BEGIN
 IF p_lease IS NULL OR v_tail->'version' IS DISTINCT FROM '1'::jsonb
    OR v_tail->>'step_id' IS DISTINCT FROM p_step_id::text
    OR nullif(v_node,'') IS NULL OR v_node IS DISTINCT FROM p_checkpoint->>'paused_at_node'
    OR p_checkpoint->>'pause_reason' IS DISTINCT FROM 'executor_in_flight'
    OR jsonb_typeof(v_tail->'step_index') IS DISTINCT FROM 'number'
 THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name=p_environment_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id AND status='paused'
   AND environment_id=p_environment_id AND environment=p_environment_name
   AND parameters->'_graph_execution'=p_checkpoint FOR UPDATE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 -- Hold the exact recovery lease until the readback and terminal intent
 -- commit. Renewal/release cannot replace ownership mid-transaction.
 PERFORM 1 FROM public.workflow_recovery_leases l WHERE l.run_id=p_run_id AND l.org_id=p_org_id
   AND l.token=p_lease AND l.lease_expires_at>clock_timestamp() FOR SHARE;
 IF NOT FOUND OR NOT public.scoped_batch_graph_effect_allowed(
     p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease) THEN RETURN NULL; END IF;
 SELECT w.* INTO v_write FROM public.workflow_steps s
   JOIN public.write_invoke_idempotency w ON w.org_id=s.org_id AND w.idempotency_key=s.input_snapshot->>'_batch_write_key'
 WHERE s.id=p_step_id AND s.org_id=p_org_id AND s.run_id=p_run_id AND s.status='running'
   AND s.step_type='invoke_tool' AND s.step_id=v_node AND to_jsonb(s.step_index)=v_tail->'step_index'
   AND s.input_snapshot=p_step_input AND w.authority_run_id=p_run_id
   AND w.status IN ('in_progress','uncertain','completed')
   AND w.recovery_context_bound_at IS NOT NULL AND nullif(w.connector_id,'') IS NOT NULL
   AND jsonb_typeof(w.original_args)='object'
 FOR UPDATE OF s FOR SHARE OF w;
 IF NOT FOUND OR p_proof #>> '{verification,action}' IS DISTINCT FROM v_write.invoke_action
   THEN RETURN NULL; END IF;
 -- Caller-provided effect metadata is not authoritative. A successful read
 -- confirms final fields, not that this run caused a new action.
 v_proof := (p_proof - 'outcome_effect' - 'success' - 'invoke_action' - 'already_existed') ||
   jsonb_build_object('success',true,'invoke_action',v_write.invoke_action,'outcome_effect','unknown');
 IF v_write.status='completed' AND v_write.result->'success'='true'::jsonb
    AND v_write.result->>'action'=v_write.invoke_action
    AND v_write.result #>> '{data,id}'=p_proof->>'resource_id'
    AND v_write.result #>> '{data,outcome_effect}' IN ('created','updated','deleted')
    AND v_write.result #> '{data,already_existed}' IS DISTINCT FROM 'true'::jsonb
 THEN
   v_proof := v_proof || jsonb_build_object('outcome_effect',v_write.result #>> '{data,outcome_effect}');
 END IF;
 IF NOT public.persist_scoped_batch_graph_readback(
     p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease,
     p_step_id,p_step_input,'applied',v_proof) THEN RETURN NULL; END IF;
 IF NOT public.claim_scoped_workflow_resume(
   p_org_id,p_run_id,p_environment_name,p_environment_id,p_checkpoint,true,p_lease
 ) THEN
    RAISE EXCEPTION 'Scoped graph tail checkpoint could not be consumed' USING ERRCODE='40001';
 END IF;
 SELECT public.scoped_batch_graph_terminal_snapshot(
   p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease,NULL,true
 ) INTO v_snapshot;
 IF v_snapshot IS NULL THEN
    RAISE EXCEPTION 'Scoped graph tail readback could not be sealed' USING ERRCODE='40001';
 END IF;
 RETURN v_snapshot;
END;
$$;
REVOKE ALL ON FUNCTION public.persist_scoped_batch_graph_tail_readback(
 uuid,uuid,text,uuid,uuid,uuid,jsonb,uuid,jsonb,jsonb
) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.persist_scoped_batch_graph_tail_readback(
 uuid,uuid,text,uuid,uuid,uuid,jsonb,uuid,jsonb,jsonb
) TO service_role;
