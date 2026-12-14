-- PROPOSAL ONLY: not a migration and not applied anywhere. Applying it needs
-- explicit human approval through the migration governance runbook.
--
-- At most one active objective with unattended-continuation consent per
-- organization, workspace, metric and period. Core's create route checks for a
-- conflict before saving; this index makes that check atomic between two
-- concurrent consenting creates. The losing insert fails with 23505 on this
-- index name, and Core saves that objective without consent instead.
--
-- Scope: only objectives that carry consent (success_metrics ? 'continuation').
-- Objectives created without consent are unaffected, and manual creation
-- behaves as today. A consenting create that races a manual (non-consenting)
-- create is covered only by the pre-save check.
--
-- How to apply (two steps, outside a transaction block):
--
-- Step 1. Pre-check. It must return no rows. Any rows are existing duplicates
-- that would make step 2 fail; resolve them first (an owner decision: which
-- objective keeps its consent).
SELECT org_id,
       success_metrics->'contract'->>'environmentId' AS environment_id,
       success_metrics->'contract'->>'metricKey' AS metric_key,
       success_metrics->'contract'->'target'->>'period' AS period,
       count(*) AS active_with_consent
FROM public.goals
WHERE category = 'objective' AND status = 'active' AND success_metrics ? 'continuation'
GROUP BY 1, 2, 3, 4
HAVING count(*) > 1;

-- Step 2. Build without blocking writes on goals. CONCURRENTLY cannot run inside
-- a transaction block. If it fails, it leaves an INVALID index: drop it (see
-- rollback) and retry after resolving the cause.
CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS goals_one_active_continuation_uidx
ON public.goals (
  org_id,
  (success_metrics->'contract'->>'environmentId'),
  (success_metrics->'contract'->>'metricKey'),
  (success_metrics->'contract'->'target'->>'period')
)
WHERE category = 'objective'
  AND status = 'active'
  AND success_metrics ? 'continuation';

-- Rollback:
-- DROP INDEX CONCURRENTLY IF EXISTS public.goals_one_active_continuation_uidx;
