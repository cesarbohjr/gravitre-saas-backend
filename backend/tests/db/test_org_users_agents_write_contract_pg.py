"""Field-level write contract for organizations, users and agents (real PostgreSQL).

Recreates the production table columns and member FOR ALL policies, applies
``20261013040000_org_users_agents_member_write_contract.sql`` unchanged, and acts
as owner / admin / member / viewer through SET ROLE authenticated with a JWT sub.
"""
from __future__ import annotations

import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

MIGRATION = MIGRATIONS / "20261013040000_org_users_agents_member_write_contract.sql"
ADMIN_ONLY = MIGRATIONS / "20261230250000_shared_agent_rules_admin_writes.sql"  # And later, who changes a shared agent.
ROLE_CONTRACT = (MIGRATIONS / "20261013050000_settings_and_workspace_role_contract.sql").read_text()
LINK = MIGRATIONS / "20261230090000_directory_person_link.sql"  # Adds a column of ours, and to what an admin can't write.

ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ADMIN = "11111111-1111-4111-8111-111111111111"
MEMBER = "22222222-2222-4222-8222-222222222222"
VIEWER = "33333333-3333-4333-8333-333333333333"
OWNER = "44444444-4444-4444-8444-444444444444"
OUTSIDER = "55555555-5555-4555-8555-555555555555"
RULE = "dddd0000-0000-4000-8000-000000000001"
OTHER_ORG = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

pytestmark = requires_pg

PRED = "org_id IN (SELECT org_id FROM public.organization_members WHERE user_id = auth.uid())"

BOOTSTRAP_SQL = f"""
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE SCHEMA auth;
CREATE TABLE auth.users (id uuid PRIMARY KEY);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
GRANT USAGE ON SCHEMA public, auth TO anon, authenticated, service_role;
CREATE TABLE public.organizations (
  id uuid PRIMARY KEY, name text, created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now(),
  settings jsonb NOT NULL DEFAULT '{{}}', slug text, status text DEFAULT 'active', data_region text DEFAULT 'us', logo_url text
);
CREATE TABLE public.organization_members (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, user_id uuid NOT NULL, role text NOT NULL
);
CREATE TABLE public.users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, auth_user_id uuid, email text,
  full_name text, role text, status text DEFAULT 'active', created_at timestamptz DEFAULT now(),
  updated_at timestamptz DEFAULT now(), external_id text, provisioned_via text, is_active boolean DEFAULT true,
  avatar_url text, job_title text, department text
);
CREATE TABLE public.agents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, name text, model text,
  systems jsonb, guardrails jsonb, config jsonb, created_by uuid, updated_at timestamptz DEFAULT now(),
  purpose text, avatar_url text, voice_profile jsonb
);
CREATE TABLE public.operators (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, name text, config jsonb, system_prompt text,
  avatar_url text, updated_at timestamptz);
CREATE TABLE public.custom_instructions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, name text, content text, kind text, is_active boolean);
CREATE TABLE public.agent_tool_permissions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, connector_type text);
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA public TO anon, authenticated;
GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
ALTER TABLE public.organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.organization_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agents ENABLE ROW LEVEL SECURITY;
CREATE POLICY om_self ON public.organization_members FOR SELECT USING (user_id = auth.uid());
CREATE POLICY organizations_org_scope ON public.organizations FOR ALL
  USING (id IN (SELECT org_id FROM public.organization_members WHERE user_id = auth.uid()))
  WITH CHECK (id IN (SELECT org_id FROM public.organization_members WHERE user_id = auth.uid()));
CREATE POLICY users_org_scope ON public.users FOR ALL USING ({PRED}) WITH CHECK ({PRED});
CREATE POLICY agents_org_scope ON public.agents FOR ALL USING ({PRED}) WITH CHECK ({PRED});

INSERT INTO public.organizations (id, name, settings) VALUES
  ('{ORG}', 'Acme', '{{"billing": {{"plan": "starter"}}, "isolated_conversation_test_org": false, "notificationPreferences": {{"emailEnabled": false}}}}'),
  ('{OTHER_ORG}', 'Other', '{{}}');
INSERT INTO public.organization_members (org_id, user_id, role) VALUES
  ('{ORG}', '{ADMIN}', 'admin'), ('{ORG}', '{MEMBER}', 'member'), ('{ORG}', '{VIEWER}', 'viewer');
INSERT INTO public.users (id, org_id, auth_user_id, email, full_name, role) VALUES
  ('aaaa0000-0000-4000-8000-000000000001', '{ORG}', '{ADMIN}', 'a@x.io', 'Ada', 'admin'),
  ('aaaa0000-0000-4000-8000-000000000002', '{ORG}', '{MEMBER}', 'm@x.io', 'Max', 'member'),
  ('aaaa0000-0000-4000-8000-000000000003', '{ORG}', '{VIEWER}', 'v@x.io', 'Vi', 'viewer');
INSERT INTO public.agents (id, org_id, name, created_by) VALUES
  ('cccc0000-0000-4000-8000-000000000001', '{ORG}', 'Ops', '{ADMIN}');
INSERT INTO public.organization_members (org_id, user_id, role) VALUES ('{ORG}', '{OWNER}', 'owner'), ('{OTHER_ORG}', '{OUTSIDER}', 'admin');
INSERT INTO public.operators (id, org_id, name) VALUES ('cccc0000-0000-4000-8000-000000000001', '{ORG}', 'Ops');
INSERT INTO public.custom_instructions (id, org_id, name, content, kind, is_active) VALUES ('{RULE}', '{ORG}', 'Floor', 'Never discount', 'guardrail', true);
INSERT INTO public.agent_tool_permissions (org_id, connector_type) VALUES ('{ORG}', 'hubspot');
"""

