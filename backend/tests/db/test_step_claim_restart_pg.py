"""M1 recovery: a legitimate step claim left ``running`` across a worker kill and restart.

The normal disposable worker recovery path, on one PostgreSQL ledger:

1. Lineage is registered on the governed write's pre-created ``pending`` row
   (the attestor and registration RPCs stand in for Nexus's reviewer).
2. Worker 1 runs the real ``process_workflow_run_job`` -> ``execute_workflow_steps``
   -> graph runtime. The runtime claims the registered row (C2); ``invoke_tool``
   stages the observed handoff, takes the ledger reservation, binds recovery
   context, commits dispatch and calls the provider. The provider applies the
   write, then the worker process is killed before anything settles.
3. The lease lapses and worker 2 runs the same job on the same ledger, with the
   established retry and refusal rules unchanged.

Observed, not assumed:

* the provider effect stays singular (one write across kill, restart and redelivery);
* the receipt stays singular: one reservation, which the restart marks ``uncertain``
  (``reconciliation_required``) and never re-dispatches;
* lineage stays singular: the killed claim's registered row is still ``running``,
  so the restart's staging returns ``duplicate`` for the same deterministic write key;
* the killed claim's row is left as the record of the interrupted attempt; the
  restart inserts its own row (the registered one is not ``pending``) and fails it closed.

First unmet prerequisite: the restart's refusal (``write_idempotency_blocked``) is
not an ambiguous write failure to the runtime, so its reconciliation is not reached
and the receipt stays unsettled until something runs it. Driving that same
reconciliation by hand (as ``test_receipt_finalization_restart_pg`` does) settles
the one receipt once, and the next restart replays it.

Fixture boundary: the Freshservice provider is a local ticket table whose write
counter survives the kill, the provider read-back reads that table, and only the
Supabase transport is simulated. Lineage registration stands in for the Nexus
reviewer contract (C1, owned by Nexus). Nothing here certifies a live provider.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from contextlib import ExitStack
from datetime import UTC
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.workflow_approval_scope import persist_run_approval_scope
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import ENV, Query
from tests.db.test_objective_receipt_outcome_pg import Client

pytestmark = requires_pg
WORKER_MAIN = "import sys; from tests.db.test_step_claim_restart_pg import run_worker; run_worker(*sys.argv[1:])"
ORG, RUN, ACTION, TICKET = receipt.ORG, receipt.RUN, receipt.ACTION, receipt.TICKET
STEP = "write-1"
WRITE = dict(receipt.WRITE)
DECISION, CALL = str(uuid4()), str(uuid4())
NODE = {"id": STEP, "node_type": "connector", "label": "Approved status update",
        "config": {"action": ACTION, "connector_id": WRITE["connector_id"],
                   "params": {"ticket_id": WRITE["ticket_id"], "status": WRITE["status"]}}}
DEFINITION = {
    "steps": [{"id": STEP, "type": "invoke_tool", "config": dict(NODE["config"])}],
    "graph": {"nodes": [NODE], "edges": []},
    # A prepared Objective: lineage is required (``absent`` refuses) and the sealed write is re-verified
    # before dispatch. The re-verification is a provider call, so it is the recorded fixture below.
    "_core_objective_binding": {"version": 1, "action": ACTION, "arguments": dict(WRITE)},
}
# The account the recorded re-verification reports; the receipt binds it as the approved measurement source.
ACCOUNT = "fixture-msp"
SOURCE = {"connector_id": WRITE["connector_id"], "environment": "acceptance", "account": ACCOUNT,
          "record_id": str(TICKET)}


def _connect(host, port):
    return psycopg.connect(host=host, port=port, user="postgres", dbname="postgres", autocommit=True)


class LedgerClient:
    """Supabase stand-in: tables through the Query adapter, RPCs as service_role on the same database."""

    def __init__(self, db, host, port, trace: Path):
        self.db, self.host, self.port, self.trace = db, host, port, trace

    def table(self, name):
        return Query(self.db, name, lambda: None)

    def rpc(self, name, args):
        client = self

        class Call:
            def execute(self):
                if name in {"stage_durable_core_handoff", "claim_approved_autonomous_write", "commit_run_write_dispatch",
                            "bind_write_recovery_context", "finalize_write_invoke_idempotency"}:
                    data = worker.SqlRpc(client.host, client.port, name, args).execute().data
                elif name == "reconcile_write_invoke_idempotency":
                    data = client.db.execute("SELECT public.reconcile_write_invoke_idempotency(%s,%s,%s,%s)", (
                        args["p_org_id"], args["p_key"], args["p_status"], Jsonb(args["p_result"]))).fetchone()[0]
                else:
                    raise AssertionError("unexpected RPC: " + name)
                verdict = data.get("outcome") if isinstance(data, dict) else data
                with client.trace.open("a") as out:
                    out.write(json.dumps([name, args.get("p_status"), verdict, data.get("reason")
                                          if isinstance(data, dict) else None]) + "\n")
                return SimpleNamespace(data=data)
        return Call()


def run_worker(host: str, port: str, stage: str, marker: str, trace: str, readback: str = "full",
               finalizer: str = "stub") -> bool:
    """One workflow worker process. ``stage='kill_after_effect'`` blocks after the provider applies the write.

    ``readback='incomplete'``: the provider read-back answers without the ticket's status.
    """
    from app.config import Settings
    from app.services import tool_service
    from app.workers.workflow_queue import WorkflowRunJob
    from app.workers.workflow_worker import process_workflow_run_job

    db = _connect(host, port)
    client = LedgerClient(db, host, port, Path(trace))
    # Synthetic, never-contacted Supabase values; the flag is on here only, as the M1 run sets it.
    settings = Settings(
        supabase_url="http://supabase.invalid", supabase_anon_key="fixture", supabase_service_role_key="fixture",
        supabase_jwt_secret="fixture-secret-for-tests-only-0000000000", write_authority_mode="enforce",
        write_invoke_idempotency_enabled=True, private_connector_runtime_enabled=False,
        nexus_durable_core_handoff_enabled=True)
    run = db.execute("SELECT status, triggered_by::text, definition_snapshot, parameters, environment, workflow_id::text "
                     "FROM workflow_runs WHERE id=%s", (RUN,)).fetchone()
    run = dict(zip(("status", "triggered_by", "definition_snapshot", "parameters", "environment", "workflow_id"), run),
               id=RUN)

    def provider(ctx, args):
        assert ctx.run_id == RUN and ctx.step_id == STEP and args["ticket_id"] == TICKET
        with _connect(host, port) as own:  # committed before the kill, like the real provider
            own.execute("UPDATE fixture_tickets SET status=%s, writes=writes+1 WHERE id=%s", (args["status"], TICKET))
        if stage == "kill_after_effect":
            Path(marker).write_text("provider applied")
            while True:
                time.sleep(0.1)
        return worker.NormalizedResult(success=True, action=ACTION, data={"ticket": {"id": TICKET, "status": 4}})

    def reverify(ctx, params, binding):
        with Path(trace).open("a") as out:
            out.write(json.dumps(["reverify_sealed_write", None, binding["action"], None]) + "\n")
        # The verified scope verify_freshservice_write_binding returns: the sealed connector, the
        # account the provider reported and the sealed ticket.
        return {"connector_id": binding["arguments"]["connector_id"], "account": ACCOUNT,
                "ticket_id": int(binding["arguments"]["ticket_id"])}

    def read_ticket(ctx, read_action, params):
        status, = db.execute("SELECT status FROM fixture_tickets WHERE id=%s", (TICKET,)).fetchone()
        with Path(trace).open("a") as out:
            out.write(json.dumps(["provider_read", None, read_action, readback]) + "\n")
        ticket = {"id": TICKET, "status": status} if readback == "full" else {"id": TICKET}
        return worker.NormalizedResult(success=True, action=read_action, data={"ticket": ticket})

    with ExitStack() as stack:
        for target, kwargs in (
            ("app.workers.workflow_worker.get_supabase_client", {"return_value": client}),
            ("app.services.canvas_write_gate.bind_f1_write_hmac_context",
             {"side_effect": lambda **k: (k["tool_ctx"], k["params"])}),
            ("app.services.sealed_read_execution.bind_read_preflight",
             {"side_effect": lambda ctx, act, params, **kw: (ctx, params, None)}),
            ("app.services.sealed_read_execution.invoke_compiled_read", {"side_effect": read_ticket}),
            ("app.services.managed_service_desk_tools.verify_freshservice_write_binding", {"side_effect": reverify}),
            ("app.services.write_success_verification.schedule_write_success_verification", {"return_value": None}),
            ("app.services.conversation_write_guard.assert_org_write_allowed", {}),
            ("app.services.agent_interrupt_service.enforce_interrupt", {}),
            ("app.workflows.execution_engine_runtime.enforce_interrupt", {}),
            ("app.services.write_preflight.enforce_invoke_write_preflight",
             {"side_effect": lambda ctx, act, params: params}),
            ("app.services.hipaa_service.enforce_hipaa_for_tool_invoke", {}),
            ("app.services.agent_guardrail_limits.enforce_agent_guardrail_limits", {}),
            ("app.services.compensation_service.should_track_compensation", {"return_value": False}),
            ("app.workers.workflow_queue.assert_current_workflow_claim_live", {}),
            # The fixture org's authority; the fence itself re-checks it against the ledger rows.
            ("app.services.run_dispatch_authority.current_dispatch_authority",
             {"side_effect": lambda *_a, **_k: worker.fixture_authority()}),
        ):
            stack.enter_context(patch(target, **kwargs))
        if finalizer == "stub":
            stack.enter_context(patch("app.services.execution_outcome.finalize_execution_outcome"))
        stack.enter_context(patch.object(tool_service, "_resolve_tool_executor", return_value=provider))
        stack.enter_context(patch.object(tool_service, "assert_agent_tool_permission"))
        stack.enter_context(patch.object(tool_service, "_write_tool_audit"))
        job = WorkflowRunJob(run_id=RUN, org_id=ORG, workflow_id=run["workflow_id"])
        return process_workflow_run_job(settings, json.dumps(job.__dict__))


def _seed(db) -> str:
    """The approved run as the execute route leaves it: one pre-created pending row, lineage registered on it."""
    receipt._seed(db)
    db.execute("ALTER TABLE fixture_tickets ADD COLUMN writes int NOT NULL DEFAULT 0")
    # The step and run columns the graph runtime writes when it settles a step and finalizes the run.
    db.execute("""ALTER TABLE workflow_steps ADD COLUMN IF NOT EXISTS started_at timestamptz,
        ADD COLUMN IF NOT EXISTS completed_at timestamptz, ADD COLUMN IF NOT EXISTS input_snapshot jsonb,
        ADD COLUMN IF NOT EXISTS output_snapshot jsonb, ADD COLUMN IF NOT EXISTS logs text,
        ADD COLUMN IF NOT EXISTS error_code text, ADD COLUMN IF NOT EXISTS error_message text,
        ADD COLUMN IF NOT EXISTS is_retryable boolean""")
    db.execute("""ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS completed_at timestamptz,
        ADD COLUMN IF NOT EXISTS error_message text, ADD COLUMN IF NOT EXISTS duration_ms bigint""")
    db.execute("UPDATE workflow_runs SET definition_snapshot=%s WHERE id=%s", (Jsonb(DEFINITION), RUN))
    row, = db.execute("SELECT id::text FROM workflow_steps WHERE run_id=%s AND step_id=%s", (RUN, STEP)).fetchone()
    db.execute("SET request.jwt.claim.role='service_role'")
    db.execute("INSERT INTO model_calls(id,org_id,task_type,provider,model_name) "
               "VALUES(%s,%s,'decision_reasoning','fixture','model')", (CALL, ORG))
    db.execute("SET ROLE gravitre_model_attestor")
    assert db.execute("SELECT attest_nexus_moderated_model_call(%s,%s,%s,%s,'model','fixture','rec',%s)",
                      (CALL, ORG, ENV, DECISION, ACTION)).fetchone() == (True,)
    db.execute("SET ROLE service_role")
    verdict, = db.execute("""SELECT register_nexus_observed_handoff(%s,%s,'acceptance',%s,%s,%s,%s,
                          'model-selector','v1','seg','llm:fast',%s,'model','fixture','rec')""",
                          (ORG, ENV, RUN, row, ACTION, DECISION, CALL)).fetchone()
    db.execute("RESET ROLE")
    assert db.execute("SELECT step_row_id::text FROM core_planner_step_handoffs").fetchall() == [(row,)], verdict
    # Approval as the approve route records it: the sealed scope, then the run starts.
    persist_run_approval_scope(SimpleNamespace(table=lambda name: Query(db, name, lambda: None)), RUN, DEFINITION)
    receipt.approve_directly(db)
    return row


def _trace(path: Path) -> list[tuple]:
    return [tuple(json.loads(line)) for line in path.read_text().splitlines()] if path.exists() else []


def _kill_after_effect(pg, db, tmp_path) -> tuple[str, str]:
    """Worker 1 claims the registered row, stages, dispatches; the provider applies; the process is killed."""
    registered = _seed(db)
    marker, trace = tmp_path / "applied", tmp_path / "worker1.jsonl"
    proc = subprocess.Popen([sys.executable, "-c", WORKER_MAIN, pg.host, str(pg.port), "kill_after_effect",
                             str(marker), str(trace)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 60
        while not marker.exists():
            if proc.poll() is not None:
                raise AssertionError("worker 1 exited before the controlled kill: " + proc.communicate()[1][-4000:])
            assert time.monotonic() < deadline, "worker 1 never reached the provider"
            time.sleep(0.05)
        proc.kill()
        proc.communicate(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate(timeout=10)
    assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
    # Killed after the provider applied, before any settle. A prepared write binds its recovery
    # context once, after re-verification, so the observed source is on the fenced receipt before dispatch.
    assert [tuple(t[:3]) for t in _trace(trace)] == [
        ("stage_durable_core_handoff", None, "staged"),
        ("claim_approved_autonomous_write", None, "claimed"),
        ("reverify_sealed_write", None, ACTION),
        ("bind_write_recovery_context", None, "bound"),
        ("commit_run_write_dispatch", None, "committed"),
    ]
    # The approved source survives the kill on the receipt itself, not only in worker memory.
    assert db.execute("SELECT connector_id, original_args->'_approved_measurement_source' "
                      "FROM write_invoke_idempotency").fetchall() == [(WRITE["connector_id"], SOURCE)]
    # The interrupted claim: the registered row is still running, the reservation still held.
    assert db.execute("SELECT id::text, status FROM workflow_steps WHERE step_id=%s", (STEP,)).fetchall() == [
        (registered, "running")]
    (receipt_id, status, committed), = db.execute(
        "SELECT id::text, status, dispatch_committed_at IS NOT NULL FROM write_invoke_idempotency").fetchall()
    assert (status, committed) == ("in_progress", True)
    assert _links(db) == [(registered,)]
    return registered, receipt_id


def _links(db):
    return db.execute("SELECT step_row_id::text FROM core_governed_decision_links").fetchall()


def _receipts(db):
    return db.execute("SELECT id::text, status, result->>'settlement' FROM write_invoke_idempotency").fetchall()


def _restart_steps(db, registered):
    """The rows the restarts inserted (the registered row stays the killed claim's record)."""
    rows = db.execute("SELECT id::text, status, error_code FROM workflow_steps WHERE step_id=%s "
                      "ORDER BY started_at NULLS LAST, id", (STEP,)).fetchall()
    assert [r for r in rows if r[0] == registered] == [(registered, "running", None)], rows
    return [r[1:] for r in rows if r[0] != registered]


def _restart(pg, tmp_path, name, readback="full"):
    trace = tmp_path / f"{name}.jsonl"
    run_worker(pg.host, str(pg.port), "restart", "", str(trace), readback)
    return [tuple(t) for t in _trace(trace)]


STAGE_DUPLICATE = ("stage_durable_core_handoff", None, "duplicate", None)
CLAIM_RECONCILE = ("claim_approved_autonomous_write", None, "blocked", "reconciliation_required")
READ_BACK = ("provider_read", None, "freshservice.tickets.get")
NEVER_AFTER_KILL = {"bind_write_recovery_context", "reverify_sealed_write", "commit_run_write_dispatch",
                    "finalize_write_invoke_idempotency"}


def test_restart_reconciles_the_killed_claims_receipt_once(tmp_path):
    with pg_cluster(*receipt._schema()) as pg, _connect(pg.host, pg.port) as db:
        registered, receipt_id = _kill_after_effect(pg, db, tmp_path)
        client = Client(db)

        # The lease lapses; worker 2 runs the same job. The claim's typed reconciliation-required verdict
        # takes the runtime's existing reconciliation branch: verified read-back, then the same receipt settles.
        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        rpcs = _restart(pg, tmp_path, "worker2")
        assert rpcs[:2] == [STAGE_DUPLICATE, CLAIM_RECONCILE], rpcs
        assert READ_BACK in [t[:3] for t in rpcs], rpcs
        assert [t[:3] for t in rpcs if t[0] == "reconcile_write_invoke_idempotency"] == [
            ("reconcile_write_invoke_idempotency", "completed", "reconciled")], rpcs
        assert not NEVER_AFTER_KILL & {t[0] for t in rpcs}, rpcs
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert _receipts(db) == [(receipt_id, "completed", "reconciliation")]
        settled = committed_run_receipt(client, ORG, RUN, ACTION)
        assert settled is not None
        # The reconciled receipt still carries the source bound before the killed dispatch.
        assert settled["source"] == SOURCE
        assert _restart_steps(db, registered) == [("completed", None)]
        assert _links(db) == [(registered,)]

        # Repeated delivery: the write step completed, so a redelivered job does not execute it again
        # (S2 G3-5: completed steps keep their recorded outputs): no ledger call, effect, receipt or lineage.
        for name in ("worker3", "worker4"):
            assert _restart(pg, tmp_path, name) == []
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert _receipts(db) == [(receipt_id, "completed", "reconciliation")]
        assert committed_run_receipt(client, ORG, RUN, ACTION) == settled
        assert _links(db) == [(registered,)]


def test_incomplete_readback_cannot_settle_the_receipt(tmp_path):
    with pg_cluster(*receipt._schema()) as pg, _connect(pg.host, pg.port) as db:
        registered, receipt_id = _kill_after_effect(pg, db, tmp_path)
        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        for name in ("worker2", "worker3"):
            rpcs = _restart(pg, tmp_path, name, readback="incomplete")
            assert rpcs[:2] == [STAGE_DUPLICATE, CLAIM_RECONCILE], rpcs
            assert ("provider_read", None, "freshservice.tickets.get", "incomplete") in rpcs, rpcs
            assert not (NEVER_AFTER_KILL | {"reconcile_write_invoke_idempotency"}) & {t[0] for t in rpcs}, rpcs
        # Still one write, the same receipt left uncertain, nothing attests it; the steps fail closed as uncertain.
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert _receipts(db) == [(receipt_id, "uncertain", None)]
        assert committed_run_receipt(Client(db), ORG, RUN, ACTION) is None
        assert _restart_steps(db, registered) == [("failed", "outcome_uncertain"), ("failed", "outcome_uncertain")]
        assert _links(db) == [(registered,)]


def test_generic_refusal_neither_reconciles_nor_dispatches(tmp_path):
    """Control: while the killed worker's lease is live the claim is a plain in-flight refusal."""
    with pg_cluster(*receipt._schema()) as pg, _connect(pg.host, pg.port) as db:
        registered, receipt_id = _kill_after_effect(pg, db, tmp_path)
        rpcs = _restart(pg, tmp_path, "worker2")
        assert rpcs == [STAGE_DUPLICATE, ("claim_approved_autonomous_write", None, "blocked", None)], rpcs
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert [r[:2] for r in _receipts(db)] == [(receipt_id, "in_progress")]
        assert _restart_steps(db, registered) == [("failed", "step_failed")]
        assert _links(db) == [(registered,)]


def test_settled_restart_readback_status_and_operations(tmp_path):
    """Customer readback after the restart settles: the interrupted attempt is told apart, read-only.

    Runs the real execution-outcome finalizer, then reads the supported customer paths: run
    detail (``GET /api/workflows/runs/{id}``), the run observability console
    (``GET /api/runs/{id}/observability``) and the stale-run sweep's decision. The run reads
    completed and verified everywhere. The interrupted claim's row keeps its stored
    ``running`` status (staging matches it on redelivery) and gains the additive
    ``attemptDisposition='interrupted'`` with ``supersededBy`` naming the settled attempt.
    """
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routers import workflows
    from app.services import stale_run_recovery

    with pg_cluster(*receipt._schema()) as pg, _connect(pg.host, pg.port) as db:
        registered, receipt_id = _kill_after_effect(pg, db, tmp_path)
        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        trace = tmp_path / "worker2.jsonl"
        run_worker(pg.host, str(pg.port), "restart", "", str(trace), "full", "real")
        assert [tuple(t) for t in _trace(trace)] == [
            STAGE_DUPLICATE, CLAIM_RECONCILE, (*READ_BACK, "full"),
            ("reconcile_write_invoke_idempotency", "completed", "reconciled", None)]
        assert _receipts(db) == [(receipt_id, "completed", "reconciliation")]
        stored = db.execute("SELECT id::text, status FROM workflow_steps ORDER BY started_at").fetchall()

        app = FastAPI()
        app.include_router(workflows.router)
        app.include_router(workflows.runs_router)
        app.dependency_overrides.update({
            workflows.get_current_user: lambda: {"user_id": receipt.REVIEWER},
            workflows.get_org_context: lambda: ORG, workflows.get_environment_context: lambda: "acceptance",
            workflows.get_settings: lambda: SimpleNamespace()})
        client = SimpleNamespace(table=lambda name: Query(db, name, lambda: None))

        def read():
            with patch.object(workflows, "get_supabase_client", lambda _: client), \
                    patch.object(workflows, "_workflow_names_for_ids", lambda *_a: {}):  # no workflows table here
                http = TestClient(app)
                detail = http.get(f"/api/workflows/runs/{RUN}")
                console = http.get(f"/api/runs/{RUN}/observability")
            assert detail.status_code == console.status_code == 200
            return detail.json(), console.json()

        def check(detail, console):
            # Run level: completed, verified, no error, nothing in flight.
            run = detail["run"]
            assert (run["status"], run["errorMessage"]) == ("completed", None) and run["completedAt"]
            assert console["finalResult"]["status"] == "completed"
            # Step level: stored statuses unchanged; only the replaced attempt carries a disposition.
            (settled_id, _),  = [r for r in stored if r[0] != registered]
            steps = {s["id"]: s for s in detail["steps"]}
            assert {k: (v["status"], v["attemptDisposition"], v["supersededBy"]) for k, v in steps.items()} == {
                registered: ("running", "interrupted", settled_id), settled_id: ("completed", None, None)}
            assert steps[registered]["completedAt"] is None and steps[settled_id]["completedAt"]
            replay = {r["id"]: (r["status"], r["attemptDisposition"], r["supersededBy"])
                      for r in console["replay"] if r["kind"] == "step"}
            assert replay == {registered: ("running", "interrupted", settled_id),
                              settled_id: ("completed", None, None)}

        check(*read())
        rollup, = db.execute("SELECT metadata->'outcome_rollup' FROM intelligence_outcome_events "
                             "WHERE outcome_event='workflow_executed'").fetchone()
        assert {k: rollup[k] for k in ("consequential", "verified", "unverified", "status")} == {
            "consequential": 1, "verified": 1, "unverified": 0, "status": "completed"}
        run_row, = db.execute("SELECT to_jsonb(r) FROM workflow_runs r").fetchone()
        step_rows = [r for r, in db.execute("SELECT to_jsonb(s) FROM workflow_steps s").fetchall()]
        assert stale_run_recovery.decide(run_row, step_rows, now=datetime.now(UTC) + timedelta(days=1),
                                         threshold=timedelta(minutes=30),
                                         verifying_threshold=timedelta(minutes=30)) is None

        # Repeat delivery of the finished run: the worker's terminal guard repeats nothing, and the readback
        # (and every stored row) is unchanged; the readback itself wrote nothing.
        for name in ("worker3", "worker4"):
            assert _restart(pg, tmp_path, name) == []
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert _receipts(db) == [(receipt_id, "completed", "reconciliation")]
        assert _links(db) == [(registered,)]
        check(*read())
        assert db.execute("SELECT id::text, status FROM workflow_steps ORDER BY started_at").fetchall() == stored
