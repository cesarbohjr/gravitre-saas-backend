"""Worker redelivery reads the stored run, not a stand-in (F3, F4 of Integration's M1 self-test).

The queued job carries only ``org_id`` and ``run_id``. These tests use the real
``get_run_with_steps`` against PostgreSQL and replace only ``execute_workflow_steps``,
which records whether (and in which environment) the run would execute.

* F3: a run stored in any environment is found by its org and id, and runs in its
  own environment. Before the fix the worker looked only in ``default``, logged the
  run as missing, and acked the job, so a ``production`` run stayed ``running``.
* F3 guard: the org filter still holds; another org's run id is not found.
* F4: a redelivered run whose status is terminal is acked without executing again,
  for every terminal outcome (and ``rejected``), not only completed/failed/cancelled.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.config import Settings
from app.services.execution_outcome import TERMINAL_STATUSES
from app.workers.workflow_queue import WorkflowRunJob
from app.workers.workflow_worker import process_workflow_run_job
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, Query

pytestmark = requires_pg
ORG, OTHER_ORG, RUN, WF, ACTOR = (str(UUID(int=i)) for i in range(101, 106))
SETTINGS = Settings(supabase_url="http://supabase.invalid", supabase_anon_key="fixture",
                    supabase_service_role_key="fixture", supabase_jwt_secret="fixture-secret-for-tests-only-0000000000")
DEFINITION = {"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": "fixture.write"}}]}


@pytest.fixture(scope="module")
def db():
    with pg_cluster(DDL) as pg, psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres",
                                                autocommit=True) as conn:
        yield conn


def _store(db, *, environment: str, status: str, org: str = ORG) -> None:
    db.execute("DELETE FROM workflow_steps; DELETE FROM workflow_runs")
    db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,run_type,status,triggered_by,definition_snapshot,
                  parameters,environment) VALUES (%s,%s,%s,'execute',%s,%s,%s,%s,%s)""",
               (RUN, org, WF, status, ACTOR, Jsonb(DEFINITION), Jsonb({}), environment))
    db.execute("INSERT INTO workflow_steps(run_id,org_id,step_id,step_index,step_type,status) "
               "VALUES (%s,%s,'write-1',0,'invoke_tool','pending')", (RUN, org))


def _deliver(db) -> tuple[bool, list[dict]]:
    """One delivery of the run's queued job; returns (acked, executions)."""
    executions: list[dict] = []

    def execute(**kwargs):
        executions.append({k: kwargs[k] for k in ("org_id", "run_id", "environment_name", "definition")})
        return "completed", [], [], False

    client = SimpleNamespace(table=lambda name: Query(db, name, lambda: None))
    job = WorkflowRunJob(run_id=RUN, org_id=ORG, workflow_id=WF)
    with patch("app.workers.workflow_worker.get_supabase_client", return_value=client), \
            patch("app.workers.workflow_worker.execute_workflow_steps", side_effect=execute):
        acked = process_workflow_run_job(SETTINGS, json.dumps(job.__dict__))
    return acked, executions


@pytest.mark.parametrize("environment", ["default", "production", "acceptance"])
def test_a_running_run_executes_in_its_stored_environment(db, environment):
    _store(db, environment=environment, status="running")
    acked, executions = _deliver(db)
    assert acked is True
    assert executions == [{"org_id": ORG, "run_id": RUN, "environment_name": environment, "definition": DEFINITION}]


def test_another_orgs_run_is_not_found(db):
    _store(db, environment="production", status="running", org=OTHER_ORG)
    acked, executions = _deliver(db)
    assert (acked, executions) == (True, [])


@pytest.mark.parametrize("status", sorted(TERMINAL_STATUSES | {"rejected"}))
@pytest.mark.parametrize("environment", ["default", "production"])
def test_a_redelivered_terminal_run_never_executes_again(db, status, environment):
    _store(db, environment=environment, status=status)
    acked, executions = _deliver(db)
    assert (acked, executions) == (True, [])
    assert db.execute("SELECT status FROM workflow_runs WHERE id=%s", (RUN,)).fetchone() == (status,)


def test_the_terminal_set_covers_the_outcomes_this_report_saw():
    """F4 named these two; both must be in the set the guard uses."""
    assert {"verification_inconclusive", "partial_success"} <= TERMINAL_STATUSES
