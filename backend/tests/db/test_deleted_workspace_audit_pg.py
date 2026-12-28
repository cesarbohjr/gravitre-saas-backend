"""What is left of a deleted workspace, on real PostgreSQL: who did what for 90 days, no content, and a restore can't bring it back."""
from __future__ import annotations

import subprocess

import pytest

from tests.db.pg_harness import MIGRATIONS, PG_BIN, pg_cluster, requires_pg

pytestmark = requires_pg
GONE, KEPT = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002"
ANN, BOB = "11111111-0000-4000-8000-000000000001", "22222222-0000-4000-8000-000000000002"
SECRET = "canary: the customer's document"
TABLES = """
CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE TABLE public.organizations (id uuid PRIMARY KEY, name text);
CREATE TABLE public.users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  auth_user_id uuid UNIQUE, email text NOT NULL, role text NOT NULL DEFAULT 'member', status text DEFAULT 'active', is_active boolean DEFAULT true,
  external_id text, provisioned_via text DEFAULT 'manual', UNIQUE (org_id, email));
CREATE TABLE public.chats (org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  user_id uuid PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE);
CREATE TABLE public.user_preferences (user_id uuid PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE, likes text);
CREATE TABLE public.scim_group_memberships (group_id text NOT NULL, user_id uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE, UNIQUE (group_id, user_id));
CREATE TABLE public.workspace_creation_requests (org_id uuid REFERENCES public.organizations(id) ON DELETE SET NULL, name text);
CREATE TABLE public.promotion_code_events (org_id uuid REFERENCES public.organizations(id) ON DELETE SET NULL, details jsonb NOT NULL);
CREATE TABLE public.msp_delegation_audit (provider_org_id uuid NOT NULL, customer_org_id uuid NOT NULL, metadata jsonb NOT NULL);
CREATE TABLE public.organization_members (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE, user_id uuid NOT NULL, role text NOT NULL, created_at timestamptz DEFAULT now());
CREATE TABLE public.audit_events (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  action text NOT NULL, actor_id uuid, resource_type text, resource_id uuid, metadata jsonb, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE public.audit_logs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  action text NOT NULL, actor_id uuid, actor text, resource_type text, resource_id uuid, details jsonb, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE public.org_legal_holds (org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE, released_at timestamptz);
CREATE TABLE public.documents (org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE, body text);
CREATE TABLE public.domain_event_outbox (org_id uuid NOT NULL, payload text, event_type text NOT NULL DEFAULT 'execution.outcome_finalized');
CREATE TABLE public.stuck (org_id uuid REFERENCES public.organizations(id));
CREATE TABLE public.old_text_table (org_id text, payload text);
CREATE TABLE public.source_purge_receipts (org_id uuid NOT NULL, vendor text);
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO service_role;
"""


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(TABLES, (MIGRATIONS / "20261229160000_deleted_workspace_audit.sql").read_text()) as server:
        yield server


@pytest.fixture(autouse=True)
def _two_workspaces(pg):
    pg.psql("TRUNCATE public.organizations, public.deleted_workspaces, public.domain_event_outbox, public.old_text_table, public.source_purge_receipts, public.msp_delegation_audit CASCADE;")
    for org in (GONE, KEPT):
        pg.psql(f"""INSERT INTO public.organizations VALUES ('{org}', 'x');
            INSERT INTO public.documents VALUES ('{org}', '{SECRET.replace("'", "''")}');
            INSERT INTO public.domain_event_outbox VALUES ('{org}', 'canary', 'execution.outcome_finalized'), ('{org}', 'connector', 'source.disconnected');
            INSERT INTO public.workspace_creation_requests VALUES ('{org}', 'canary'); INSERT INTO public.promotion_code_events VALUES ('{org}', '{{"a": "canary"}}');
            INSERT INTO public.msp_delegation_audit VALUES ('{GONE}', '{KEPT}', '{{"a": "canary"}}'); INSERT INTO public.old_text_table VALUES ('{org}', 'canary');
            INSERT INTO public.source_purge_receipts VALUES ('{org}', 'freshservice');
            INSERT INTO public.audit_events (org_id, action, actor_id, resource_type, resource_id, metadata)
              VALUES ('{org}', 'workflow.execute.rejected', '{BOB}', 'workflow_run', gen_random_uuid(), '{{"prompt": "canary"}}');
            INSERT INTO public.audit_logs (org_id, action, actor, resource_type, details) VALUES ('{org}', 'canary: free text', 'canary', 'canary payload', '{{"a": "canary"}}');""")
    pg.psql(f"""INSERT INTO public.users (org_id, auth_user_id, email, role) VALUES ('{GONE}', '{ANN}', 'ann@example.com', 'owner'), ('{GONE}', '{BOB}', 'bob@example.com', 'member');
        INSERT INTO public.organization_members (org_id, user_id, role) VALUES ('{GONE}', '{ANN}', 'owner'), ('{GONE}', '{BOB}', 'member'), ('{KEPT}', '{ANN}', 'admin');""")


