"""M1 governed graph recovery on a disposable PostgreSQL ledger.

Kill a real worker after its provider effect commits and before receipt
settlement. Ordinary queue redelivery must not re-enter the write handler.
The receipt-owned stale sweep may fence the expired claim, independently
read the bound source, settle the one receipt, and continue the anchored
graph from the verified step. Incomplete evidence and live leases refuse.
The provider is a local ticket table; no live-provider certification.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.workflow_approval_scope import persist_run_approval_scope
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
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
                elif name in {"reconcile_write_invoke_idempotency", "merge_workflow_run_parameters",
                              "refresh_workflow_run_projection", "journal_graph_dispatch",
                              "persist_workflow_run_outcome", "checkpoint_workflow_run_outcome",
                              "observed_recommendation_for_receipt"}:
                    # Named arguments and the actual service-role SQL, not a mocked acceptance.
                    statement = sql.SQL("SELECT public.{}({})").format(
                        sql.Identifier(name), sql.SQL(",").join(
                            sql.SQL("{}=>%s").format(sql.Identifier(k)) for k in args))
                    # RPC requests own their connection; asynchronous audit reads
                    # cannot accidentally share the service-role transaction.
                    with _connect(client.host, client.port) as rpc_db, rpc_db.transaction():
                        rpc_db.execute("SET LOCAL ROLE service_role")
                        rpc_db.execute("SET LOCAL request.jwt.claim.role='service_role'")
                        data = rpc_db.execute(statement, [
                            Jsonb(v) if isinstance(v, (dict, list)) else v for v in args.values()
                        ]).fetchone()[0]
                    if name != "reconcile_write_invoke_idempotency":
                        # Lifecycle SQL is recorded separately from the provider/receipt trace.
                        with client.trace.with_suffix(".lifecycle.jsonl").open("a") as out:
                            out.write(json.dumps([name, data]) + "\n")
                        return SimpleNamespace(data=data)
                else:
                    raise AssertionError("unexpected RPC: " + name)
                verdict = data.get("outcome") if isinstance(data, dict) else data
                with client.trace.open("a") as out:
                    out.write(json.dumps([name, args.get("p_status"), verdict, data.get("reason")
                                          if isinstance(data, dict) else None]) + "\n")
                return SimpleNamespace(data=data)
        return Call()


def run_worker(host: str, port: str, stage: str, marker: str, trace: str, readback: str = "full"):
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
        assert read_action == "freshservice.tickets.get"
        assert str(params.get("ticket_id")) == str(TICKET)
        assert params.get("connector_id") == ctx.connector_id == WRITE["connector_id"]
        status, = db.execute("SELECT status FROM fixture_tickets WHERE id=%s", (TICKET,)).fetchone()
        with Path(trace).open("a") as out:
            out.write(json.dumps(["provider_read", None, read_action, readback]) + "\n")
        ticket = {"id": TICKET, "status": status} if readback != "incomplete" else {"id": TICKET}
        if readback == "different_value":
            ticket["status"] = 2
        return worker.NormalizedResult(
            success=True, action=read_action,
            connector_id="wrong-connector" if readback == "foreign_source" else WRITE["connector_id"],
            data={"ticket": ticket})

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
        stack.enter_context(patch.object(tool_service, "_resolve_tool_executor", return_value=provider))
        stack.enter_context(patch.object(tool_service, "assert_agent_tool_permission"))
        stack.enter_context(patch.object(tool_service, "_write_tool_audit"))
        if stage == "recover":
            from app.services.stale_run_recovery import recover_stale_runs

            # No queue infrastructure in this disposable SQL test. Exercise the
            # production inline continuation through the actual worker handler.
            stack.enter_context(patch("app.workers.workflow_dispatch.try_enqueue_workflow_run_sync",
                                      return_value=False))
            return recover_stale_runs(client, threshold_minutes=5, dry_run=False, settings=settings)
        job = WorkflowRunJob(run_id=RUN, org_id=ORG, workflow_id=run["workflow_id"])
        return process_workflow_run_job(settings, json.dumps(job.__dict__))


def _schema():
    from tests.master_qa.canonical_pg_repository import CANONICAL_PROJECTION_SCHEMA

    return (*receipt._schema(),
            """ALTER TABLE workflow_steps ADD COLUMN created_at timestamptz DEFAULT now(),
                ADD COLUMN started_at timestamptz, ADD COLUMN completed_at timestamptz,
                ADD COLUMN input_snapshot jsonb, ADD COLUMN output_snapshot jsonb, ADD COLUMN logs text,
                ADD COLUMN error_code text, ADD COLUMN error_message text, ADD COLUMN is_retryable boolean;
                ALTER TABLE workflow_runs ADD COLUMN created_at timestamptz DEFAULT now(),
                ADD COLUMN completed_at timestamptz, ADD COLUMN error_message text, ADD COLUMN duration_ms bigint;
                GRANT SELECT, UPDATE ON workflow_runs, workflow_steps TO service_role;
                CREATE TABLE auth.users (id uuid PRIMARY KEY);
                CREATE TABLE public.users (id uuid PRIMARY KEY);
                CREATE FUNCTION public.auth_org_accessible(oid uuid) RETURNS boolean LANGUAGE sql STABLE AS
                $$ SELECT EXISTS (SELECT 1 FROM public.organization_members
                   WHERE org_id=oid AND user_id=auth.uid()) $$;
                CREATE TABLE audit_events (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid,
                    actor_id uuid, action text, resource_type text, resource_id uuid, metadata jsonb);
                CREATE TABLE audit_logs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid,
                    actor_id uuid, action text, resource_type text, resource_id uuid, details jsonb);
                CREATE TABLE marketplace_installs (id uuid PRIMARY KEY, org_id uuid,
                    asset_id uuid, metadata jsonb, installed_entity_type text, installed_entity_id uuid, status text);
                GRANT SELECT ON organization_members TO service_role;""",
            CANONICAL_PROJECTION_SCHEMA,
            "GRANT SELECT ON workflows,workflow_defs TO service_role; "
            "GRANT SELECT,INSERT,UPDATE ON runs,run_steps TO service_role;",
            (MIGRATIONS / "20260604120000_assistant_conversations.sql").read_text(),
            "GRANT SELECT,UPDATE ON conversations TO service_role;",
            (MIGRATIONS / "20260708150000_notifications.sql").read_text(),
            (MIGRATIONS / "20260728150200_activity_events.sql").read_text(),
            (MIGRATIONS / "20261212110000_objective_actioned_observed_recommendation.sql").read_text(),
            (MIGRATIONS / "20261220063000_require_consent_for_observed_receipt.sql").read_text(),
            *((MIGRATIONS / name).read_text() for name in (
                "20261107235500_p27_graph_recovery_leases.sql",
                "20261116160849_atomic_workflow_run_parameters.sql",
                "20261116161807_atomic_outcome_and_monotonic_receipts.sql",
                "20261116164627_atomic_run_projection_refresh.sql",
                "20261210001000_chat_notification_election.sql",
                "20261215200000_graph_recovery_owner_fence.sql",
            )))


def _seed(db, client) -> str:
    """The approved run as the execute route leaves it: one pre-created pending row, lineage registered on it."""
    receipt._seed(db)
    db.execute("INSERT INTO auth.users VALUES (%s), (%s)", (receipt.REQUESTER, receipt.REVIEWER))
    db.execute("INSERT INTO public.users VALUES (%s), (%s)", (receipt.REQUESTER, receipt.REVIEWER))
    db.execute("ALTER TABLE fixture_tickets ADD COLUMN writes int NOT NULL DEFAULT 0")
    db.execute("UPDATE workflow_runs SET definition_snapshot=%s WHERE id=%s", (Jsonb(DEFINITION), RUN))
    # The execute route pre-creates the indexed step before approval.
    db.execute("UPDATE workflow_steps SET step_index=0, step_name=%s WHERE run_id=%s AND step_id=%s",
               (NODE["label"], RUN, STEP))
    row, = db.execute("SELECT id::text FROM workflow_steps WHERE run_id=%s AND step_id=%s", (RUN, STEP)).fetchone()
    # The recommendation is learning input: attribution needs the exact consent the
    # pending step pins at registration (20261220063000).
    db.execute("""INSERT INTO nexus_exact_learning_consent(grant_id,org_id,environment_id,consumer,policy_version,
                  segment_key,granted_at,expires_at) VALUES (gen_random_uuid(),%s,%s,'model-selector','v1','seg',
                  now()-interval '1 hour',now()+interval '1 day')""", (ORG, ENV))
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
    assert verdict == "pinned", verdict
    assert db.execute("SELECT step_row_id::text FROM core_planner_step_handoffs").fetchall() == [(row,)], verdict
    # Approval as the approve route records it: the sealed scope, then the run starts.
    persist_run_approval_scope(client, RUN, DEFINITION)
    receipt.approve_directly(db)
    return row


def _trace(path: Path) -> list[tuple]:
    return [tuple(json.loads(line)) for line in path.read_text().splitlines()] if path.exists() else []


def _kill_after_effect(pg, db, tmp_path) -> tuple[str, str]:
    """Worker 1 claims the registered row, stages, dispatches; the provider applies; the process is killed."""
    registered = _seed(db, LedgerClient(db, pg.host, pg.port, tmp_path / "seed.jsonl"))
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
    # The current graph fence anchors the one interrupted claim before dispatch.
    journal, = db.execute("SELECT parameters->'_graph_execution' FROM workflow_runs").fetchone()
    assert journal["pause_reason"] == "executor_in_flight"
    assert journal["recovery_owner"] == "run_receipt"
    assert journal["journal_step_uuid"] == registered and journal["journal_step_id"] == STEP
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


def _step_state(db):
    return db.execute("SELECT id::text, status, error_code FROM workflow_steps WHERE step_id=%s",
                      (STEP,)).fetchall()


def _restart(pg, tmp_path, name):
    trace = tmp_path / f"{name}.jsonl"
    assert run_worker(pg.host, str(pg.port), "restart", "", str(trace))
    return _trace(trace)


def _age_run(db):
    # Make the interrupted run stale without moving the receipt lease deadline.
    db.execute("UPDATE workflow_runs SET created_at=now()-interval '10 minutes'")
    db.execute("UPDATE workflow_steps SET created_at=now()-interval '10 minutes', "
               "started_at=now()-interval '10 minutes'")


def _recover(pg, tmp_path, name, readback="full"):
    trace = tmp_path / f"{name}.jsonl"
    summary = run_worker(pg.host, str(pg.port), "recover", "", str(trace), readback)
    return summary, _trace(trace)


CLAIM_RECONCILE = ("claim_approved_autonomous_write", None, "blocked", "reconciliation_required")
READ_BACK = ("provider_read", None, "freshservice.tickets.get")
SETTLED_TRACE = [CLAIM_RECONCILE, (*READ_BACK, "full"),
                 ("reconcile_write_invoke_idempotency", "completed", "reconciled", None)]


def test_restart_reconciles_the_killed_claims_receipt_once(tmp_path, monkeypatch):
    receipt.record_proves_the_write(monkeypatch)
    with pg_cluster(*_schema()) as pg, _connect(pg.host, pg.port) as db:
        registered, receipt_id = _kill_after_effect(pg, db, tmp_path)
        client = Client(db)

        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        _age_run(db)
        # Redelivery is not recovery; it may neither claim nor read nor write.
        assert _restart(pg, tmp_path, "worker2") == []
        assert _step_state(db) == [(registered, "running", None)]
        assert _receipts(db) == [(receipt_id, "in_progress", None)]

        summary, rpcs = _recover(pg, tmp_path, "sweep")
        assert rpcs == SETTLED_TRACE, rpcs
        assert summary["by_outcome"] == {"continued": 1} and summary["applied"] == 1, summary
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert _receipts(db) == [(receipt_id, "completed", "reconciliation")]
        settled = committed_run_receipt(client, ORG, RUN, ACTION)
        assert settled is not None and settled["source"] == SOURCE
        assert _step_state(db) == [(registered, "completed", None)]
        assert db.execute("SELECT status FROM workflow_runs").fetchone() == ("completed",)
        assert _links(db) == [(registered,)]

        for name in ("worker3", "worker4"):
            assert _restart(pg, tmp_path, name) == []
        summary, rpcs = _recover(pg, tmp_path, "sweep2")
        assert summary["applied"] == summary["candidates"] == 0 and rpcs == []
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert _receipts(db) == [(receipt_id, "completed", "reconciliation")]
        assert committed_run_receipt(client, ORG, RUN, ACTION) == settled
        assert _step_state(db) == [(registered, "completed", None)]
        assert _links(db) == [(registered,)]


def _assert_refused_readback(tmp_path, readback):
    with pg_cluster(*_schema()) as pg, _connect(pg.host, pg.port) as db:
        registered, receipt_id = _kill_after_effect(pg, db, tmp_path)
        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        _age_run(db)
        assert _restart(pg, tmp_path, "worker2") == []
        summary, rpcs = _recover(pg, tmp_path, "sweep", readback=readback)
        assert rpcs == [CLAIM_RECONCILE, (*READ_BACK, readback)], rpcs
        assert summary["by_outcome"] == {"flagged_for_review": 1} and summary["applied"] == 1, summary
        assert _restart(pg, tmp_path, "worker3") == []
        summary, rpcs = _recover(pg, tmp_path, "sweep2", readback=readback)
        assert summary["applied"] == summary["candidates"] == 0 and rpcs == []
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert _receipts(db) == [(receipt_id, "uncertain", None)]
        assert committed_run_receipt(Client(db), ORG, RUN, ACTION) is None
        assert _step_state(db) == [(registered, "failed", "interrupted")]
        assert db.execute("SELECT status FROM workflow_runs").fetchone() == ("flagged_for_review",)
        assert _links(db) == [(registered,)]


def test_a_matching_ticket_after_a_kill_stays_unconfirmed(tmp_path):
    """The ticket holds the approved status, but doesn't say which request put it there."""
    _assert_refused_readback(tmp_path, "full")


