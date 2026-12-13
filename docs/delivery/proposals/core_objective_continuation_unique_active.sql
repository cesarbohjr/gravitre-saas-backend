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
-- Objectives created without consent are unaffected, so existing data, which may
-- already hold duplicate manual objectives, cannot block the index build, and
-- manual creation behaves as today. A consenting create that races a manual
-- (non-consenting) create is covered only by the pre-save check.
CREATE UNIQUE INDEX IF NOT EXISTS goals_one_active_continuation_uidx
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
-- DROP INDEX IF EXISTS public.goals_one_active_continuation_uidx;