def delete(pg, org=GONE, by=ANN, check=True):
    return pg.psql(f"SET ROLE service_role; SELECT public.delete_workspace('{org}', '{by}');", check=check)


def dump(pg, *more):
    return subprocess.run([str(PG_BIN / "pg_dump"), "-h", pg.host, "-p", pg.port, "-U", "postgres", *more, "postgres"],
                          text=True, capture_output=True, check=True).stdout


def test_who_did_what_stays_and_nothing_the_workspace_held(pg):
    delete(pg)
    assert pg.value("SELECT string_agg(concat_ws(' ', source, action, resource_type, actor_id), ', ' ORDER BY id) FROM public.deleted_workspace_audit;") == (
        f"audit_events workflow.execute.rejected workflow_run {BOB}, audit_logs other other")
    assert pg.value("SELECT org_id || ' ' || deleted_by || ' ' || (expires_at - deleted_at) FROM public.deleted_workspaces;") == f"{GONE} {ANN} 90 days"
    pg.psql(f"DELETE FROM public.organizations WHERE id='{KEPT}';")  # Any route does the same.
    left = dump(pg, "--data-only")
    assert "canary" not in left and "example.com" not in left and "freshservice" in left


def test_the_other_workspace_and_its_people_are_untouched(pg):
    delete(pg)
    assert pg.value("SELECT string_agg(concat_ws(' ', org_id, auth_user_id, role), ',') FROM public.users;") == f"{KEPT} {ANN} admin"
    assert pg.value("SELECT string_agg(concat_ws(' ', org_id, event_type), ',' ORDER BY org_id, event_type) FROM public.domain_event_outbox;") == (
        f"{GONE} source.disconnected,{KEPT} execution.outcome_finalized,{KEPT} source.disconnected")  # Still to be cleaned up after.
    assert pg.value("SELECT count(*) || ' ' || min(metadata::text) FROM public.msp_delegation_audit;") == "2 {}"  # The other side's record too.
    for table in ("documents", "old_text_table", "audit_events", "audit_logs"):
        assert pg.value(f"SELECT string_agg(org_id::text, ',') FROM public.{table};") == KEPT, table


def test_a_legal_hold_refuses_it_and_changes_nothing(pg):
    pg.psql(f"INSERT INTO public.org_legal_holds VALUES ('{GONE}', NULL);")
    before = dump(pg, "--data-only")
    assert "legal hold" in delete(pg, check=False).stderr
    strip = lambda text: [line for line in text.splitlines() if not line.startswith("\\")]  # noqa: E731 - a random token per dump
    assert strip(dump(pg, "--data-only")) == strip(before)


def test_it_expires_on_its_date_and_not_before(pg):
    delete(pg)
    expire = "SET ROLE service_role; SELECT public.expire_deleted_workspace_audit();"
    pg.psql("UPDATE public.deleted_workspaces SET deleted_at = now() - interval '89 days 23 hours', expires_at = now() - interval '89 days 23 hours' + interval '90 days';")
    assert pg.value(expire) == "0"
    pg.psql("UPDATE public.deleted_workspaces SET deleted_at = now() - interval '91 days', expires_at = now() - interval '91 days' + interval '90 days';")
    assert pg.value(expire) == "1" and pg.value(expire) == "0"
    assert pg.value("SELECT count(*) FROM public.deleted_workspace_audit;") == "0"


@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_nobody_signed_in_can_read_or_run_any_of_it(pg, role):
    for sql in ("SELECT * FROM public.deleted_workspaces", "SELECT * FROM public.deleted_workspace_audit", f"SELECT public.delete_workspace('{KEPT}', NULL)",
                "SELECT public.replay_workspace_deletions('[]')", "SELECT public.expire_deleted_workspace_audit()"):
        assert "permission denied" in pg.psql(f"SET ROLE {role}; {sql};", check=False).stderr
    for sql in ("UPDATE public.deleted_workspace_audit SET action='x'", "DELETE FROM public.deleted_workspaces"):  # Nor can the API change them.
        assert "permission denied" in pg.psql(f"SET ROLE service_role; {sql};", check=False).stderr


