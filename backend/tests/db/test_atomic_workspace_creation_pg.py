"""Core M1: workspace + owner membership + production environment in one transaction.

Disposable PostgreSQL with the real migration
``20261212100000_atomic_workspace_creation.sql`` over the production shape of
``organizations``, ``organization_members`` (FK to ``auth.users``) and
``environments`` (unique ``(org_id, name)``). Synthetic identities only.

Covers: authorized success with independent readback, rollback on an injected
failure at every write boundary, privilege refusal for anon/authenticated,
unknown owner refusal, sequential and concurrent replay with one request key,
key reuse for a different workspace, a deleted workspace never recreated, and
no cross-actor sharing of request keys. The registered Auth/API route is
covered separately in tests/integration/test_workspace_creation_registered.py.
"""
from __future__ import annotations

import threading
from uuid import UUID, uuid4

import psycopg
import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg

MIGRATION = MIGRATIONS / "20261212100000_atomic_workspace_creation.sql"
OWNER, RIVAL, GHOST = (UUID(int=i) for i in (11, 12, 13))

SCHEMA = f"""
CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
CREATE SCHEMA auth;
CREATE TABLE auth.users (id uuid PRIMARY KEY);
INSERT INTO auth.users VALUES ('{OWNER}'), ('{RIVAL}');
CREATE TABLE public.organizations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  slug text UNIQUE,
  settings jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  status text NOT NULL DEFAULT 'active',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE public.organization_members (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  role text NOT NULL DEFAULT 'member',
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, user_id)
);
CREATE TABLE public.environments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  name text NOT NULL,
  config_json jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX idx_environments_org_name ON public.environments(org_id, name);
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
GRANT ALL ON ALL TABLES IN SCHEMA public TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role;
"""

CALL = "SELECT public.create_workspace_with_owner(%s, %s, %s, %s)"
TABLES = ("organizations", "organization_members", "environments", "workspace_creation_requests")


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(SCHEMA, MIGRATION.read_text()) as server:
        yield server


def _connect(pg, role: str | None = None) -> psycopg.Connection:
    conn = psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True)
    if role:
        conn.execute(f"SET ROLE {role}")
    return conn


def _counts(db) -> dict[str, int]:
    return {t: db.execute(f"SELECT count(*) FROM public.{t}").fetchone()[0] for t in TABLES}


@pytest.fixture
def db(pg):
    with _connect(pg) as conn:
        for t in reversed(TABLES):
            conn.execute(f"DELETE FROM public.{t}")
        yield conn


def _create(conn, actor=OWNER, name="Acme Ops", slug=None, key=None):
    return conn.execute(CALL, (actor, name, slug or f"acme-{uuid4().hex[:8]}", key)).fetchone()[0]


def test_service_role_creates_all_three_records_with_independent_readback(pg, db):
    with _connect(pg, "service_role") as svc:
        result = _create(svc, name="  Acme Ops  ", slug="acme-ops")
    assert result["created"] is True
    org = result["organization"]
    assert (org["name"], org["slug"], org["status"]) == ("Acme Ops", "acme-ops", "active")
    # Read back on a separate superuser connection, not through the function.
    assert db.execute("SELECT name, slug FROM organizations WHERE id=%s", (org["id"],)).fetchall() == [("Acme Ops", "acme-ops")]
    assert db.execute("SELECT user_id, role FROM organization_members WHERE org_id=%s", (org["id"],)).fetchall() == [(OWNER, "owner")]
    assert db.execute("SELECT id::text, name, is_active FROM environments WHERE org_id=%s", (org["id"],)).fetchall() == [
        (result["environment_id"], "production", True)
    ]
    assert _counts(db) == {"organizations": 1, "organization_members": 1, "environments": 1, "workspace_creation_requests": 0}


@pytest.mark.parametrize("table", TABLES)
def test_injected_failure_at_each_write_boundary_rolls_everything_back(pg, db, table):
    db.execute(
        "CREATE FUNCTION public.fail_write() RETURNS trigger LANGUAGE plpgsql AS "
        "$$ BEGIN RAISE EXCEPTION 'injected failure' USING ERRCODE = 'XX000'; END $$"
    )
    op = "UPDATE" if table == "workspace_creation_requests" else "INSERT"
    db.execute(f"CREATE TRIGGER fail_write BEFORE {op} ON public.{table} FOR EACH ROW EXECUTE FUNCTION public.fail_write()")
    try:
        with _connect(pg, "service_role") as svc, pytest.raises(psycopg.errors.InternalError_, match="injected failure"):
            _create(svc, key=uuid4())
        assert _counts(db) == dict.fromkeys(TABLES, 0)
    finally:
        db.execute(f"DROP TRIGGER fail_write ON public.{table}")
        db.execute("DROP FUNCTION public.fail_write()")
    # The same request succeeds once the fault is gone.
    with _connect(pg, "service_role") as svc:
        assert _create(svc, key=uuid4())["created"] is True


@pytest.mark.parametrize("role", ["anon", "authenticated", "PUBLIC"])
def test_only_service_role_may_execute(pg, db, role):
    if role == "PUBLIC":
        db.execute("DROP ROLE IF EXISTS somebody")
        db.execute("CREATE ROLE somebody NOLOGIN")
        role = "somebody"
    with _connect(pg, role) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        _create(conn)
    with _connect(pg, role) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT * FROM public.workspace_creation_requests")
    assert _counts(db) == dict.fromkeys(TABLES, 0)


