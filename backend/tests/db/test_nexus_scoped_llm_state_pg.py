"""Nexus scoped learner state: exposure, scope binding and the reader contract.

Applies 20261215031000_nexus_exact_scope_state_reader.sql to a disposable cluster. The
end-to-end case drives nexus_scoped_llm_reader through a disposable PostgREST
when GRAVITRE_POSTGREST_BIN is set.
"""
from __future__ import annotations

import asyncio
import os
import secrets
import socket
import subprocess
import time
from contextlib import ExitStack
from uuid import UUID

import httpx
import jwt
import psycopg
import pytest
from postgrest import SyncPostgrestClient

from app.services.nexus_scoped_llm_reader import LLMReadScope, choose_scoped_llm, read_scoped_llm_choice
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg

ORG, ENV, OTHER_ORG, OTHER_ENV = (str(UUID(int=i)) for i in range(1, 5))
MIGRATION = (MIGRATIONS / "20261215031000_nexus_exact_scope_state_reader.sql").read_text()
BASE = """
CREATE ROLE service_role; CREATE ROLE anon; CREATE ROLE authenticated;
CREATE SCHEMA auth;
CREATE FUNCTION auth.role() RETURNS text LANGUAGE sql STABLE AS
  $$ SELECT coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb->>'role',
                     current_setting('request.jwt.claim.role', true)) $$;
GRANT USAGE ON SCHEMA auth TO service_role, anon, authenticated;
GRANT EXECUTE ON FUNCTION auth.role() TO PUBLIC;
GRANT USAGE ON SCHEMA public TO service_role, anon, authenticated;
CREATE TABLE public.organizations(id uuid PRIMARY KEY);
CREATE TABLE public.environments(id uuid PRIMARY KEY,
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE, name text NOT NULL, is_active boolean NOT NULL DEFAULT true);
"""
SEED = f"""
INSERT INTO organizations VALUES ('{ORG}'), ('{OTHER_ORG}');
INSERT INTO environments(id, org_id, name) VALUES ('{ENV}', '{ORG}', 'synthetic'), ('{OTHER_ENV}', '{OTHER_ORG}', 'synthetic');
INSERT INTO nexus_scoped_llm_state(environment_id, consumer, policy_version,
  segment_key, strategy_key, wins, losses, weight, valid_until) VALUES
  ('{ENV}', 'model-selector', 'v2', 'sales:objective_review', 'llm:standard', 5, 0, 1, now() + interval '1 hour'),
  ('{ENV}', 'model-selector', 'v2', 'sales:objective_review', 'llm:reasoning', 5, 0, 1.05, now() + interval '1 hour'),
  ('{ENV}', 'model-selector', 'v1', 'sales:objective_review', 'llm:fast', 9, 0, 2, now() + interval '1 hour'),
  ('{OTHER_ENV}', 'model-selector', 'v2', 'sales:objective_review', 'llm:fast', 9, 0, 2, now() + interval '1 hour');
"""
ARGS = (ORG, ENV, "synthetic", "model-selector", "v2", "sales:objective_review")


def _read(db, role: str, args=ARGS):
    with db.transaction():
        db.execute(f"SET LOCAL ROLE {role}")
        db.execute("SELECT set_config('request.jwt.claim.role', %s, true)", (role,))
        return db.execute(
            "SELECT read_nexus_scoped_llm_state(%s,%s,%s,%s,%s,%s)",
            args,
        ).fetchone()[0]


@pytest.fixture()
def db():
    with pg_cluster(BASE, MIGRATION, SEED) as pg, psycopg.connect(
        host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True,
    ) as conn:
        yield conn


def test_service_role_reads_exact_scope_only(db):
    rows = _read(db, "service_role")
    assert rows == [dict(strategy_key="llm:reasoning", wins=5, losses=0, weight=1.05),
                    dict(strategy_key="llm:standard", wins=5, losses=0, weight=1)]
    for i, wrong in enumerate((OTHER_ORG, OTHER_ENV, "production", "planner", "v3", "ops:objective_review")):
        args = list(ARGS)
        args[i] = wrong
        assert _read(db, "service_role", tuple(args)) == [], args
    # Another org's environment id cannot be borrowed under this org.
    assert _read(db, "service_role", (ORG, OTHER_ENV, *ARGS[2:])) == []


