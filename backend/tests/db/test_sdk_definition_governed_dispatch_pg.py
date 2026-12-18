"""AUTO-3c: a connector added by definition only goes through the canonical approval and governed dispatch.

The connector here exists only as an SDK manifest, its handlers and a
measurement identity, registered through ``register_partner_connector``. No
planner, approval, execution, receipt or measurement module is changed or
patched to know about it. On one disposable PostgreSQL ledger the same parts
are real as in ``test_objective_freshservice_receipt_pg`` (the S1-shaped
journey this module reuses):

* the registered approval route with a distinct eligible reviewer;
* the workflow worker -> handler -> ``invoke_tool`` write spine, with the real
  claim, recovery-binding, dispatch-commit (authority fence) and finalize RPCs;
* the executor the tool registry itself resolves for the SDK action (the
  shared worker helper is handed exactly that executor);
* the ACTIONED recorder, the SDK's guarded independent read, the Outcome Pack
  measurement and Objective progress.

Fixture boundaries: the provider is a local table changed by the SDK write
handler and read back by the SDK read handler; the verification recipe is the
existing SLA recipe re-pointed at the SDK definition's actions. Nothing here
certifies a live provider, and this module is evidence for review, not an
attestation.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.connectors.sdk import clear_partner_registry
from app.connectors.sdk.registry import (
    get_public_partner_executor,
    register_partner_connector,
)
from app.outcome_packs import registry as packs
from app.routers import workflows
from app.services import execution_outcome as eo
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services import tool_service
from app.services.connector_output_refs import (
    collect_connector_output_refs,
    enrich_invoke_tool_snapshot,
)
from app.services.gate_write_seal import _fingerprint, seal_gate_writes
from app.services.tool_types import NormalizedResult
from app.services.workflow_approval_scope import (
    APPROVAL_SCOPE_KEY,
    block_invoke_by_approval_scope,
    seal_approval_scope,
)
from app.workflows import repository
from app.workflows.step_outcome import step_outcome_rollup
from tests.connectors.sdk.test_partner_outcome_verification import (
    READ,
    VENDOR,
    WRITE,
    handler_map,
    manifest,
)
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as s1
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import ENV, GOAL, PLAN, WF, Query
from tests.db.test_objective_receipt_outcome_pg import Client
from tests.db.test_objective_reviewer_eligibility_pg import (
    _persist_substituted_execution_status,
    _rpc,
)

pytestmark = requires_pg
ORG, RUN = worker.ORG_A, worker.RUN
OTHER_ORG = str(uuid4())
CONNECTOR, OTHER_CONNECTOR = str(uuid4()), str(uuid4())
RECORD = 4242
ACCOUNT = "fixture-sdk-account"
METRIC = "tickets_resolved_within_sla"
ARGS = {"record": str(RECORD), "status": "resolved", "priority": 2, "connector_id": CONNECTOR}
SOURCE = {"connector_id": CONNECTOR, "environment": "acceptance", "account": ACCOUNT, "record_id": str(RECORD)}
REQUESTER, REVIEWER = s1.REQUESTER, s1.REVIEWER


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_partner_registry()
    yield
    clear_partner_registry()


def _seed(db) -> str:
    step = str(uuid4())
    # The saved step carries the write and its arguments; the run's approval scope seals exactly that.
    definition = {"steps": [{"id": "write-1", "type": "invoke_tool",
                             "config": {"action": WRITE, "connector_id": CONNECTOR, "params": dict(ARGS)}}]}
    # The run-start route seals the definition's write surface with this same production function.
    parameters = {"_core_objective_environment": ENV,
                  "play": {"key": "sla-rescue", "version": "1", "objective_id": GOAL},
                  APPROVAL_SCOPE_KEY: seal_approval_scope(definition)}
    db.execute("INSERT INTO organizations VALUES (%s, NULL)", (ORG,))
    db.execute("INSERT INTO environments VALUES (%s,%s,'acceptance',true)", (ENV, ORG))
    for user in (REQUESTER, REVIEWER):
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, user))
    db.execute("INSERT INTO goals(id,org_id,category,success_metrics,status) VALUES (%s,%s,'objective',%s,'active')",
               (GOAL, ORG, Jsonb({"contract": {"environmentId": ENV, "metricKey": METRIC}})))
    db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,'[]')",
               (PLAN, ORG, GOAL, Jsonb({"revision": 1, "environmentId": ENV})))
    db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,workflow_version_id,run_hash,environment,environment_id,
                      run_type,status,triggered_by,required_approvals,approver_roles,approval_status,definition_snapshot,parameters)
                  VALUES (%s,%s,%s,%s,'hash','acceptance',%s,'execute','pending_approval',%s,1,%s,'pending_approval',%s,%s)""",
               (RUN, ORG, WF, str(uuid4()), ENV, REQUESTER, Jsonb(["admin", "owner"]),
                Jsonb(definition), Jsonb(parameters)))
    db.execute("INSERT INTO workflow_steps(id,org_id,run_id,step_id,step_index,step_name,step_type,status) "
               "VALUES (%s,%s,%s,'write-1',0,'Write','invoke_tool','pending')", (step, ORG, RUN))
    # The definition's connector rows: this workspace's, and another tenant's with the same vendor.
    for connector, org in ((CONNECTOR, ORG), (OTHER_CONNECTOR, OTHER_ORG)):
        db.execute("INSERT INTO connectors(id,org_id,environment,vendor,type,status) "
                   "VALUES (%s,%s,'acceptance',%s,%s,'active')", (connector, org, VENDOR, VENDOR))
    # The independent provider: one record per tenant account, both unresolved.
    db.execute("CREATE TABLE fixture_sdk_records(id int, account text, state text, priority int, "
               "PRIMARY KEY (id, account))")
    db.execute("INSERT INTO fixture_sdk_records VALUES (%s,%s,'open',1), (%s,'other-tenant-account','open',1)",
               (RECORD, ACCOUNT, RECORD))
    return step


