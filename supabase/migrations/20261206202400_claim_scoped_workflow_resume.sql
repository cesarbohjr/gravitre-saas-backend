-- Check original environment before reconciliation and compare the exact paused
-- checkpoint again before clearing it. No execution is authorised by a read.
CREATE OR REPLACE FUNCTION public.claim_scoped_workflow_resume(
    p_org_id uuid, p_run_id uuid, p_environment_name text, p_environment_id uuid,
    p_checkpoint jsonb, p_commit boolean, p_recovery_token uuid DEFAULT NULL
) RETURNS boolean
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
BEGIN
    IF p_commit IS NULL OR jsonb_typeof(p_checkpoint) IS DISTINCT FROM 'object' THEN RETURN false; END IF;
    PERFORM 1 FROM public.environments
      WHERE id=p_environment_id AND org_id=p_org_id AND name=p_environment_name AND is_active IS TRUE
      FOR SHARE;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM 1 FROM public.workflow_runs
      WHERE id=p_run_id AND org_id=p_org_id AND environment=p_environment_name
        AND environment_id=p_environment_id AND status='paused' AND parameters->'_graph_execution'=p_checkpoint
      FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    IF p_recovery_token IS NULL THEN
      IF public.graph_recovery_lease_active(p_run_id) THEN RETURN false; END IF;
    ELSIF NOT public.assert_graph_recovery_lease(p_run_id,p_recovery_token) THEN
      RETURN false;
    END IF;
    IF NOT p_commit THEN RETURN true; END IF;

    UPDATE public.workflow_runs SET status='running', error_message=NULL,
        parameters=parameters || '{"_graph_execution":null,"paused_at_node":null,"approval_context":null}'::jsonb
      WHERE id=p_run_id AND org_id=p_org_id;
    UPDATE public.agent_execution_interrupts SET status='expired', acknowledged_at=clock_timestamp()
      WHERE target_type='workflow_run' AND target_id=p_run_id AND org_id=p_org_id
        AND signal='pause' AND status='pending'
        AND metadata->>'environment_id'=p_environment_id::text
        AND metadata->>'committed_scope_version'='1';
    RETURN true;
END;
$$;
REVOKE ALL ON FUNCTION public.claim_scoped_workflow_resume(uuid,uuid,text,uuid,jsonb,boolean,uuid)
FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_scoped_workflow_resume(uuid,uuid,text,uuid,jsonb,boolean,uuid)
TO service_role;
