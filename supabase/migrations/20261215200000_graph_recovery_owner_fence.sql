-- Keep #611 graph leases separate from development's governed write receipts.
-- An operator/approval checkpoint is not a dispatch journal. The receipt
-- recovery sweep owns run-bound provider writes and their continuation.
-- Completed, anchored nested checkpoints may be recovered without replay.
CREATE OR REPLACE FUNCTION public.claim_stale_graph_recovery(
    p_owner text, p_stale_seconds integer DEFAULT 3600,
    p_lease_seconds integer DEFAULT 600)
RETURNS TABLE(run_id uuid, org_id uuid, claim_token uuid, environment_name text, actor_id text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE
    v_run record;
    v_token uuid := gen_random_uuid();
    v_claimed uuid;
BEGIN
    IF p_owner IS NULL OR length(trim(p_owner)) < 3 OR length(p_owner) > 160
       OR p_stale_seconds < 300 OR p_lease_seconds < 30
       OR p_lease_seconds > 3600 THEN
        RAISE EXCEPTION 'invalid recovery lease parameters';
    END IF;
    -- Lock the source run; concurrent claimers cannot select it together.
    -- A dispatch journal and its running/anchored completed step are mandatory. Age is measured from
    -- the step, not merely from the creation date of a long-lived workflow.
    SELECT wr.id, wr.org_id, wr.environment, wr.triggered_by INTO v_run
    FROM public.workflow_runs wr
    WHERE jsonb_typeof(wr.parameters->'_graph_execution') = 'object'
      AND wr.parameters->'_graph_execution'->>'pause_reason' = 'executor_in_flight'
      AND coalesce(wr.parameters->'_graph_execution'->>'recovery_owner', 'legacy') <> 'run_receipt'
      AND NOT EXISTS (
        SELECT 1 FROM public.write_invoke_idempotency w
        WHERE w.org_id = wr.org_id AND w.authority_run_id = wr.id)
      AND (
        -- First takeover: abandoned in-flight action, no recent step activity.
        (wr.status = 'running' AND EXISTS (
          SELECT 1 FROM public.workflow_steps s
          WHERE s.run_id = wr.id AND s.org_id = wr.org_id
            AND (s.step_id = wr.parameters->'_graph_execution'->>'journal_step_id'
                 OR (wr.parameters->'_graph_execution'->>'journal_step_id' IS NULL
                     AND s.step_id = wr.parameters->'_graph_execution'->>'paused_at_node'))
            AND (wr.parameters->'_graph_execution'->>'journal_step_uuid' IS NULL
                 OR s.id::text = wr.parameters->'_graph_execution'->>'journal_step_uuid')
            AND ((s.status = 'running' AND s.started_at IS NOT NULL
                  AND s.started_at <= now() - make_interval(secs => p_stale_seconds))
                 OR (s.status = 'completed' AND s.completed_at IS NOT NULL
                     AND s.completed_at <= now() - make_interval(secs => p_stale_seconds)
                     AND wr.parameters->'_graph_execution'->>'journal_step_uuid' IS NOT NULL
                     AND NOT EXISTS (SELECT 1 FROM public.workflow_steps open_step
                       WHERE open_step.run_id = wr.id AND open_step.org_id = wr.org_id
                         AND open_step.status = 'running')))))
        OR
        -- The recovery owner itself died after the atomic running -> paused
        -- transition. Reclaim ONLY a previously leased in-flight run, never
        -- an ordinary human-paused workflow or a deliberately blocked result.
        (wr.status = 'paused'
         AND wr.parameters->'_graph_execution'->>'pause_reason' = 'executor_in_flight'
         AND EXISTS (
           SELECT 1 FROM public.workflow_recovery_leases old
           WHERE old.run_id=wr.id AND old.lease_expires_at <= now()))
      )
      AND NOT EXISTS (
        SELECT 1 FROM public.workflow_steps recent
        WHERE recent.run_id=wr.id AND recent.org_id=wr.org_id
          AND greatest(recent.started_at,recent.completed_at) > now() - make_interval(secs=>p_stale_seconds))
      AND NOT EXISTS (
        SELECT 1 FROM public.workflow_recovery_leases active
        WHERE active.run_id = wr.id AND active.lease_expires_at > now())
    ORDER BY wr.created_at, wr.id
    LIMIT 1
    FOR UPDATE OF wr SKIP LOCKED;
    IF NOT FOUND THEN RETURN; END IF;

    INSERT INTO public.workflow_recovery_leases
        (run_id, org_id, token, owner, claimed_at, lease_expires_at, attempts)
    VALUES (v_run.id, v_run.org_id, v_token, p_owner, now(),
            now() + make_interval(secs => p_lease_seconds), 1)
    ON CONFLICT ON CONSTRAINT workflow_recovery_leases_pkey DO UPDATE
       SET token=excluded.token, owner=excluded.owner, claimed_at=excluded.claimed_at,
           lease_expires_at=excluded.lease_expires_at,
           attempts=public.workflow_recovery_leases.attempts + 1
       WHERE public.workflow_recovery_leases.lease_expires_at <= now()
    RETURNING token INTO v_claimed;
    IF v_claimed IS NULL THEN RETURN; END IF;

    -- The claim and status transition commit atomically. The old worker's
    -- next status-conditional write must reject the now-paused run.
    UPDATE public.workflow_runs wr SET status='paused'
    WHERE wr.id=v_run.id AND wr.org_id=v_run.org_id
      AND wr.status IN ('running','paused');
    IF NOT FOUND THEN
        DELETE FROM public.workflow_recovery_leases l WHERE l.run_id=v_run.id AND l.token=v_token;
        RETURN;
    END IF;
    RETURN QUERY SELECT v_run.id::uuid, v_run.org_id::uuid, v_token,
                        coalesce(v_run.environment::text,'default'), v_run.triggered_by::text;
END; $$;

REVOKE ALL ON FUNCTION public.claim_stale_graph_recovery(text,integer,integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_stale_graph_recovery(text,integer,integer) TO service_role;

-- Atomically journal the step and run parameters under the same run lock
-- used by graph lease takeover. Only the service-role runtime can call this.
CREATE OR REPLACE FUNCTION public.journal_graph_dispatch(
    p_run_id uuid, p_org_id uuid, p_step_uuid uuid, p_input_snapshot jsonb,
    p_checkpoint jsonb, p_recovery_token uuid DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE
    v_run public.workflow_runs%ROWTYPE;
    v_step public.workflow_steps%ROWTYPE;
    v_checkpoint jsonb;
BEGIN
    IF jsonb_typeof(p_checkpoint) IS DISTINCT FROM 'object'
       OR jsonb_typeof(p_input_snapshot) IS DISTINCT FROM 'object'
       OR jsonb_typeof(p_checkpoint->'node_outputs') IS DISTINCT FROM 'object'
       OR jsonb_typeof(p_checkpoint->'skipped_nodes') IS DISTINCT FROM 'array'
       OR p_checkpoint->>'pause_reason' IS DISTINCT FROM 'executor_in_flight'
       OR coalesce(p_checkpoint->>'recovery_owner','') NOT IN ('run_receipt','graph_lease') THEN
        RETURN jsonb_build_object('accepted',false,'reason','invalid_journal');
    END IF;
    SELECT * INTO v_run FROM public.workflow_runs
       WHERE id=p_run_id AND org_id=p_org_id FOR UPDATE;
    IF NOT FOUND OR v_run.status <> 'running' THEN
        RETURN jsonb_build_object('accepted',false,'reason','run_not_running');
    END IF;
    IF p_recovery_token IS NULL THEN
        IF EXISTS (SELECT 1 FROM public.workflow_recovery_leases l
                   WHERE l.run_id=p_run_id AND l.org_id=p_org_id) THEN
            RETURN jsonb_build_object('accepted',false,'reason','recovery_ownership_lost');
        END IF;
    ELSIF NOT EXISTS (SELECT 1 FROM public.workflow_recovery_leases l
                       WHERE l.run_id=p_run_id AND l.org_id=p_org_id AND l.token=p_recovery_token
                         AND l.lease_expires_at>clock_timestamp()) THEN
        RETURN jsonb_build_object('accepted',false,'reason','recovery_ownership_lost');
    END IF;
    SELECT * INTO v_step FROM public.workflow_steps
       WHERE id=p_step_uuid AND run_id=p_run_id AND org_id=p_org_id FOR UPDATE;
    IF NOT FOUND OR v_step.status <> 'running'
       OR v_step.step_id IS DISTINCT FROM p_checkpoint->>'paused_at_node' THEN
        RETURN jsonb_build_object('accepted',false,'reason','step_not_claimed');
    END IF;
    v_checkpoint := p_checkpoint || jsonb_build_object(
        'journal_step_uuid',v_step.id,'journal_step_id',v_step.step_id,
        'journal_step_index',v_step.step_index);
    UPDATE public.workflow_steps SET input_snapshot=p_input_snapshot WHERE id=v_step.id;
    UPDATE public.workflow_runs SET parameters=coalesce(v_run.parameters,'{}'::jsonb)
        || jsonb_build_object('_graph_execution',v_checkpoint,'paused_at_node',v_step.step_id)
        WHERE id=p_run_id AND org_id=p_org_id;
    RETURN jsonb_build_object('accepted',true,'checkpoint',v_checkpoint);
END; $$;
REVOKE ALL ON FUNCTION public.journal_graph_dispatch(uuid,uuid,uuid,jsonb,jsonb,uuid)
    FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.journal_graph_dispatch(uuid,uuid,uuid,jsonb,jsonb,uuid)
    TO service_role;