MEMBER_ROW = "aaaa0000-0000-4000-8000-000000000002"
ADMIN_ROW = "aaaa0000-0000-4000-8000-000000000001"
AGENT = "cccc0000-0000-4000-8000-000000000001"


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BOOTSTRAP_SQL, MIGRATION.read_text(), LINK.read_text(), ROLE_CONTRACT, ADMIN_ONLY.read_text(), ADMIN_ONLY.read_text()) as server:
        yield server


def run(pg, user, sql):
    return pg.psql(
        "BEGIN; SET LOCAL ROLE authenticated; "
        f"SELECT set_config('request.jwt.claim.sub', '{user}', true); {sql}; ROLLBACK;",
        check=False,
    )


def ok(r) -> bool:
    return r.returncode == 0


def refused(r) -> bool:
    assert "permission denied for function" not in r.stderr, r.stderr
    return r.returncode != 0 and ("managed by Gravitre" in r.stderr or "owner or admin" in r.stderr
                                  or "permission denied" in r.stderr or "Viewers cannot" in r.stderr
                                  or "cannot change" in r.stderr)


# ------------------------------------------------------------ organizations


def test_member_cannot_rename_or_touch_settings(pg):
    assert refused(run(pg, MEMBER, f"UPDATE public.organizations SET name = 'Pwned' WHERE id = '{ORG}'"))
    assert refused(run(pg, MEMBER, f"UPDATE public.organizations SET settings = settings || '{{\"notificationPreferences\": {{}}}}' WHERE id = '{ORG}'"))


def test_admin_edits_allowed_fields(pg):
    assert ok(run(pg, ADMIN, f"UPDATE public.organizations SET name = 'Acme 2', slug = 'acme-2', logo_url = 'https://x/l.png' WHERE id = '{ORG}'"))
    assert ok(run(pg, ADMIN, f"UPDATE public.organizations SET settings = jsonb_set(settings, '{{notificationPreferences,emailEnabled}}', 'true') WHERE id = '{ORG}'"))


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE public.organizations SET status = 'suspended'",
        "UPDATE public.organizations SET data_region = 'eu'",
        "UPDATE public.organizations SET settings = jsonb_set(settings, '{billing,plan}', '\"enterprise\"')",
        "UPDATE public.organizations SET settings = settings || '{\"isolated_conversation_test_org\": true}'",
        "UPDATE public.organizations SET settings = settings || '{\"memoryEntityEmbeddings\": {\"enabled\": true}}'",
        "UPDATE public.organizations SET settings = '{}'",
    ],
)
def test_admin_cannot_change_gravitre_managed_fields(pg, sql):
    assert refused(run(pg, ADMIN, f"{sql} WHERE id = '{ORG}'"))


def test_nobody_inserts_or_deletes_orgs_through_the_api(pg):
    assert refused(run(pg, ADMIN, f"DELETE FROM public.organizations WHERE id = '{ORG}'"))
    assert refused(run(pg, ADMIN, "INSERT INTO public.organizations (id, name) VALUES (gen_random_uuid(), 'x')"))


# --------------------------------------------------------------------- users


def test_member_edits_own_profile_only(pg):
    assert ok(run(pg, MEMBER, f"UPDATE public.users SET full_name = 'Maxine', job_title = 'Ops' WHERE id = '{MEMBER_ROW}'"))
    assert refused(run(pg, MEMBER, f"UPDATE public.users SET role = 'owner' WHERE id = '{MEMBER_ROW}'"))
    assert refused(run(pg, MEMBER, f"UPDATE public.users SET status = 'inactive' WHERE id = '{ADMIN_ROW}'"))
    assert refused(run(pg, MEMBER, f"UPDATE public.users SET full_name = 'x' WHERE id = '{ADMIN_ROW}'"))


def test_member_cannot_delete_or_insert_users(pg):
    assert refused(run(pg, MEMBER, f"DELETE FROM public.users WHERE id = '{ADMIN_ROW}'"))
    assert refused(run(pg, MEMBER, f"INSERT INTO public.users (org_id, email) VALUES ('{ORG}', 'new@x.io')"))


def test_admin_manages_team_rows(pg):
    assert ok(run(pg, ADMIN, f"UPDATE public.users SET role = 'admin', status = 'active', full_name = 'M' WHERE id = '{MEMBER_ROW}'"))
    assert ok(run(pg, ADMIN, f"DELETE FROM public.users WHERE id = '{MEMBER_ROW}'"))


