-- Fence standalone verifier ownership against moves after the callback's pre-read.
-- Keep its canonical terminal/outbox/projection mutation in the same transaction.
CREATE OR REPLACE FUNCTION public.persist_owned_write_verification(
    p_run_id uuid, p_org_id uuid, p_status text, p_patch jsonb,
    p_completed_at timestamptz, p_error_message text, p_approval_status text,
    p_completion_proven boolean, p_actor_id text
) RETURNS jsonb
LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
    v_run public.workflow_runs%ROWTYPE;
BEGIN
    SELECT * INTO v_run FROM public.workflow_runs
      WHERE id=p_run_id AND org_id=p_org_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'workflow run not found' USING ERRCODE='P0002';
    END IF;
    IF v_run.parameters->'verification_owns_terminal' IS DISTINCT FROM 'true'::jsonb
       OR (
           v_run.status NOT IN ('running','verifying')
           AND NOT (v_run.status=p_status AND
               coalesce(v_run.parameters->>'terminal_outcome_version'='2',false))
       ) THEN
        RETURN jsonb_build_object('accepted',false,'status',v_run.status);
    END IF;

    RETURN public.persist_workflow_run_outcome(
        p_run_id, p_org_id, p_status, p_patch, p_completed_at,
        p_error_message, p_approval_status, p_completion_proven, p_actor_id
    );
END;
$$;

REVOKE ALL ON FUNCTION public.persist_owned_write_verification(uuid,uuid,text,jsonb,timestamptz,text,text,boolean,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.persist_owned_write_verification(uuid,uuid,text,jsonb,timestamptz,text,text,boolean,text) TO service_role;
