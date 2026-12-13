-- Nexus N5 (owner-approved for review 2026-12-13): tenant-fair outbox claim. Same signature, lease,
-- retry and dead-letter steps as 20261013020000; the claim takes each tenant's oldest due events and
-- interleaves them round-robin, keeping order within a tenant and SKIP LOCKED leasing.
-- Tradeoff: one call row-locks up to p_limit due rows per tenant while ranking (released at the end of
-- the call). Measured locally (preregistered, docs/delivery/nexus-n5-claim-benchmark-20261213.md, without
-- the index below): starvation removed; steady state 0.87x throughput, 1.17x P99; 0 missing/duplicates.
-- Recommended index, created separately and CONCURRENTLY (cannot run inside a migration transaction):
--   CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_domain_event_outbox_org_due
--     ON public.domain_event_outbox (org_id, available_at, id) WHERE status = 'pending';
-- Rollback: re-run claim_domain_events from 20261013020000_domain_event_claim_handled_types.sql.
-- Proof: backend/tests/db/test_nexus_n5_fair_claim_proposal_pg.py (throwaway PostgreSQL).
-- Status: owner-approved for production 2026-12-13 (#638 7675606483). NOT APPLIED to any managed
-- database. A human applies it through the repo's migration governance runbook; no agent applies it.
-- After applying: the relay still claims and completes, and no row stays 'processing' past one lease.

CREATE OR REPLACE FUNCTION public.claim_domain_events(
  p_worker text,
  p_limit integer DEFAULT 50,
  p_lease_seconds integer DEFAULT 120,
  p_event_types text[] DEFAULT NULL
)
RETURNS SETOF public.domain_event_outbox
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
  IF p_worker IS NULL OR length(p_worker) = 0 THEN
    RAISE EXCEPTION 'p_worker is required';
  END IF;

  UPDATE public.domain_event_outbox o
     SET status = 'dead',
         lease_owner = NULL,
         lease_expires_at = NULL,
         last_error = coalesce(o.last_error, '') || ' [lease expired after final attempt]'
   WHERE o.id IN (
     SELECT id FROM public.domain_event_outbox
      WHERE status = 'processing'
        AND lease_expires_at < now()
        AND attempts >= max_attempts
      ORDER BY id
      LIMIT 500
      FOR UPDATE SKIP LOCKED
   );

  -- Expired leases with attempts left go back to the queue (index: lease scan).
  UPDATE public.domain_event_outbox o
     SET status = 'pending',
         lease_owner = NULL,
         lease_expires_at = NULL,
         available_at = now()
   WHERE o.id IN (
     SELECT id FROM public.domain_event_outbox
      WHERE status = 'processing'
        AND lease_expires_at < now()
        AND attempts < max_attempts
      ORDER BY id
      LIMIT 500
      FOR UPDATE SKIP LOCKED
   );

  IF p_event_types IS NOT NULL AND cardinality(p_event_types) = 0 THEN
    RETURN;
  END IF;

  -- Claim due pending events of the handled types (index: idx_domain_event_outbox_due).
  RETURN QUERY
  WITH orgs AS (
    SELECT DISTINCT org_id FROM public.domain_event_outbox
     WHERE status = 'pending'
       AND available_at <= now()
       AND (p_event_types IS NULL OR event_type = ANY (p_event_types))
  ), candidates AS (
    -- Each tenant's oldest due events, at most one batch per tenant.
    SELECT c.id, c.available_at,
           row_number() OVER (PARTITION BY orgs.org_id ORDER BY c.available_at, c.id) AS turn
      FROM orgs
      CROSS JOIN LATERAL (
        SELECT id, available_at FROM public.domain_event_outbox
         WHERE org_id = orgs.org_id
           AND status = 'pending'
           AND available_at <= now()
           AND (p_event_types IS NULL OR event_type = ANY (p_event_types))
         ORDER BY available_at, id
         LIMIT greatest(1, least(coalesce(p_limit, 50), 500))
         -- Lock while scanning, as the current claim does, so concurrent claimers skip each other's rows.
         -- Rows locked here but not claimed are released when this call's transaction ends.
         FOR UPDATE SKIP LOCKED
      ) c
  ), due AS (
    -- Round-robin across tenants: every tenant's 1st event, then every 2nd, and so on.
    SELECT id FROM candidates
     ORDER BY turn, available_at, id
     LIMIT greatest(1, least(coalesce(p_limit, 50), 500))
  )
  UPDATE public.domain_event_outbox o
     SET status = 'processing',
         lease_owner = p_worker,
         lease_expires_at = now() + make_interval(secs => greatest(10, least(coalesce(p_lease_seconds, 120), 3600))),
         attempts = o.attempts + 1
    FROM due
   WHERE o.id = due.id
  RETURNING o.*;
END;
$$;
