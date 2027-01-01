"""AUTO-3c: a connector added by definition only is planned by the production planner and gated in-run.

``test_sdk_definition_governed_dispatch_pg`` left two rows open: the run was seeded (no planner
ran) and the graph runtime's gate node was not executed. This module closes those two for a
connector that exists only as an SDK manifest, its handlers, its account identity and two
capability bindings (ontology data), registered through ``register_partner_connector``. No
planner, approval, execution or receipt module is changed or patched to know about it.

What runs as shipped, on one disposable PostgreSQL ledger:

* **Plan.** ``POST /api/goals/objectives`` (the registered route) -> ``plan_objective`` ->
  ``org_context`` / ``connected_vendors`` (the definition's readiness callback decides
  "connected") -> ``discover_resources`` -> ``recommend_plan`` -> ``save_objective``. The stored
  plan revision names the definition's vendor and actions; the run's ``capability_vendors`` are
  what ``execution_requests`` derives from that stored revision.
* **Gate node.** ``POST /api/workflows/runs/{id}/approve`` -> ``execute_workflow_steps`` ->
  the graph runtime: the capability read (``invoke_tool`` -> the SDK's guarded executor), the
  analysis, then the approval node pauses the run and shows the exact write.
  ``POST /api/workflows/runs/{id}/resume`` -> the runtime seals what was shown and runs the write
  through ``invoke_tool``: the approval-scope and gate-seal checks, then the real claim,
  recovery-binding, dispatch-commit (authority fence) and finalize RPCs, then the SDK handler.

Fixture boundaries (see each ``monkeypatch`` below): the model behind the analysis step is a
deterministic stub at the seam ``test_sales_play_in_run_inputs`` uses; the provider is a local
dict; the run row is inserted here from the stored plan (the Objective execute route, the Play
run and the run-start route are not driven); ``journal_graph_dispatch`` is acknowledged by the
fixture client; the terminal finalizer is the shared acknowledgement fixture; the connector rate
limiter is a no-op; tables the disposable schema does not define are served by the in-memory
store. The Play is the catalog ``stalled-deal-recovery`` Play, whose steps are capability-bound;
the write is not source-verified in-run and no measurement or credit is asserted here. This is
evidence for review, not an attestation.
"""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from app.capability_ontology.registry import (
    CAPABILITY_REGISTRY,
    VendorCapabilityBinding,
)
from app.connectors.sdk import clear_partner_registry, parse_manifest
from app.connectors.sdk.registry import register_partner_connector
from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs import memory_store
from app.outcome_packs.manifests import sales_pipeline
from app.routers import goals, workflows
from app.services import objective_capability_composer as composer
from app.services.gate_write_seal import GATE_SEALS_KEY
from app.services.tool_types import NormalizedResult
from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY, seal_approval_scope
from app.workflows import handlers, repository
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as s1
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import Query
from tests.db.test_objective_reviewer_eligibility_pg import _rpc
from tests.workflows.terminal_outcome_fixture import acknowledge_test_terminal

pytestmark = requires_pg
VENDOR = "proof_sdk"
READ, WRITE = f"{VENDOR}.deals.list", f"{VENDOR}.deals.update"
CAP_READ, CAP_WRITE = "crm.pipeline.open.read", "crm.deal.update"
ORG, RUN = worker.ORG_A, worker.RUN
OTHER_ORG = str(uuid4())
ENV_ID, CONNECTOR, OTHER_CONNECTOR, WF = (str(uuid4()) for _ in range(4))
REQUESTER, REVIEWER = s1.REQUESTER, s1.REVIEWER
ENVIRONMENT = "acceptance"
ACCOUNT, OTHER_ACCOUNT = "fixture-sdk-account", "other-tenant-account"
STATEMENT = "Help us close $500k in won revenue per quarter"
PLAY = "stalled-deal-recovery"