def test_function_security_context_is_hardened(db):
    secdef, config = db.execute(
        "SELECT prosecdef, proconfig FROM pg_proc WHERE oid = "
        "'public.create_workspace_with_owner(uuid, text, text, uuid)'::regprocedure"
    ).fetchone()
    assert secdef is True
    assert config == ['search_path=""']
    assert db.execute("SELECT relrowsecurity FROM pg_class WHERE oid='public.workspace_creation_requests'::regclass").fetchone()[0]


def test_unknown_owner_and_blank_name_create_nothing(pg, db):
    with _connect(pg, "service_role") as svc:
        with pytest.raises(psycopg.Error) as unknown:
            _create(svc, actor=GHOST)
        assert unknown.value.sqlstate == "GW401"
        with pytest.raises(psycopg.Error) as blank:
            _create(svc, name="   ")
        assert blank.value.sqlstate == "22023"
    assert _counts(db) == dict.fromkeys(TABLES, 0)


def test_sequential_replay_returns_the_same_workspace_and_changes_nothing(pg, db):
    key = uuid4()
    with _connect(pg, "service_role") as svc:
        first = _create(svc, slug="replay-co", key=key)
        db.execute("UPDATE organizations SET settings = '{\"kept\": true}' WHERE id=%s", (first["organization"]["id"],))
        before = db.execute("SELECT to_jsonb(o) FROM organizations o").fetchall()
        second = _create(svc, slug="replay-co", key=key)
    assert (first["created"], second["created"]) == (True, False)
    assert second["organization"]["id"] == first["organization"]["id"]
    assert second["environment_id"] == first["environment_id"]
    assert second["organization"]["settings"] == {"kept": True}
    assert db.execute("SELECT to_jsonb(o) FROM organizations o").fetchall() == before
    assert _counts(db) == {"organizations": 1, "organization_members": 1, "environments": 1, "workspace_creation_requests": 1}


def test_concurrent_replays_create_exactly_one_workspace(pg, db):
    key, results, errors = uuid4(), [], []
    barrier = threading.Barrier(6)

    def call():
        try:
            with _connect(pg, "service_role") as svc:
                barrier.wait()
                results.append(_create(svc, slug="race-co", key=key))
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=call) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert errors == []
    assert sorted(r["created"] for r in results) == [False] * 5 + [True]
    assert len({r["organization"]["id"] for r in results}) == 1
    assert _counts(db) == {"organizations": 1, "organization_members": 1, "environments": 1, "workspace_creation_requests": 1}


def test_concurrent_replay_after_a_rolled_back_first_call_creates_once(pg, db):
    """A second call blocked on the request key proceeds when the first rolls back."""
    key = uuid4()
    with _connect(pg) as first:
        first.autocommit = False
        first.execute("SET ROLE service_role")
        _create(first, slug="retry-co", key=key)
        done = []
        waiter = threading.Thread(target=lambda: done.append(_create(_connect(pg, "service_role"), slug="retry-co", key=key)))
        waiter.start()
        waiter.join(1)
        assert waiter.is_alive(), "the replay must wait on the uncommitted request row"
        first.rollback()
    waiter.join(30)
    assert [r["created"] for r in done] == [True]
    assert _counts(db) == {"organizations": 1, "organization_members": 1, "environments": 1, "workspace_creation_requests": 1}


def test_key_reused_for_a_different_workspace_is_refused(pg, db):
    key = uuid4()
    with _connect(pg, "service_role") as svc:
        _create(svc, name="First", slug="first-co", key=key)
        with pytest.raises(psycopg.Error) as refused:
            _create(svc, name="Second", slug="second-co", key=key)
    assert refused.value.sqlstate == "GW409"
    assert db.execute("SELECT name FROM organizations").fetchall() == [("First",)]


def test_deleted_workspace_is_never_recreated_by_a_late_replay(pg, db):
    key = uuid4()
    with _connect(pg, "service_role") as svc:
        org_id = _create(svc, slug="gone-co", key=key)["organization"]["id"]
        db.execute("DELETE FROM organizations WHERE id=%s", (org_id,))
        with pytest.raises(psycopg.Error) as refused:
            _create(svc, slug="gone-co", key=key)
    assert refused.value.sqlstate == "GW410"
    assert _counts(db) == {"organizations": 0, "organization_members": 0, "environments": 0, "workspace_creation_requests": 1}


def test_request_keys_are_scoped_to_the_actor(pg, db):
    """Another tenant's user reusing a key gets their own workspace, never the first one."""
    key = uuid4()
    with _connect(pg, "service_role") as svc:
        mine = _create(svc, actor=OWNER, name="Mine", slug="mine-co", key=key)
        theirs = _create(svc, actor=RIVAL, name="Mine", slug="theirs-co", key=key)
    assert theirs["created"] is True
    assert theirs["organization"]["id"] != mine["organization"]["id"]
    assert db.execute(
        "SELECT o.slug, m.user_id FROM organization_members m JOIN organizations o ON o.id = m.org_id ORDER BY o.slug"
    ).fetchall() == [("mine-co", OWNER), ("theirs-co", RIVAL)]


def test_without_a_key_each_call_creates_a_new_workspace(pg, db):
    with _connect(pg, "service_role") as svc:
        a, b = _create(svc, name="Same"), _create(svc, name="Same")
    assert a["organization"]["id"] != b["organization"]["id"]
    assert _counts(db) == {"organizations": 2, "organization_members": 2, "environments": 2, "workspace_creation_requests": 0}


def test_slug_collision_rolls_back_and_reports_unique_violation(pg, db):
    with _connect(pg, "service_role") as svc:
        _create(svc, slug="taken")
        with pytest.raises(psycopg.errors.UniqueViolation):
            _create(svc, actor=RIVAL, slug="taken", key=uuid4())
    assert _counts(db) == {"organizations": 1, "organization_members": 1, "environments": 1, "workspace_creation_requests": 0}
