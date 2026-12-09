-- The existing stale-run lease remains the only takeover authority. For
-- batch continuations require the recorded effect journal and original scope.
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
    -- A checkpoint and a running step are mandatory. Age is measured from
    -- the step, not merely from the creation date of a long-lived workflow.
    SELECT wr.id, wr.org_id, wr.environment,
      CASE WHEN wr.parameters->'_workflow_batch_continuation'->'version'='1'::jsonb
           THEN wr.parameters->'_workflow_batch_continuation'->>'actor_id'
           ELSE wr.triggered_by::text END AS triggered_by
      INTO v_run
    FROM public.workflow_runs wr
    WHERE jsonb_typeof(wr.parameters->'_graph_execution') = 'object'
      AND (
        wr.parameters->'_workflow_batch_continuation'->'version' IS DISTINCT FROM '1'::jsonb
        OR (
          wr.parameters->'_workflow_batch_continuation'->>'phase'='dispatch_started'
          AND wr.parameters->'_graph_execution'->>'pause_reason'='executor_in_flight'
          AND wr.parameters->'_workflow_batch_continuation'->>'environment_id'=wr.environment_id::text
          AND nullif(wr.parameters->'_workflow_batch_continuation'->>'actor_id','') IS NOT NULL
          AND EXISTS (SELECT 1 FROM public.environments e WHERE e.id=wr.environment_id
             AND e.org_id=wr.org_id AND e.name=wr.environment AND e.is_active IS TRUE)
        )
      )
      AND (
        -- First takeover: abandoned in-flight action, no recent step activity.
        (wr.status = 'running' AND EXISTS (
          SELECT 1 FROM public.workflow_steps s
          WHERE s.run_id = wr.id AND s.status = 'running'
            AND s.started_at IS NOT NULL
            AND s.started_at <= now() - make_interval(secs => p_stale_seconds)))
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

    -- Persist the batch ownership epoch with the existing lease claim.
    -- Lease expiry/release must never restore the original owner's authority.
    UPDATE public.workflow_runs wr SET status='paused',
      parameters=CASE
        WHEN wr.parameters->'_workflow_batch_continuation'->'version'='1'::jsonb THEN
          jsonb_set(wr.parameters,'{_workflow_batch_continuation,recovery_generation}',
            to_jsonb(coalesce((wr.parameters->'_workflow_batch_continuation'->>'recovery_generation')::bigint,0)+1))
        ELSE wr.parameters END
    WHERE wr.id=v_run.id AND wr.org_id=v_run.org_id
      AND wr.status IN ('running','paused');
    IF NOT FOUND THEN
        DELETE FROM public.workflow_recovery_leases l WHERE l.run_id=v_run.id AND l.token=v_token;
        RETURN;
    END IF;
    RETURN QUERY SELECT v_run.id::uuid, v_run.org_id::uuid, v_token,
                        coalesce(v_run.environment::text,'default'), v_run.triggered_by::text;
END; $$;
