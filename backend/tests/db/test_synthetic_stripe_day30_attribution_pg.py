"""Synthetic Stripe: governed subscription write, then Day-30 attribution (correlational, no revenue claim).

Provider-free. Real on one disposable PostgreSQL ledger:

* the registered approval route for a governed (approval-required) run;
* the workflow worker -> handler -> ``invoke_tool`` write spine with the real
  staging, reservation, recovery-binding, dispatch-commit (revocation fence)
  and finalize RPCs that create the durable receipt;
* the real ``stripe.subscriptions.update`` executor and its Day-30 baseline hook;
* the real ``OutcomeAttributionService.measure_outcomes_due`` tick reading the
  subscription back through ``stripe_tools.fetch_subscription_state``.

Fixture boundaries: Stripe is an in-memory store behind the Stripe client
functions (no network, no key), and the Play-result half of the measurement
tick is skipped (it is proven elsewhere). Results here are kept separate from
Objective credit: nothing writes the outcome ledger, and the metric is a
subscription status code with a correlational note, not revenue.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from app.routers import workflows
from app.services import outcome_attribution_service as attribution
from app.services import stripe_tools, tool_service
from app.connectors.stripe_api import StripeAPIError
from app.workflows import repository
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, ENV, WF, Query, registration_dependencies
from tests.db.test_objective_receipt_outcome_pg import _ledger_sql
from tests.db.test_objective_reviewer_eligibility_pg import _persist_substituted_execution_status, _rpc

pytestmark = requires_pg
ORG, RUN = worker.ORG_A, worker.RUN
ACTION = "stripe.subscriptions.update"
SUB = "sub_synthetic_day30"
CONNECTOR = "22222222-2222-4222-8222-222222222222"
WRITE = {"subscription_id": SUB, "cancel_at_period_end": False, "connector_id": CONNECTOR}
REQUESTER, REVIEWER = str(uuid4()), str(uuid4())
OUTCOMES_DDL = (MIGRATIONS / "20260708161000_outcome_dependency_optimization_v8_v10.sql").read_text().split(
    "CREATE INDEX IF NOT EXISTS idx_agent_action_outcomes_pending_measurement", 1)[0].split(
    "-- v8: agent_action_outcomes", 1)[1].split("\n", 1)[1]


def _schema() -> tuple[str, ...]:
    return (
        DDL, *registration_dependencies(),
        "CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';",
        worker.MIGRATION.read_text(), worker.GRANTS.read_text(), worker.ATOMIC.read_text(),
        worker.CONTEXT.read_text(), worker.DISPATCH.read_text(),
        *(next(MIGRATIONS.glob(f"{v}*")).read_text() for v in ("20261210004000", "20261210005000", "20261210006000")),
        *_ledger_sql()[:-2],
        """ALTER TABLE organizations ADD COLUMN settings jsonb;
        CREATE TABLE organization_members(org_id uuid, user_id uuid, role text);
        CREATE TABLE connectors(id uuid PRIMARY KEY, org_id uuid NOT NULL, environment text NOT NULL,
            vendor text NOT NULL, type text NOT NULL, status text NOT NULL, config jsonb NOT NULL,
            created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now(), deleted_at timestamptz);
        CREATE TABLE run_approvals(run_id uuid, org_id uuid, approver_id uuid, status text, comment text,
            UNIQUE(run_id, approver_id));""",
        OUTCOMES_DDL,
    )


def _seed(db) -> str:
    step = str(uuid4())
    db.execute("INSERT INTO organizations VALUES (%s, NULL)", (ORG,))
    db.execute("INSERT INTO environments VALUES (%s,%s,'acceptance',true)", (ENV, ORG))
    db.execute("INSERT INTO connectors(id,org_id,environment,vendor,type,status,config) "
               "VALUES (%s,%s,'acceptance','stripe','stripe','active',%s)", (CONNECTOR, ORG, Jsonb({})))
    for user in (REQUESTER, REVIEWER):
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, user))
    db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,workflow_version_id,run_hash,environment,environment_id,
                      run_type,status,triggered_by,required_approvals,approver_roles,approval_status,definition_snapshot,parameters)
                  VALUES (%s,%s,%s,%s,'hash','acceptance',%s,'execute','pending_approval',%s,1,%s,'pending_approval',%s,%s)""",
               (RUN, ORG, WF, str(uuid4()), ENV, REQUESTER, Jsonb(["admin", "owner"]),
                Jsonb({"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": ACTION}}]}),
                Jsonb({"source": "synthetic_stripe"})))
    db.execute("INSERT INTO workflow_steps(id,org_id,run_id,step_id,step_index,step_name,step_type,status) "
               "VALUES (%s,%s,%s,'write-1',0,'Write','invoke_tool','pending')", (step, ORG, RUN))
    return step


