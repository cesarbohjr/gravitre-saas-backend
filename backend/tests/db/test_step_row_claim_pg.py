"""M1: the governed write runs on the same durable step row its lineage was registered on.

``register_nexus_observed_handoff`` attaches Nexus's observed lineage to the
``pending`` ``invoke_tool`` row the execute route pre-creates for each step, and
``stage_durable_core_handoff`` later requires that same row to be ``running``.
The graph runtime used to insert a fresh row per node, so the registered row
never ran and staging could only return ``rejected`` (and every run showed a
``pending`` row next to each executed one). ``test_observed_handoff_staging_pg``
marks the registered row running with a hand-written UPDATE; here the runtime's
own ``_start_step_row`` does it.

Disposable PostgreSQL with the published registration and staging migrations.
Lineage is registered through the real attestor and registration RPCs, standing
in for Nexus's reviewer (its contract is Nexus's; see #638). Three-step run in
SLA Rescue order: two reads, then the governed write.
"""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.workflows import execution_engine_runtime as runtime
from app.workflows import repository
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import (
    DDL,
    Query,
    registration_dependencies,
)

WRITE = "freshservice.tickets.update_status"
STEPS = [("sla-ticket-context", "freshservice.tickets.get"),
         ("sla-ticket-activities", "freshservice.tickets.activities"),
         ("sla-approved-status-update", WRITE)]


@pytest.fixture
def cluster():  # one cluster per test: lineage rows and write keys must not leak between cases
    with pg_cluster(DDL, *registration_dependencies(),
                    next(MIGRATIONS.glob("20261210004000*")).read_text(),
                    "CREATE TABLE write_invoke_idempotency(org_id uuid, idempotency_key text)",
                    next(MIGRATIONS.glob("20261210005000*")).read_text(),
                    "ALTER TABLE workflow_steps ADD COLUMN started_at timestamptz") as pg:
        yield pg


def _connect(cluster, *, autocommit=True):
    return psycopg.connect(host=cluster.host, port=cluster.port, user="postgres", dbname="postgres",
                           autocommit=autocommit)


def _client(db):
    return SimpleNamespace(table=lambda name: Query(db, name, lambda: None))


def _seed(db) -> SimpleNamespace:
    """A pending-approval run with one pre-created pending row per step, as the execute route makes it."""
    ids = SimpleNamespace(org=uuid4(), env=uuid4(), run=uuid4(), workflow=uuid4(), version=uuid4(),
                          decision=uuid4(), call=uuid4())
    db.execute("INSERT INTO organizations VALUES (%s)", (ids.org,))
    db.execute("INSERT INTO environments VALUES (%s,%s,'qa',true)", (ids.env, ids.org))
    definition = {"steps": [{"id": key, "type": "invoke_tool", "config": {"action": action}} for key, action in STEPS]}
    db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,workflow_version_id,run_hash,environment,
               environment_id,run_type,status,approval_status,definition_snapshot)
               VALUES (%s,%s,%s,%s,'h','qa',%s,'execute','pending_approval','pending_approval',%s)""",
               (ids.run, ids.org, ids.workflow, ids.version, ids.env, Jsonb(definition)))
    client = _client(db)
    ids.rows = {key: str(repository.create_step(client=client, run_id=str(ids.run), org_id=str(ids.org), step_id=key,
                                                step_index=index, step_name=key, step_type="invoke_tool")["id"])
                for index, (key, _action) in enumerate(STEPS)}
    return ids


def _register(db, ids, step_key: str, action: str):
    """Nexus's attestation and registration on a pre-created pending row, through the real RPCs."""
    db.execute("SET request.jwt.claim.role='service_role'")
    db.execute("INSERT INTO model_calls(id,org_id,task_type,provider,model_name) "
               "VALUES(%s,%s,'decision_reasoning','fixture','model')", (ids.call, ids.org))
    db.execute("SET ROLE gravitre_model_attestor")
    assert db.execute("SELECT attest_nexus_moderated_model_call(%s,%s,%s,%s,'model','fixture','rec',%s)",
                      (ids.call, ids.org, ids.env, ids.decision, action)).fetchone() == (True,)
    db.execute("SET ROLE service_role")
    verdict = db.execute("""SELECT register_nexus_observed_handoff(%s,%s,'qa',%s,%s,%s,%s,
                         'model-selector','v1','seg','llm:fast',%s,'model','fixture','rec')""",
                         (ids.org, ids.env, ids.run, ids.rows[step_key], action, ids.decision, ids.call)).fetchone()[0]
    db.execute("RESET ROLE")
    return verdict


