"""Review-only 20261213180000: approval_policies loses member writes; reads stay (real PostgreSQL).

Nexus F6 (#638 7682413993). Builds the pre-migration shape copied from 20250204000006 (the member
FOR ALL policy) with Supabase's default grants, then acts as an `authenticated` member through
SET ROLE with a JWT subject, the way PostgREST does. Synthetic, disposable cluster only; the
migration is applied nowhere else.
"""
from __future__ import annotations

import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

MIGRATION = MIGRATIONS / "20261213180000_approval_policies_member_write_lockdown.sql"
ORG_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ORG_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
MEMBER = "11111111-1111-4111-8111-111111111111"
ADMIN = "22222222-2222-4222-8222-222222222222"

pytestmark = requires_pg

BOOTSTRAP_SQL = f"""
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE SCHEMA auth;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
GRANT USAGE ON SCHEMA public, auth TO anon, authenticated, service_role;
CREATE TABLE public.organization_members (org_id uuid NOT NULL, user_id uuid NOT NULL, role text NOT NULL);
CREATE TABLE public.approval_policies (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, workflow_id uuid,
  required_approvals int NOT NULL DEFAULT 1, approver_roles text[] NOT NULL DEFAULT '{{admin}}',
  run_types text[] NOT NULL DEFAULT '{{execute}}');
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO anon, authenticated;
GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
ALTER TABLE public.organization_members ENABLE ROW LEVEL SECURITY;
CREATE POLICY members_self ON public.organization_members FOR SELECT USING (user_id = auth.uid());
-- As in 20250204000006.
ALTER TABLE public.approval_policies ENABLE ROW LEVEL SECURITY;
CREATE POLICY "approval_policies_org" ON public.approval_policies FOR ALL
  USING (org_id = (SELECT org_id FROM public.organization_members WHERE user_id = auth.uid() LIMIT 1));
INSERT INTO public.organization_members VALUES ('{ORG_A}', '{MEMBER}', 'member'), ('{ORG_A}', '{ADMIN}', 'admin');
INSERT INTO public.approval_policies (org_id) VALUES ('{ORG_A}'), ('{ORG_B}');
"""

WRITES = [
    "UPDATE public.approval_policies SET required_approvals = 0",
    "UPDATE public.approval_policies SET approver_roles = '{member}'",
    "DELETE FROM public.approval_policies",
    f"INSERT INTO public.approval_policies (org_id, required_approvals) VALUES ('{ORG_A}', 0)",
]


def _as(user: str, sql: str) -> str:
    return ("BEGIN; SET LOCAL ROLE authenticated; "
            f"SELECT set_config('request.jwt.claim.sub', '{user}', true); {sql}; COMMIT;")


def _denied(result) -> bool:
    return result.returncode != 0 and (
        "permission denied" in result.stderr or "row-level security" in result.stderr)


def _rows(pg) -> str:
    return pg.value("SELECT string_agg(required_approvals || ':' || array_to_string(approver_roles, ','), ' ' "
                    "ORDER BY org_id) FROM public.approval_policies")


@pytest.mark.parametrize("sql", WRITES)
def test_before_the_migration_a_member_can_rewrite_the_policy(sql):
    # The gap itself, so this file fails if the bootstrap stops modelling it.
    with pg_cluster(BOOTSTRAP_SQL) as pg:
        before = _rows(pg)
        assert pg.psql(_as(MEMBER, sql), check=False).returncode == 0
        assert _rows(pg) != before


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BOOTSTRAP_SQL, MIGRATION.read_text()) as server:
        yield server


@pytest.mark.parametrize("user", [MEMBER, ADMIN])  # policy changes go through the backend, for admins too
@pytest.mark.parametrize("sql", WRITES)
def test_after_the_migration_no_member_writes_the_policy(pg, user, sql):
    before = _rows(pg)
    assert _denied(pg.psql(_as(user, sql), check=False))
    assert _rows(pg) == before == "1:admin 1:admin"


def test_members_still_read_their_own_org_policy_only(pg):
    r = pg.psql(_as(MEMBER, "SELECT count(*) FROM public.approval_policies"), check=False)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == "1"


def test_anon_has_no_access_and_the_service_role_still_writes(pg):
    r = pg.psql("BEGIN; SET LOCAL ROLE anon; SELECT count(*) FROM public.approval_policies; COMMIT;", check=False)
    assert _denied(r)
    r = pg.psql("BEGIN; SET LOCAL ROLE service_role; UPDATE public.approval_policies SET required_approvals = 2 "
                f"WHERE org_id = '{ORG_B}'; ROLLBACK;", check=False)
    assert r.returncode == 0, r.stderr


def test_the_migration_is_idempotent(pg):
    pg.psql(MIGRATION.read_text())
    assert pg.value("SELECT string_agg(policyname || '/' || cmd, ' ' ORDER BY policyname) FROM pg_policies "
                    "WHERE tablename = 'approval_policies'") == "approval_policies_org_read/SELECT"


# Nexus 7683183061, L3: an unexpected restrictive or role-scoped policy aborts the migration unchanged.
UNEXPECTED = {
    "restrictive": ('CREATE POLICY odd ON public.approval_policies AS RESTRICTIVE FOR UPDATE '
                    'USING (true)'),
    "role_scoped": ('CREATE POLICY odd ON public.approval_policies FOR ALL TO authenticated '
                    'USING (true)'),
}


POLICIES = ("SELECT string_agg(policyname || '/' || cmd || '/' || permissive, ' ' ORDER BY policyname) "
            "FROM pg_policies WHERE tablename = 'approval_policies'")


@pytest.mark.parametrize("kind", sorted(UNEXPECTED))
def test_an_unexpected_write_policy_aborts_the_migration(pg, kind):
    before = pg.value(POLICIES)
    r = pg.psql(f"BEGIN; {UNEXPECTED[kind]}; {MIGRATION.read_text()}\nCOMMIT;", check=False)
    assert r.returncode != 0 and "review it by hand" in r.stderr, r.stderr
    assert pg.value(POLICIES) == before == "approval_policies_org_read/SELECT/PERMISSIVE"
