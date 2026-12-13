# GOV-Q1 F1c: client writes to workflow_runs (2026-12-13)

**Result: no new migration is needed. The finding was wrong for the repository's migrations.**

The GOV-Q1 review (#638, 7667858303) said `workflow_runs` had org-scoped FOR ALL RLS and that no migration revoked client INSERT/UPDATE. That review missed `20261013010000_governance_tables_member_write_lockdown.sql`, which:
- drops every non-SELECT policy on `workflow_runs` and keeps each FOR ALL policy's read scope as a SELECT-only `_read` policy;
- runs `REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.workflow_runs FROM anon, authenticated`, then `GRANT SELECT ... TO authenticated` and `REVOKE ALL ... FROM anon`.

## Checks (repository only)
- None of the 79 later migrations re-grants writes on `workflow_runs`, adds a write policy to it, or widens default privileges. `20261013060000` only revokes TRUNCATE by default.
- Five migrations define functions that write `workflow_runs`:
  - Four are SECURITY INVOKER, so the revoked table grants still apply, and each of those four also revokes EXECUTE from authenticated.
  - The only SECURITY DEFINER writer, `claim_objective_run` (`20261211090000`), is executable by service_role only.
- So, according to the migrations, a signed-in member cannot change `parameters`, `status` or `definition_snapshot` through PostgREST. The F1a/F1b/F3 resume issues are in backend code and still need Core's fixes.

## Remaining check (needs a human, read-only)
Confirm that production actually has `20261013010000` applied. The preflight is in that migration's header:
- `pg_policies` for `workflow_runs`: SELECT only;
- `information_schema.role_table_grants` for anon/authenticated on `workflow_runs`: SELECT only.

Nothing was applied, and no production database was queried.
