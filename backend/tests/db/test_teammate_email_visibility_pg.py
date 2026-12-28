"""20261228180000: signed-in members can't read teammates' emails straight from the database (real PostgreSQL).

Acts as an ``authenticated`` member through SET ROLE with a JWT subject, the way PostgREST does, with Supabase's default
grants and the row policies the tables have today. Synthetic, disposable cluster only; the migration is applied nowhere else.
"""
from __future__ import annotations

import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

MIGRATION = MIGRATIONS / "20261228180000_teammate_email_visibility.sql"
WRITE_CONTRACT = MIGRATIONS / "20261013040000_org_users_agents_member_write_contract.sql"
ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
MEMBER = "11111111-1111-4111-8111-111111111111"
ADMIN = "22222222-2222-4222-8222-222222222222"

pytestmark = requires_pg

BOOTSTRAP_SQL = """
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE SCHEMA auth;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
GRANT USAGE ON SCHEMA public, auth TO anon, authenticated, service_role;
CREATE TABLE public.organization_members (org_id uuid NOT NULL, user_id uuid NOT NULL, role text NOT NULL);
CREATE TABLE public.users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, auth_user_id uuid, email text NOT NULL,
  full_name text, avatar_url text, job_title text, department text, role text, status text, is_active boolean,
  external_id text, provisioned_via text, created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
CREATE TABLE public.audit_logs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, action text, actor_id uuid, actor text,
  resource_type text, resource_id uuid, details jsonb, severity text, created_at timestamptz DEFAULT now());
CREATE TABLE public.audit_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, action text, actor_id uuid,
  resource_type text, resource_id uuid, metadata jsonb, created_at timestamptz DEFAULT now());
CREATE TABLE public.connectors (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, name text, status text, last_sync_at timestamptz,
  config jsonb NOT NULL DEFAULT '{}', api_key_encrypted text);
CREATE TABLE public.organizations (id uuid PRIMARY KEY, name text, settings jsonb NOT NULL DEFAULT '{}');
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO anon, authenticated;
GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
ALTER TABLE public.organization_members ENABLE ROW LEVEL SECURITY;
CREATE POLICY members_self ON public.organization_members FOR SELECT USING (user_id = auth.uid());
""" + "".join(f"""
ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
CREATE POLICY {table}_org ON public.{table} FOR {verb}
  USING (org_id IN (SELECT org_id FROM public.organization_members WHERE user_id = auth.uid()));
""" for table, verb in [("users", "ALL"), ("audit_logs", "SELECT"), ("audit_events", "SELECT"), ("connectors", "SELECT")]) + f"""
INSERT INTO public.organization_members VALUES ('{ORG}', '{MEMBER}', 'member'), ('{ORG}', '{ADMIN}', 'admin');
INSERT INTO public.users (org_id, auth_user_id, email, full_name, job_title, external_id) VALUES
  ('{ORG}', '{MEMBER}', 'max@example.test', 'Max Member', 'Agent', 'max@example.test'),
  ('{ORG}', '{ADMIN}', 'ada@example.test', 'Ada Admin', 'Lead', 'ada@example.test');
INSERT INTO public.audit_logs (org_id, action, actor, details, severity)
  VALUES ('{ORG}', 'org.member.invited', 'ada@example.test', '{{"email": "ivy@example.test"}}', 'info');
INSERT INTO public.users (org_id, auth_user_id, email, full_name)
  VALUES ('{ORG}', gen_random_uuid(), 'zoe@example.test', 'zoe@example.test');
INSERT INTO public.connectors (org_id, name, status, config)
  VALUES ('{ORG}', 'PagerDuty', 'active', '{{"pagerduty_requester_email": "ada@example.test"}}');
INSERT INTO public.organizations VALUES
  ('{ORG}', 'Synthetic', '{{"theme": "x", "intelligenceReports": {{"views": [
     {{"id": "v1", "savedByName": "ada@example.test"}}, {{"id": "v2", "savedByName": "Ada Admin"}}]}}}}'),
  (gen_random_uuid(), 'No views', '{{"theme": "y"}}'), (gen_random_uuid(), 'Empty', '{{"intelligenceReports": {{"views": []}}}}');
INSERT INTO public.audit_events (org_id, action, metadata) VALUES ('{ORG}', 'org.member.invited', '{{"email": "ivy@example.test"}}');
"""