def _approve(db, ids):
    db.execute("UPDATE workflow_runs SET status='running',approval_status='approved' WHERE id=%s", (ids.run,))


def _ctx(db, ids):
    return SimpleNamespace(client=_client(db), run_id=str(ids.run), org_id=str(ids.org))


def _start(db, ids, step_key: str) -> str:
    return runtime._start_step_row(_ctx(db, ids), step_id=step_key, step_index=0, step_name=step_key,
                                   step_type="invoke_tool", started_at="2026-12-12T20:00:00+00:00")


def _stage(db, ids, step_key=STEPS[2][0], action=WRITE):
    db.execute("SET request.jwt.claim.role='service_role'")
    db.execute("SET ROLE service_role")
    verdict = db.execute("SELECT stage_durable_core_handoff(%s,'qa',%s,%s,%s,'write-key')",
                         (ids.org, ids.run, step_key, action)).fetchone()[0]
    db.execute("RESET ROLE")
    return verdict


def _wait_for_lock_waiter(cluster):
    """Block until another session waits on a row lock (the losing claim)."""
    with _connect(cluster) as watch:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if watch.execute("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type='Lock'").fetchone()[0]:
                return
            time.sleep(0.05)
    raise AssertionError("the competing claim never waited on the row lock")


def _rows(db, ids):
    return db.execute("SELECT step_id, id::text, status FROM workflow_steps WHERE run_id=%s ORDER BY step_index, step_id",
                      (ids.run,)).fetchall()


@requires_pg
def test_write_runs_on_its_registered_row_and_stages(cluster):
    with _connect(cluster) as db:
        ids = _seed(db)
        _register(db, ids, STEPS[2][0], WRITE)
        _approve(db, ids)
        # The runtime runs each step on its pre-created row: same ids, no extra rows.
        assert [_start(db, ids, key) for key, _a in STEPS] == [ids.rows[key] for key, _a in STEPS]
        assert _rows(db, ids) == [(key, ids.rows[key], "running") for key, _a in STEPS]
        assert _stage(db, ids) == "staged"
        assert _stage(db, ids) == "duplicate"
        links = db.execute("SELECT step_row_id::text, decision_id FROM core_governed_decision_links").fetchall()
        assert links == [(ids.rows[STEPS[2][0]], ids.decision)]


@requires_pg
def test_insert_only_runtime_could_never_stage(cluster):
    """The previous behavior: a fresh row per node leaves the registered row pending."""
    with _connect(cluster) as db:
        ids = _seed(db)
        _register(db, ids, STEPS[2][0], WRITE)
        _approve(db, ids)
        client = _client(db)
        fresh = repository.create_step(client=client, run_id=str(ids.run), org_id=str(ids.org), step_id=STEPS[2][0],
                                       step_index=9, step_name="x", step_type="invoke_tool")
        repository.set_step_running(client, str(fresh["id"]), "2026-12-12T20:00:00+00:00")
        assert _stage(db, ids) == "rejected"
        assert db.execute("SELECT count(*) FROM core_governed_decision_links").fetchone() == (0,)


@requires_pg
def test_missing_lineage_still_refuses(cluster):
    with _connect(cluster) as db:
        ids = _seed(db)
        _approve(db, ids)
        assert _start(db, ids, STEPS[2][0]) == ids.rows[STEPS[2][0]]
        assert _stage(db, ids) == "absent"  # tool_service turns this into prepared_lineage_required


