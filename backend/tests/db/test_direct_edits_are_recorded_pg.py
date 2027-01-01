"""An agent or workflow edited on the website goes straight to the database. It leaves a record too, and a server edit doesn't leave a second one."""
from __future__ import annotations

import json

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg

ORG, PERSON, GONE, THING, OTHER = (f"00000000-0000-4000-8000-{n:012d}" for n in range(1, 6))
COLUMNS = "(id uuid PRIMARY KEY, org_id uuid, name text, status text, config jsonb DEFAULT '{}', updated_at timestamptz DEFAULT now())"
BASE = f"""
CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS;
CREATE SCHEMA auth; CREATE TABLE auth.users (id uuid PRIMARY KEY); INSERT INTO auth.users VALUES ('{PERSON}');
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('test.person', true), '')::uuid $$;
GRANT USAGE ON SCHEMA auth TO authenticated, service_role;
CREATE TABLE public.agents {COLUMNS}; CREATE TABLE public.workflows {COLUMNS};
CREATE TABLE public.audit_logs (id uuid DEFAULT gen_random_uuid(), org_id uuid NOT NULL, action text NOT NULL, actor_id uuid REFERENCES auth.users(id),
  actor text, resource_type text, resource_id uuid, details jsonb NOT NULL DEFAULT '{{}}', n serial);
ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;
CREATE FUNCTION public.changed_columns(p_old jsonb, p_new jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE AS
  $$ SELECT coalesce(array_agg(n.key ORDER BY n.key), '{{}}') FROM jsonb_each(p_new) n WHERE n.value IS DISTINCT FROM (p_old -> n.key) $$;
GRANT ALL ON public.agents, public.workflows TO service_role, authenticated;
"""
MIGRATION = (MIGRATIONS / "20261230230000_direct_edits_are_recorded.sql").read_text()


def _as(role: str, sql: str, person: str = PERSON) -> str:
    return f"SET ROLE {role}; SET test.person = '{person}'; {sql}; RESET ROLE;"


def _records(pg) -> list[dict]:
    return json.loads(pg.value("SELECT coalesce(json_agg(to_jsonb(a) - 'id' - 'n' ORDER BY n), '[]') FROM public.audit_logs a;"))


def test_every_direct_edit_leaves_one_record_with_its_person_and_a_server_edit_none():
    with pg_cluster() as pg:
        pg.psql(BASE + MIGRATION + MIGRATION)
        for table, kind in (("agents", "agent"), ("workflows", "workflow")):
            pg.psql("DELETE FROM public.audit_logs;")
            new = f"INSERT INTO public.{table} (id, org_id, name, status) VALUES ('{THING}', '{ORG}', 'Helper', 'active')"
            change = f"UPDATE public.{table} SET config = '{{\"key\": \"private words\"}}', status = 'inactive', updated_at = now() + interval '1 second'"
            pg.psql(_as("authenticated", new) + _as("authenticated", change) + _as("authenticated", f"UPDATE public.{table} SET updated_at = now()")
                    + _as("authenticated", f"DELETE FROM public.{table}"))
            said = _records(pg)
            assert [r["action"] for r in said] == [f"{kind}.created", f"{kind}.updated", f"{kind}.deleted"]  # Not one where nothing changed.
            assert {(r["org_id"], r["actor_id"], r["resource_type"], r["resource_id"]) for r in said} == {(ORG, PERSON, kind, THING)}
            assert said[1]["details"] == {"name": "Helper", "status": "inactive", "from": "website", "fields": ["config", "status"]}
            assert "private words" not in json.dumps(said)
            pg.psql(_as("service_role", new) + _as("service_role", change) + _as("service_role", f"DELETE FROM public.{table}"))
            assert len(_records(pg)) == 3


def test_an_edit_that_cannot_be_recorded_is_not_saved_and_nobody_writes_a_record_by_hand():
    with pg_cluster() as pg:
        pg.psql(BASE + MIGRATION + f"INSERT INTO public.agents (id, org_id, name, status) VALUES ('{THING}', '{ORG}', 'Helper', 'active');")
        pg.psql(_as("authenticated", "UPDATE public.agents SET name = 'New'", person=GONE))  # Their login was removed.
        assert [(r["actor_id"], r["actor"]) for r in _records(pg)] == [(None, GONE)]
        assert "permission denied" in pg.psql(_as("authenticated", f"INSERT INTO public.audit_logs (org_id, action) VALUES ('{ORG}', 'agent.updated')"), check=False).stderr
        pg.psql("ALTER TABLE public.audit_logs ADD CONSTRAINT full_up CHECK (false) NOT VALID;")
        assert "full_up" in pg.psql(_as("authenticated", "UPDATE public.agents SET name = 'Unseen'"), check=False).stderr
        assert pg.value("SELECT name FROM public.agents;") == "New"
