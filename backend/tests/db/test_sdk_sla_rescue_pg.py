"""AUTO-3c: signed planner and approval routes, catalog SLA graph and SQL dispatch.

The disposable harness inserts the run from the plan like the CRM test. Membership
and environment dependencies are fixed, JWT verification and approval policy run.
"""
import time
from uuid import uuid4

import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.config import Settings
from app.connectors.sdk import clear_partner_registry, parse_manifest
from app.connectors.sdk.registry import register_partner_connector
from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.registry import get_pack
from app.routers import goals, workflows
from app.services import objective_capability_composer as composer
from app.services.gate_write_seal import GATE_SEALS_KEY
from app.services.tool_types import NormalizedResult
from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY, seal_approval_scope
from app.workflows import handlers, repository
from tests.db import test_objective_freshservice_receipt_pg as s1
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_sdk_definition_plan_and_gate_pg import (
    ACCOUNT, CONNECTOR, ENV_ID, ENVIRONMENT, ORG, OTHER_CONNECTOR, OTHER_ORG,
    REQUESTER, REVIEWER, RUN, SCHEMA_ADDITIONS, VENDOR, WF, _Client,
)
from tests.workflows.terminal_outcome_fixture import acknowledge_test_terminal

pytestmark = requires_pg
PLAY = "sla-rescue"
READ = f"{VENDOR}.tickets.get"
ACTIVITY = f"{VENDOR}.tickets.activities"
WRITE = f"{VENDOR}.tickets.update"
ACTIONS = {"support.ticket.read": READ, "support.ticket.activities": ACTIVITY,
           "support.ticket.update": WRITE}
BINDINGS = {key: action.removeprefix(f"{VENDOR}.") for key, action in ACTIONS.items()}


@pytest.fixture(autouse=True)
def clean_registry():
    clear_partner_registry()
    yield
    clear_partner_registry()


def manifest():
    ticket = {"ticket_id": {"type": "string"}}

    def action(name, kind, fields, required):
        return {"id": name, "name": name, "kind": kind, "inputSchema": {
            "type": "object", "properties": fields, "required": required, "additionalProperties": False}}

    return parse_manifest({
        "manifestVersion": "1.0", "id": "com.proof.sdk.tickets", "name": "Ticket SDK", "version": "1",
        "vendor": VENDOR, "auth": {"type": "apiKey"},
        "actions": [
            action("tickets.get", "read", {**ticket, "include": {"type": "string"}}, ["ticket_id"]),
            action("tickets.activities", "read", ticket, ["ticket_id"]),
            {**action("tickets.update", "write", {**ticket, "status": {"type": "string"}}, ["ticket_id", "status"]),
             "writeVerification": {"readAction": "tickets.get", "recordIdParam": "ticket_id",
                                   "readIdParam": "ticket_id", "recordPath": "ticket", "recordIdField": "id",
                                   "fields": {"status": "status"}}},
        ],
    })


