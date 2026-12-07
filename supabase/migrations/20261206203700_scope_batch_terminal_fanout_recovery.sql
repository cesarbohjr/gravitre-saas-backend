-- Commit only a digest of already persisted scoped terminal evidence. Restart
-- projects this exact first outcome; it cannot replay the graph or rewrite
-- terminal state. Keep mutable fanout receipts outside the sealed evidence.
CREATE OR REPLACE FUNCTION public.scoped_batch_graph_fanout_projection(p_run public.workflow_runs)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path = '' AS $$
 SELECT jsonb_build_object(
   'org_id',p_run.org_id,'run_id',p_run.id,'environment_id',p_run.environment_id,'environment',p_run.environment,
   'actor_id',p_run.parameters->>'outcome_actor_id',
   'intent',p_run.parameters->'_workflow_batch_terminal_intent',
   'continuation',p_run.parameters->'_workflow_batch_continuation',
   'status',p_run.status,'completed_at',to_char(p_run.completed_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'workflow_id',p_run.workflow_id,
   'error_message',p_run.error_message,
   'source',CASE WHEN p_run.parameters->>'source'='canvas' THEN 'canvas' ELSE 'api' END,
   'workflow_name',coalesce(p_run.parameters->>'_batch_delivery_workflow_name','Workflow'),
   'verified_output',p_run.parameters->'verified_output',
   'metadata',jsonb_strip_nulls(jsonb_build_object(
     'verification',p_run.parameters->'verification','outcome_rollup',p_run.parameters->'outcome_rollup',
     'requires_outcome_verification',p_run.parameters->'requires_outcome_verification',
     'outcome_effect',p_run.parameters->'outcome_effect','verification_status',p_run.parameters->'verification_status',
     'integration',p_run.parameters->'integration','environment',p_run.environment
   ))
 );
$$;
REVOKE ALL ON FUNCTION public.scoped_batch_graph_fanout_projection(public.workflow_runs) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.scoped_batch_graph_fanout_projection(public.workflow_runs) TO service_role;

CREATE OR REPLACE FUNCTION public.scoped_batch_graph_fanout_snapshot(
 p_org_id uuid,p_run_id uuid,p_environment_name text,p_environment_id uuid,p_actor_id uuid,p_intent_id uuid
) RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE v_run public.workflow_runs%ROWTYPE;
DECLARE v_projected jsonb;
DECLARE v_digest text;
BEGIN
 PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name=p_environment_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO v_run FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id
   AND environment_id=p_environment_id AND environment=p_environment_name
   AND status IN ('completed','partial_success','verification_inconclusive','flagged_for_review','failed')
   FOR UPDATE;
 IF NOT FOUND OR p_actor_id IS NULL OR p_intent_id IS NULL
   OR v_run.parameters->'terminal_outcome_version' IS DISTINCT FROM '2'::jsonb
   OR v_run.parameters->'outcome_fanout_version' IS DISTINCT FROM '1'::jsonb
   OR v_run.parameters->>'outcome_actor_id' IS DISTINCT FROM p_actor_id::text
   OR v_run.parameters->'outcome_fanout'->>'status' IS DISTINCT FROM v_run.status
   OR v_run.parameters->'_workflow_batch_terminal_intent'->>'id' IS DISTINCT FROM p_intent_id::text
   OR v_run.parameters->'_workflow_batch_continuation'->>'actor_id' IS DISTINCT FROM p_actor_id::text
   OR v_run.parameters->'_workflow_batch_continuation'->>'environment_id' IS DISTINCT FROM p_environment_id::text
 THEN RETURN NULL; END IF;
 v_projected := public.scoped_batch_graph_fanout_projection(v_run);
 v_digest := encode(sha256(convert_to(v_projected::text,'UTF8')),'hex');
 IF v_run.parameters->>'_workflow_batch_terminal_fanout_digest' IS DISTINCT FROM v_digest THEN RETURN NULL; END IF;
 RETURN v_projected - 'intent' - 'continuation' ||
    jsonb_build_object('digest',v_digest,'receipt',v_run.parameters->'outcome_fanout');
END;
$$;
REVOKE ALL ON FUNCTION public.scoped_batch_graph_fanout_snapshot(uuid,uuid,text,uuid,uuid,uuid) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.scoped_batch_graph_fanout_snapshot(uuid,uuid,text,uuid,uuid,uuid) TO service_role;

CREATE OR REPLACE FUNCTION public.checkpoint_scoped_batch_graph_fanout(
 p_run_id uuid,p_org_id uuid,p_status text,p_receipt jsonb,p_finalize boolean,p_actor_required boolean,
 p_environment_name text,p_environment_id uuid,p_intent_id uuid,p_actor_id uuid,p_fanout_digest text
) RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE v_snapshot jsonb;
BEGIN
 v_snapshot := public.scoped_batch_graph_fanout_snapshot(
   p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_intent_id);
 IF v_snapshot IS NULL OR p_fanout_digest IS NULL
   OR v_snapshot->>'digest' IS DISTINCT FROM p_fanout_digest
   OR v_snapshot->>'status' IS DISTINCT FROM p_status THEN
   RETURN jsonb_build_object('accepted',false,'status','unknown');
 END IF;
 RETURN public.checkpoint_workflow_run_outcome(p_run_id,p_org_id,p_status,p_receipt,p_finalize,true);
END;
$$;
REVOKE ALL ON FUNCTION public.checkpoint_scoped_batch_graph_fanout(
 uuid,uuid,text,jsonb,boolean,boolean,text,uuid,uuid,uuid,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.checkpoint_scoped_batch_graph_fanout(
 uuid,uuid,text,jsonb,boolean,boolean,text,uuid,uuid,uuid,text) TO service_role;

CREATE OR REPLACE FUNCTION public.persist_scoped_batch_graph_terminal(
 p_run_id uuid,p_org_id uuid,p_status text,p_patch jsonb,p_completed_at timestamptz,
 p_error_message text,p_approval_status text,p_completion_proven boolean,p_actor_id text,
 p_environment_name text,p_environment_id uuid,p_intent_id uuid
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE v_current text;
DECLARE v_result jsonb;
DECLARE v_run public.workflow_runs%ROWTYPE;
DECLARE v_digest text;
BEGIN
 IF p_status IS NULL OR p_status NOT IN ('completed','partial_success','verification_inconclusive','flagged_for_review','failed')
    OR p_intent_id IS NULL OR p_actor_id IS NULL THEN
   RAISE EXCEPTION 'Invalid scoped batch terminal request' USING ERRCODE='22023';
 END IF;
 IF public.scoped_batch_graph_terminal_snapshot(p_org_id,p_run_id,p_environment_name,p_environment_id,
      p_actor_id::uuid,NULL,p_intent_id,false) IS NULL THEN
   SELECT status INTO v_current FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id;
   RETURN jsonb_build_object('accepted',false,'status',coalesce(v_current,'unknown'));
 END IF;
 v_result := public.persist_workflow_run_outcome(p_run_id,p_org_id,p_status,p_patch,p_completed_at,
           p_error_message,p_approval_status,p_completion_proven,p_actor_id);
 IF v_result->'accepted'='true'::jsonb THEN
   SELECT * INTO STRICT v_run FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id;
   v_digest := encode(sha256(convert_to(public.scoped_batch_graph_fanout_projection(v_run)::text,'UTF8')),'hex');
   PERFORM public.merge_workflow_run_parameters(p_run_id,jsonb_build_object(
      '_workflow_batch_terminal_fanout_digest',v_digest));
 END IF;
 RETURN v_result;
END;
$$;
REVOKE ALL ON FUNCTION public.persist_scoped_batch_graph_terminal(uuid,uuid,text,jsonb,timestamptz,text,text,boolean,text,text,uuid,uuid)
 FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.persist_scoped_batch_graph_terminal(uuid,uuid,text,jsonb,timestamptz,text,text,boolean,text,text,uuid,uuid)
 TO service_role;
