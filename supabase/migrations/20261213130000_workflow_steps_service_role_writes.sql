-- GOV-Q1 F1(c): PROPOSAL. Do not apply to any managed database without explicit human approval.
--
-- workflow_runs client writes are already revoked by
-- 20261013010000_governance_tables_member_write_lockdown.sql. workflow_steps is not
-- in that list: its org-scoped FOR ALL policy (workflow_steps_org) and Supabase's
-- default grants let an org member's own session insert or update step rows through
-- the REST API. Step retry rebuilds carried outputs from completed step rows
-- (_node_outputs_from_completed_steps), so a forged step output would be treated
-- as work already done. Only the backend (service_role) writes steps; the web app
-- has no direct writes. Client sessions keep SELECT; nothing else changes.
-- This migration touches workflow_steps only. Its rollback must not grant anything on
-- workflow_runs: 20261013010000 removed those client writes on purpose.
--
-- Owner-approved for production (2026-12-13); a human applies it through the migration
-- governance runbook, together with the Core GOV-Q1 fix (A and B). No agent applies it.
--
-- Production preflight (read-only):
--   select policyname, cmd, qual, with_check from pg_policies
--   where schemaname = 'public' and tablename = 'workflow_steps';
--   select grantee, privilege_type from information_schema.role_table_grants
--   where table_schema = 'public' and table_name = 'workflow_steps'
--     and grantee in ('anon','authenticated','service_role') order by 1, 2;
--
-- Post-apply verification:
--   the grants query above shows only SELECT for anon/authenticated, service_role unchanged;
--   then start and approve one workflow run in the product: its step rows are created and
--   settled (service_role writes still work), and an org member's REST insert is refused.
--
-- Rollback (workflow_steps only; TRUNCATE is deliberately not restored):
--   GRANT INSERT, UPDATE, DELETE ON public.workflow_steps TO authenticated;
DO $$
BEGIN
  IF to_regclass('public.workflow_steps') IS NOT NULL THEN
    EXECUTE 'REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.workflow_steps FROM anon, authenticated';
  END IF;
END $$;
