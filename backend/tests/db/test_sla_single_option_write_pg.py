"""The frozen one-option SLA write dispatches without Nexus lineage (founder decision, Option A).

Real PostgreSQL ledger and the real ``stage_durable_core_handoff`` (which answers ``absent``:
nothing was attested or registered), the real worker and ``invoke_tool``; only the provider
is a recorded fixture, as in ``test_step_claim_restart_pg``. The approved run is the frozen
catalog ``sla-rescue`` Play at an exact revision: its sealed plan carries the frozen Play's
tool steps (the engine runs the write node only; the reads are other tests' subject), one
governed write, and the catalog has no other Freshservice write, so the review is not
applicable: the write is dispatched once, with one durable receipt, and a replay or a
restart adds nothing. Any other Objective or Play, one-option or not, still needs lineage.
"""
from __future__ import annotations

import copy
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

from psycopg.types.json import Jsonb

from app.services import objective_single_option
from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.workflow_approval_scope import persist_run_approval_scope
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db import test_step_claim_restart_pg as restart
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import Query
from tests.db.test_objective_receipt_outcome_pg import Client

pytestmark = requires_pg
ORG, RUN, ACTION = restart.ORG, restart.RUN, restart.ACTION
STEP = "sla-approved-status-update"  # the frozen Play's write step (Integration's step 8)
REVISION = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
WORKER_MAIN = ("import sys; from tests.db import test_step_claim_restart_pg as r; "
               f"r.STEP = {STEP!r}; r.run_worker(*sys.argv[1:])")
NODE = {**restart.NODE, "id": STEP}
READS = [
    {"id": "sla-ticket-context", "type": "invoke_tool",
     "config": {"action": "freshservice.tickets.get", "connector_id": restart.WRITE["connector_id"],
                "params": {"ticket_id": restart.TICKET, "include": "stats"}}},
    {"id": "sla-ticket-activities", "type": "invoke_tool",
     "config": {"action": "freshservice.tickets.activities", "connector_id": restart.WRITE["connector_id"],
                "params": {"ticket_id": restart.TICKET}}},
]
SLA_PLAN = {
    "steps": [*READS, {"id": STEP, "type": "invoke_tool", "config": dict(NODE["config"])}],
    "graph": {"nodes": [NODE], "edges": []},
    "_core_objective_binding": copy.deepcopy(restart.DEFINITION["_core_objective_binding"]),
}
SECOND_WRITE = {"id": "notify-1", "type": "invoke_tool",
                "config": {"action": "slack.post_message", "connector_id": "qa-slack",
                           "params": {"channel": "C1", "text": "SLA rescue"}}}
DISPOSITION = {"nexusReview": "not_applicable", "revisionId": REVISION, "playKey": "sla-rescue",
               "reason": "no_qualifying_shortlist", "basis": "frozen_sla_play_sole_governed_write",
               "stepKey": STEP, "action": ACTION, "catalogOptions": [ACTION]}


def _sealed(definition: dict, play_key: str = "sla-rescue") -> dict:
    """The plan as preparation seals it: the review disposition joins the binding when there is one."""
    sealed = copy.deepcopy(definition)
    sealed["_core_objective_binding"]["scope"] = {"org_id": ORG, "revision_id": REVISION, "play_key": play_key}
    review = objective_single_option.plan_review_disposition(sealed, ACTION)
    if review is not None:
        sealed["_core_objective_binding"]["review"] = review
    return sealed