# The disposable schema of the S1 module, plus the columns the unpatched repository and
# composer functions write (run and step settlement, the Objective and its plan revision).
SCHEMA_ADDITIONS = """
ALTER TABLE workflow_steps ADD COLUMN IF NOT EXISTS output_snapshot jsonb, ADD COLUMN IF NOT EXISTS input_snapshot jsonb,
  ADD COLUMN IF NOT EXISTS logs text, ADD COLUMN IF NOT EXISTS error_code text, ADD COLUMN IF NOT EXISTS error_message text,
  ADD COLUMN IF NOT EXISTS is_retryable boolean, ADD COLUMN IF NOT EXISTS started_at timestamptz,
  ADD COLUMN IF NOT EXISTS completed_at timestamptz;
ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS completed_at timestamptz, ADD COLUMN IF NOT EXISTS error_message text,
  ADD COLUMN IF NOT EXISTS started_at timestamptz, ADD COLUMN IF NOT EXISTS duration_ms int;
ALTER TABLE goals ALTER COLUMN id SET DEFAULT gen_random_uuid(), ADD COLUMN IF NOT EXISTS objective text,
  ADD COLUMN IF NOT EXISTS department text, ADD COLUMN IF NOT EXISTS connected_systems jsonb,
  ADD COLUMN IF NOT EXISTS updated_at timestamptz;
ALTER TABLE goal_plans ALTER COLUMN id SET DEFAULT gen_random_uuid(), ADD COLUMN IF NOT EXISTS required_connectors jsonb,
  ADD COLUMN IF NOT EXISTS approval_gates jsonb;
"""


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_partner_registry()
    yield
    clear_partner_registry()


def manifest():
    """The connector definition: a deal read and a deal write in a fresh vendor namespace."""
    return parse_manifest({
        "manifestVersion": "1.0", "id": "com.proof.sdk.deals", "name": "Proof SDK", "version": "1",
        "vendor": VENDOR, "auth": {"type": "apiKey"},
        "actions": [
            {"id": "deals.list", "name": "List open deals", "kind": "read",
             "inputSchema": {"type": "object", "properties": {"max_records": {"type": "integer"},
                             "open_only": {"type": "boolean"}}, "additionalProperties": False}},
            {"id": "deals.update", "name": "Update a deal", "kind": "write",
             "inputSchema": {"type": "object", "properties": {"deal_id": {"type": "string"},
                             "properties": {"type": "object"}},
                             "required": ["deal_id", "properties"], "additionalProperties": False}},
        ],
    })


class _MemoryQuery(memory_store._Query):
    def is_(self, column, value):
        assert value in (None, "null")
        self.filters.append(lambda r, c=column: memory_store._path_value(r, c) is None)
        return self


class _Memory(memory_store.MemoryStore):
    def table(self, name):
        return _MemoryQuery(self, name)


class _PgQuery(Query):
    def is_(self, column, value):
        if "->" not in column:
            return super().is_(column, value)
        assert value in (None, "null")
        root, *path = column.replace("->>", "->").split("->")
        self.scan_filters.append((sql.SQL("({} #>> {}) IS NULL AND %s").format(
            sql.Identifier(root), sql.Literal(path)), True))
        return self


class _Client:
    """The PostgREST transport only: tables of the disposable database, else the in-memory store.

    RPCs run the shipped SQL functions, except ``journal_graph_dispatch`` (its migration needs the
    recovery-lease schema), which is acknowledged here for the step row the runtime names.
    """

    def __init__(self, db, pg):
        self.db, self.pg, self.memory, self.rpc_trace = db, pg, _Memory(), []

    def table(self, name):
        exists, = self.db.execute("SELECT to_regclass(%s) IS NOT NULL", (f"public.{name}",)).fetchone()
        return _PgQuery(self.db, name, lambda: None) if exists else self.memory.table(name)

    def rpc(self, name, args):
        if name == "merge_workflow_run_parameters":
            merged, = self.db.execute("SELECT public.merge_workflow_run_parameters(%s,%s)",
                                      (args["p_run_id"], Jsonb(args["p_patch"]))).fetchone()
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=merged))
        if name == "journal_graph_dispatch":
            step_id, = self.db.execute(
                "SELECT step_id FROM workflow_steps WHERE id=%s AND run_id=%s AND org_id=%s AND status='running'",
                (args["p_step_uuid"], args["p_run_id"], args["p_org_id"])).fetchone()
            checkpoint = {**args["p_checkpoint"], "journal_step_uuid": args["p_step_uuid"], "journal_step_id": step_id}
            return SimpleNamespace(execute=lambda: SimpleNamespace(data={"accepted": True, "checkpoint": checkpoint}))
        if name == "claim_objective_run":
            return _rpc(self.db)(name, args)
        request, trace = worker.SqlRpc(self.pg.host, self.pg.port, name, args), self.rpc_trace

        def execute():
            result = request.execute()
            trace.append((name, result.data.get("outcome") if isinstance(result.data, dict) else result.data))
            return result
        return SimpleNamespace(execute=execute)