def test_incomplete_readback_cannot_settle_the_receipt(tmp_path):
    _assert_refused_readback(tmp_path, "incomplete")


@pytest.mark.parametrize("readback", ["foreign_source", "different_value"])
def test_mismatched_readback_cannot_settle_the_receipt(tmp_path, readback):
    _assert_refused_readback(tmp_path, readback)


def test_generic_refusal_neither_reconciles_nor_dispatches(tmp_path):
    """A live write lease forbids both raw redelivery and receipt recovery."""
    with pg_cluster(*_schema()) as pg, _connect(pg.host, pg.port) as db:
        registered, receipt_id = _kill_after_effect(pg, db, tmp_path)
        _age_run(db)
        assert _restart(pg, tmp_path, "worker2") == []
        summary, rpcs = _recover(pg, tmp_path, "sweep")
        assert summary["candidates"] == 1 and summary["applied"] == 0 and rpcs == [], summary
        assert db.execute("SELECT status, writes FROM fixture_tickets").fetchone() == (4, 1)
        assert _receipts(db) == [(receipt_id, "in_progress", None)]
        assert _step_state(db) == [(registered, "running", None)]
        assert _links(db) == [(registered,)]


def test_settled_restart_readback_status_and_operations(tmp_path, monkeypatch):
    """Customer readback after the restart settles: the interrupted attempt is told apart, read-only.

    Runs the real execution-outcome finalizer, then reads the supported customer paths: run
    detail (``GET /api/workflows/runs/{id}``), the run observability console
    (``GET /api/runs/{id}/observability``) and the stale-run sweep's decision. The run reads
    completed and verified everywhere. Receipt-owned recovery settles the
    journal's exact original row instead of fabricating a replacement attempt.
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routers import workflows
    from app.services import stale_run_recovery

    receipt.record_proves_the_write(monkeypatch)
    with pg_cluster(*_schema()) as pg, _connect(pg.host, pg.port) as db:
        registered, receipt_id = _kill_after_effect(pg, db, tmp_path)
        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        _age_run(db)
        summary, rpcs = _recover(pg, tmp_path, "sweep")
        assert rpcs == SETTLED_TRACE, rpcs
        assert summary["by_outcome"] == {"continued": 1} and summary["applied"] == 1, summary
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
            # Recovery settles the original anchored row; no phantom attempt.
            steps = {s["id"]: s for s in detail["steps"]}
            assert {k: (v["status"], v["attemptDisposition"], v["supersededBy"]) for k, v in steps.items()} == {
                registered: ("completed", None, None)}
            assert steps[registered]["completedAt"]
            replay = {r["id"]: (r["status"], r["attemptDisposition"], r["supersededBy"])
                      for r in console["replay"] if r["kind"] == "step"}
            assert replay == {registered: ("completed", None, None)}

        def check_fanout():
            receipt, = db.execute("SELECT parameters->'outcome_fanout' FROM workflow_runs").fetchone()
            assert all(receipt[key] is True for key in ("run_persisted", "audit_written",
                       "notification_emitted", "learning_recorded", "complete")), receipt
            (rollup,), = db.execute("SELECT metadata->'outcome_rollup' FROM intelligence_outcome_events "
                                    "WHERE outcome_event='workflow_executed'").fetchall()
            assert {k: rollup[k] for k in ("consequential", "verified", "unverified", "status")} == {
                "consequential": 1, "verified": 1, "unverified": 0, "status": "completed"}
            (actioned, recommendation), = db.execute(
                "SELECT metadata,recommendation_id FROM intelligence_outcome_events "
                "WHERE outcome_event='play_business_result'").fetchall()
            assert actioned["verification_state"] == "ACTIONED"
            assert actioned["governed_receipt"]["receiptId"] == receipt_id
            assert recommendation == "rec"
            assert db.execute("SELECT count(*) FROM notifications").fetchone() == (1,)
            assert db.execute("SELECT count(*) FROM audit_events WHERE action='workflow.execute.completed'").fetchone() == (1,)
            assert db.execute("SELECT count(*) FROM audit_logs WHERE action='workflow.run.write_reconciled'").fetchone() == (1,)
            return db.execute("SELECT id::text,outcome_event FROM intelligence_outcome_events ORDER BY id").fetchall()

        check(*read())
        fanout = check_fanout()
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
        assert check_fanout() == fanout
        assert db.execute("SELECT id::text, status FROM workflow_steps ORDER BY started_at").fetchall() == stored
