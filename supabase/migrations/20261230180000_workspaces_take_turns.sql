-- Workspaces take turns for agent jobs and document ingestion, as they already do for workflow runs. Both were taken
-- oldest first across all workspaces, so one workspace's backlog held up everyone else's.
--
-- Only the order changes. What may be claimed, by whom, the lease, the takeover of a stalled job and what the claim
-- writes are as before. Grants and rows are unchanged. The backend needs no change and works before and after this.
-- Safe to run again.
--
-- Rollback: re-run the functions from 20260607120000, 20261229090000 and 20261012024300. The two indexes can stay.

CREATE INDEX IF NOT EXISTS idx_agent_jobs_org_worked_on
  ON public.agent_jobs (org_id, updated_at DESC) WHERE started_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_rag_ingest_jobs_org_worked_on
  ON public.rag_ingest_jobs (org_id, updated_at DESC) WHERE started_at IS NOT NULL;

CREATE OR REPLACE FUNCTION public.claim_agent_job()
RETURNS SETOF public.agent_jobs
LANGUAGE plpgsql
AS $$
DECLARE
  v_job_id uuid;
BEGIN
  -- The workspace worked on longest ago goes first; within it, the oldest job.
  SELECT j.id
    INTO v_job_id
  FROM public.agent_jobs j
  JOIN (
    SELECT w.org_id,
           (SELECT max(d.updated_at) FROM public.agent_jobs d
             WHERE d.org_id = w.org_id AND d.started_at IS NOT NULL) AS last_worked_on
      FROM (SELECT DISTINCT j.org_id FROM public.agent_jobs j WHERE j.status = 'queued') w
  ) t ON t.org_id = j.org_id
  WHERE j.status = 'queued'
  ORDER BY t.last_worked_on ASC NULLS FIRST, j.created_at ASC, j.id
  LIMIT 1
  FOR UPDATE OF j SKIP LOCKED;

  IF v_job_id IS NULL THEN
    RETURN;
  END IF;

  RETURN QUERY
  UPDATE public.agent_jobs
     SET status = 'running',
         started_at = COALESCE(started_at, now()),
         attempts = COALESCE(attempts, 0) + 1,
         updated_at = now()
   WHERE id = v_job_id
  RETURNING *;
END;
$$;

CREATE OR REPLACE FUNCTION public.claim_rag_ingest_job(
  p_worker_id text,
  p_visibility_timeout_seconds int DEFAULT 300
)
RETURNS TABLE (
  id uuid,
  org_id uuid,
  source_id uuid,
  external_id text,
  created_by uuid,
  environment text,
  worker_id text,
  request_payload jsonb
)
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_job_id uuid;
BEGIN
  -- The workspace worked on longest ago goes first; within it, the oldest job.
  SELECT j.id
    INTO v_job_id
  FROM public.rag_ingest_jobs j
  JOIN (
    SELECT w.org_id,
           (SELECT max(d.updated_at) FROM public.rag_ingest_jobs d
             WHERE d.org_id = w.org_id AND d.started_at IS NOT NULL) AS last_worked_on
      FROM (SELECT DISTINCT j.org_id FROM public.rag_ingest_jobs j WHERE (
    j.status = 'queued'
    OR (
      j.status = 'running'
      AND COALESCE(j.heartbeat_at, j.updated_at, j.started_at, j.created_at)
          < now() - make_interval(secs => p_visibility_timeout_seconds)
    )
  )) w
  ) t ON t.org_id = j.org_id
  WHERE (
    j.status = 'queued'
    OR (
      j.status = 'running'
      AND COALESCE(j.heartbeat_at, j.updated_at, j.started_at, j.created_at)
          < now() - make_interval(secs => p_visibility_timeout_seconds)
    )
  )
  ORDER BY t.last_worked_on ASC NULLS FIRST, j.created_at ASC, j.id
  LIMIT 1
  FOR UPDATE OF j SKIP LOCKED;

  IF v_job_id IS NULL THEN
    RETURN;
  END IF;

  RETURN QUERY
  UPDATE public.rag_ingest_jobs AS u
     SET status = 'running',
         started_at = COALESCE(u.started_at, now()),
         updated_at = now(),
         worker_id = p_worker_id,
         heartbeat_at = now()
   WHERE u.id = v_job_id
  RETURNING u.id, u.org_id, u.source_id, u.external_id, u.created_by, u.environment, u.worker_id,
            u.request_payload;
END;
$$;

CREATE OR REPLACE FUNCTION public.claim_rag_ingest_job_for_orgs(
  p_worker_id text,
  p_visibility_timeout_seconds int DEFAULT 300,
  p_org_ids uuid[] DEFAULT '{}'
)
RETURNS TABLE (
  id uuid,
  org_id uuid,
  source_id uuid,
  external_id text,
  created_by uuid,
  environment text,
  worker_id text,
  request_payload jsonb
)
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_job_id uuid;
  v_stale_before timestamptz;
BEGIN
  IF p_org_ids IS NULL OR cardinality(p_org_ids) = 0 THEN
    RETURN;  -- an empty allowlist claims nothing, never everything
  END IF;
  v_stale_before := now() - make_interval(secs => p_visibility_timeout_seconds);

  -- The workspace worked on longest ago goes first; within it, the oldest job.
  SELECT j.id
    INTO v_job_id
  FROM public.rag_ingest_jobs j
  JOIN (
    SELECT w.org_id,
           (SELECT max(d.updated_at) FROM public.rag_ingest_jobs d
             WHERE d.org_id = w.org_id AND d.started_at IS NOT NULL) AS last_worked_on
      FROM (SELECT DISTINCT j.org_id FROM public.rag_ingest_jobs j WHERE j.org_id = ANY (p_org_ids)
    AND (
      j.status = 'queued'
      OR (
        j.status = 'running'
        AND COALESCE(j.heartbeat_at, j.updated_at, j.started_at, j.created_at) < v_stale_before
      )
    )) w
  ) t ON t.org_id = j.org_id
  WHERE j.org_id = ANY (p_org_ids)
    AND (
      j.status = 'queued'
      OR (
        j.status = 'running'
        AND COALESCE(j.heartbeat_at, j.updated_at, j.started_at, j.created_at) < v_stale_before
      )
    )
  ORDER BY t.last_worked_on ASC NULLS FIRST, j.created_at ASC, j.id
  LIMIT 1
  FOR UPDATE OF j SKIP LOCKED;

  IF v_job_id IS NULL THEN
    RETURN;
  END IF;

  RETURN QUERY
  UPDATE public.rag_ingest_jobs AS u
     SET status = 'running',
         started_at = COALESCE(u.started_at, now()),
         updated_at = now(),
         worker_id = p_worker_id,
         heartbeat_at = now()
   WHERE u.id = v_job_id
  RETURNING u.id, u.org_id, u.source_id, u.external_id, u.created_by, u.environment, u.worker_id,
            u.request_payload;
END;
$$;
