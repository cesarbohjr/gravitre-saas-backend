"""Governed Freshservice Objective write: one committed receipt, then independent SLA credit, on the same run.

Provider-free and synthetic. The parts that are real, on one disposable
PostgreSQL ledger:

* the registered approval route, with the atomic Objective claim
  (``public.claim_objective_run``) and a distinct eligible reviewer;
* the workflow worker -> handler -> ``invoke_tool`` write spine, with the
  real staging, reservation, recovery-binding, dispatch-commit and finalize
  RPCs that create the durable receipt;
* the ACTIONED recorder, the Outcome Pack measurement and Objective progress.

The fixture boundaries: the Freshservice provider is a local table changed by
the test executor (no connector call), the independent SLA evidence is a
fixture re-read of that ticket, and the ACTIONED recorder is handed the
connector output reference the worker's outcome finalizer would carry.
Nothing here certifies a live provider.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.routers import workflows
from app.services import execution_outcome as eo
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services.connector_output_refs import collect_connector_output_refs, enrich_invoke_tool_snapshot
from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.tool_types import ToolOutcomeUncertainError
from app.workflows import execution_engine_runtime as runtime
from app.workflows.step_outcome import step_outcome_rollup
from app.workflows import repository
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, ENV, GOAL, PLAN, WF, Query, registration_dependencies
from tests.db.test_objective_receipt_outcome_pg import ACCOUNT, TICKET, Client, _ledger_sql, approved_source, observing
from tests.db.test_objective_reviewer_eligibility_pg import ATOMIC_CLAIM, _persist_substituted_execution_status, _rpc

pytestmark = requires_pg
ORG, RUN = worker.ORG_A, worker.RUN
ACTION = "freshservice.tickets.update_status"
WRITE = {"ticket_id": TICKET, "status": 4, "connector_id": "qa-freshservice"}
REQUESTER, REVIEWER = str(uuid4()), str(uuid4())
SOURCE = approved_source("acceptance")


def _schema() -> tuple[str, ...]:
    return (
        DDL, *registration_dependencies(),
        "CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';",
        worker.MIGRATION.read_text(), worker.GRANTS.read_text(), worker.ATOMIC.read_text(),
        worker.CONTEXT.read_text(), worker.DISPATCH.read_text(),
        *(next(MIGRATIONS.glob(f"{v}*")).read_text() for v in ("20261210004000", "20261210005000", "20261210006000")),
        *_ledger_sql()[:-2],  # outcome ledger and its claim indexes; the receipt table comes from the migrations above
        """ALTER TABLE organizations ADD COLUMN settings jsonb;
        ALTER TABLE goals ADD COLUMN created_at timestamptz DEFAULT '2026-12-01';
        CREATE TABLE organization_members(org_id uuid, user_id uuid, role text);
        CREATE TABLE run_approvals(run_id uuid, org_id uuid, approver_id uuid, status text, comment text,
            UNIQUE(run_id, approver_id));
        CREATE TABLE connectors(id uuid PRIMARY KEY, org_id uuid, environment text, vendor text,
            type text, status text, config jsonb, created_at timestamptz, updated_at timestamptz, deleted_at timestamptz);
        CREATE TABLE fixture_tickets(id int PRIMARY KEY, status int);""",
        ATOMIC_CLAIM,
    )


def _seed(db, *, prepared: bool = False) -> str:
    """Seed the approved run. ``prepared``: the run's sealed snapshot carries the Objective binding."""
    step = str(uuid4())
    definition = {"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": ACTION}}]}
    if prepared:
        definition["_core_objective_binding"] = {
            "version": 1, "action": ACTION, "arguments": dict(WRITE),
            # The sealed BindingScope: this org, environment, requester, Objective and current revision.
            "scope": {"org_id": ORG, "environment_name": "acceptance", "environment_id": ENV, "actor_id": REQUESTER,
                      "objective_id": GOAL, "revision_id": PLAN, "play_key": "sla-rescue"}}
    db.execute("INSERT INTO organizations VALUES (%s, NULL)", (ORG,))
    db.execute("INSERT INTO environments VALUES (%s,%s,'acceptance',true)", (ENV, ORG))
    for user in (REQUESTER, REVIEWER):
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, user))
    db.execute("INSERT INTO goals(id,org_id,category,success_metrics,status) VALUES (%s,%s,'objective',%s,'active')",
               (GOAL, ORG, Jsonb({"contract": {"environmentId": ENV, "metricKey": "tickets_resolved_within_sla"}})))
    db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,'[]')",
               (PLAN, ORG, GOAL, Jsonb({"revision": 1, "environmentId": ENV})))
    db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,workflow_version_id,run_hash,environment,environment_id,
                      run_type,status,triggered_by,required_approvals,approver_roles,approval_status,definition_snapshot,parameters)
                  VALUES (%s,%s,%s,%s,'hash','acceptance',%s,'execute','pending_approval',%s,1,%s,'pending_approval',%s,%s)""",
               (RUN, ORG, WF, str(uuid4()), ENV, REQUESTER, Jsonb(["admin", "owner"]),
                Jsonb(definition),
                Jsonb({"_core_objective_environment": ENV,
                       "play": {"key": "sla-rescue", "version": "1", "objective_id": GOAL}})))
    db.execute("INSERT INTO workflow_steps(id,org_id,run_id,step_id,step_index,step_name,step_type,status) "
               "VALUES (%s,%s,%s,'write-1',0,'Write','invoke_tool','pending')", (step, ORG, RUN))
    db.execute("INSERT INTO fixture_tickets VALUES (%s, 2)", (TICKET,))
    if prepared:
        _register_lineage(db, step)
    return step


def _register_lineage(db, step: str) -> None:
    """Observed planner lineage on the pending write row, as a prepared Objective requires.

    The attestor and registration RPCs stand in for Nexus's reviewer, as in the restart test.
    """
    call, decision = str(uuid4()), str(uuid4())
    db.execute("SET request.jwt.claim.role='service_role'")
    db.execute("INSERT INTO model_calls(id,org_id,task_type,provider,model_name) "
               "VALUES(%s,%s,'decision_reasoning','fixture','model')", (call, ORG))
    db.execute("SET ROLE gravitre_model_attestor")
    assert db.execute("SELECT attest_nexus_moderated_model_call(%s,%s,%s,%s,'model','fixture','rec',%s)",
                      (call, ORG, ENV, decision, ACTION)).fetchone() == (True,)
    db.execute("SET ROLE service_role")
    verdict, = db.execute("""SELECT register_nexus_observed_handoff(%s,%s,'acceptance',%s,%s,%s,%s,
                          'model-selector','v1','seg','llm:fast',%s,'model','fixture','rec')""",
                          (ORG, ENV, RUN, step, ACTION, decision, call)).fetchone()
    db.execute("RESET ROLE")
    assert db.execute("SELECT step_row_id::text FROM core_planner_step_handoffs").fetchall() == [(step,)], verdict


def record_proves_the_write(monkeypatch):
    """Settle as for an app whose record shows which request changed it. A Freshservice ticket doesn't, so
    without this its unanswered write stays unconfirmed. What settling does is the same for every app."""
    monkeypatch.setattr("app.services.outcome_reconciliation.FRESHSERVICE_STATUS_WRITE", None)


def approve_directly(db) -> None:
    """The run as an approval leaves it, without driving the route: approved and running, with the
    reviewer's recorded approval (the dispatch commit counts current approve-capable approvers)."""
    db.execute("UPDATE workflow_runs SET status='running', approval_status='approved' WHERE id=%s", (RUN,))
    db.execute("INSERT INTO run_approvals(run_id, org_id, approver_id, status) VALUES (%s,%s,%s,'approved') "
               "ON CONFLICT DO NOTHING", (RUN, ORG, REVIEWER))