def _seed_without_lineage(db, definition=None) -> str:
    """The approved run as the execute route leaves it on the SLA plan: no attestation, no handoff."""
    definition = _sealed(SLA_PLAN) if definition is None else definition
    receipt._seed(db)
    db.execute("UPDATE workflow_steps SET step_id=%s WHERE run_id=%s", (STEP, RUN))
    db.execute("ALTER TABLE fixture_tickets ADD COLUMN writes int NOT NULL DEFAULT 0")
    db.execute("""ALTER TABLE workflow_steps ADD COLUMN IF NOT EXISTS started_at timestamptz,
        ADD COLUMN IF NOT EXISTS completed_at timestamptz, ADD COLUMN IF NOT EXISTS input_snapshot jsonb,
        ADD COLUMN IF NOT EXISTS output_snapshot jsonb, ADD COLUMN IF NOT EXISTS logs text,
        ADD COLUMN IF NOT EXISTS error_code text, ADD COLUMN IF NOT EXISTS error_message text,
        ADD COLUMN IF NOT EXISTS is_retryable boolean""")
    db.execute("""ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS completed_at timestamptz,
        ADD COLUMN IF NOT EXISTS error_message text, ADD COLUMN IF NOT EXISTS duration_ms bigint""")
    db.execute("UPDATE workflow_runs SET definition_snapshot=%s WHERE id=%s", (Jsonb(definition), RUN))
    row, = db.execute("SELECT id::text FROM workflow_steps WHERE run_id=%s AND step_id=%s", (RUN, STEP)).fetchone()
    persist_run_approval_scope(SimpleNamespace(table=lambda name: Query(db, name, lambda: None)), RUN, definition)
    db.execute("UPDATE workflow_runs SET status='running', approval_status='approved' WHERE id=%s", (RUN,))
    assert _counts(db) == {"handoffs": 0, "attestations": 0, "links": 0}
    return row


def _counts(db) -> dict[str, int]:
    one = lambda sql: db.execute(sql).fetchone()[0]
    return {"handoffs": one("SELECT count(*) FROM core_planner_step_handoffs"),
            "attestations": one("SELECT count(*) FROM nexus_model_call_attestations"),
            "links": one("SELECT count(*) FROM core_governed_decision_links")}


def _run(pg, tmp_path, name, stage="restart"):
    """One worker in this process; returns its RPC trace and every disposition it decided."""
    seen: list = []
    real = objective_single_option.sole_option_disposition

    def spy(*args, **kwargs):
        seen.append(real(*args, **kwargs))
        return seen[-1]

    trace = tmp_path / f"{name}.jsonl"
    with patch.object(objective_single_option, "sole_option_disposition", side_effect=spy), \
            patch.object(restart, "STEP", STEP):
        restart.run_worker(pg.host, str(pg.port), stage, "", str(trace))
    return [tuple(t[:3]) for t in restart._trace(trace)], seen


DISPATCHED = [
    ("stage_durable_core_handoff", None, "absent"),
    ("claim_approved_autonomous_write", None, "claimed"),
    ("bind_write_recovery_context", None, "bound"),
    ("reverify_sealed_write", None, ACTION),
    ("commit_run_write_dispatch", None, "committed"),
]


def test_the_sole_sla_write_dispatches_once_without_lineage_and_replays_inertly(tmp_path):
    with pg_cluster(*receipt._schema()) as pg, restart._connect(pg.host, pg.port) as db:
        _seed_without_lineage(db)
        rpcs, seen = _run(pg, tmp_path, "worker1")
        assert rpcs[:5] == DISPATCHED, rpcs
        assert seen == [DISPOSITION]
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        settled = committed_run_receipt(Client(db), ORG, RUN, ACTION)
        assert settled is not None
        assert [r[1] for r in restart._receipts(db)] == ["completed"]
        assert _counts(db) == {"handoffs": 0, "attestations": 0, "links": 0}

        # Redelivered twice: the receipt replays; no effect, receipt or lineage is added.
        for name in ("worker2", "worker3"):
            rpcs, _ = _run(pg, tmp_path, name)
            assert rpcs[:2] == [("stage_durable_core_handoff", None, "absent"),
                                ("claim_approved_autonomous_write", None, "replay")], rpcs
            # Anything after the replay is a read-back only: nothing is bound, dispatched or settled again.
            assert {t[0] for t in rpcs[2:]} <= {"provider_read"}, rpcs
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert committed_run_receipt(Client(db), ORG, RUN, ACTION) == settled
        assert _counts(db) == {"handoffs": 0, "attestations": 0, "links": 0}