def test_definition_only_connector_through_canonical_approval_and_governed_dispatch(monkeypatch):
    with pg_cluster(*s1._schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        db.execute("SET request.jwt.claim.role='service_role'")
        monkeypatch.setattr(worker, "ACTION", WRITE)
        route_client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=_rpc(db))
        monkeypatch.setattr(worker.PgClient, "table", lambda _, t: route_client.table(t), raising=False)

        # ---- The whole extension: one definition, its handlers and its account identity. ----
        provider_writes, provider_reads = [], []

        def sdk_change(ctx, params):
            assert ctx.org_id == ORG and ctx.run_id == RUN and str(ctx.connector_id) == CONNECTOR
            changed = db.execute("UPDATE fixture_sdk_records SET state=%s, priority=%s WHERE id=%s AND account=%s",
                                 (params["status"], params.get("priority"), int(params["record"]), ACCOUNT)).rowcount
            provider_writes.append((ctx.run_id, dict(params)))
            return NormalizedResult(True, WRITE, {"accepted": changed == 1}, connector_id=ctx.connector_id)

        def sdk_get(ctx, params):
            # Provider evidence is the provider's own row for the connector's account, not the write payload.
            assert ctx.expected_measurement_source is None
            row = db.execute("SELECT id,account,state,priority FROM fixture_sdk_records WHERE id=%s AND account=%s",
                             (int(params["key"]), ACCOUNT)).fetchone()
            provider_reads.append(params["key"])
            observed = {"connector_id": str(ctx.connector_id), "environment": ctx.environment_name,
                        "account": row[1], "record_id": str(row[0])}
            return NormalizedResult(True, READ, {"ticket": {
                "id": row[0], "state": row[2], "priority": row[3],
                "created_at": "2026-12-08T08:00:00Z", "due_by": "2026-12-08T14:00:00Z",
                "stats": {"resolved_at": "2026-12-08T12:00:00Z"},
            }}, connector_id=ctx.connector_id, measurement_source=observed)

        handlers = handler_map()
        handlers["records.change"] = Mock(side_effect=sdk_change)
        handlers["records.get"] = Mock(side_effect=sdk_get)
        register_partner_connector(
            manifest(), handlers, readiness=Mock(return_value=True),
            measurement_identity=lambda _client, org, row: ACCOUNT if (
                org == ORG and str(row["id"]) == CONNECTOR and row["environment"] == "acceptance") else None)
        # The existing SLA verification recipe, re-pointed at the definition's actions (business recipe data).
        definitions = packs.verification_recipes()
        template_pack, template = next((p, r) for p, r in definitions
                                       if s1.ACTION in r.match_actions
                                       and any(c.metric_key == METRIC for c in r.contributions))
        recipe = template.model_copy(update={
            "key": "sdk-definition-sla", "source_system": VENDOR, "match_actions": [WRITE],
            "read_action": READ, "record_type": "ticket", "record_id_param": "key",
            "record_id_fields": ["record"], "read_params": {}, "baseline_read": False})
        monkeypatch.setattr(packs, "verification_recipes", lambda: [*definitions, (template_pack, recipe)])
        # ---- End of the extension. Everything below is the shared path. ----

        # The run is created after the definition is registered, so its write is sealed as a write.
        db.execute("RESET request.jwt.claim.role")
        step = _seed(db)
        db.execute("SET request.jwt.claim.role='service_role'")

        # The tool registry itself resolves the definition's guarded executor for the action.
        resolved = tool_service._resolve_tool_executor(WRITE, SimpleNamespace(settings=SimpleNamespace()))
        sdk_executor = get_public_partner_executor(WRITE)
        assert sdk_executor is not None and resolved is not None

        def scoped_connector(_client, org_id, connector_id, *, environment_name):
            rows = db.execute("SELECT to_jsonb(c.*) FROM connectors c WHERE id=%s AND org_id=%s AND environment=%s "
                              "AND deleted_at IS NULL", (connector_id, org_id, environment_name)).fetchall()
            return rows[0][0] if len(rows) == 1 else None
        monkeypatch.setattr("app.connectors.repository.get_connector", scoped_connector)
        monkeypatch.setattr("app.connectors.rate_limit.enforce_rate_limit", lambda *_a, **_k: None)
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read",
                            lambda ctx, action, params: get_public_partner_executor(action)(ctx, params))
        monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification",
                            lambda **_: None)

        rpc_trace, handled = [], []
        original = worker.SqlRpc.execute

        def traced(request):
            result = original(request)
            verdict = result.data.get("outcome") if isinstance(result.data, dict) else result.data
            rpc_trace.append((request.name, verdict))
            return result
        monkeypatch.setattr(worker.SqlRpc, "execute", traced)

        def handler_snapshot(context, result, params):
            from app.workflows.handlers import (
                _attach_step_verification,
                _truncate_output_snapshot,
            )
            context.config = {**context.config, "connector_id": params["connector_id"]}
            snapshot = enrich_invoke_tool_snapshot(action=WRITE, data=result.to_step_output(), success=True, params=params)
            handled.append(_truncate_output_snapshot(_attach_step_verification(context, WRITE, params, result, snapshot)))

        def run_worker(params=None, *, claim_running=False):
            run_status, = db.execute("SELECT status FROM workflow_runs WHERE id=%s AND org_id=%s", (RUN, ORG)).fetchone()
            if claim_running:
                # A worker that wrongly believes the run is running: the database must still refuse.
                run_status = "running"
            try:
                return worker.child_worker(pg.host, pg.port, "", "lineage", "", lineage=True,
                                           local_executor=sdk_executor, write_params=dict(params or ARGS),
                                           check_result=handler_snapshot, run_status=run_status)
            except AssertionError:
                return None

        noop = lambda *_a, **_k: None
        for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started",
                     "emit_execute_rejected", "require_feature"):
            monkeypatch.setattr(workflows, name, noop)
        monkeypatch.setattr(workflows, "get_supabase_client", lambda _: route_client)
        monkeypatch.setattr(workflows, "get_plan_for_org", lambda *_: {})
        monkeypatch.setattr(repository, "mirror_legacy_run_to_contract", noop)
        monkeypatch.setattr("app.services.approval_record_service.finalize_contract_approval", noop)
        monkeypatch.setattr("app.services.transparency_service.record_human_override", noop)

        # The real atomic parameter merge the gate seal is written through.
        db.execute((MIGRATIONS / "20261116160849_atomic_workflow_run_parameters.sql").read_text())

        def merge_rpc(name, args):
            assert name == "merge_workflow_run_parameters"
            merged, = db.execute("SELECT public.merge_workflow_run_parameters(%s,%s)",
                                 (args["p_run_id"], Jsonb(args["p_patch"]))).fetchone()
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=merged))
        sealing_client = SimpleNamespace(table=route_client.table, rpc=merge_rpc)

        def step_engine(*_args):
            assert db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s",
                              (RUN,)).fetchone() == ("running", "approved")
            db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s AND status='pending'", (step,))
            # The approved gate's seal for this write, recorded by the production sealing function in the
            # run's approval scope. The graph runtime's gate node itself is not executed in this module.
            parameters, = db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (RUN,)).fetchone()
            seal_gate_writes(sealing_client, RUN, parameters, "approval", [{
                "node_id": "write-1", "invoke_action": WRITE, "arguments": dict(ARGS),
                "fingerprint": _fingerprint(WRITE, ARGS)}])
            status = "completed" if run_worker() else "failed"
            return _persist_substituted_execution_status(db, ORG, RUN, status), [], [], False
        monkeypatch.setattr(workflows, "execute_workflow_steps", step_engine)

        def provider_rows():
            return db.execute("SELECT account,state,priority FROM fixture_sdk_records ORDER BY account").fetchall()
        untouched = [(ACCOUNT, "open", 1), ("other-tenant-account", "open", 1)]

        # Negative 1: before approval the worker reaches the real claim and is refused; nothing is sent.
        assert not run_worker(claim_running=True)
        assert not provider_writes and provider_rows() == untouched
        assert db.execute("SELECT count(*) FROM write_invoke_idempotency WHERE dispatch_committed_at IS NOT NULL"
                          ).fetchone() == (0,)
        unapproved_trace = list(rpc_trace)
        assert ("commit_run_write_dispatch", "committed") not in unapproved_trace

        app = FastAPI()
        app.include_router(workflows.router)
        current = {"user_id": REQUESTER}
        app.dependency_overrides.update({
            workflows.get_current_user: lambda: dict(current), workflows.get_org_context: lambda: ORG,
            workflows.get_environment_context: lambda: "acceptance",
            workflows.get_settings: lambda: SimpleNamespace(disable_execute=False, disable_connectors=False),
        })
        http = TestClient(app)

        # Canonical approval: the requester is refused; a distinct eligible reviewer approves.
        refused = http.post(f"/api/workflows/runs/{RUN}/approve", json={})
        assert refused.status_code == 403 and refused.json()["detail"]["reason"] == "requester"
        assert not provider_writes
        current["user_id"] = REVIEWER
        approved = http.post(f"/api/workflows/runs/{RUN}/approve", json={})
        assert approved.status_code == 200, approved.text
        assert (approved.json()["status"], approved.json()["approval_status"]) == ("completed", "approved")

        # Negative 2: the run's approval scope sealed the saved write. The shared approval-scope check refuses
        # any other payload for this action and admits the sealed one.
        sealed_parameters, sealed_definition, required = db.execute(
            "SELECT parameters, definition_snapshot, required_approvals FROM workflow_runs WHERE id=%s", (RUN,)).fetchone()
        assert isinstance(sealed_parameters.get(APPROVAL_SCOPE_KEY), dict), "the run carries its sealed scope"
        run_row = {"required_approvals": required, "parameters": sealed_parameters}

        def scope_block(params):
            return block_invoke_by_approval_scope(
                invoke_action=WRITE, run_row=run_row, run_parameters=sealed_parameters,
                definition=sealed_definition, invoke_params=params, step_id="write-1")
        mismatch = scope_block({**ARGS, "status": "closed"})
        assert mismatch is not None and mismatch["error_code"] == "approval_scope_args_mismatch", mismatch
        assert scope_block({**ARGS, "record": str(RECORD + 1)}) is not None
        assert scope_block(dict(ARGS)) is None

        # Governed dispatch: exactly one provider effect, through the claim, binding, fenced commit and finalize.
        assert [run for run, _ in provider_writes] == [RUN]
        assert {k: provider_writes[0][1][k] for k in ("record", "status", "priority")} == {
            "record": str(RECORD), "status": "resolved", "priority": 2}
        approved_trace = rpc_trace[len(unapproved_trace):]
        assert [entry for entry in approved_trace if entry[0] != "stage_durable_core_handoff"] == [
            ("claim_approved_autonomous_write", "claimed"), ("bind_write_recovery_context", "bound"),
            ("commit_run_write_dispatch", "committed"), ("finalize_write_invoke_idempotency", "finalized")]
        # Only this tenant's provider record changed.
        assert provider_rows() == [(ACCOUNT, "resolved", 2), ("other-tenant-account", "open", 1)]

        receipts = db.execute("""SELECT id::text, status, claim_generation, dispatch_claim_generation,
                                        dispatch_committed_at IS NOT NULL, authority_run_id::text, connector_id,
                                        invoke_action, original_args->'_approved_measurement_source'
                                 FROM write_invoke_idempotency WHERE dispatch_committed_at IS NOT NULL""").fetchall()
        assert len(receipts) == 1
        receipt_id, status, generation, dispatched, committed, authority, connector, action, bound = receipts[0]
        assert (status, committed, dispatched, authority, connector, action) == (
            "completed", True, generation, RUN, CONNECTOR, WRITE)
        # The approved measurement source came from the definition's identity, bound before dispatch.
        assert bound == SOURCE
        assert db.execute("SELECT count(*) FROM write_invoke_idempotency WHERE org_id=%s", (OTHER_ORG,)).fetchone() == (0,)

        client = Client(db)
        monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
        monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                            lambda *_a, **_k: {"metrics": []})

        def progress():
            return composer.objective_progress(client, ORG, GOAL)
        assert progress()["attributedToObjective"] == {}  # dispatch is not an outcome

        snapshot, = handled
        step_row = {"status": "completed", "step_name": "Write", "step_type": "invoke_tool", "output_snapshot": snapshot}
        refs = collect_connector_output_refs([step_row])
        assert [r["invoke_action"] for r in refs] == [WRITE]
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

        now = datetime(2026, 12, 9, tzinfo=UTC)

        def measure(row, org=ORG):
            reader = measurement.tool_reader(client, org, settings=SimpleNamespace(),
                                             environment_name="acceptance", connector_id=CONNECTOR)
            row = {**row, "created_at": (now - timedelta(hours=12)).isoformat()}
            return measurement.measure_actioned_row(client, org, row, reader=reader, now=now)

        def verified_ids():
            return sorted(r[0] for r in db.execute("""SELECT id::text FROM intelligence_outcome_events
                WHERE metadata->>'verification_state'='VERIFIED SUCCESS'""").fetchall())

        first, = actioned()
        assert first["workflow_run_id"] == RUN
        assert first["metadata"]["objective_credit_basis"] == "durable_receipt"
        assert first["metadata"]["governed_receipt"]["receiptId"] == receipt_id
        assert first["metadata"]["governed_receipt"]["source"] == SOURCE
        assert progress()["attributedToObjective"] == {} and progress()["actionsAwaitingVerification"] == 1

        # Independent readback through the definition's guarded read, then one credit.
        reads_before = len(provider_reads)
        assert measure(first).verified >= 1
        assert len(provider_reads) > reads_before
        credited = progress()["attributedToObjective"]
        assert credited.get(METRIC) == 1.0
        ids = verified_ids()
        assert ids

        # Replay: a redelivered terminal run and an in-flight replay never repeat the write or the credit.
        assert run_worker()
        assert [run for run, _ in provider_writes] == [RUN]
        assert db.execute("UPDATE workflow_runs SET status='running' WHERE id=%s AND status='completed' "
                          "RETURNING id::text", (RUN,)).fetchone() == (RUN,)
        try:
            assert run_worker()
        finally:
            _persist_substituted_execution_status(db, ORG, RUN, "completed")
        assert [run for run, _ in provider_writes] == [RUN]
        assert rpc_trace.count(("claim_approved_autonomous_write", "replay")) == 1
        assert db.execute("SELECT id::text, status FROM write_invoke_idempotency "
                          "WHERE dispatch_committed_at IS NOT NULL").fetchall() == [(receipt_id, "completed")]
        assert measure(first).verified == 0
        assert [r["id"] for r in actioned()] == [first["id"]]
        assert verified_ids() == ids and progress()["attributedToObjective"] == credited

        # Cross-tenant: the other workspace has the same vendor connected; nothing of this run reaches it.
        other = composer.objective_progress(client, OTHER_ORG, GOAL)
        assert other is None or other["attributedToObjective"] == {}
        # The same ACTIONED row measured as the other tenant proves nothing and credits nothing.
        foreign = measure(first, org=OTHER_ORG)
        assert foreign.verified == 0, foreign.as_dict()
        assert verified_ids() == ids and progress()["attributedToObjective"] == credited
        assert provider_rows() == [(ACCOUNT, "resolved", 2), ("other-tenant-account", "open", 1)]
        assert db.execute("SELECT count(*) FROM intelligence_outcome_events WHERE org_id=%s", (OTHER_ORG,)).fetchone() == (0,)
