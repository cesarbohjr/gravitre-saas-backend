"""A real disposable database proves the same successor slot serves both writers."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

DDL = """CREATE TABLE goal_plans (id uuid PRIMARY KEY, org_id uuid NOT NULL, goal_id uuid NOT NULL,
                                    estimated_impact jsonb NOT NULL);"""
MIGRATION = (MIGRATIONS / "20261216030000_objective_revision_successor_fence.sql").read_text()


def uid(n):
    return str(UUID(int=n))


@requires_pg
def test_replan_and_confirmation_compete_for_same_parent():
    with pg_cluster(DDL, MIGRATION) as pg:
        barrier = Barrier(2)

        def write(n, metadata):
            with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
                barrier.wait(timeout=10)
                try:
                    db.execute("INSERT INTO goal_plans VALUES (%s,%s,%s,%s)", (uid(n), uid(1), uid(2), Jsonb(metadata)))
                    return "saved"
                except psycopg.errors.UniqueViolation as exc:
                    assert exc.diag.constraint_name == "goal_plans_one_revision_successor"
                    return "conflict"

        with ThreadPoolExecutor(max_workers=2) as workers:
            a = workers.submit(write, 5, {"predecessorId": uid(4)})
            b = workers.submit(write, 6, {"bindingParentId": uid(4), "predecessorId": uid(3)})
            assert sorted([a.result(), b.result()]) == ["conflict", "saved"]
        assert pg.value("SELECT count(*) FROM goal_plans") == "1"
        # A binding carries earlier impact metadata but must reserve its own actual parent.
        pg.psql(f"""INSERT INTO goal_plans VALUES ('{uid(7)}','{uid(1)}','{uid(2)}',
                    '{{"bindingParentId":"{uid(8)}","predecessorId":"{uid(4)}"}}');""")
        assert pg.value("SELECT count(*) FROM goal_plans") == "2"


@requires_pg
def test_existing_fork_fails_migration_without_deleting_history():
    with pg_cluster(DDL) as pg:
        pg.psql(f"""INSERT INTO goal_plans VALUES
          ('{uid(5)}','{uid(1)}','{uid(2)}','{{"predecessorId":"{uid(4)}"}}'),
          ('{uid(6)}','{uid(1)}','{uid(2)}','{{"bindingParentId":"{uid(4)}"}}');""")
        assert pg.psql(MIGRATION, check=False).returncode != 0
        assert pg.value("SELECT count(*) FROM goal_plans") == "2"
