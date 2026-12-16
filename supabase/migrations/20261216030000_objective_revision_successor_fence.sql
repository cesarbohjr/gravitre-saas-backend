-- A plan re-evaluation and a member input confirmation must not both become
-- successors of the same revision. Confirmation copies prior impact metadata,
-- so its bindingParentId takes precedence over an inherited predecessorId.
-- No historical rows are modified: if forks already exist, migration fails
-- rather than selecting a winner or destroying an approved input record.
CREATE UNIQUE INDEX IF NOT EXISTS goal_plans_one_revision_successor
ON public.goal_plans (
    org_id, goal_id,
    (COALESCE(estimated_impact->>'bindingParentId', estimated_impact->>'predecessorId'))
)
WHERE COALESCE(estimated_impact->>'bindingParentId', estimated_impact->>'predecessorId') IS NOT NULL;
