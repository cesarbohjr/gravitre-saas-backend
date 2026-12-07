-- Store only the existing ledger identity, never a second copy of write args.
CREATE OR REPLACE FUNCTION public.bind_scoped_batch_graph_write(
 p_org_id uuid,p_run_id uuid,p_environment_name text,p_environment_id uuid,p_actor_id uuid,p_lease uuid,
 p_step_id uuid,p_key text,p_claim_token uuid,p_action text
) RETURNS boolean
LANGUAGE plpgsql SECURITY INVOKER SET search_path=''
AS $$
DECLARE v_checkpoint jsonb;
DECLARE v_step public.workflow_steps%ROWTYPE;
BEGIN
 IF p_key IS NULL OR p_claim_token IS NULL THEN RETURN false; END IF;
 PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
  AND name=p_environment_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN false; END IF;
 SELECT r.parameters->'_graph_execution' INTO v_checkpoint
   FROM public.workflow_runs r WHERE r.id=p_run_id AND r.org_id=p_org_id AND r.status='running'
     AND r.environment_id=p_environment_id AND r.environment=p_environment_name FOR UPDATE;
 IF NOT FOUND OR NOT public.scoped_batch_graph_effect_allowed(
   p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease) THEN RETURN false; END IF;
 SELECT * INTO v_step FROM public.workflow_steps
  WHERE id=p_step_id AND org_id=p_org_id AND run_id=p_run_id AND status='running'
    AND step_type='invoke_tool' FOR UPDATE;
 IF NOT FOUND OR jsonb_typeof(v_checkpoint) IS DISTINCT FROM 'object'
    OR v_checkpoint->>'pause_reason' IS DISTINCT FROM 'executor_in_flight'
    OR v_checkpoint->>'paused_at_node' IS DISTINCT FROM v_step.step_id
    OR v_step.input_snapshot #>> '{config,action}' IS DISTINCT FROM p_action
    OR (v_checkpoint ? 'terminal_tail' AND (
        v_checkpoint #> '{terminal_tail,version}' IS DISTINCT FROM '1'::jsonb
        OR v_checkpoint #>> '{terminal_tail,step_id}' IS DISTINCT FROM v_step.id::text
        OR v_checkpoint #>> '{terminal_tail,node_id}' IS DISTINCT FROM v_step.step_id
        OR v_checkpoint #> '{terminal_tail,step_index}' IS DISTINCT FROM to_jsonb(v_step.step_index)
    )) THEN RETURN false; END IF;
 PERFORM 1 FROM public.write_invoke_idempotency WHERE org_id=p_org_id AND idempotency_key=p_key
   AND authority_run_id=p_run_id AND claim_token=p_claim_token AND invoke_action=p_action AND status='in_progress'
   AND lease_expires_at>clock_timestamp()
   AND recovery_context_bound_at IS NOT NULL AND nullif(connector_id,'') IS NOT NULL FOR SHARE;
 IF NOT FOUND THEN RETURN false; END IF;
 UPDATE public.workflow_steps SET input_snapshot=coalesce(input_snapshot,'{}'::jsonb) ||
       jsonb_build_object('_batch_write_key',p_key)
  WHERE id=p_step_id AND run_id=p_run_id AND org_id=p_org_id AND status='running'
    AND (input_snapshot->>'_batch_write_key' IS NULL OR input_snapshot->>'_batch_write_key'=p_key);
 RETURN FOUND;
END;
$$;
REVOKE ALL ON FUNCTION public.bind_scoped_batch_graph_write(uuid,uuid,text,uuid,uuid,uuid,uuid,text,uuid,text)
 FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.bind_scoped_batch_graph_write(uuid,uuid,text,uuid,uuid,uuid,uuid,text,uuid,text)
 TO service_role;

CREATE OR REPLACE FUNCTION public.read_scoped_batch_graph_write(
 p_org_id uuid,p_run_id uuid,p_environment_name text,p_environment_id uuid,p_actor_id uuid,p_lease uuid,p_step_id uuid
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=''
AS $$
 SELECT jsonb_build_object('action',w.invoke_action,'connector_id',w.connector_id,'args',w.original_args,
   'record_id',CASE WHEN w.status='completed' AND w.result->'success'='true'::jsonb
                    AND w.result->>'action'=w.invoke_action THEN nullif(w.result #>> '{data,id}','') END)
 FROM public.workflow_steps s JOIN public.write_invoke_idempotency w
   ON w.org_id=s.org_id AND w.idempotency_key=s.input_snapshot->>'_batch_write_key'
 WHERE p_lease IS NOT NULL AND s.id=p_step_id AND s.run_id=p_run_id AND s.org_id=p_org_id
   AND s.status='running' AND nullif(w.connector_id,'') IS NOT NULL
   AND jsonb_typeof(w.original_args)='object' AND w.recovery_context_bound_at IS NOT NULL
   AND w.status IN ('in_progress','uncertain','completed') AND w.authority_run_id=p_run_id
   AND public.scoped_batch_graph_effect_allowed(p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease)
 LIMIT 1;
$$;
REVOKE ALL ON FUNCTION public.read_scoped_batch_graph_write(uuid,uuid,text,uuid,uuid,uuid,uuid)
 FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.read_scoped_batch_graph_write(uuid,uuid,text,uuid,uuid,uuid,uuid)
 TO service_role;
