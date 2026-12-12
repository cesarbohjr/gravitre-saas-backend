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
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.tool_types import ToolOutcomeUncertainError
from app.services.workflow_approval_scope import persist_run_approval_scope
from app.workflows import execution_engine_runtime as runtime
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


def run_worker(host: str, port: str, stage: str, marker: str, trace: str) -> bool:
    """One workflow worker process. ``stage='kill_after_effect'`` blocks after the provider applies the write."""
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
        return {}

    def read_ticket(ctx, read_action, params):
        status, = db.execute("SELECT status FROM fixture_tickets WHERE id=%s", (TICKET,)).fetchone()
        return worker.NormalizedResult(success=True, action=read_action, data={"ticket": {"id": TICKET, "status": status}})

    with ExitStack() as stack:
        for target, kwargs in (
            ("app.workers.workflow_worker.get_supabase_client", {"return_value": client}),
            ("app.workers.workflow_worker.get_run_with_steps", {"return_value": run}),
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
            ("app.services.execution_outcome.finalize_execution_outcome", {}),
            ("app.workers.workflow_queue.assert_current_workflow_claim_live", {}),
        ):
            stack.enter_context(patch(target, **kwargs))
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
    db.execute("UPDATE workflow_runs SET status='running', approval_status='approved' WHERE id=%s", (RUN,))
    return row


def _trace(path: Path) -> list[tuple]:
    return [tuple(json.loads(line)) for line in path.read_text().splitlines()] if path.exists() else []


