-- claim_rag_ingest_job failed whenever a job was waiting: "column reference id is ambiguous". Its result columns
-- share names with the table's columns. Same rules as before, with every column qualified, as in
-- claim_rag_ingest_job_for_orgs. Grants, tables and rows are unchanged. Safe to run again.
--
-- Rollback: re-run the function from 20250220000007_phase7_worker_strategy.sql (it returns to failing).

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
  SELECT j.id
    INTO v_job_id
  FROM public.rag_ingest_jobs j
  WHERE j.status = 'queued'
     OR (
       j.status = 'running'
       AND COALESCE(j.heartbeat_at, j.updated_at, j.started_at, j.created_at)
           < now() - make_interval(secs => p_visibility_timeout_seconds)
     )
  ORDER BY j.created_at ASC
  LIMIT 1
  FOR UPDATE SKIP LOCKED;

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