class _Outcomes:
    """PostgREST-shaped access to agent_action_outcomes: select/insert/update with eq, is_ null, limit."""

    def __init__(self, db):
        self.db, self.op, self.data, self.filters = db, "select", None, []

    def select(self, *_): return self
    def limit(self, *_): return self
    def insert(self, row):
        self.op, self.data = "insert", row
        return self
    def update(self, row):
        self.op, self.data = "update", row
        return self
    def eq(self, col, val):
        self.filters.append(sql.SQL("{}::text = %s").format(sql.Identifier(col)))
        self.params = [*getattr(self, "params", []), str(val)]
        return self
    def is_(self, col, val):
        assert val == "null"
        self.filters.append(sql.SQL("{} IS NULL").format(sql.Identifier(col)))
        return self

    def execute(self):
        table, params = sql.Identifier("agent_action_outcomes"), list(getattr(self, "params", []))
        where = sql.SQL(" WHERE ") + sql.SQL(" AND ").join(self.filters) if self.filters else sql.SQL("")
        if self.op == "insert":
            keys = list(self.data)
            stmt = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING to_jsonb({}.*)").format(
                table, sql.SQL(",").join(map(sql.Identifier, keys)), sql.SQL(",").join(sql.Placeholder() * len(keys)), table)
            params = list(self.data.values())
        elif self.op == "update":
            sets = sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in self.data)
            stmt = sql.SQL("UPDATE {} SET {}{} RETURNING to_jsonb({}.*)").format(table, sets, where, table)
            params = [*self.data.values(), *params]
        else:
            stmt = sql.SQL("SELECT to_jsonb(t.*) FROM {} t{}").format(table, where)
        return SimpleNamespace(data=[r[0] for r in self.db.execute(stmt, params).fetchall()])


