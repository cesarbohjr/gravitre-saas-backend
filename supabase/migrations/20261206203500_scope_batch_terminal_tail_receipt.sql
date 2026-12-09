-- Settle the executor-proven terminal write receipt and emit the existing
-- terminal intent in the same transaction. This is not a completion decision
-- derived from workflow_steps: the canonical graph traversal minted the tail
-- identity before the effective write, and the canonical finalizer still
-- validates provider effect proof separately.
CREATE OR REPLACE FUNCTION public.persist_scoped_batch_graph_tail_receipt(
 p_org_id uuid,p_run_id uuid,p_environment_name text,p_environment_id uuid,p_actor_id uuid,p_lease uuid,
 p_checkpoint jsonb,p_step_id uuid,p_step_input jsonb,p_input jsonb,p_output jsonb,p_logs text,
 p_completed_at timestamptz
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE v_snapshot jsonb;
DECLARE v_tail jsonb := p_checkpoint->'terminal_tail';
DECLARE v_node text := v_tail->>'node_id';
BEGIN
 IF v_tail->'version' IS DISTINCT FROM '1'::jsonb
    OR v_tail->>'step_id' IS DISTINCT FROM p_step_id::text
    OR nullif(v_node,'') IS NULL OR v_node IS DISTINCT FROM p_checkpoint->>'paused_at_node'
    OR p_checkpoint->>'pause_reason' IS DISTINCT FROM 'executor_in_flight'
    OR jsonb_typeof(v_tail->'step_index') IS DISTINCT FROM 'number'
    OR jsonb_typeof(p_input) IS DISTINCT FROM 'object'
    OR jsonb_typeof(p_output) IS DISTINCT FROM 'object' OR p_completed_at IS NULL
 THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name=p_environment_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id AND status='running'
   AND environment_id=p_environment_id AND environment=p_environment_name
   AND parameters->'_graph_execution'=p_checkpoint FOR UPDATE;
 IF NOT FOUND OR NOT public.scoped_batch_graph_effect_allowed(
     p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease) THEN RETURN NULL; END IF;
 UPDATE public.workflow_steps s SET status='completed',
   input_snapshot=p_input || jsonb_build_object('_batch_write_key',s.input_snapshot->>'_batch_write_key'),
   output_snapshot=p_output,
   logs=p_logs, completed_at=p_completed_at, is_retryable=false
 WHERE id=p_step_id AND org_id=p_org_id AND run_id=p_run_id AND status='running'
   AND step_type='invoke_tool' AND step_id=v_node AND to_jsonb(step_index)=v_tail->'step_index'
   AND s.input_snapshot-'_batch_write_key'=p_step_input
   AND EXISTS (SELECT 1 FROM public.write_invoke_idempotency w
     WHERE w.org_id=s.org_id AND w.idempotency_key=s.input_snapshot->>'_batch_write_key'
       AND w.invoke_action=p_step_input->'config'->>'action' AND w.status='completed'
       AND w.recovery_context_bound_at IS NOT NULL AND nullif(w.connector_id,'') IS NOT NULL
     FOR SHARE);
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT public.scoped_batch_graph_terminal_snapshot(
   p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease,NULL,true
 ) INTO v_snapshot;
 IF v_snapshot IS NULL THEN
    -- Raising rolls back the step update too. Do not leave the old crash gap,
    -- and do not write a new completion record for an ambiguous graph.
    RAISE EXCEPTION 'Scoped graph tail could not be sealed' USING ERRCODE='40001';
 END IF;
 RETURN v_snapshot;
END;
$$;
REVOKE ALL ON FUNCTION public.persist_scoped_batch_graph_tail_receipt(
 uuid,uuid,text,uuid,uuid,uuid,jsonb,uuid,jsonb,jsonb,jsonb,text,timestamptz
) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.persist_scoped_batch_graph_tail_receipt(
 uuid,uuid,text,uuid,uuid,uuid,jsonb,uuid,jsonb,jsonb,jsonb,text,timestamptz
) TO service_role;