@pytest.mark.parametrize("decision", ["approved", "rejected", "tampered", "wrong_record"])
def test_signed_sdk_sla_rescue(monkeypatch, decision):
    with pg_cluster(*s1._schema(), (MIGRATIONS / "20261116160849_atomic_workflow_run_parameters.sql").read_text(),
                    SCHEMA_ADDITIONS) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        client = _Client(db, pg)
        db.execute("INSERT INTO organizations VALUES (%s, NULL)", (ORG,))
        db.execute("INSERT INTO environments VALUES (%s,%s,%s,true)", (ENV_ID, ORG, ENVIRONMENT))
        for user in (REQUESTER, REVIEWER):
            db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, user))
        # The definition's connector rows: this workspace's, and another tenant's with the same vendor.
        for connector, org in ((CONNECTOR, ORG), (OTHER_CONNECTOR, OTHER_ORG)):
            db.execute("INSERT INTO connectors(id,org_id,environment,vendor,type,status) "
                       "VALUES (%s,%s,%s,%s,%s,'active')", (connector, org, ENVIRONMENT, VENDOR, VENDOR))
        db.execute("SET request.jwt.claim.role='service_role'")

        settings = Settings(app_env="dev", supabase_url="http://127.0.0.1:1",
                            supabase_anon_key="fixture", supabase_service_role_key="fixture",
                            supabase_jwt_secret="disposable-ticket-key-only-not-a-real-secret",
                            disable_execute=False, disable_connectors=False)

        def noop(*_a, **_k):
            return None
        monkeypatch.setattr(goals, "shared_service_client", lambda *_a, **_k: client)
        monkeypatch.setattr(workflows, "get_supabase_client", lambda _: client)
        monkeypatch.setattr(workflows, "get_plan_for_org", lambda *_: {})
        for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started",
                     "emit_execute_rejected", "require_feature"):
            monkeypatch.setattr(workflows, name, noop)
        monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", noop)
        monkeypatch.setattr("app.services.approval_record_service.finalize_contract_approval", noop)
        monkeypatch.setattr("app.services.transparency_service.record_human_override", noop)
        monkeypatch.setattr("app.connectors.rate_limit.enforce_rate_limit", noop)

        terminal = []

        def save_test_terminal(store, *, run_id, org_id, status, metadata, error_summary=None, **kwargs):
            # The approval endpoint reloads its response from SQL. Persist the graph's
            # actual verdict, without claiming production finalization or KPI credit.
            assert (run_id, org_id) == (RUN, ORG)
            row = db.execute("UPDATE workflow_runs SET status=%s WHERE id=%s AND org_id=%s RETURNING status",
                             (status, run_id, org_id)).fetchone()
            assert row == (status,)
            terminal.append((status, error_summary, metadata["verification"]))
            return acknowledge_test_terminal(store, status=status, run_id=run_id)

        monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", save_test_terminal)

        app = FastAPI()
        app.include_router(goals.router)
        app.include_router(workflows.router)
        for module in (goals, workflows):
            app.dependency_overrides.update({
                module.get_org_context: lambda: ORG,
                module.get_environment_context: lambda: ENVIRONMENT, module.get_settings: lambda: settings})
        http = TestClient(app)

        def auth(actor):
            now = int(time.time())
            token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                                "iat": now, "exp": now + 300}, settings.supabase_jwt_secret, algorithm="HS256")
            return {"Authorization": f"Bearer {token}"}

        tickets = {CONNECTOR: {"42": "open", "43": "open"}, OTHER_CONNECTOR: {"42": "open"}}
        calls = []

        def observe(ctx, params, action):
            assert ctx.org_id == ORG and str(ctx.connector_id) == CONNECTOR
            assert params["ticket_id"] == "42"
            calls.append(action)

        def read(ctx, params):
            observe(ctx, params, READ)
            record = "43" if decision == "wrong_record" else "42"
            return NormalizedResult(True, READ, {"ticket": {"id": record, "status": tickets[CONNECTOR][record]}},
                                    connector_id=ctx.connector_id)

        def activities(ctx, params):
            observe(ctx, params, ACTIVITY)
            return NormalizedResult(True, ACTIVITY, {"activities": []}, connector_id=ctx.connector_id)

        def update(ctx, params):
            observe(ctx, params, WRITE)
            assert ctx.run_id == RUN
            tickets[str(ctx.connector_id)][params["ticket_id"]] = params["status"]
            return NormalizedResult(True, WRITE, {"accepted": True}, connector_id=ctx.connector_id)

        register_partner_connector(
            manifest(), {"tickets.get": read, "tickets.activities": activities, "tickets.update": update},
            planner_bindings=BINDINGS,
            readiness=lambda _client, org, row, *_a, **_k: org == ORG and str(row["id"]) == CONNECTOR,
            measurement_identity=lambda _client, org, row: ACCOUNT if (
                org == ORG and str(row["id"]) == CONNECTOR and row["environment"] == ENVIRONMENT) else None)

        body = {"statement": "Improve SLA compliance", "definitionConfirmed": True}
        assert http.post("/api/goals/objectives", json=body).status_code == 401
        created = http.post("/api/goals/objectives", json=body, headers=auth(REQUESTER))
        assert created.status_code == 200, created.text
        objective = composer.load_objective(client, ORG, created.json()["objectiveId"])
        revision = objective["plan"]
        planned = {s["playKey"]: s for s in revision["proposed_steps"]}
        assert PLAY in planned, revision["proposed_steps"]
        step = planned[PLAY]
        assert step["status"] == "ready", step
        assert step["capabilityActions"] == ACTIONS
        assert {"approval": "always", "capability": "support.ticket.update"} in step["approvals"]
        assert composer.org_context(client, OTHER_ORG, environment_name=ENVIRONMENT, settings=settings)["connected"] == []
        client.table("play_installations").insert({
            "id": str(uuid4()), "org_id": ORG, "environment_name": ENVIRONMENT, "play_key": PLAY,
            "operating_mode": "ACT WITH APPROVAL", "status": "active"}).execute()
        installs = composer.org_context(client, ORG, environment_name=ENVIRONMENT)["playInstallations"]
        request, = [r for r in composer.execution_requests(revision["proposed_steps"], installs, objective["id"])
                    if r["state"] == "runnable"]
        assert request["playKey"] == PLAY and not calls
        catalog = get_pack("msp-service-desk").raw_config
        play = next(p for p in catalog["plays"] if p["key"] == PLAY)
        definition = definition_with_sequential_graph(play["workflow_steps"])
        parameters = {"TICKET_ID": "42", "_core_objective_environment": ENV_ID,
                      "play": {"key": PLAY, "objective_id": objective["id"],
                               "execution_authority": "canonical_workflow_runtime",
                               "capability_vendors": request["capabilityVendors"]},
                      APPROVAL_SCOPE_KEY: seal_approval_scope(definition)}
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,workflow_version_id,run_hash,environment,environment_id,
                          run_type,status,triggered_by,required_approvals,approver_roles,approval_status,definition_snapshot,parameters)
                      VALUES (%s,%s,%s,%s,'hash',%s,%s,'execute','pending_approval',%s,1,%s,'pending_approval',%s,%s)""",
                   (RUN, ORG, WF, str(uuid4()), ENVIRONMENT, ENV_ID, REQUESTER, Jsonb(["admin", "owner"]),
                    Jsonb(definition), Jsonb(parameters)))
        for index, planned in enumerate(definition["steps"]):  # The start saves every step before anyone can approve.
            db.execute("""INSERT INTO workflow_steps(run_id,org_id,step_id,step_index,step_name,step_type,status)
                          VALUES (%s,%s,%s,%s,%s,%s,'pending')""",
                       (RUN, ORG, planned["id"], index, planned["name"], planned["type"]))


        async def analysis(*args, **kwargs):
            return {"source_output": {"answer": '{"status":"resolved"}', "summary": "analysis", "tool_calls": []},
                    "summary": "analysis"}

        monkeypatch.setattr(handlers, "execute_agent_step_with_handoff", analysis)
        approve = f"/api/workflows/runs/{RUN}/approve"
        resume = f"/api/workflows/runs/{RUN}/resume"
        assert http.post(approve, json={}, headers=auth(REQUESTER)).status_code == 403
        assert not calls
        started = http.post(approve, json={}, headers=auth(REVIEWER))
        assert started.status_code == 200, started.text

        def parameters_now():
            return db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (RUN,)).fetchone()[0]

        def receipts():
            return db.execute("SELECT status, connector_id::text, invoke_action, dispatch_committed_at IS NOT NULL "
                              "FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s",
                              (ORG, RUN)).fetchall()

        assert not receipts() and WRITE not in calls
        if decision == "wrong_record":
            assert calls == [READ]
            assert started.json()["status"] == "failed", started.text
            assert terminal[0][0] == "failed"
            assert db.execute("SELECT step_id, status FROM workflow_steps WHERE run_id=%s AND status <> 'pending'", (RUN,)).fetchall() == [
                ("sla-ticket-context", "failed")]
            return
        assert calls == [READ, ACTIVITY], (calls, started.text)
        assert started.json()["status"] == "awaiting_approval", started.text
        graph = parameters_now()["_graph_execution"]
        shown, = graph["approval_context"]["proposed_writes"]
        assert shown["arguments"] == {"ticket_id": "42", "status": "resolved", "connector_id": CONNECTOR}
        assert http.post(resume, json={"decision": "approved"}, headers=auth(REQUESTER)).status_code == 403
        if decision == "tampered":
            shown["arguments"]["ticket_id"] = "43"
            db.execute("UPDATE workflow_runs SET parameters = parameters || %s WHERE id=%s",
                       (Jsonb({"_graph_execution": graph}), RUN))
        choice = "rejected" if decision == "rejected" else "approved"
        result = http.post(resume, json={"decision": choice}, headers=auth(REVIEWER))
        assert tickets[OTHER_CONNECTOR] == {"42": "open"} and tickets[CONNECTOR]["43"] == "open"
        if decision != "approved":
            assert result.status_code == 200 and result.json()["status"] == "failed", result.text
            expected = ("Approval rejected" if decision == "rejected"
                        else "The approved write differs from the write the approver was shown")
            assert terminal[0][:2] == ("failed", expected)
            assert calls == [READ, ACTIVITY] and not receipts() and not client.rpc_trace
            assert not parameters_now()[APPROVAL_SCOPE_KEY].get(GATE_SEALS_KEY)
            return
        assert result.status_code == 200, result.text
        assert calls == [READ, ACTIVITY, WRITE, READ], (calls, result.text)
        assert tickets[CONNECTOR]["42"] == "resolved"
        assert result.json()["status"] == "completed", result.text
        assert len(terminal) == 1 and terminal[0][2]["verified"] is True
        written, = [s for s in result.json()["steps"] if s["step_id"] == "sla-approved-status-update"]
        proof = written["output_snapshot"]["verification"]
        assert proof["method"] == "sdk_field_assert" and proof["verified"] is True
        assert (proof["read_action"], proof["entity_id"], proof["field"]) == (READ, "42", "status")
        assert client.rpc_trace == [
            ("claim_approved_autonomous_write", "claimed"), ("bind_write_recovery_context", "bound"),
            ("commit_run_write_dispatch", "committed"), ("finalize_write_invoke_idempotency", "finalized")]
        assert receipts() == [("completed", CONNECTOR, WRITE, True)]
        assert parameters_now()[APPROVAL_SCOPE_KEY][GATE_SEALS_KEY][0]["arguments"] == shown["arguments"]
        assert http.post(resume, json={"decision": "approved"}, headers=auth(REVIEWER)).status_code == 400
        assert calls.count(WRITE) == 1 and len(receipts()) == 1