READS_EMAIL = [
    "SELECT email FROM public.users",
    "SELECT * FROM public.users",
    "SELECT external_id FROM public.users",
    "SELECT full_name FROM public.users WHERE email = 'ada@example.test'",  # a filter would confirm the address
    "SELECT full_name FROM public.users ORDER BY email",
    "UPDATE public.users SET full_name = full_name RETURNING email",
    "SELECT actor FROM public.audit_logs",
    "SELECT details FROM public.audit_logs",
    "SELECT metadata FROM public.audit_events",
    "SELECT config FROM public.connectors",
    "SELECT * FROM public.connectors",
]


def _as(role: str, user: str, sql: str) -> str:
    return (f"BEGIN; SET LOCAL ROLE {role}; "
            f"SELECT set_config('request.jwt.claim.sub', '{user}', true); {sql}; COMMIT;")


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BOOTSTRAP_SQL, WRITE_CONTRACT.read_text(), MIGRATION.read_text()) as server:
        yield server


def test_before_the_migration_a_member_reads_every_address():
    # The gap itself, so this file fails if the bootstrap stops modelling it.
    with pg_cluster(BOOTSTRAP_SQL, WRITE_CONTRACT.read_text()) as pg:
        for sql in READS_EMAIL:
            assert pg.psql(_as("authenticated", MEMBER, sql), check=False).returncode == 0, sql
        assert "ada@example.test" in pg.psql(_as("authenticated", MEMBER, READS_EMAIL[0])).stdout


@pytest.mark.parametrize("sql", READS_EMAIL)
@pytest.mark.parametrize("role,user", [("authenticated", MEMBER), ("authenticated", ADMIN), ("anon", "")])
def test_after_it_nobody_signed_in_reads_addresses_directly(pg, role, user, sql):
    # Admins too: they get addresses from the backend, which checks that they manage invitations.
    result = pg.psql(_as(role, user, sql), check=False)
    assert result.returncode != 0 and "permission denied" in result.stderr
    assert "@example.test" not in result.stdout


def test_names_titles_and_the_columns_the_web_app_uses_still_work(pg):
    # The exact columns in apps/web/app/api/settings/team/route.ts and connectors/[id]/health/route.ts.
    profile = "id, org_id, auth_user_id, full_name, avatar_url, job_title, department, role, status, created_at, updated_at"
    out = pg.psql(_as("authenticated", MEMBER, f"SELECT {profile} FROM public.users ORDER BY full_name")).stdout
    assert "Ada Admin" in out and "Lead" in out
    pg.psql(_as("authenticated", MEMBER, "SELECT severity, created_at FROM public.audit_logs ORDER BY created_at DESC LIMIT 120"))
    out = pg.psql(_as("authenticated", MEMBER, "UPDATE public.users SET job_title = 'Senior agent' "
                      f"WHERE auth_user_id = '{MEMBER}' RETURNING {profile}")).stdout
    assert "Senior agent" in out
    pg.psql(_as("authenticated", ADMIN, f"DELETE FROM public.users WHERE org_id = '{ORG}' AND full_name = 'Nobody'"))


def test_connections_can_still_be_checked_without_their_settings(pg):
    out = pg.psql(_as("authenticated", MEMBER, "SELECT id, status, last_sync_at FROM public.connectors")).stdout
    assert "active" in out


def test_names_and_saved_views_that_held_an_address_no_longer_do(pg):
    names = pg.psql("SELECT full_name FROM public.users ORDER BY email").stdout
    assert "@" not in names and "zoe" in names and "Ada Admin" in names
    pg.psql("UPDATE public.users SET full_name = 'Zoe Z (zoe@example.test)' WHERE email = 'zoe@example.test'")
    pg.psql("UPDATE public.users SET department = 'Ops @ HQ' WHERE email = 'zoe@example.test'")
    assert "Zoe Z (zoe)" in pg.psql("SELECT full_name FROM public.users").stdout
    settings = pg.psql("SELECT settings FROM public.organizations ORDER BY name").stdout
    assert "@" not in settings
    for kept in ('"v1"', '"v2"', '"Ada Admin"', '"theme": "x"', '"theme": "y"', '"views": []'):
        assert kept in settings


def test_the_backend_still_reads_addresses(pg):
    assert "ada@example.test" in pg.psql(_as("service_role", "", "SELECT * FROM public.users")).stdout


def test_a_later_column_stays_hidden_until_it_is_listed_and_the_migration_can_run_again(pg):
    pg.psql("ALTER TABLE public.users ADD COLUMN personal_email text")
    pg.psql(MIGRATION.read_text())
    assert pg.psql(_as("authenticated", MEMBER, "SELECT personal_email FROM public.users"), check=False).returncode != 0
    pg.psql(_as("authenticated", MEMBER, "SELECT full_name FROM public.users"))