@pytest.mark.parametrize("case", ["committed", "uncertain_then_reconciled", "committed_unprepared"])
def test_freshservice_objective_receipt_then_independent_credit(case, monkeypatch):
    # ``committed_unprepared``: the same governed write from a run without the sealed Objective binding,
    # so no approved measurement source is bound on its receipt and it earns no credit.
    prepared = case != "committed_unprepared"
    with pg_cluster(*_schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = _seed(db, prepared=prepared)
        db.execute("SET request.jwt.claim.role='service_role'")
        monkeypatch.setattr(worker, "ACTION", ACTION)
        route_client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=_rpc(db))
        monkeypatch.setattr(worker.PgClient, "table", lambda _, t: route_client.table(t), raising=False)

        provider_writes, rpc_trace = [], []

        def freshservice(ctx, args):
            # The provider-free Freshservice: the ticket really changes in the fixture table.
            assert ctx.run_id == RUN and args["ticket_id"] == TICKET
            db.execute("UPDATE fixture_tickets SET status=%s WHERE id=%s", (args["status"], TICKET))
            provider_writes.append(ctx.run_id)
            if case == "uncertain_then_reconciled":
                # The request left and applied, but the answer was lost.
                raise ToolOutcomeUncertainError("provider response lost after send")
            return worker.NormalizedResult(success=True, action=ACTION, data={"ticket": {"id": TICKET, "status": 4}})

        def read_ticket(ctx, read_action, params):
            assert read_action == "freshservice.tickets.get"
            assert str(params.get("ticket_id")) == str(TICKET)
            assert ctx.connector_id == WRITE["connector_id"]
            status, = db.execute("SELECT status FROM fixture_tickets WHERE id=%s", (TICKET,)).fetchone()
            return worker.NormalizedResult(success=True, action=read_action, connector_id=ctx.connector_id,
                                           data={"ticket": {"id": TICKET, "status": status}})
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", read_ticket)
        reverified = []

        def reverify(ctx, params, binding):
            # The pre-dispatch provider re-verification is a provider call; this is its verified scope.
            reverified.append(binding["action"])
            return {"connector_id": binding["arguments"]["connector_id"], "account": ACCOUNT,
                    "ticket_id": int(binding["arguments"]["ticket_id"])}
        monkeypatch.setattr("app.services.managed_service_desk_tools.verify_freshservice_write_binding", reverify)
        monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification", lambda **_: None)
        original = worker.SqlRpc.execute

        def traced(request):
            result = original(request)
            verdict = result.data.get("outcome") if isinstance(result.data, dict) else result.data
            rpc_trace.append((request.name, verdict))
            return result
        monkeypatch.setattr(worker.SqlRpc, "execute", traced)

        handled = []

        def handler_snapshot(context, result, params):
            # The step snapshot exactly as InvokeToolHandler stores it, read-back verification included.
            from app.workflows.handlers import _attach_step_verification, _truncate_output_snapshot
            # The compiled graph carries the selected connector at step level.
            assert params["connector_id"] == WRITE["connector_id"]
            context.config = {**context.config, "connector_id": params["connector_id"]}
            snapshot = enrich_invoke_tool_snapshot(action=ACTION, data=result.to_step_output(), success=True, params=params)
            handled.append(_truncate_output_snapshot(_attach_step_verification(context, ACTION, params, result, snapshot)))

        def run_worker():
            # The synthetic worker's readback must reflect the actual run row.
            # A terminal redelivery is not an in-flight receipt replay.
            run_status, = db.execute("SELECT status FROM workflow_runs WHERE id=%s AND org_id=%s",
                                     (RUN, ORG)).fetchone()
            try:
                return worker.child_worker(pg.host, pg.port, "", "lineage", "", lineage=True,
                                           local_executor=freshservice, write_params=dict(WRITE),
                                           check_result=handler_snapshot, run_status=run_status)
            except AssertionError:
                return None  # the handler saw an unsuccessful write; the ledger says why

        @contextmanager
        def in_flight_receipt_probe(terminal_status):
            """Only the disposable fixture recreates the interrupted engine boundary.

            The existing SQL staging gate requires running/approved. Preserve
            the original terminal disposition and independently recorded approval
            before/after the separate in-flight receipt replay test.
            """
            assert terminal_status in {"completed", "failed"}
            restored = db.execute(
                "UPDATE workflow_runs SET status='running' WHERE id=%s AND org_id=%s "
                "AND status=%s AND approval_status='approved' RETURNING id::text",
                (RUN, ORG, terminal_status),
            ).fetchone()
            assert restored == (RUN,)
            try:
                yield
            finally:
                _persist_substituted_execution_status(db, ORG, RUN, terminal_status)

        noop = lambda *_a, **_k: None  # noqa: E731
        for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started",
                     "emit_execute_rejected", "require_feature"):
            monkeypatch.setattr(workflows, name, noop)
        monkeypatch.setattr(workflows, "get_supabase_client", lambda _: route_client)
        monkeypatch.setattr(workflows, "get_plan_for_org", lambda *_: {})
        monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", noop)
        monkeypatch.setattr("app.services.approval_record_service.finalize_contract_approval", noop)
        monkeypatch.setattr("app.services.transparency_service.record_human_override", noop)

        def step_engine(*_args):
            assert db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s",
                              (RUN,)).fetchone() == ("running", "approved")
            db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s AND status='pending'", (step,))
            status = "completed" if run_worker() else "failed"
            return _persist_substituted_execution_status(db, ORG, RUN, status), [], [], False
        monkeypatch.setattr(workflows, "execute_workflow_steps", step_engine)

        app = FastAPI()
        app.include_router(workflows.router)
        current = {"user_id": REQUESTER}
        app.dependency_overrides.update({
            workflows.get_current_user: lambda: dict(current), workflows.get_org_context: lambda: ORG,
            workflows.get_environment_context: lambda: "acceptance",
            workflows.get_settings: lambda: SimpleNamespace(disable_execute=False, disable_connectors=False),
        })
        http = TestClient(app)

        # Separate authorization: the requester cannot approve; a distinct eligible reviewer can.
        refused = http.post(f"/api/workflows/runs/{RUN}/approve", json={})
        assert refused.status_code == 403 and refused.json()["detail"]["reason"] == "requester"
        assert not provider_writes
        current["user_id"] = REVIEWER
        approved = http.post(f"/api/workflows/runs/{RUN}/approve", json={})
        assert approved.status_code == 200, approved.text
        returned_step, = approved.json()["steps"]
        assert (returned_step["id"], returned_step["step_id"], returned_step["step_index"], returned_step["step_name"]) == (step, "write-1", 0, "Write")
        assert approved.json()["approval_status"] == "approved"
        assert (approved.json()["status"], approved.json()["approval_status"]) == db.execute(
            "SELECT status, approval_status FROM workflow_runs WHERE id=%s AND org_id=%s", (RUN, ORG)
        ).fetchone()
        assert provider_writes == [RUN]
        assert reverified == ([ACTION] if prepared else [])
        # The approved source is bound on the fenced receipt before dispatch, only for the prepared run.
        bound_source, = db.execute("SELECT original_args->'_approved_measurement_source' "
                                   "FROM write_invoke_idempotency").fetchone()
        assert bound_source == (SOURCE if prepared else None)

        receipts = db.execute("""SELECT id::text, status, claim_generation, dispatch_claim_generation,
                                        dispatch_committed_at IS NOT NULL, authority_run_id::text
                                 FROM write_invoke_idempotency""").fetchall()
        assert len(receipts) == 1
        receipt_id, status, generation, dispatched, committed, authority = receipts[0]
        assert (committed, dispatched, authority) == (True, generation, RUN)

        client = Client(db)
        monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
        monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                            lambda *_a, **_k: {"metrics": []})

        def progress():
            return composer.objective_progress(client, ORG, GOAL)

        # Dispatch is not an outcome: nothing is credited before measurement.
        assert progress()["attributedToObjective"] == {}

        if case == "uncertain_then_reconciled":
            assert approved.json()["status"] == "failed" and status == "uncertain"
            # Restart: a fresh worker on the same durable ledger must not write again.
            db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
            with in_flight_receipt_probe("failed"):
                assert not run_worker()
            assert provider_writes == [RUN]
            assert ("claim_approved_autonomous_write", "blocked") in rpc_trace
            assert db.execute("SELECT count(*), min(status) FROM write_invoke_idempotency").fetchone() == (1, "uncertain")
            # The ticket did change, but until reconciliation no completed receipt attests it.
            assert db.execute("SELECT status FROM fixture_tickets").fetchone() == (4,)
            assert committed_run_receipt(client, ORG, RUN, ACTION) is None
            assert progress()["attributedToObjective"] == {}

            # Recovery: the runtime's own reconciliation reads the ticket back (same fixture
            # provider) and, because the requested status is present, settles the receipt.
            def reconcile_rpc(name, args):
                assert name == "reconcile_write_invoke_idempotency"
                row = db.execute("SELECT public.reconcile_write_invoke_idempotency(%s,%s,%s,%s)",
                                 (args["p_org_id"], args["p_key"], args["p_status"], Jsonb(args["p_result"])))
                return SimpleNamespace(execute=lambda: SimpleNamespace(data=row.fetchone()[0]))
            runtime_ctx = SimpleNamespace(
                settings=SimpleNamespace(write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
                                         private_connector_runtime_enabled=False,
                                         nexus_durable_core_handoff_enabled=True),
                org_id=ORG, user_id=REVIEWER, run_id=RUN, environment_name="acceptance", parameters={},
                client=SimpleNamespace(table=client.table, rpc=reconcile_rpc))
            config = {"action": ACTION, "params": dict(WRITE)}
            lost = ToolOutcomeUncertainError("provider did not confirm the change", details={
                "action": ACTION, "params": dict(WRITE), "requires_reconciliation": True})
            missing = runtime._reconcile_step(runtime_ctx, step_type="invoke_tool", config=config, exc=lost)
            assert (missing.state, missing.detail) == ("unknown", "durable_recovery_key_missing")
            key, = db.execute("SELECT idempotency_key FROM write_invoke_idempotency WHERE org_id=%s "
                              "AND authority_run_id=%s AND invoke_action=%s", (ORG, RUN, ACTION)).fetchone()
            lost = ToolOutcomeUncertainError("provider did not confirm the change", details={
                "action": ACTION, "params": dict(WRITE), "requires_reconciliation": True, "idempotency_key": key})
            recon = runtime._reconcile_step(runtime_ctx, step_type="invoke_tool", config=config, exc=lost)
            # The ticket holds the approved status, but not who changed it.
            assert (recon.state, recon.detail) == ("unknown", "change_not_attributable")
            assert committed_run_receipt(client, ORG, RUN, ACTION) is None and progress()["attributedToObjective"] == {}
            record_proves_the_write(monkeypatch)
            recon = runtime._reconcile_step(runtime_ctx, step_type="invoke_tool", config=config, exc=lost)
            assert recon.state == "applied", recon.as_dict()
            output = runtime._reconciled_step_output(runtime_ctx, recon, config, {}, lost)
            assert output["receipt_settlement"] == "settled"
            assert db.execute("SELECT id::text, status, result->>'settlement' FROM write_invoke_idempotency").fetchall() == [
                (receipt_id, "completed", "reconciliation")]
            step_row = {"status": "completed", "step_name": "Write", "step_type": "invoke_tool", "output_snapshot": output}
        else:
            assert approved.json()["status"] == "completed" and status == "completed"
            snapshot, = handled
            assert snapshot["outcome_verified"] is True
            step_row = {"status": "completed", "step_name": "Write", "step_type": "invoke_tool", "output_snapshot": snapshot}

        # The outcome metadata execute_workflow_steps builds from its step rows, then the real finalizer.
        refs = collect_connector_output_refs([step_row])
        assert [r["invoke_action"] for r in refs] == [ACTION]
        rollup = step_outcome_rollup([step_row])

        def actioned():
            final = eo.finalize_execution_outcome(
                client, org_id=ORG, status="completed", source="api", run_id=RUN, workflow_id=WF, persist_run=False,
                metadata={"path": "execute_workflow_steps", "environment": "acceptance", "step_results": refs,
                          "connector_output_refs": refs, "outcome_rollup": rollup.as_dict(),
                          "requires_outcome_verification": rollup.consequential > 0})
            assert final.status == "completed" and final.fanout["play_actioned_recorded"] is True, final
            return [r[0] for r in db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
                WHERE metadata->>'verification_state'='ACTIONED' ORDER BY created_at""").fetchall()]

        def measure(row):
            now = datetime(2026, 12, 9, tzinfo=timezone.utc)
            row = {**row, "created_at": (now - timedelta(hours=12)).isoformat()}
            return measurement.measure_actioned_row(client, ORG, row, reader=observing(SOURCE), now=now)

        def verified_ids():
            return sorted(r[0] for r in db.execute("""SELECT id::text FROM intelligence_outcome_events
                WHERE metadata->>'verification_state'='VERIFIED SUCCESS'""").fetchall())

        first, = actioned()
        assert first["workflow_run_id"] == RUN
        assert first["metadata"]["objective_credit_basis"] == "durable_receipt"
        assert first["metadata"]["governed_receipt"]["receiptId"] == receipt_id
        assert progress()["attributedToObjective"] == {} and progress()["actionsAwaitingVerification"] == 1

        if prepared:
            assert first["metadata"]["governed_receipt"]["source"] == SOURCE
            assert measure(first).verified >= 1
            credited = progress()["attributedToObjective"]
            assert credited.get("tickets_resolved_within_sla") == 1.0
        else:
            # No approved source on the receipt: no fallback read, no decision, no credit.
            assert "source" not in first["metadata"]["governed_receipt"]
            summary = measure(first)
            assert (summary.verified, summary.failed, summary.inconclusive) == (0, 0, 0), summary.as_dict()
            assert summary.pending >= 1
            credited = progress()["attributedToObjective"]
            assert credited == {} and progress()["actionsAwaitingVerification"] == 1
        ids = verified_ids()

        # A redelivered terminal run must be acknowledged without entering the
        # handler, staging an RPC or touching the provider. Test that separately
        # from a worker interrupted before the run's terminal status persisted.
        terminal_status = approved.json()["status"]
        assert db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s AND org_id=%s",
                          (RUN, ORG)).fetchone() == (terminal_status, "approved")
        terminal_trace, terminal_handled = list(rpc_trace), list(handled)
        assert run_worker()
        assert rpc_trace == terminal_trace and handled == terminal_handled
        assert provider_writes == [RUN]

        # An in-flight replay reaches the real receipt fence, but does not
        # repeat the write. Then restore the canonical terminal state.
        with in_flight_receipt_probe(terminal_status):
            assert run_worker()
        assert db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s AND org_id=%s",
                          (RUN, ORG)).fetchone() == (terminal_status, "approved")
        assert provider_writes == [RUN]
        assert rpc_trace.count(("claim_approved_autonomous_write", "replay")) == 1
        assert db.execute("SELECT id::text, status FROM write_invoke_idempotency").fetchall() == [(receipt_id, "completed")]
        assert measure(first).verified == 0
        replayed = actioned()
        assert [r["id"] for r in replayed] == [first["id"]]
        assert measure(replayed[-1]).verified == 0
        assert verified_ids() == ids
        assert progress()["attributedToObjective"] == credited
