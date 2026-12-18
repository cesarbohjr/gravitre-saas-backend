"""Nexus N4 gaps 1-3 fixture: the dispatch commit's authority inputs in the disposable clusters.

``commit_run_write_dispatch`` (20261218090000) re-checks run status, the trigger's membership,
approvals from current approve-capable members and the stored approval count against current
policy. ``AUTHORITY_SQL`` gives each run the clusters insert a current trigger member and one
approval from a current admin, so tests about other fences still dispatch; tests about these
fences change exactly those rows.
"""
from __future__ import annotations

from tests.db.pg_harness import MIGRATIONS

ACTOR = "aaaaaaaa-0000-4000-8000-00000000000a"
APPROVER = "aaaaaaaa-0000-4000-8000-00000000000b"
# Nexus N4 gaps 1-3: the dispatch commit re-checks run status, membership, approvals and policy.
# Every harness that applies DISPATCH gets the fence as it ships, on top of 20261128150000, with
# a current trigger member and one approval from a current admin for each run it inserts.
AUTHORITY_SQL = f"""
ALTER TABLE public.workflow_runs ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'running';
ALTER TABLE public.workflow_runs ADD COLUMN IF NOT EXISTS triggered_by uuid;
ALTER TABLE public.workflow_runs ALTER COLUMN triggered_by SET DEFAULT '{ACTOR}';
UPDATE public.workflow_runs SET triggered_by='{ACTOR}' WHERE triggered_by IS NULL;
CREATE TABLE IF NOT EXISTS public.organizations(id uuid PRIMARY KEY);
ALTER TABLE public.organizations ADD COLUMN IF NOT EXISTS settings jsonb;
UPDATE public.organizations SET settings='{{}}'::jsonb WHERE settings IS NULL;
CREATE TABLE IF NOT EXISTS public.organization_members(org_id uuid, user_id uuid, role text);
CREATE TABLE IF NOT EXISTS public.run_approvals(run_id uuid, org_id uuid, approver_id uuid, status text);
CREATE OR REPLACE FUNCTION public._n4_fixture_authority() RETURNS trigger LANGUAGE plpgsql AS $f$
BEGIN
  INSERT INTO public.organizations(id, settings) SELECT NEW.org_id, '{{}}'::jsonb
    WHERE NOT EXISTS (SELECT 1 FROM public.organizations WHERE id=NEW.org_id);
  INSERT INTO public.organization_members(org_id, user_id, role)
    SELECT NEW.org_id, u, r FROM (VALUES ('{ACTOR}'::uuid, 'member'), ('{APPROVER}'::uuid, 'admin')) v(u, r)
    WHERE NOT EXISTS (SELECT 1 FROM public.organization_members m WHERE m.org_id=NEW.org_id AND m.user_id=v.u);
  INSERT INTO public.run_approvals(run_id, org_id, approver_id, status)
    VALUES (NEW.id, NEW.org_id, '{APPROVER}', 'approved');
  RETURN NEW;
END $f$;
CREATE TRIGGER _n4_fixture_authority AFTER INSERT ON public.workflow_runs
  FOR EACH ROW EXECUTE FUNCTION public._n4_fixture_authority();
INSERT INTO public.organizations(id, settings) SELECT DISTINCT org_id, '{{}}'::jsonb FROM public.workflow_runs r
  WHERE NOT EXISTS (SELECT 1 FROM public.organizations o WHERE o.id=r.org_id);
INSERT INTO public.organization_members(org_id, user_id, role)
  SELECT DISTINCT r.org_id, v.u, v.r FROM public.workflow_runs r,
    (VALUES ('{ACTOR}'::uuid, 'member'), ('{APPROVER}'::uuid, 'admin')) v(u, r);
INSERT INTO public.run_approvals(run_id, org_id, approver_id, status)
  SELECT id, org_id, '{APPROVER}', 'approved' FROM public.workflow_runs;
"""
FENCE = MIGRATIONS / "20261218090000_run_write_dispatch_authority_fence.sql"


# What the application resolves before the commit: one approval, roles holding approve_writes
# under the default matrix, and the fixture org's (empty) settings.
FIXTURE_AUTHORITY = {"required_approvals": 1, "capable_roles": ["admin", "member", "owner"], "role_settings": {}}