@pytest.mark.parametrize("case", ["committed", "revoked_before_dispatch", "provider_refused"])
def test_synthetic_stripe_governed_write_then_day30_attribution(case, monkeypatch):
    with pg_cluster(*_schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = _seed(db)
        db.execute("SET request.jwt.claim.role='service_role'")
        monkeypatch.setattr(worker, "ACTION", ACTION)
        route_client = SimpleNamespace(
            table=lambda t: _Outcomes(db) if t == "agent_action_outcomes" else Query(db, t, lambda: None), rpc=_rpc(db))
        from app.connectors.repository import get_connector
        assert get_connector(route_client, ORG, CONNECTOR, environment_name="acceptance")["id"] == CONNECTOR
        assert get_connector(route_client, ORG, CONNECTOR, environment_name="production") is None
        monkeypatch.setattr(worker.PgClient, "table", lambda _, t: route_client.table(t), raising=False)
        monkeypatch.setattr(attribution, "get_supabase_client", lambda *_: route_client)
        monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification", lambda **_: None)

        # Synthetic Stripe: one subscription, past due before the write.
        stripe = {SUB: {"id": SUB, "object": "subscription", "status": "past_due", "cancel_at_period_end": True,
                        "items": {"data": []}}}
        updates: list[dict] = []

        def get_subscription(_key, sub_id, **_):
            return dict(stripe[sub_id])

        def update_subscription(_key, sub_id, changes, **_):
            updates.append(dict(changes))
            if case == "provider_refused":
                raise StripeAPIError("synthetic card_declined", status_code=402)
            stripe[sub_id].update(changes)
            return dict(stripe[sub_id])
        monkeypatch.setattr(tool_service, "_stripe_connector_and_key", lambda *_: (CONNECTOR, "synthetic", None))
        monkeypatch.setattr(tool_service, "get_subscription", get_subscription)
        monkeypatch.setattr(tool_service, "update_subscription", update_subscription)

        # The revocation fence: approval is withdrawn after the claim, right before dispatch commits.
        rpc_trace, original = [], worker.SqlRpc.execute

        def traced(request):
            if case == "revoked_before_dispatch" and request.name == "commit_run_write_dispatch":
                db.execute("UPDATE workflow_runs SET approval_status='revoked' WHERE id=%s", (RUN,))
            result = original(request)
            rpc_trace.append((request.name, result.data.get("outcome") if isinstance(result.data, dict) else result.data))
            return result
        monkeypatch.setattr(worker.SqlRpc, "execute", traced)

        def run_worker():
            try:
                return worker.child_worker(pg.host, pg.port, "", "lineage", "", lineage=True,
                                           local_executor=tool_service._exec_stripe_subscriptions_update,
                                           write_params=dict(WRITE))
            except Exception:  # noqa: BLE001 — the handler saw an unsuccessful write; the ledger says why
                return None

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
            assert db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s AND org_id=%s",
                              (RUN, ORG)).fetchone() == ("running", "approved")
            db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s AND status='pending'", (step,))
            status = "completed" if run_worker() else "failed"
            approval_status = "revoked" if case == "revoked_before_dispatch" else "approved"
            return _persist_substituted_execution_status(
                db, ORG, RUN, status, approval_status=approval_status
            ), [], [], False
        monkeypatch.setattr(workflows, "execute_workflow_steps", step_engine)

        app = FastAPI()
        app.include_router(workflows.router)
        app.dependency_overrides.update({
            workflows.get_current_user: lambda: {"user_id": REVIEWER}, workflows.get_org_context: lambda: ORG,
            workflows.get_environment_context: lambda: "acceptance",
            workflows.get_settings: lambda: SimpleNamespace(disable_execute=False, disable_connectors=False),
        })
        approved = TestClient(app).post(f"/api/workflows/runs/{RUN}/approve", json={})
        assert approved.status_code == 200, approved.text
        returned_step, = approved.json()["steps"]
        assert (returned_step["id"], returned_step["step_id"], returned_step["step_index"], returned_step["step_name"]) == (step, "write-1", 0, "Write")
        assert (approved.json()["status"], approved.json()["approval_status"]) == db.execute(
            "SELECT status, approval_status FROM workflow_runs WHERE id=%s AND org_id=%s", (RUN, ORG)
        ).fetchone()
        assert approved.json()["approval_status"] == ("revoked" if case == "revoked_before_dispatch" else "approved")

        def outcomes():
            return [r[0] for r in db.execute("SELECT to_jsonb(o.*) FROM agent_action_outcomes o").fetchall()]
        receipts = db.execute("SELECT status, dispatch_committed_at IS NOT NULL FROM write_invoke_idempotency").fetchall()

        if case == "revoked_before_dispatch":
            # Revoked between claim and dispatch: Stripe is never called and nothing is attributed.
            assert ("commit_run_write_dispatch", "denied") in rpc_trace
            assert approved.json()["status"] == "failed"
            assert updates == [] and outcomes() == []
            assert len(receipts) == 1 and receipts[0][1] is False and receipts[0][0] != "completed"
            assert stripe[SUB]["cancel_at_period_end"] is True
            return
        if case == "provider_refused":
            # Stripe refused the change after dispatch: no baseline for a write that did not happen.
            assert approved.json()["status"] == "failed"
            assert len(updates) == 1 and outcomes() == []
            assert len(receipts) == 1 and receipts[0] != ("completed", True)
            return

        # Governed write: one Stripe update, one committed receipt, one baseline on that run.
        assert approved.json()["status"] == "completed"
        assert updates == [{"cancel_at_period_end": False}]
        assert receipts == [("completed", True)]
        baseline, = outcomes()
        assert (baseline["workflow_run_id"], baseline["action_type"], baseline["target_entity_id"]) == (RUN, ACTION, SUB)
        assert baseline["metric_name"] == attribution.METRIC_SUBSCRIPTION_STATUS
        assert baseline["metric_value_before"] == attribution.encode_subscription_status("past_due")
        assert baseline["attribution_window_days"] == 30 and baseline["measured_at"] is None
        assert baseline["confidence_note"].startswith("correlational only")

        # Retry/restart: a fresh worker on the same ledger replays the receipt, never writes or baselines again.
        db.execute("UPDATE workflow_runs SET status='running'")
        rpc_trace.clear()
        assert run_worker()
        assert ("claim_approved_autonomous_write", "replay") in rpc_trace
        assert len(updates) == 1 and len(outcomes()) == 1
        db.execute("UPDATE workflow_runs SET status='completed'")

        # Day-30 measurement through the real tick; Stripe read back via fetch_subscription_state.
        monkeypatch.setattr(stripe_tools, "get_connector_by_type", lambda *_a, **_k: {"id": CONNECTOR})
        monkeypatch.setattr(stripe_tools, "resolve_stripe_credentials", lambda *_: ("synthetic", None))
        monkeypatch.setattr(stripe_tools, "get_subscription", get_subscription)

        async def no_play_results(*_):
            return 0
        acted = datetime.fromisoformat(baseline["action_taken_at"])
        stripe[SUB]["status"] = "active"  # the customer recovered during the window

        def tick(at, service_cls=attribution.OutcomeAttributionService):
            service = service_cls(settings=SimpleNamespace())
            monkeypatch.setattr(service, "_now", lambda: at)
            monkeypatch.setattr(service, "_measure_play_results_due", no_play_results)
            monkeypatch.setattr(service, "_mirror_outcome_to_clickhouse", lambda *_a, **_k: None)
            return asyncio.run(service.measure_outcomes_due(ORG))

        assert tick(acted + timedelta(days=29, hours=23)) == 0  # inside the window: no claim yet
        assert outcomes()[0]["measured_at"] is None
        assert tick(acted + timedelta(days=30, minutes=1)) == 1
        measured, = outcomes()
        assert measured["metric_value_after"] == attribution.encode_subscription_status("active")
        assert measured["metric_value_before"] == baseline["metric_value_before"]

        # Idempotent replay: later ticks change nothing, even if Stripe moved again.
        stripe[SUB]["status"] = "canceled"
        assert tick(acted + timedelta(days=45)) == 0
        assert outcomes() == [measured]

        # Write-once under a race: a competing tick measures between this tick's read and its update.
        db.execute("UPDATE agent_action_outcomes SET measured_at=NULL, metric_value_after=NULL")
        competing = {"measured_at": "2026-12-01T00:00:00+00:00", "after": 0.5}

        def racing_get_subscription(_key, sub_id, **_):
            db.execute("UPDATE agent_action_outcomes SET measured_at=%s, metric_value_after=%s",
                       (competing["measured_at"], competing["after"]))
            return dict(stripe[sub_id])
        monkeypatch.setattr(stripe_tools, "get_subscription", racing_get_subscription)
        assert tick(acted + timedelta(days=31)) == 0
        raced, = outcomes()
        assert raced["metric_value_after"] == competing["after"]
        assert datetime.fromisoformat(raced["measured_at"]) == datetime.fromisoformat(competing["measured_at"])

        # Kept separate from Objective credit and revenue: no outcome-ledger rows at all.
        assert db.execute("SELECT count(*) FROM intelligence_outcome_events").fetchone() == (0,)
