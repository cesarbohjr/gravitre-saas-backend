-- An accepted first Play owns this objective start key across replan.
-- Keep the existing Play primary-key fence for one attempt per revision.
-- Canonical claims store only digests and identifiers, not the client key.
CREATE UNIQUE INDEX IF NOT EXISTS play_runs_objective_start_key_uidx
ON public.play_runs (
  org_id, created_by,
  (metadata->>'objective_id'),
  (metadata->'objective_execution'->>'environment_id'),
  (metadata->'objective_execution'->>'key_digest')
)
WHERE metadata->'objective_execution'->'version' = '1'::jsonb
  AND metadata->'objective_execution'->'index' = '0'::jsonb;
