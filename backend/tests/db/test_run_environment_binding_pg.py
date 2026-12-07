"""Exact environment binding on disposable PostgreSQL."""
from contextlib import contextmanager

import psycopg
import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

ORG = "10000000-0000-4000-8000-000000000001"
ENV = "20000000-0000-4000-8000-000000000001"
REPLACEMENT = "20000000-0000-4000-8000-000000000002"
RUN = "30000000-0000-4000-8000-000000000001"
LEGACY = "30000000-0000-4000-8000-000000000002"
ACTOR = "40000000-0000-4000-8000-000000000001"
BIND = "20261206202000_bind_workflow_run_environment_at_insert.sql"
COMMIT = "20261206202100_commit_scoped_workflow_interrupt.sql"
RETRY = "20261206202300_require_original_environment_for_workflow_retry.sql"
RESUME = "20261206202400_claim_scoped_workflow_resume.sql"
RECOVER = "20261206202500_read_pending_cancellation_recovery.sql"
LEASES = "20261107235500_p27_graph_recovery_leases.sql"
ACK = "20261206202200_acknowledge_scoped_workflow_interrupt.sql"

DDL = f"""
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role;
CREATE TABLE public.organizations (id uuid PRIMARY KEY);
CREATE TABLE public.environments (
 id uuid PRIMARY KEY, org_id uuid NOT NULL, name text NOT NULL, is_active boolean NOT NULL, UNIQUE(org_id, name)
);
CREATE TABLE public.workflow_runs (
 id uuid PRIMARY KEY, org_id uuid NOT NULL, environment text NOT NULL, environment_id uuid REFERENCES environments(id) ON DELETE SET NULL,
 trigger_type text, status text NOT NULL, completed_at timestamptz, error_message text, approval_status text, parameters jsonb DEFAULT '{{}}'
);
INSERT INTO organizations VALUES ('{ORG}');
INSERT INTO environments VALUES ('{ENV}', '{ORG}', 'fixture', true);
INSERT INTO workflow_runs (id,org_id,environment,status) VALUES ('{LEGACY}','{ORG}','fixture','running');
GRANT SELECT, INSERT, UPDATE ON public.environments, public.workflow_runs TO service_role;
"""


@contextmanager
def isolated_runs(*extras):
    interrupts_path = MIGRATIONS / "20260606200000_agent_execution_interrupts.sql"
    interrupt_schema = interrupts_path.read_text().split("ALTER TABLE public.agent_jobs", 1)[0]
    migrations = [
        "20261116160849_atomic_workflow_run_parameters.sql",
        "20261116161807_atomic_outcome_and_monotonic_receipts.sql",
        BIND, *extras,
    ]
    with pg_cluster(DDL, interrupt_schema, "GRANT SELECT, INSERT, UPDATE ON agent_execution_interrupts TO service_role;",
                    *((MIGRATIONS / name).read_text() for name in migrations)) as pg:
        yield pg


def connect(pg):
    return psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres")


def insert_run(db, candidate=None):
    db.execute("INSERT INTO workflow_runs (id,org_id,environment,status,environment_id) VALUES (%s,%s,'fixture','running',%s)",
               (RUN, ORG, candidate))


@requires_pg
def test_new_run_binds_authoritative_environment_and_existing_run_is_not_reassigned():
    with isolated_runs() as pg, connect(pg) as db:
        db.execute("SET LOCAL ROLE service_role")
        insert_run(db, REPLACEMENT)
        assert db.execute("SELECT environment_id::text FROM workflow_runs WHERE id=%s", (RUN,)).fetchone() == (ENV,)
        assert db.execute("SELECT environment_id FROM workflow_runs WHERE id=%s", (LEGACY,)).fetchone() == (None,)
        db.execute("RESET ROLE")
        db.execute("DELETE FROM environments WHERE id=%s", (ENV,))
        db.execute("INSERT INTO environments VALUES (%s,%s,'fixture', true)", (REPLACEMENT, ORG))
        assert db.execute("SELECT environment_id FROM workflow_runs WHERE id=%s", (RUN,)).fetchone() == (None,)


@requires_pg
def test_objective_insert_rejects_replaced_environment_and_requires_pending_approval():
    with isolated_runs() as pg, connect(pg) as db:
        def create(env, state):
            db.execute(
                "INSERT INTO workflow_runs(id,org_id,environment,environment_id,status,parameters) "
                "VALUES (%s,%s,'fixture',%s,%s,jsonb_build_object('_core_objective_environment',%s::text))",
                (RUN, ORG, env, state, env),
            )

        with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
            create(ENV, "running")
        db.execute("DELETE FROM environments WHERE id=%s", (ENV,))
        db.execute("INSERT INTO environments VALUES (%s,%s,'fixture', true)", (REPLACEMENT, ORG))
        with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
            create(ENV, "pending_approval")
        create(REPLACEMENT, "pending_approval")
        assert db.execute("SELECT environment_id::text FROM workflow_runs WHERE id=%s", (RUN,)).fetchone() == (REPLACEMENT,)
