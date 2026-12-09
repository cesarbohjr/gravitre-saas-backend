-- Operator preflight for the new approval-gated run pin. Run only against an
-- explicitly authorized metadata source. Emits counts, never org/run IDs,
-- credentials, payloads or customer rows; does not remediate any result.
-- Recent activity is a rollout signal, not proof of every eligible tenant.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='8s';

WITH active_scopes AS (
  SELECT org_id, environment
  FROM public.workflow_runs
  WHERE run_type='execute'
    AND (status='pending_approval' OR required_approvals>0)
    AND created_at >= statement_timestamp() - interval '90 days'
  GROUP BY org_id, environment
), status AS (
  SELECT s.org_id, CASE
    WHEN EXISTS (SELECT 1 FROM public.environments e
      WHERE e.org_id=s.org_id AND e.name COLLATE "C"=s.environment COLLATE "C" AND e.is_active IS TRUE)
      THEN 'exact_active'
    WHEN EXISTS (SELECT 1 FROM public.environments e
      WHERE e.org_id=s.org_id AND e.name COLLATE "C"=s.environment COLLATE "C")
      THEN 'exact_inactive'
    WHEN s.environment COLLATE "C"='production' AND EXISTS (SELECT 1 FROM public.environments e
      WHERE e.org_id=s.org_id AND e.name COLLATE "C"='default' AND e.is_active IS TRUE)
      THEN 'active_legacy_default_but_production_missing'
    ELSE 'missing_exact_environment'
    END AS state
  FROM active_scopes s
)
SELECT state, count(*) AS environment_scopes, count(DISTINCT org_id) AS tenants
FROM status
GROUP BY state ORDER BY state;

ROLLBACK;