@requires_pg
def test_read_row_cannot_carry_the_write_lineage(cluster):
    with _connect(cluster) as db:
        ids = _seed(db)
        verdict = _register(db, ids, STEPS[0][0], WRITE)
        assert db.execute("SELECT count(*) FROM core_planner_step_handoffs").fetchone() == (0,), verdict
        _approve(db, ids)
        for key, _a in STEPS:
            _start(db, ids, key)
        assert _stage(db, ids) == "absent"


@requires_pg
def test_lineage_for_another_action_on_the_write_row_is_rejected_at_stage(cluster):
    with _connect(cluster) as db:
        ids = _seed(db)
        _register(db, ids, STEPS[2][0], WRITE)
        _approve(db, ids)
        _start(db, ids, STEPS[2][0])
        assert _stage(db, ids, action="freshservice.tickets.create") == "rejected"


@requires_pg
def test_concurrent_claim_has_exactly_one_winner(cluster):
    with _connect(cluster) as db:
        ids = _seed(db)
        _register(db, ids, STEPS[2][0], WRITE)
        _approve(db, ids)
    winner = _connect(cluster, autocommit=False)
    loser = _connect(cluster)
    outcome = {}
    try:
        assert _start(winner, ids, STEPS[2][0]) == ids.rows[STEPS[2][0]]  # holds the row lock, uncommitted

        def race():
            try:
                outcome["row"] = _start(loser, ids, STEPS[2][0])
            except repository.StepClaimConflict as exc:
                outcome["conflict"] = exc

        thread = threading.Thread(target=race)
        thread.start()
        _wait_for_lock_waiter(cluster)
        winner.commit()
        thread.join(timeout=10)
    finally:
        winner.close()
        loser.close()
    assert "row" not in outcome and isinstance(outcome.get("conflict"), repository.StepClaimConflict)
    with _connect(cluster) as db:
        rows = _rows(db, ids)
        assert [r for r in rows if r[0] == STEPS[2][0]] == [(STEPS[2][0], ids.rows[STEPS[2][0]], "running")]
        assert len(rows) == len(STEPS)  # the loser inserted nothing
        assert _stage(db, ids) == "staged"


@requires_pg
def test_race_loser_does_not_run_the_step(cluster, monkeypatch):
    """The runtime's own node executor: a lost claim fails the node closed, no handler call, no extra row."""
    with _connect(cluster) as db:
        ids = _seed(db)
        _approve(db, ids)
    called = []
    monkeypatch.setattr(runtime, "get_handler", lambda step_type: called.append(step_type))
    monkeypatch.setattr(runtime, "enforce_interrupt", lambda *_a, **_k: None)
    node = {"id": STEPS[2][0], "node_type": "connector",
            "config": {"action": WRITE, "connector_id": "c", "params": {"ticket_id": 42, "status": 4}}}
    graph = runtime._graph.build_execution_graph([node], [])
    winner = _connect(cluster, autocommit=False)
    loser = _connect(cluster)
    result = {}
    try:
        _start(winner, ids, STEPS[2][0])  # claimed, uncommitted

        def race():
            ctx = runtime._GraphRunContext(
                settings=SimpleNamespace(), org_id=str(ids.org), user_id="u", run_id=str(ids.run), graph=graph,
                edge_dicts=[], parameters={}, client=_client(loser), environment_name="qa", node_outputs={},
                skipped_nodes=[])
            result["node"] = runtime._execute_graph_node(ctx, STEPS[2][0], 0)

        thread = threading.Thread(target=race)
        thread.start()
        _wait_for_lock_waiter(cluster)
        winner.commit()
        thread.join(timeout=10)
    finally:
        winner.close()
        loser.close()
    assert (result["node"].halt, result["node"].error) == ("failed", "step_claim_conflict")
    assert called == []
    with _connect(cluster) as db:
        assert len(_rows(db, ids)) == len(STEPS)


@requires_pg
def test_step_without_a_precreated_row_is_inserted_as_before(cluster):
    with _connect(cluster) as db:
        ids = _seed(db)
        _approve(db, ids)
        new_id = _start(db, ids, "added-later")
        assert new_id not in ids.rows.values()
        assert db.execute("SELECT status FROM workflow_steps WHERE id=%s", (new_id,)).fetchone() == ("running",)
