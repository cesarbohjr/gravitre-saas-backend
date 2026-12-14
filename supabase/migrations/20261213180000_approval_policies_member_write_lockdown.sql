-- approval_policies: org members read through PostgREST, only the backend writes.
--
-- REVIEW-ONLY. Not applied anywhere. Applying it in any managed environment needs the owner's
-- approval through the migration governance runbook.
--
-- Why (Nexus F6, #638 7682413993). approval_policies decides how many approvals a run needs and
-- which roles may give them (resolve_policy -> workflow_runs.required_approvals / approver_roles).
-- It still has the member FOR ALL policy "approval_policies_org" (20250204000006) and Supabase's
-- default INSERT/UPDATE/DELETE grant to `authenticated`, so any member holding the public anon key
-- and their own session token could, for every future run of their org:
--   set required_approvals = 0                 (runs start without approval), or
--   set approver_roles = ['member']            (widen who may approve), or
--   delete the row                             (fall back to the safe default).
-- 20261013010000 locked down the other governance tables the same way but left this one out.
--
-- The web, desktop and extension apps never write approval_policies (checked: apps/); the FastAPI
-- backend writes it with the service role, which bypasses RLS and is unaffected. Members keep read
-- access exactly as before: the dropped FOR ALL policy's USING expression becomes a SELECT policy.
--
-- Production preflight (read-only):
--   select policyname, cmd, roles, qual, with_check from pg_policies
--   where schemaname = 'public' and tablename = 'approval_policies' order by 1;
--   select grantee, privilege_type from information_schema.role_table_grants
--   where table_schema = 'public' and table_name = 'approval_policies'
--     and grantee in ('anon','authenticated') order by 1, 2;
--   -- the migration aborts, changing nothing, if a non-SELECT policy is RESTRICTIVE or not for PUBLIC
--   -- rows a member could have changed: compare against the expected policies before applying
--   select org_id, workflow_id, required_approvals, approver_roles, run_types, updated_at
--   from public.approval_policies order by updated_at desc nulls last limit 50;
--
-- Rollback (restores member writes; only if a client turns out to depend on them):
--   DROP POLICY IF EXISTS approval_policies_org_read ON public.approval_policies;
--   CREATE POLICY "approval_policies_org" ON public.approval_policies FOR ALL
--     USING (org_id = (SELECT org_id FROM public.organization_members WHERE user_id = auth.uid() LIMIT 1));
--   GRANT INSERT, UPDATE, DELETE ON public.approval_policies TO authenticated;

DO $$
DECLARE
  p record;
  select_name text;
BEGIN
  IF to_regclass('public.approval_policies') IS NULL THEN
    RETURN;
  END IF;
  ALTER TABLE public.approval_policies ENABLE ROW LEVEL SECURITY;

  FOR p IN
    SELECT policyname, cmd, qual, permissive, roles
    FROM pg_policies
    WHERE schemaname = 'public' AND tablename = 'approval_policies' AND cmd <> 'SELECT'
  LOOP
    -- Only a permissive policy for PUBLIC is turned into a read policy. Anything else is
    -- unexpected here; recreating it as PERMISSIVE for PUBLIC could widen reads, so stop and
    -- let a human review it (Nexus 7683183061, L3). Nothing is changed: the block aborts.
    IF p.permissive <> 'PERMISSIVE' OR p.roles <> ARRAY['public']::name[] THEN
      RAISE EXCEPTION 'approval_policies lockdown: policy % is % for roles %; review it by hand before applying',
        p.policyname, p.permissive, p.roles;
    END IF;
    EXECUTE format('DROP POLICY %I ON public.approval_policies', p.policyname);
    -- A FOR ALL policy also granted reads; keep exactly that read scope.
    IF p.cmd = 'ALL' AND p.qual IS NOT NULL THEN
      select_name := left(p.policyname, 50) || '_read';
      IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public' AND tablename = 'approval_policies' AND policyname = select_name
      ) THEN
        EXECUTE format('CREATE POLICY %I ON public.approval_policies FOR SELECT USING (%s)', select_name, p.qual);
      END IF;
    END IF;
  END LOOP;

  REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.approval_policies FROM anon, authenticated;
  GRANT SELECT ON public.approval_policies TO authenticated;
  REVOKE ALL ON public.approval_policies FROM anon;
END;
$$;