def test_claim_left_running_across_kill_and_restart_keeps_effect_and_receipt_singular(tmp_path, monkeypatch):
    with pg_cluster(*receipt._schema()) as pg, _connect(pg.host, pg.port) as db:
        registered = _seed(db)
        marker, trace1, trace2 = tmp_path / "applied", tmp_path / "worker1.jsonl", tmp_path / "worker2.jsonl"

        # 1. Worker 1 claims the registered row, stages, dispatches, the provider applies; then it is killed.
        proc = subprocess.Popen(
            [sys.executable, "-c", WORKER_MAIN, pg.host, str(pg.port), "kill_after_effect", str(marker), str(trace1)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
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
        # Killed after the provider applied, before any settle.
        assert [tuple(t[:3]) for t in _trace(trace1)] == [
            ("stage_durable_core_handoff", None, "staged"),
            ("claim_approved_autonomous_write", None, "claimed"),
            ("bind_write_recovery_context", None, "bound"),
            ("reverify_sealed_write", None, ACTION),
            ("commit_run_write_dispatch", None, "committed"),
        ]
        # The interrupted claim: the registered row is still running, the reservation still held.
        steps = db.execute("SELECT id::text, status FROM workflow_steps WHERE step_id=%s ORDER BY started_at NULLS LAST",
                           (STEP,)).fetchall()
        assert steps == [(registered, "running")], steps
        (receipt_id, status, committed), = db.execute(
            "SELECT id::text, status, dispatch_committed_at IS NOT NULL FROM write_invoke_idempotency").fetchall()
        assert (status, committed) == ("in_progress", True)
        assert db.execute("SELECT step_row_id::text FROM core_governed_decision_links").fetchall() == [(registered,)]

        # 2. The lease lapses; worker 2 runs the same job on the same ledger.
        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        run_worker(pg.host, str(pg.port), "restart", "", str(trace2))
        observed = {
            "worker2_rpcs": _trace(trace2),
            "steps": db.execute("SELECT id::text, status, error_code FROM workflow_steps WHERE step_id=%s "
                                "ORDER BY started_at NULLS LAST", (STEP,)).fetchall(),
            "receipts": db.execute("SELECT id::text, status, result->>'settlement' FROM write_invoke_idempotency").fetchall(),
            "run": db.execute("SELECT status FROM workflow_runs WHERE id=%s", (RUN,)).fetchone(),
            "links": db.execute("SELECT step_row_id::text FROM core_governed_decision_links").fetchall(),
        }
        (tmp_path / "observed.json").write_text(json.dumps(observed, indent=2, default=str))

        client = Client(db)

        # Effect singular: the restart never called the provider again.
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        # Lineage singular: the registered row is still the killed claim's, so the restart's staging
        # matches the handoff worker 1 staged (same deterministic write key) instead of staging another.
        assert observed["links"] == [(registered,)]
        rpcs = [tuple(t) for t in observed["worker2_rpcs"]]
        assert rpcs == [("stage_durable_core_handoff", None, "duplicate", None),
                        ("claim_approved_autonomous_write", None, "blocked", "reconciliation_required")], rpcs
        # Receipt singular: the same reservation, now uncertain; nothing attests the write yet.
        assert observed["receipts"] == [(receipt_id, "uncertain", None)], observed
        assert committed_run_receipt(client, ORG, RUN, ACTION) is None
        # The killed claim's row stays as the record of the interrupted attempt; the restart could not claim
        # it (not pending), inserted its own row as before, and failed it closed.
        restarted = observed["steps"][1][0]
        assert observed["steps"] == [(registered, "running", None), (restarted, "failed", "step_failed")], observed

        # First unmet prerequisite: the restart's refusal (write_idempotency_blocked, reconciliation_required)
        # is not an ambiguous write failure to the runtime, so its reconciliation is not reached and the
        # receipt stays unsettled. A redelivered job changes nothing.
        trace3 = tmp_path / "worker3.jsonl"
        run_worker(pg.host, str(pg.port), "restart", "", str(trace3))
        assert [tuple(t[:3]) for t in _trace(trace3)] == [("stage_durable_core_handoff", None, "duplicate"),
                                                         ("claim_approved_autonomous_write", None, "blocked")]
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert db.execute("SELECT id::text, status FROM write_invoke_idempotency").fetchall() == [(receipt_id, "uncertain")]

        # 3. The runtime's own reconciliation (what it runs on an ambiguous write failure, driven by hand as
        # test_receipt_finalization_restart_pg does) reads the ticket back and settles that same receipt once.
        def read_ticket(ctx, read_action, params):
            status, = db.execute("SELECT status FROM fixture_tickets WHERE id=%s", (TICKET,)).fetchone()
            return worker.NormalizedResult(success=True, action=read_action,
                                           data={"ticket": {"id": TICKET, "status": status}})
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", read_ticket)
        runtime_ctx = SimpleNamespace(
            settings=SimpleNamespace(write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
                                     private_connector_runtime_enabled=False,
                                     nexus_durable_core_handoff_enabled=True),
            org_id=ORG, user_id=receipt.REVIEWER, run_id=RUN, environment_name="acceptance", parameters={},
            client=LedgerClient(db, pg.host, str(pg.port), tmp_path / "reconcile.jsonl"))
        config = {"action": ACTION, "params": dict(WRITE)}
        unconfirmed = ToolOutcomeUncertainError("the killed worker never settled the write", details={
            "action": ACTION, "params": dict(WRITE), "requires_reconciliation": True})
        recon = runtime._reconcile_step(runtime_ctx, step_type="invoke_tool", config=config, exc=unconfirmed)
        assert recon.state == "applied", recon.as_dict()
        output = runtime._reconciled_step_output(runtime_ctx, recon, config, {}, unconfirmed)
        assert output["receipt_settlement"] == "settled"
        assert db.execute("SELECT id::text, status, result->>'settlement' FROM write_invoke_idempotency"
                          ).fetchall() == [(receipt_id, "completed", "reconciliation")]
        settled = committed_run_receipt(client, ORG, RUN, ACTION)
        assert settled is not None
        assert runtime._reconciled_step_output(runtime_ctx, recon, config, {}, unconfirmed)["receipt_settlement"] != "settled"

        # 4. A restart after settlement replays the receipt: same lineage, same receipt, no second write.
        trace4 = tmp_path / "worker4.jsonl"
        run_worker(pg.host, str(pg.port), "restart", "", str(trace4))
        assert [tuple(t[:3]) for t in _trace(trace4)] == [("stage_durable_core_handoff", None, "duplicate"),
                                                         ("claim_approved_autonomous_write", None, "replay")]
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert db.execute("SELECT id::text, status FROM write_invoke_idempotency").fetchall() == [(receipt_id, "completed")]
        assert committed_run_receipt(client, ORG, RUN, ACTION) == settled
        assert db.execute("SELECT step_row_id::text FROM core_governed_decision_links").fetchall() == [(registered,)]