def test_same_tenant_two_environments_and_reused_name_never_share_state(db):
    # Recover the invariant from the earlier environment-isolation proof at
    # 605dc7137 on the actual immutable-ID read contract, not its prototype store.
    second, replacement = str(UUID(int=5)), str(UUID(int=6))
    db.execute("INSERT INTO environments(id,org_id,name) VALUES (%s,%s,'pilot')", (second, ORG))
    db.execute("""INSERT INTO nexus_scoped_llm_state(environment_id,consumer,policy_version,
        segment_key,strategy_key,wins,losses,weight,valid_until)
        VALUES (%s,'model-selector','v2','sales:objective_review','llm:fast',7,0,1.5,now()+interval '1 hour')""", (second,))
    first_before = _read(db, "service_role")
    assert len(first_before) == 2
    assert _read(db, "service_role", (ORG, second, "pilot", *ARGS[3:])) == [
        dict(strategy_key="llm:fast", wins=7, losses=0, weight=1.5)]
    assert _read(db, "service_role", (ORG, ENV, "pilot", *ARGS[3:])) == []
    assert _read(db, "service_role", (ORG, second, "synthetic", *ARGS[3:])) == []
    db.execute("UPDATE environments SET name='retired',is_active=false WHERE id=%s", (ENV,))
    db.execute("INSERT INTO environments(id,org_id,name) VALUES (%s,%s,'synthetic')", (replacement, ORG))
    assert _read(db, "service_role") == []
    assert _read(db, "service_role", (ORG, replacement, "synthetic", *ARGS[3:])) == []
    assert _read(db, "service_role", (ORG, second, "pilot", *ARGS[3:])) == [
        dict(strategy_key="llm:fast", wins=7, losses=0, weight=1.5)]


def test_environment_rename_or_move_hides_state(db):
    db.execute("UPDATE environments SET name = 'renamed' WHERE id = %s", (ENV,))
    assert _read(db, "service_role") == []
    db.execute("UPDATE environments SET name = 'synthetic', org_id = %s WHERE id = %s", (OTHER_ORG, ENV))
    assert _read(db, "service_role") == []


def test_inactive_environment_and_expired_evidence_are_excluded(db):
    db.execute("UPDATE environments SET is_active=false WHERE id=%s", (ENV,))
    assert _read(db, "service_role") == []
    db.execute("UPDATE environments SET is_active=true WHERE id=%s", (ENV,))
    db.execute("UPDATE nexus_scoped_llm_state SET valid_until=now() - interval '1 second' WHERE environment_id=%s", (ENV,))
    assert _read(db, "service_role") == []


