-- Checkpoint the executor's explicit terminal decision. Do not infer it from
-- the last step's status; the canonical Python finalizer still computes proof.
CREATE OR REPLACE FUNCTION public.scoped_batch_graph_terminal_snapshot(
 p_org_id uuid,p_run_id uuid,p_environment_name text,p_environment_id uuid,p_actor_id uuid,
 p_lease uuid,p_intent_id uuid,p_create boolean
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE v_run public.workflow_runs%ROWTYPE;
DECLARE v_steps jsonb;
DECLARE v_hash text;
DECLARE v_intent jsonb;
BEGIN
 IF p_create IS NULL OR p_actor_id IS NULL OR (p_create IS FALSE AND p_intent_id IS NULL) THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.environments WHERE id=p_environment_id AND org_id=p_org_id
    AND name=p_environment_name AND is_active IS TRUE FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO v_run FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id
   AND status='running' AND environment_id=p_environment_id AND environment=p_environment_name FOR UPDATE;
 IF NOT FOUND OR v_run.parameters->'_workflow_batch_continuation'->'version' IS DISTINCT FROM '1'::jsonb
    OR v_run.parameters->'_workflow_batch_continuation'->>'phase' IS DISTINCT FROM 'dispatch_started'
    OR v_run.parameters->'_workflow_batch_continuation'->>'actor_id' IS DISTINCT FROM p_actor_id::text
    OR v_run.parameters->'_workflow_batch_continuation'->>'environment_id' IS DISTINCT FROM p_environment_id::text
 THEN RETURN NULL; END IF;
 PERFORM 1 FROM public.workflow_steps WHERE run_id=p_run_id AND org_id=p_org_id ORDER BY step_index,id FOR SHARE;
 IF NOT FOUND OR EXISTS (SELECT 1 FROM public.workflow_steps WHERE run_id=p_run_id AND org_id=p_org_id
      AND status NOT IN ('completed','failed','skipped')) THEN RETURN NULL; END IF;
 SELECT jsonb_agg(to_jsonb(s) ORDER BY s.step_index,s.id) INTO v_steps
   FROM public.workflow_steps s WHERE s.run_id=p_run_id AND s.org_id=p_org_id;
 v_hash := encode(sha256(convert_to(v_steps::text,'UTF8')),'hex');
 v_intent := v_run.parameters->'_workflow_batch_terminal_intent';
 IF p_create THEN
   IF NOT public.scoped_batch_graph_effect_allowed(
       p_org_id,p_run_id,p_environment_name,p_environment_id,p_actor_id,p_lease) THEN RETURN NULL; END IF;
   IF v_intent IS NULL OR v_intent='null'::jsonb THEN
      v_intent := jsonb_build_object('version',1,'id',gen_random_uuid(),'step_digest',v_hash,
                  'batch_id',v_run.parameters->'_workflow_batch_continuation'->>'batch_id');
      UPDATE public.workflow_runs SET parameters=parameters || jsonb_build_object('_workflow_batch_terminal_intent',v_intent)
       WHERE id=p_run_id AND org_id=p_org_id;
      INSERT INTO public.domain_event_outbox(org_id,event_type,aggregate_type,aggregate_id,idempotency_key,payload)
       VALUES(p_org_id,'workflow.batch_terminal_ready','workflow_run',p_run_id::text,v_intent->>'id',
              jsonb_build_object('intent_id',v_intent->>'id','environment_id',p_environment_id,'actor_id',p_actor_id));
   END IF;
 END IF;
 IF v_intent->'version' IS DISTINCT FROM '1'::jsonb
    OR v_intent->>'step_digest' IS DISTINCT FROM v_hash
    OR v_intent->>'batch_id' IS DISTINCT FROM v_run.parameters->'_workflow_batch_continuation'->>'batch_id'
    OR (p_intent_id IS NOT NULL AND v_intent->>'id' IS DISTINCT FROM p_intent_id::text)
 THEN RETURN NULL; END IF;
 RETURN jsonb_build_object('id',v_intent->>'id','steps',v_steps);
END;
$$;
REVOKE ALL ON FUNCTION public.scoped_batch_graph_terminal_snapshot(uuid,uuid,text,uuid,uuid,uuid,uuid,boolean)
 FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.scoped_batch_graph_terminal_snapshot(uuid,uuid,text,uuid,uuid,uuid,uuid,boolean)
 TO service_role;

-- Revalidate the exact snapshot under the same transaction that calls the
-- existing run outcome writer. There is no second terminal-state authority.
CREATE OR REPLACE FUNCTION public.persist_scoped_batch_graph_terminal(
 p_run_id uuid,p_org_id uuid,p_status text,p_patch jsonb,p_completed_at timestamptz,
 p_error_message text,p_approval_status text,p_completion_proven boolean,p_actor_id text,
 p_environment_name text,p_environment_id uuid,p_intent_id uuid
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE v_current text;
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
 RETURN public.persist_workflow_run_outcome(p_run_id,p_org_id,p_status,p_patch,p_completed_at,
           p_error_message,p_approval_status,p_completion_proven,p_actor_id);
END;
$$;
REVOKE ALL ON FUNCTION public.persist_scoped_batch_graph_terminal(uuid,uuid,text,jsonb,timestamptz,text,text,boolean,text,text,uuid,uuid)
 FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.persist_scoped_batch_graph_terminal(uuid,uuid,text,jsonb,timestamptz,text,text,boolean,text,text,uuid,uuid)
 TO service_role;
