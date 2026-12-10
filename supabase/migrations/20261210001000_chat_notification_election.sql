CREATE OR REPLACE FUNCTION public.persist_workflow_run_outcome(
    p_run_id uuid, p_org_id uuid, p_status text, p_patch jsonb,
    p_completed_at timestamptz, p_error_message text, p_approval_status text,
    p_completion_proven boolean, p_actor_id text
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
    v_run public.workflow_runs%ROWTYPE;
    v_params jsonb;
    v_require_election boolean := p_patch->'require_chat_election' = 'true'::jsonb;
    v_elected boolean := false;
BEGIN
    IF p_status IS NULL OR p_status NOT IN ('completed','failed','cancelled',
        'partial_success','flagged_for_review','verification_inconclusive')
        OR p_patch IS NULL OR jsonb_typeof(p_patch) <> 'object' THEN
        RAISE EXCEPTION 'invalid outcome mutation' USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_run FROM public.workflow_runs
      WHERE id=p_run_id AND org_id=p_org_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'workflow run not found' USING ERRCODE='P0002';
    END IF;
    IF (v_run.status IN ('completed','failed','cancelled','partial_success') AND v_run.status<>p_status)
       OR (v_run.status IN ('verification_inconclusive','flagged_for_review')
           AND p_status='completed' AND p_completion_proven IS DISTINCT FROM true) THEN
        RETURN jsonb_build_object('accepted',false,'status',v_run.status);
    END IF;
    -- Keep the first committed proof/actor for an outcome; retries cannot replace
    -- it with another summary or recipient while resuming delivery.
    IF v_run.status=p_status AND v_run.parameters->>'terminal_outcome_version'='2' THEN
        PERFORM public.refresh_workflow_run_projection(p_run_id);
        RETURN jsonb_build_object('accepted',true,'status',v_run.status,
            'parameters',v_run.parameters,'error_message',v_run.error_message);
    END IF;
    IF p_status='completed' AND p_completion_proven IS DISTINCT FROM true
       AND (v_run.parameters->'requires_outcome_verification'='true'::jsonb
            OR p_patch->'requires_outcome_verification'='true'::jsonb) THEN
        RAISE EXCEPTION 'completion requires verification' USING ERRCODE='23514';
    END IF;
    -- The helper and status write share this transaction and row lock. Failure
    -- of status/outbox constraints rolls back the proof mutation as well.
    v_params := public.merge_workflow_run_parameters(p_run_id,
        (p_patch - 'require_chat_election' - 'outcome_fanout' - 'notification_emitted' - 'outcome_finalized') ||
        jsonb_build_object('terminal_outcome_version',2,'outcome_actor_id',p_actor_id,
            'outcome_actor_required',coalesce(length(trim(p_actor_id))>0,false),
            'outcome_fanout_version',1,'outcome_fanout',
            CASE WHEN v_run.status=p_status
                AND v_run.parameters->>'outcome_fanout_version'='1'
                AND v_run.parameters->'outcome_fanout'->>'status'=p_status
                THEN v_run.parameters->'outcome_fanout'
                ELSE jsonb_build_object('status',p_status) END,
            'notification_emitted',coalesce(v_run.status=p_status
                AND v_run.parameters->'outcome_fanout'->'notification_emitted'='true'::jsonb,false),
            'outcome_finalized',coalesce(v_run.status=p_status
                AND v_run.parameters->'outcome_fanout'->'complete'='true'::jsonb,false)));
    UPDATE public.workflow_runs SET status=p_status, completed_at=p_completed_at,
        error_message=p_error_message,
        approval_status=coalesce(p_approval_status,approval_status)
      WHERE id=p_run_id AND org_id=p_org_id;
    PERFORM public.refresh_workflow_run_projection(p_run_id);
    -- Elect only this first, proven transition. The same-status replay returned above.
    IF v_run.status = 'verifying' AND p_status = 'completed' AND p_completion_proven
       AND v_run.triggered_by::text = p_actor_id
       AND v_run.parameters->'verification_owns_terminal' = 'true'::jsonb
       AND v_run.parameters->'provider_accepted' = 'true'::jsonb
       AND p_patch#>'{verification,verified}' = 'true'::jsonb
       AND p_patch->>'conversation_id' = v_run.parameters->>'conversation_id'
       AND p_patch->>'invoke_action' = v_run.parameters->>'invoke_action'
       AND EXISTS (
           SELECT 1 FROM public.conversations c
           JOIN public.organization_members m ON m.org_id=c.org_id AND m.user_id=c.user_id
           WHERE c.id::text=v_run.parameters->>'conversation_id'
             AND c.org_id=v_run.org_id AND c.user_id::text=p_actor_id
           FOR SHARE OF c,m
       ) THEN
        INSERT INTO public.domain_event_outbox
            (org_id,event_type,aggregate_type,aggregate_id,idempotency_key,payload)
        VALUES (v_run.org_id,'execution.chat_notification_elected','workflow_run',
                v_run.id::text,v_run.id::text || ':completed',
                jsonb_build_object('actor_id',v_run.triggered_by,'status',p_status));
        v_elected := true;
    ELSIF v_require_election THEN
        RAISE EXCEPTION 'verified chat election refused' USING ERRCODE='23514';
    END IF;
    RETURN jsonb_build_object('accepted',true,'chat_elected',v_elected,'status',p_status,
        'parameters',v_params,'error_message',p_error_message);
END;
$$;

REVOKE ALL ON FUNCTION public.persist_workflow_run_outcome(uuid,uuid,text,jsonb,timestamptz,text,text,boolean,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.persist_workflow_run_outcome(uuid,uuid,text,jsonb,timestamptz,text,text,boolean,text) TO service_role;