def test_killed_after_the_effect_the_restart_reconciles_the_same_receipt_once(tmp_path):
    with pg_cluster(*receipt._schema()) as pg, restart._connect(pg.host, pg.port) as db:
        _seed_without_lineage(db)
        marker, trace = tmp_path / "applied", tmp_path / "worker1.jsonl"
        proc = subprocess.Popen([sys.executable, "-c", WORKER_MAIN, pg.host, str(pg.port),
                                 "kill_after_effect", str(marker), str(trace)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 60
            while not marker.exists():
                if proc.poll() is not None:
                    raise AssertionError("worker 1 exited before the kill: " + proc.communicate()[1][-4000:])
                assert time.monotonic() < deadline, "worker 1 never reached the provider"
                time.sleep(0.05)
        finally:
            proc.kill()
            proc.communicate(timeout=10)
        assert [tuple(t[:3]) for t in restart._trace(trace)] == DISPATCHED
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        (receipt_id, status, _), = restart._receipts(db)
        assert status == "in_progress"

        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        rpcs, _ = _run(pg, tmp_path, "worker2")
        assert rpcs[:2] == [("stage_durable_core_handoff", None, "absent"), restart.CLAIM_RECONCILE[:3]], rpcs
        assert ("reconcile_write_invoke_idempotency", "completed", "reconciled") in rpcs, rpcs
        assert not restart.NEVER_AFTER_KILL & {t[0] for t in rpcs}, rpcs
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert restart._receipts(db) == [(receipt_id, "completed", "reconciliation")]
        assert committed_run_receipt(Client(db), ORG, RUN, ACTION) is not None
        assert _counts(db) == {"handoffs": 0, "attestations": 0, "links": 0}


def test_a_plan_with_a_second_governed_write_still_needs_lineage(tmp_path):
    definition = _sealed({**SLA_PLAN, "steps": [*SLA_PLAN["steps"], SECOND_WRITE]})
    assert "review" not in definition["_core_objective_binding"]
    with pg_cluster(*receipt._schema()) as pg, restart._connect(pg.host, pg.port) as db:
        _seed_without_lineage(db, definition)
        rpcs, seen = _run(pg, tmp_path, "worker1")
        assert rpcs == [("stage_durable_core_handoff", None, "absent")], rpcs
        assert seen == [None]
        assert db.execute("SELECT writes FROM fixture_tickets").fetchone() == (0,)
        assert restart._receipts(db) == []
        assert committed_run_receipt(Client(db), ORG, RUN, ACTION) is None
        assert _counts(db) == {"handoffs": 0, "attestations": 0, "links": 0}


def test_a_run_prepared_without_the_sealed_disposition_still_needs_lineage(tmp_path):
    """Runs prepared before this change (or any plan not sealed one-option) keep failing closed."""
    unsealed = _sealed(SLA_PLAN)
    del unsealed["_core_objective_binding"]["review"]
    with pg_cluster(*receipt._schema()) as pg, restart._connect(pg.host, pg.port) as db:
        _seed_without_lineage(db, unsealed)
        rpcs, seen = _run(pg, tmp_path, "worker1")
        assert rpcs == [("stage_durable_core_handoff", None, "absent")], rpcs
        assert seen == [None]
        assert db.execute("SELECT writes FROM fixture_tickets").fetchone() == (0,)
        assert restart._receipts(db) == []
        assert _counts(db) == {"handoffs": 0, "attestations": 0, "links": 0}


def _refused(tmp_path, definition):
    assert "review" not in definition["_core_objective_binding"]
    with pg_cluster(*receipt._schema()) as pg, restart._connect(pg.host, pg.port) as db:
        _seed_without_lineage(db, definition)
        rpcs, seen = _run(pg, tmp_path, "worker1")
        assert rpcs == [("stage_durable_core_handoff", None, "absent")], rpcs
        assert seen == [None]
        assert db.execute("SELECT writes FROM fixture_tickets").fetchone() == (0,)
        assert restart._receipts(db) == []
        assert _counts(db) == {"handoffs": 0, "attestations": 0, "links": 0}


def test_an_unrelated_one_option_objective_on_another_play_still_needs_lineage(tmp_path):
    """Same single Freshservice write and catalog, but not the frozen SLA Play: refused."""
    _refused(tmp_path, _sealed(SLA_PLAN, play_key="stale-ticket-recovery"))


def test_a_one_option_plan_that_is_not_the_frozen_sla_plan_still_needs_lineage(tmp_path):
    """The SLA Play key with an edited plan (the write alone, no frozen reads): refused."""
    edited = {**SLA_PLAN, "steps": [s for s in SLA_PLAN["steps"] if s["id"] == STEP]}
    _refused(tmp_path, _sealed(edited))