def _ready_steps(brief: dict) -> list[dict]:
    return [step for step in (brief.get("plan") or {}).get("steps") or [] if step.get("status") == "ready"]


@pytest.mark.parametrize("decision", ["approved", "rejected", "tampered", "changed_properties"])
def test_definition_only_connector_is_planned_then_gated_in_run(monkeypatch, decision):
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

        settings = SimpleNamespace(disable_execute=False, disable_connectors=False)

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
        monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", acknowledge_test_terminal)

        app = FastAPI()
        app.include_router(goals.router)
        app.include_router(workflows.router)
        current = {"user_id": REQUESTER}
        for module in (goals, workflows):
            app.dependency_overrides.update({
                module.get_current_user: lambda: dict(current), module.get_org_context: lambda: ORG,
                module.get_environment_context: lambda: ENVIRONMENT, module.get_settings: lambda: settings})
        http = TestClient(app)

        # ---- The whole extension: capability bindings, one definition, its handlers and identity. ----
        for capability, action, kind in ((CAP_READ, READ, "read"), (CAP_WRITE, WRITE, "write")):
            definition = CAPABILITY_REGISTRY[capability]
            monkeypatch.setitem(CAPABILITY_REGISTRY, capability, replace(definition, bindings=(
                *definition.bindings, VendorCapabilityBinding(VENDOR, action, "Proof SDK deal", kind=kind))))

        # Control: the connector row and the bindings exist, but nothing is registered. The
        # production planner offers no ready step and sees nothing connected.
        before = http.post("/api/goals/objectives/plan", json={"statement": STATEMENT})
        assert before.status_code == 200, before.text
        assert _ready_steps(before.json()) == [] and before.json()["context"]["connected"] == []

        provider = {ACCOUNT: {"D-7": {"dealname": "Acme"}, "D-9": {"dealname": "Globex"}},
                    OTHER_ACCOUNT: {"D-7": {"dealname": "Other tenant"}}}
        untouched = json.loads(json.dumps(provider))
        provider_calls: list[tuple[str, dict]] = []

        def deals_list(ctx, params):
            assert ctx.org_id == ORG and ctx.run_id == RUN and str(ctx.connector_id) == CONNECTOR
            provider_calls.append((READ, dict(params)))
            return NormalizedResult(True, READ, {"records": [
                {"id": key, "properties": dict(value)} for key, value in provider[ACCOUNT].items()]},
                connector_id=ctx.connector_id)

        def deals_update(ctx, params):
            assert ctx.org_id == ORG and ctx.run_id == RUN and str(ctx.connector_id) == CONNECTOR
            provider_calls.append((WRITE, dict(params)))
            provider[ACCOUNT][params["deal_id"]].update(params["properties"])
            return NormalizedResult(True, WRITE, {"id": params["deal_id"]}, connector_id=ctx.connector_id)

        register_partner_connector(
            manifest(), {"deals.list": deals_list, "deals.update": deals_update},
            readiness=lambda _client, org, row, *_a, **_k: org == ORG and str(row["id"]) == CONNECTOR,
            measurement_identity=lambda _client, org, row: ACCOUNT if (
                org == ORG and str(row["id"]) == CONNECTOR and row["environment"] == ENVIRONMENT) else None)
        # ---- End of the extension. Everything below is the shared path. ----

        # ---- Plan: the registered Objective route runs the production planner and stores its plan. ----
        created = http.post("/api/goals/objectives", json={"statement": STATEMENT, "definitionConfirmed": True})
        assert created.status_code == 200, created.text
        assert created.json()["context"]["connected"] == [VENDOR]
        objective = composer.load_objective(client, ORG, created.json()["objectiveId"])
        revision = objective["plan"]
        assert revision["goal_id"] == objective["id"]
        planned = {step["playKey"]: step for step in revision["proposed_steps"]}
        step = planned[PLAY]
        # The stored revision resolved both capabilities to the definition, and the write waits for approval.
        assert step["status"] == "ready"
        assert {"approval": "always", "capability": CAP_WRITE} in step["approvals"]
        assert step["capabilityVendors"] == {CAP_READ: VENDOR, CAP_WRITE: VENDOR}
        assert step["capabilityActions"] == {CAP_READ: READ, CAP_WRITE: WRITE}
        assert revision["required_connectors"] == [VENDOR]
        # The other tenant has the same vendor row; the planner does not treat it as connected there.
        assert composer.org_context(client, OTHER_ORG, environment_name=ENVIRONMENT, settings=settings)["connected"] == []
        assert provider_calls == []  # planning read and wrote nothing

        # ---- Run: what the Objective execute route derives from the stored revision for the installed Play. ----
        client.table("play_installations").insert({
            "id": str(uuid4()), "org_id": ORG, "environment_name": ENVIRONMENT, "play_key": PLAY,
            "operating_mode": "ACT WITH APPROVAL", "status": "active"}).execute()
        installs = composer.org_context(client, ORG, environment_name=ENVIRONMENT)["playInstallations"]
        request, = [r for r in composer.execution_requests(revision["proposed_steps"], installs, objective["id"])
                    if r["state"] == "runnable"]
        assert request["playKey"] == PLAY
        catalog_play = next(p for p in sales_pipeline.PLAYS if p["key"] == request["playKey"])
        definition = definition_with_sequential_graph(catalog_play["workflow_steps"])
        write_config = next(step["config"] for step in definition["steps"] if step["id"] == "update-deal")
        assert not write_config.get("params")
        assert set(write_config["param_sources"]) == {"deal_id", "properties", "connector_id"}
        assert all(source.get("from_step") for source in write_config["param_sources"].values())
        # The run parameters the Play run passes on (plays._run_play), sealed as the run-start route seals them.
        parameters = {"_core_objective_environment": ENV_ID,
                      "play": {"key": request["playKey"], "objective_id": objective["id"],
                               "execution_authority": "canonical_workflow_runtime",
                               "capability_vendors": dict(request["capabilityVendors"])},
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

        # The model behind the analysis step: a deterministic stub that selects the first record the provider holds.
        selection = {"deal_id": next(iter(provider[ACCOUNT])), "properties": {"next_step": "Call the champion"}}

        async def analysis(_settings, *, step_def, **_k):
            answer = "One deal has gone quiet.\n" + json.dumps(selection)
            return {"source_output": {"answer": answer, "summary": "analysis"}, "summary": "analysis"}
        monkeypatch.setattr(handlers, "execute_agent_step_with_handoff", analysis)

        def run_state():
            return db.execute("SELECT status, approval_status, parameters FROM workflow_runs WHERE id=%s", (RUN,)).fetchone()

        def steps():
            # Steps that were worked on; before that each is only planned.
            return db.execute("SELECT step_id, status FROM workflow_steps WHERE run_id=%s AND status <> 'pending' ORDER BY step_index",
                              (RUN,)).fetchall()

        def receipts():
            return db.execute("""SELECT status, dispatch_committed_at IS NOT NULL, authority_run_id::text, connector_id::text,
                                        invoke_action, org_id::text FROM write_invoke_idempotency""").fetchall()

        def writes():
            return [params for action, params in provider_calls if action == WRITE]

        # ---- Run approval: the requester is refused; nothing has been read or written yet. ----
        refused = http.post(f"/api/workflows/runs/{RUN}/approve", json={})
        assert refused.status_code == 403 and refused.json()["detail"]["reason"] == "requester"
        assert provider_calls == [] and steps() == []
        current["user_id"] = REVIEWER
        started = http.post(f"/api/workflows/runs/{RUN}/approve", json={})
        assert started.status_code == 200, started.text

        # ---- Gate node: the runtime read through the definition, analysed, and paused at the approval node. ----
        assert (started.json()["status"], started.json()["approval_status"]) == ("awaiting_approval", "approved")
        status, approval_status, paused = run_state()
        assert (status, approval_status) == ("awaiting_approval", "approved")
        assert steps() == [("read-stalled", "completed"), (f"{PLAY}-analyze", "completed")]
        assert [action for action, _ in provider_calls] == [READ]
        assert provider_calls[0][1]["connector_id"] == CONNECTOR
        gate = paused["_graph_execution"]["paused_at_node"]
        assert gate == "approve-next-step"
        # The gate shows the exact write: the record the analysis selected from the run's own read, on the
        # connection that read came from.
        shown = paused["_graph_execution"]["approval_context"]["proposed_writes"]
        assert [(w["node_id"], w["invoke_action"]) for w in shown] == [("update-deal", f"capability.{CAP_WRITE}")]
        assert shown[0]["arguments"] == {**selection, "connector_id": CONNECTOR}
        # Showing is not approving: nothing is sealed, claimed or sent.
        assert not paused[APPROVAL_SCOPE_KEY].get(GATE_SEALS_KEY)
        assert writes() == [] and receipts() == [] and client.rpc_trace == []
        assert provider == untouched

        # The requester cannot release the write at the gate either.
        current["user_id"] = REQUESTER
        own = http.post(f"/api/workflows/runs/{RUN}/resume", json={"decision": "approved"})
        assert own.status_code == 403 and own.json()["detail"]["reason"] == "requester"
        assert run_state()[0] == "awaiting_approval" and writes() == [] and receipts() == []
        current["user_id"] = REVIEWER

        if decision in {"tampered", "changed_properties"}:
            # The checkpoint is changed after the gate showed the write: another record of the same read.
            other = next(key for key in provider[ACCOUNT] if key != selection["deal_id"])
            tampered = json.loads(json.dumps(paused["_graph_execution"]))
            offered = tampered["approval_context"]["proposed_writes"][0]["arguments"]
            if decision == "tampered":
                offered["deal_id"] = other
            else:
                offered["properties"] = {"next_step": "Different instruction"}
            db.execute("UPDATE workflow_runs SET parameters = parameters || %s WHERE id=%s",
                       (Jsonb({"_graph_execution": tampered}), RUN))
        resumed = http.post(f"/api/workflows/runs/{RUN}/resume",
                            json={"decision": "rejected" if decision == "rejected" else "approved"})
        settled = run_state()[2]

        if decision != "approved":
            # Rejected, or approved against a write that is no longer the one shown: the provider is not written.
            # Nothing is sealed, claimed or committed, and the write step never starts. (The run's
            # terminal status is not asserted: terminal persistence is a fixture in this module.)
            assert writes() == [] and provider == untouched, resumed.text
            assert not (settled.get(APPROVAL_SCOPE_KEY) or {}).get(GATE_SEALS_KEY)
            assert receipts() == [] and client.rpc_trace == []
            assert "update-deal" not in [step_id for step_id, _ in steps()]
            return

        # ---- Approved: the runtime sealed what was shown and dispatched exactly that. ----
        assert resumed.status_code == 200, resumed.text
        # The write is not source-verified in-run (the definition declares no field proof for this
        # shape), so the honest rollup is partial_success; it must not be failed.
        assert resumed.json()["status"] in {"completed", "partial_success"}, resumed.text
        assert steps() == [("read-stalled", "completed"), (f"{PLAY}-analyze", "completed"),
                           (gate, "completed"), ("update-deal", "completed")]
        seals = settled[APPROVAL_SCOPE_KEY][GATE_SEALS_KEY]
        assert [{k: v for k, v in seal.items() if k != "gate_node_id"} for seal in seals] == shown
        assert [seal["gate_node_id"] for seal in seals] == [gate]
        # One provider write, with the sealed record and values on the sealed connection.
        sent, = writes()
        assert "play" not in sent
        assert {k: sent[k] for k in shown[0]["arguments"]} == shown[0]["arguments"]
        assert provider[ACCOUNT][selection["deal_id"]] == {**untouched[ACCOUNT][selection["deal_id"]],
                                                           **selection["properties"]}
        # Through the governed spine: claim, recovery binding, fenced commit, finalize.
        assert client.rpc_trace == [
            ("claim_approved_autonomous_write", "claimed"), ("bind_write_recovery_context", "bound"),
            ("commit_run_write_dispatch", "committed"), ("finalize_write_invoke_idempotency", "finalized")]
        assert receipts() == [("completed", True, RUN, CONNECTOR, WRITE, ORG)]
        # Only the selected record of this tenant changed.
        assert provider[OTHER_ACCOUNT] == untouched[OTHER_ACCOUNT]
        assert {k: v for k, v in provider[ACCOUNT].items() if k != selection["deal_id"]} == {
            k: v for k, v in untouched[ACCOUNT].items() if k != selection["deal_id"]}

        # The gate is not replayable: a second approval releases nothing.
        again = http.post(f"/api/workflows/runs/{RUN}/resume", json={"decision": "approved"})
        assert again.status_code != 200, again.text
        assert len(writes()) == 1 and len(receipts()) == 1