def test_a_restored_backup_does_not_bring_the_workspace_back(pg):
    backup = dump(pg)
    assert "canary" in backup
    delete(pg)
    gone = pg.value("SELECT jsonb_agg(jsonb_build_object('org_id', org_id, 'deleted_by', deleted_by, 'deleted_at', deleted_at)) FROM public.deleted_workspaces;")
    pg.psql("DROP DATABASE IF EXISTS restored;")
    pg.psql("CREATE DATABASE restored TEMPLATE template0;")
    pg.psql("\\c restored\n" + backup)
    there = lambda sql: pg.value("\\c restored\n" + sql)  # noqa: E731
    assert there(f"SELECT count(*) FROM public.documents WHERE org_id='{GONE}';") == "1"  # The backup did hold it.
    replay = f"SET ROLE service_role; SELECT outcome FROM public.replay_workspace_deletions('{gone}');"
    assert (there(replay), there(replay)) == ("deleted again", "already gone")
    for table in ("organizations WHERE id", "documents WHERE org_id", "workspace_creation_requests WHERE name='canary' AND org_id", "audit_events WHERE org_id"):
        assert there(f"SELECT count(*) FROM public.{table}='{GONE}';") == "0", table
    assert there(f"SELECT count(*) FROM public.documents WHERE org_id='{KEPT}';") == "1"
    dates = "SELECT deleted_at || ' ' || expires_at || ' ' || deleted_by FROM public.deleted_workspaces;"
    assert there(dates) == pg.value(dates) and there("SELECT count(*) FROM public.deleted_workspace_audit;") == "2"


def test_a_replay_leaves_a_held_workspace_for_a_person(pg):
    pg.psql(f"INSERT INTO public.org_legal_holds VALUES ('{GONE}', NULL);")
    items = f'[{{"org_id": "{GONE}", "deleted_at": "2026-12-01T00:00:00Z"}}, {{"org_id": "{KEPT}", "deleted_at": "2026-12-02T00:00:00Z"}}]'
    assert pg.value(f"SELECT string_agg(outcome, ',') FROM public.replay_workspace_deletions('{items}');") == "refused: legal hold,deleted again"
    assert pg.value("SELECT org_id || ' ' || (deleted_at = '2026-12-02T00:00:00Z') FROM public.deleted_workspaces;") == f"{KEPT} true"


def test_someone_the_deleted_directory_turned_off_is_themselves_again_elsewhere(pg):
    pg.psql(f"UPDATE public.users SET status='disabled', is_active=false, external_id='old', provisioned_via='scim' WHERE auth_user_id='{ANN}';")
    delete(pg)
    assert pg.value("SELECT concat_ws(' ', org_id, auth_user_id, role, status, is_active, external_id, provisioned_via) FROM public.users;") == f"{KEPT} {ANN} admin active t manual"


@pytest.mark.parametrize("address", ["ann@example.com", "Ann@Example.com"])
def test_the_other_directory_can_still_turn_them_off_by_the_id_it_knows(pg, address):
    known = pg.value(f"INSERT INTO public.users (org_id, email, external_id, provisioned_via) VALUES ('{KEPT}', '{address}', 'idp-7', 'scim') RETURNING id;")
    pg.psql(f"INSERT INTO public.chats SELECT '{KEPT}', id FROM public.users WHERE auth_user_id='{ANN}';")
    delete(pg)
    assert pg.value("SELECT concat_ws(' ', id, org_id, auth_user_id, role, status, external_id, provisioned_via) FROM public.users;") == f"{known} {KEPT} {ANN} admin active idp-7 scim"
    assert pg.value("SELECT string_agg(user_id::text, ',') FROM public.chats;") == known  # What they made there stays theirs.


def test_two_profiles_with_the_same_group_and_preferences_do_not_block_it(pg):
    known = pg.value(f"INSERT INTO public.users (org_id, email) VALUES ('{KEPT}', 'ann@example.com') RETURNING id;")
    old = pg.value(f"SELECT id FROM public.users WHERE auth_user_id='{ANN}';")
    pg.psql(f"INSERT INTO public.user_preferences VALUES ('{known}', 'theirs'), ('{old}', 'old');"
            f"INSERT INTO public.scim_group_memberships VALUES ('both', '{known}'), ('both', '{old}'), ('only old', '{old}');")
    delete(pg)
    assert pg.value("SELECT string_agg(group_id || ' ' || user_id, ',' ORDER BY group_id) FROM public.scim_group_memberships;") == f"both {known},only old {known}"
    assert pg.value("SELECT user_id || ' ' || likes FROM public.user_preferences;") == f"{known} theirs"


def test_an_address_that_is_someone_elses_sign_in_there_is_left_alone(pg):
    pg.psql(f"INSERT INTO public.users (org_id, auth_user_id, email) VALUES ('{KEPT}', gen_random_uuid(), 'ann@example.com');")
    delete(pg)
    assert pg.value(f"SELECT count(*) || ' ' || count(*) FILTER (WHERE auth_user_id='{ANN}') FROM public.users;") == "1 0"


def test_one_that_fails_does_not_stop_the_rest_of_a_replay(pg):
    pg.psql(f"INSERT INTO public.stuck VALUES ('{GONE}');")
    items = f'[{{"org_id": "{GONE}", "deleted_at": "2026-12-01T00:00:00Z"}}, {{"org_id": "{KEPT}", "deleted_at": "2026-12-02T00:00:00Z"}}]'
    assert pg.value(f"SELECT string_agg(outcome, ',') FROM public.replay_workspace_deletions('{items}');") == "failed: 23503,deleted again"
    assert pg.value(f"SELECT count(*) FROM public.documents WHERE org_id='{GONE}';") == "1"
