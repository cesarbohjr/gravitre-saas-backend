-- GOV-Q1 #5: PROPOSAL. Do not apply to any managed database without explicit human approval.
--
-- agent_execution_interrupts has an org-scoped FOR ALL policy
-- (agent_execution_interrupts_org_scope, 20260805210000) and Supabase's default
-- grants, so an org member's own session can insert a pending pause or cancel row
-- through the REST API. The worker's enforce_interrupt honours pending rows, so
-- that bypasses request_interrupt and its admin check for pausing a workflow run.
-- (The backend also now ignores a workflow pause row unless request_interrupt
-- already moved the run to paused; this closes the table itself.)
--
-- Only the backend (service_role) writes this table: apps/web, apps/desktop and
-- apps/extension reach it only through the /api/agent-interrupts backend routes.
-- Members keep read access with the dropped policy's own USING expression, as in
-- 20261013010000_governance_tables_member_write_lockdown.sql.
--
-- Production preflight (read-only):
--   select policyname, cmd, qual, with_check from pg_policies
--   where schemaname = 'public' and tablename = 'agent_execution_interrupts';
--   select grantee, privilege_type from information_schema.role_table_grants
--   where table_schema = 'public' and table_name = 'agent_execution_interrupts'
--     and grantee in ('anon','authenticated') order by 1, 2;
--
-- Owner-approved for production (2026-12-13); a human applies it through the migration
-- governance runbook, together with the Core GOV-Q1 fix (A and B). No agent applies it.
--
-- Post-apply verification:
--   the grants query above shows only SELECT for authenticated and nothing for anon;
--   pg_policies shows agent_execution_interrupts_org_scope_read (FOR SELECT) only;
--   then an admin pause and resume of one workflow run through /api/agent-interrupts
--   succeeds (service_role writes still work), and an org member's REST insert is refused.
--
-- Rollback (restores member writes on this table only):
--   DROP POLICY IF EXISTS agent_execution_interrupts_org_scope_read ON public.agent_execution_interrupts;
--   CREATE POLICY "agent_execution_interrupts_org_scope" ON public.agent_execution_interrupts FOR ALL
--     USING (org_id IN (SELECT org_id FROM public.organization_members WHERE user_id = auth.uid()))
--     WITH CHECK (org_id IN (SELECT org_id FROM public.organization_members WHERE user_id = auth.uid()));
--   GRANT INSERT, UPDATE, DELETE ON public.agent_execution_interrupts TO authenticated;
DO $$
DECLARE
  p record;
  select_name text;
BEGIN
  IF to_regclass('public.agent_execution_interrupts') IS NULL THEN
    RETURN;
  END IF;
  ALTER TABLE public.agent_execution_interrupts ENABLE ROW LEVEL SECURITY;
  FOR p IN
    SELECT policyname, cmd, qual
    FROM pg_policies
    WHERE schemaname = 'public' AND tablename = 'agent_execution_interrupts' AND cmd <> 'SELECT'
  LOOP
    EXECUTE format('DROP POLICY %I ON public.agent_execution_interrupts', p.policyname);
    -- A FOR ALL policy also granted reads; keep exactly that read scope.
    IF p.cmd = 'ALL' AND p.qual IS NOT NULL THEN
      select_name := left(p.policyname, 50) || '_read';
      IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public' AND tablename = 'agent_execution_interrupts' AND policyname = select_name
      ) THEN
        EXECUTE format(
          'CREATE POLICY %I ON public.agent_execution_interrupts FOR SELECT USING (%s)',
          select_name, p.qual
        );
      END IF;
    END IF;
  END LOOP;
  REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.agent_execution_interrupts FROM anon, authenticated;
  GRANT SELECT ON public.agent_execution_interrupts TO authenticated;
  REVOKE ALL ON public.agent_execution_interrupts FROM anon;
END;
$$;
