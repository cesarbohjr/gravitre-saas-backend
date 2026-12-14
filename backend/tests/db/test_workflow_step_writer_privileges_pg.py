"""Verify workflow decision-row privileges using PostgreSQL's effective grant checks."""
import psycopg
import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg
MIGRATION = MIGRATIONS / "20261213130000_workflow_steps_service_role_writes.sql"
SCHEMA = """
CREATE ROLE service_role;
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE TABLE public.workflow_steps(id int PRIMARY KEY, output_snapshot jsonb NOT NULL);
CREATE TABLE public.workflow_runs(id int PRIMARY KEY);
GRANT ALL ON public.workflow_steps TO anon, authenticated, service_role;
GRANT SELECT ON public.workflow_runs TO anon, authenticated, service_role;
"""


@pytest.fixture(scope="module")
def db():
    with pg_cluster(SCHEMA, MIGRATION.read_text(), MIGRATION.read_text()) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True,
    ) as db:
        yield db


@pytest.mark.parametrize("role", ["anon", "authenticated", "service_role"])
def test_step_decisions_are_writable_only_by_the_backend_role(db, role):
    for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        value, = db.execute("SELECT has_table_privilege(%s, 'public.workflow_steps', %s)",
                            (role, privilege)).fetchone()
        assert value == (role == "service_role")
    assert db.execute("SELECT has_table_privilege(%s, 'public.workflow_steps', 'SELECT')",
                      (role,)).fetchone() == (True,)
    assert db.execute("SELECT has_table_privilege(%s, 'public.workflow_runs', 'UPDATE')",
                      (role,)).fetchone() == (False,)


def test_backend_can_persist_and_read_a_decision(db):
    db.execute("SET ROLE service_role")
    try:
        db.execute("""INSERT INTO public.workflow_steps VALUES (1, '{"decision":"approved"}')""")
        row = db.execute("SELECT output_snapshot FROM public.workflow_steps WHERE id = 1").fetchone()
    finally:
        db.execute("RESET ROLE")
    assert row == ({"decision": "approved"},)