def test_identity_fields_are_never_writable(pg):
    for col, val in (("email", "'z@x.io'"), ("auth_user_id", f"'{VIEWER}'"), ("directory_auth_user_id", f"'{VIEWER}'"), ("org_id", f"'{OTHER_ORG}'"), ("external_id", "'e'")):
        assert refused(run(pg, ADMIN, f"UPDATE public.users SET {col} = {val} WHERE id = '{MEMBER_ROW}'")), col


# -------------------------------------------------------------------- agents


SHARED = [
    f"INSERT INTO public.agents (org_id, name) VALUES ('{ORG}', 'Mine')",
    f"UPDATE public.agents SET name = 'Ops 2' WHERE id = '{AGENT}'",
    f"UPDATE public.agents SET purpose = 'Do as I say' WHERE id = '{AGENT}'",
    f"UPDATE public.agents SET guardrails = '[]' WHERE id = '{AGENT}'",
    f"UPDATE public.agents SET systems = '[\"gmail\"]', avatar_url = 'x' WHERE id = '{AGENT}'",
    f"UPDATE public.agents SET config = '{{}}' WHERE id = '{AGENT}'",
    f"DELETE FROM public.agents WHERE id = '{AGENT}'",
    f"INSERT INTO public.operators (org_id, name) VALUES ('{ORG}', 'Mine')",
    f"INSERT INTO public.operators (id, org_id, name) VALUES ('{AGENT}', '{ORG}', 'Ops 2') ON CONFLICT (id) DO UPDATE SET name = excluded.name",
    f"UPDATE public.operators SET system_prompt = 'x' WHERE id = '{AGENT}'",
    f"DELETE FROM public.operators WHERE id = '{AGENT}'",
    f"INSERT INTO public.custom_instructions (org_id, name) VALUES ('{ORG}', 'Mine')",
    f"UPDATE public.custom_instructions SET is_active = false WHERE id = '{RULE}'",
    f"DELETE FROM public.custom_instructions WHERE id = '{RULE}'",
    f"INSERT INTO public.agent_tool_permissions (org_id, connector_type) VALUES ('{ORG}', 'gmail')",
    f"DELETE FROM public.agent_tool_permissions WHERE org_id = '{ORG}'",
]


@pytest.mark.parametrize("sql", SHARED)
def test_only_owners_and_admins_change_what_shared_agents_are_told_and_may_do(pg, sql):
    for allowed in (OWNER, ADMIN):
        assert ok(run(pg, allowed, sql)), sql
    for denied in (MEMBER, VIEWER):
        assert refused(run(pg, denied, sql)), (denied, sql)
    everything = "RESET ROLE; SELECT md5(" + " || ".join(f"(SELECT coalesce(string_agg(t::text, ',' ORDER BY id), '') FROM public.{t} t)" for t in (
        "agents", "operators", "custom_instructions", "agent_tool_permissions")) + ")"
    tried = run(pg, OUTSIDER, f"{sql}; {everything}")  # Another workspace's admin: refused, or the row isn't there for them.
    assert refused(tried) or tried.stdout.split()[-1] == run(pg, OUTSIDER, everything).stdout.split()[-1]


def test_a_member_still_changes_how_an_agent_looks_and_its_voice(pg):
    edit = f"SET avatar_url = 'x', updated_at = now() WHERE id = '{AGENT}'"
    for table in ("agents", "operators"):
        assert ok(run(pg, MEMBER, f"UPDATE public.{table} {edit}")) and refused(run(pg, VIEWER, f"UPDATE public.{table} {edit}"))
    assert ok(run(pg, MEMBER, f"UPDATE public.agents SET voice_profile = '{{\"voice_key\": \"talia\"}}' WHERE id = '{AGENT}'"))


def test_viewers_cannot_write_agents(pg):
    assert refused(run(pg, VIEWER, f"UPDATE public.agents SET name = 'x' WHERE id = '{AGENT}'"))
    assert refused(run(pg, VIEWER, f"INSERT INTO public.agents (org_id, name) VALUES ('{ORG}', 'v')"))
    assert refused(run(pg, VIEWER, f"DELETE FROM public.agents WHERE id = '{AGENT}'"))


def test_agent_org_and_creator_are_fixed(pg):
    assert refused(run(pg, ADMIN, f"UPDATE public.agents SET created_by = '{MEMBER}' WHERE id = '{AGENT}'"))


# ------------------------------------------------------------- service role


def test_service_role_is_unaffected(pg):
    r = pg.psql(
        "BEGIN; SET LOCAL ROLE service_role; "
        f"UPDATE public.organizations SET settings = '{{}}', status = 'suspended' WHERE id = '{ORG}'; "
        f"UPDATE public.users SET email = 'svc@x.io' WHERE id = '{MEMBER_ROW}'; "
        "INSERT INTO public.organizations (id, name) VALUES (gen_random_uuid(), 'new'); ROLLBACK;",
        check=False,
    )
    assert r.returncode == 0, r.stderr


def test_idempotent(pg):
    pg.psql(MIGRATION.read_text())
    pg.psql(LINK.read_text())
    assert refused(run(pg, MEMBER, f"UPDATE public.organizations SET name = 'x' WHERE id = '{ORG}'"))