def test_client_roles_have_no_table_or_function_access(db):
    for role in ("anon", "authenticated"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            _read(db, role)
    for role in ("anon", "authenticated", "service_role"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute(f"SET LOCAL ROLE {role}")
            db.execute("SELECT 1 FROM nexus_scoped_llm_state")
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
        db.execute("SET LOCAL ROLE service_role")
        db.execute(
            "INSERT INTO nexus_scoped_llm_state(environment_id, consumer, policy_version,"
            " segment_key, strategy_key, wins, losses, weight, valid_until)"
            " VALUES (%s,'model-selector','v2','s','llm:fast',1,0,1,now() + interval '1 hour')",
            (ENV,),
        )


def test_definer_requires_service_role_claim(db):
    # A role granted EXECUTE but carrying another JWT role sees nothing.
    db.execute("CREATE ROLE widened; GRANT EXECUTE ON FUNCTION read_nexus_scoped_llm_state"
               "(uuid,uuid,text,text,text,text) TO widened")
    with db.transaction():
        db.execute("SET LOCAL ROLE widened")
        db.execute("SELECT set_config('request.jwt.claim.role', 'authenticated', true)")
        assert db.execute("SELECT read_nexus_scoped_llm_state(%s,%s,%s,%s,%s,%s)", ARGS).fetchone()[0] == []


def test_function_grants_are_exact(db):
    grantees = db.execute(
        "SELECT coalesce(r.rolname, 'PUBLIC') FROM pg_proc p, aclexplode(p.proacl) a"
        " LEFT JOIN pg_roles r ON r.oid = a.grantee"
        " WHERE p.proname = 'read_nexus_scoped_llm_state' AND a.privilege_type = 'EXECUTE'"
        " AND a.grantee <> p.proowner ORDER BY 1"
    ).fetchall()
    assert grantees == [("service_role",)]
    secdef, config = db.execute(
        "SELECT prosecdef, proconfig FROM pg_proc WHERE proname = 'read_nexus_scoped_llm_state'"
    ).fetchone()
    assert secdef and config == ['search_path=""']


@pytest.mark.parametrize("column, value", [
    ("strategy_key", "'llm:other'"), ("consumer", "'planner'"), ("wins", "5001"), ("losses", "-1"),
    ("wins", "4000, losses = 1001"), ("weight", "0.49"), ("weight", "2.01"), ("segment_key", "' s'"),
    ("policy_version", "''"),
])
def test_rows_outside_reader_contract_are_refused(db, column, value):
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute(f"UPDATE nexus_scoped_llm_state SET {column} = {value} WHERE strategy_key = 'llm:standard'")


def test_empty_state_returns_baseline(db):
    db.execute("DELETE FROM nexus_scoped_llm_state")
    assert _read(db, "service_role") == []
    assert choose_scoped_llm([], "llm:standard") == "llm:standard"


def test_reader_end_to_end_through_postgrest(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    binary = os.environ.get("GRAVITRE_POSTGREST_BIN")
    assert binary, "Real PostgREST is required for the scoped reader qualification"
    mapping = "CREATE ROLE fixture_api LOGIN NOINHERIT; GRANT anon, authenticated, service_role TO fixture_api;"
    with pg_cluster(BASE, MIGRATION, SEED, mapping) as pg, ExitStack() as stack:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        secret = secrets.token_hex(32)
        process = subprocess.Popen([binary], env={
            "HOME": str(tmp_path), "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port),
            "PGRST_DB_URI": f"postgresql://fixture_api@127.0.0.1:{pg.port}/postgres",
            "PGRST_DB_ANON_ROLE": "anon", "PGRST_JWT_SECRET": secret,
        }, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        stack.callback(process.wait, 5)
        stack.callback(process.terminate)
        url = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False) as http:
            for _ in range(100):
                try:
                    if http.get(url).is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("disposable PostgREST unavailable")

        def client(role):
            token = jwt.encode({"role": role, "exp": int(time.time()) + 120}, secret, algorithm="HS256")
            return stack.enter_context(SyncPostgrestClient(url, headers={"Authorization": f"Bearer {token}"}))

        scope = LLMReadScope(ENV, "synthetic", "v2")

        def choose(role, **overrides):
            kwargs = dict(org_id=ORG, segment_key="sales:objective_review", default_key="llm:standard")
            kwargs.update(overrides)
            return asyncio.run(read_scoped_llm_choice(client(role), scope, **kwargs))

        expected = choose_scoped_llm(
            [dict(strategy_key="llm:standard", wins=5, losses=0, weight=1),
             dict(strategy_key="llm:reasoning", wins=5, losses=0, weight=1.05)],
            "llm:standard",
        )
        assert expected == "llm:reasoning"
        assert choose("service_role") == expected
        # Client roles and other scopes fall back to the baseline, never to another scope's state.
        assert choose("authenticated") == "llm:standard"
        assert choose("anon") == "llm:standard"
        assert choose("service_role", org_id=OTHER_ORG) == "llm:standard"
        assert choose("service_role", segment_key="ops:objective_review") == "llm:standard"
