"""DEC-012 play execution path: registered Play entry points -> approval -> worker -> receipt -> verified outcome.

Two registered ways to start the same Play bound to one workflow:

* ``POST /api/goals/objectives/{id}/execute`` - the Objective path. It opens an
  Objective-governed run (atomic reviewer-eligible claim) and is the only path
  whose verified results may be credited to the Objective.
* ``POST /api/plays/{key}/runs`` with ``objectiveId`` - a manual Play run. Its
  approval is the generic workflow approval (the requester may approve it), so
  its verified results stay visible but earn the Objective nothing.

Both then share the real downstream chain on one disposable ledger: the
approval route, the workflow worker -> handler -> ``invoke_tool`` receipt RPCs,
the real outcome finalizer and the Outcome Pack measurement. Provider-free and
synthetic: Freshservice is a local table and SLA evidence is a fixture re-read.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.routers import goals, plays, workflows
from app.services import execution_outcome as eo
from app.services import objective_capability_composer as composer
from app.services import play_outcome_measurement as measurement
from app.services.connector_output_refs import collect_connector_output_refs, enrich_invoke_tool_snapshot
from app.workflows import repository
from app.workflows.step_outcome import step_outcome_rollup
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, Query, registration_dependencies
from tests.db.test_objective_receipt_outcome_pg import TICKET, Client, _ledger_sql, approved_source, observing
from tests.db.test_objective_reviewer_eligibility_pg import ATOMIC_CLAIM, _rpc

pytestmark = requires_pg
ORG = worker.ORG_A
ENV, GOAL, PLAN, WF, VERSION, INSTALL, REQUESTER, REVIEWER = (str(uuid4()) for _ in range(8))
ACTION = "freshservice.tickets.update_status"
WRITE = {"ticket_id": TICKET, "status": 4, "connector_id": "qa-freshservice"}
DEFINITION = {"name": "SLA rescue", "steps": [{"id": "write-1", "name": "Write", "type": "invoke_tool",
                                                "config": {"action": ACTION}}]}


def _schema():
    return (
        DDL, *registration_dependencies(),
        (MIGRATIONS / "20261210004000_observed_pending_step_registration.sql").read_text(),
        (MIGRATIONS / "20261206202000_bind_workflow_run_environment_at_insert.sql").read_text(),
        "CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';",
        worker.MIGRATION.read_text(), worker.GRANTS.read_text(), worker.ATOMIC.read_text(),
        worker.CONTEXT.read_text(), worker.DISPATCH.read_text(),
        *(next(MIGRATIONS.glob(f"{v}*")).read_text() for v in ("20261210005000", "20261210006000")),
        *_ledger_sql()[:-2],
        """ALTER TABLE organizations ADD COLUMN settings jsonb;
        ALTER TABLE goals ADD COLUMN created_at timestamptz DEFAULT '2026-12-01';
        CREATE TABLE organization_members(org_id uuid, user_id uuid, role text);
        CREATE TABLE run_approvals(run_id uuid, org_id uuid, approver_id uuid, status text, comment text,
            UNIQUE(run_id, approver_id));
        CREATE TABLE fixture_tickets(id int PRIMARY KEY, status int);""",
        ATOMIC_CLAIM,
    )


def _seed(db):
    db.execute("INSERT INTO organizations VALUES (%s, NULL)", (ORG,))
    db.execute("INSERT INTO environments VALUES (%s,%s,'acceptance',true)", (ENV, ORG))
    for user in (REQUESTER, REVIEWER):
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, user))
    db.execute("INSERT INTO goals(id,org_id,category,success_metrics,status) VALUES (%s,%s,%s,%s,'active')",
               (GOAL, ORG, composer.GOAL_CATEGORY,
                Jsonb({"contract": {"environmentId": ENV, "metricKey": "tickets_resolved_within_sla"}})))
    db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,%s)",
               (PLAN, ORG, GOAL, Jsonb({"environmentId": ENV, "revision": 1}), Jsonb([{"playKey": "sla-rescue"}])))
    db.execute("INSERT INTO fixture_tickets VALUES (%s, 2)", (TICKET,))


def _patch_entry_points(monkeypatch, client, settings):
    active = lambda *_: {"id": VERSION, "definition": DEFINITION}  # noqa: E731
    noop = lambda *_a, **_k: None  # noqa: E731
    for module, replacements in (
        (goals, {"shared_service_client": lambda *_: client}),
        (composer, {"org_context": lambda *_a, **_k: {"playInstallations": {}},
                    "execution_requests": lambda *_: [dict(playKey="sla-rescue", installationId=INSTALL,
                                                           state="runnable", capabilityVendors={})]}),
        (plays, {"get_supabase_client": lambda *_: client,
                 "_load_installation": lambda *_a, **_k: {"operating_mode": "ACT WITH APPROVAL"},
                 "connected_vendors": lambda *_: set(),
                 "resolve_play_readiness": lambda *_a, **_k: SimpleNamespace(act_with_approval_ready=True),
                 "_observed_signals": lambda *_: set(), "list_play_workflow_bindings": lambda *_: [{"workflowId": WF}],
                 "get_workflow_def": lambda *_: {"id": WF}, "resolve_policy": lambda *_: (1, ["admin"]),
                 "write_audit_event": noop}),
        (workflows, {"get_supabase_client": lambda *_: client, "get_plan_for_org": lambda *_: {},
                     "get_workflow_def": lambda *_: {"id": WF},
                     "stored_play_binding": lambda *_a, **_k: {"key": "sla-rescue", "version": "1"},
                     "get_active_workflow_version": active, "validate_definition": lambda d: d,
                     "validate_execute_steps": lambda *_: None,
                     "enrich_vertical_workflow_parameters": lambda _o, _w, p, *_a, **_k: p,
                     "resolve_policy": lambda *_: (1, ["admin"]), "get_user_role": lambda *_: "admin",
                     "check_concurrency": noop, "require_feature": noop,
                     "evaluate_policy": lambda *_: SimpleNamespace(allowed=True, required_approvals=1,
                                                                   approver_roles=["admin"], approval_floor_applied=False),
                     **dict.fromkeys(["_record_workflow_run_usage", "emit_execute_created", "emit_execute_pending_approval",
                                      "emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started",
                                      "emit_execute_rejected"], noop)}),
        (repository, {"get_active_workflow_version": active, "mirror_legacy_run_to_contract": noop}),
    ):
        for name, value in replacements.items():
            monkeypatch.setattr(module, name, value)
    for path, fn in {
        "app.workflows.definition_resolver.resolve_executable_definition": lambda _c, _o, _w, v, _e: v,
        "app.services.vertical_workflow_helper.enrich_vertical_workflow_parameters": lambda *_a, **_k: {},
        "app.services.work_loop_links.resolve_run_links": lambda *_a, **_k: (None, None),
        "app.services.org_approval_rules.required_approvals_for_definition": lambda *_, **_k: 1,
        "app.services.workflow_approval_scope.persist_run_approval_scope": lambda *_: None,
        "app.services.approval_record_service.sync_workflow_pending_approval": noop,
        "app.services.approval_record_service.finalize_contract_approval": noop,
        "app.services.transparency_service.record_human_override": noop,
        "app.services.notification_emitter.emit_notification": noop,
        "app.services.write_success_verification.schedule_write_success_verification": lambda **_: None,
        "app.services.cognitive_metrics.get_org_metric_semantics": lambda *_: {},
        "app.services.business_metrics_service.compute_business_metrics": lambda *_a, **_k: {"metrics": []},
    }.items():
        monkeypatch.setattr(path, fn)


@pytest.mark.parametrize("entry", ["goal_route", "manual_play_route"])
def test_play_entry_point_decides_objective_credit(entry, monkeypatch):
    with pg_cluster(*_schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        _seed(db)
        db.execute("SET request.jwt.claim.role='service_role'")
        route_client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=_rpc(db))
        settings = SimpleNamespace(policy_allowed_envs="", policy_max_steps=0, policy_max_runtime_seconds=0,
                                   disable_execute=False, disable_connectors=False)
        _patch_entry_points(monkeypatch, route_client, settings)

        # 1. Start the Play through a registered entry point.
        app = FastAPI()
        app.include_router(goals.router)
        app.include_router(plays.router)
        app.include_router(workflows.router)
        current = {"user_id": REQUESTER}
        member = lambda: ({"user_id": current["user_id"]}, ORG, "admin")  # noqa: E731

        async def no_observation(_target):
            return None
        app.state.goal_recommendation_reviewer = no_observation
        app.dependency_overrides.update({
            goals.require_org_member: member, goals.get_environment_context: lambda: "acceptance",
            goals.get_settings: lambda: settings,
            plays.require_org_member: member, plays.get_environment_context: lambda: "acceptance",
            plays.get_settings: lambda: settings,
            workflows.get_current_user: lambda: dict(current), workflows.get_org_context: lambda: ORG,
            workflows.get_environment_context: lambda: "acceptance",
            workflows.get_settings: lambda: settings,
        })
        http = TestClient(app)
        if entry == "goal_route":
            started = http.post(f"/api/goals/objectives/{GOAL}/execute", json={})
            assert started.status_code == 200 and started.json()["started"] == ["sla-rescue"], started.text
        else:
            # Naming the objective does not make a manual run Objective-governed.
            started = http.post("/api/plays/sla-rescue/runs", json={
                "installationId": INSTALL, "objectiveId": GOAL})
            assert started.status_code == 200 and started.json()["status"] == "awaiting_approval", started.text
        (run_id, marker, play), = db.execute("""SELECT id::text, parameters->>'_core_objective_environment',
                                                       parameters->'play' FROM workflow_runs""").fetchall()
        assert play["key"] == "sla-rescue" and play["objective_id"] == GOAL
        assert marker == (ENV if entry == "goal_route" else None)
        (play_run_ids,), = db.execute("SELECT workflow_run_ids FROM play_runs").fetchall()
        assert play_run_ids == [run_id]

        # 2. Approval, then the worker's governed write with its durable receipt.
        monkeypatch.setattr(worker, "ACTION", ACTION)
        monkeypatch.setattr(worker, "RUN", run_id)
        monkeypatch.setattr(worker.PgClient, "table", lambda _, t: route_client.table(t), raising=False)
        writes, snapshots = [], []

        def freshservice(ctx, args):
            assert ctx.run_id == run_id
            db.execute("UPDATE fixture_tickets SET status=%s WHERE id=%s", (args["status"], TICKET))
            writes.append(ctx.run_id)
            return worker.NormalizedResult(success=True, action=ACTION, data={"ticket": {"id": TICKET, "status": 4}})

        def read_ticket(_ctx, read_action, _params):
            status, = db.execute("SELECT status FROM fixture_tickets WHERE id=%s", (TICKET,)).fetchone()
            return worker.NormalizedResult(success=True, action=read_action, data={"ticket": {"id": TICKET, "status": status}})
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", read_ticket)

        def handler_snapshot(context, result, params):
            from app.workflows.handlers import _attach_step_verification, _truncate_output_snapshot
            snapshot = enrich_invoke_tool_snapshot(action=ACTION, data=result.to_step_output(), success=True, params=params)
            snapshots.append(_truncate_output_snapshot(_attach_step_verification(context, ACTION, params, result, snapshot)))

        def step_engine(*_args):
            assert db.execute("SELECT status, approval_status FROM workflow_runs WHERE id=%s",
                              (run_id,)).fetchone() == ("running", "approved")
            done = worker.child_worker(pg.host, pg.port, "", "lineage", "", lineage=True, local_executor=freshservice,
                                       write_params=dict(WRITE), check_result=handler_snapshot)
            # This boundary fixture runs the real worker's governed dispatch,
            # but substitutes its step engine (terminal fanout is tested below).
            # Model the engine's persisted terminal state before the route
            # reads back the canonical row; a returned tuple is not settlement.
            status = "completed" if done else "failed"
            persisted = db.execute(
                "UPDATE workflow_runs SET status=%s WHERE id=%s AND org_id=%s "
                "AND status='running' AND approval_status='approved' RETURNING status",
                (status, run_id, ORG),
            ).fetchone()
            assert persisted == (status,)
            return status, [], [], False
        monkeypatch.setattr(workflows, "execute_workflow_steps", step_engine)

        if entry == "goal_route":
            refused = http.post(f"/api/workflows/runs/{run_id}/approve", json={})
            assert refused.status_code == 403 and refused.json()["detail"]["reason"] == "requester"
            current["user_id"] = REVIEWER
        # The manual run uses the generic approval: its own requester may approve it.
        approved = http.post(f"/api/workflows/runs/{run_id}/approve", json={})
        assert approved.status_code == 200 and approved.json()["status"] == "completed", approved.text
        assert writes == [run_id]
        (receipt_id, receipt_status, committed), = db.execute(
            """SELECT id::text, status, dispatch_committed_at IS NOT NULL AND dispatch_claim_generation = claim_generation
               FROM write_invoke_idempotency WHERE authority_run_id=%s""", (run_id,)).fetchall()
        assert (receipt_status, committed) == ("completed", True)

        # 3. Real outcome finalizer, then independent measurement on the same run.
        client = Client(db)
        snapshot, = snapshots
        step_row = {"status": "completed", "step_name": "Write", "step_type": "invoke_tool", "output_snapshot": snapshot}
        refs = collect_connector_output_refs([step_row])
        rollup = step_outcome_rollup([step_row])
        final = eo.finalize_execution_outcome(
            client, org_id=ORG, status="completed", source="api", run_id=run_id, workflow_id=WF, persist_run=False,
            metadata={"path": "execute_workflow_steps", "environment": "acceptance", "step_results": refs,
                      "connector_output_refs": refs, "outcome_rollup": rollup.as_dict(),
                      "requires_outcome_verification": rollup.consequential > 0})
        assert final.status == "completed" and final.fanout["play_actioned_recorded"] is True
        actioned, = [r[0] for r in db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
            WHERE metadata->>'verification_state'='ACTIONED'""").fetchall()]
        assert actioned["workflow_run_id"] == run_id and actioned["metadata"]["objective_id"] == GOAL
        assert composer.objective_progress(client, ORG, GOAL)["attributedToObjective"] == {}

        now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        row = {**actioned, "created_at": (now - timedelta(hours=12)).isoformat()}
        # The fixture provider re-read reports the connector and ticket the write went to.
        reader = observing(approved_source("acceptance"))
        summary = measurement.measure_actioned_row(client, ORG, row, reader=reader, now=now)
        progress = composer.objective_progress(client, ORG, GOAL)
        counted = db.execute("""SELECT count(*) FROM intelligence_outcome_events WHERE workflow_run_id=%s
            AND metadata->>'verification_state'='VERIFIED SUCCESS' AND metadata->>'counted_in_total'='true'""",
                             (run_id,)).fetchone()[0]
        if entry == "goal_route":
            # Objective-governed and receipted, but this unprepared run sealed no Objective binding, so no
            # approved measurement source is bound on its receipt: the measurement never falls back to the
            # default connector, nothing is decided and nothing is credited. (Credit with the approved
            # source bound is covered end to end by test_objective_freshservice_receipt_pg.)
            assert actioned["metadata"]["objective_credit_basis"] == "durable_receipt"
            assert actioned["metadata"]["governed_receipt"]["receiptId"] == receipt_id
            assert "source" not in actioned["metadata"]["governed_receipt"]
            assert (summary.verified, summary.failed, summary.inconclusive) == (0, 0, 0), summary.as_dict()
            assert summary.pending >= 1 and counted == 0
            assert progress["attributedToObjective"] == {}
            assert progress["actionsAwaitingVerification"] == 1
            assert progress["verifiedWithoutReceipt"] == 0
        else:
            assert summary.verified >= 1 and counted > 0
            # The write was real, receipted and independently verified, but not Objective-governed.
            assert actioned["metadata"]["objective_credit_basis"] == "not_governed_objective_run"
            assert actioned["metadata"]["governed_receipt"] is None
            assert progress["attributedToObjective"] == {}
            # An ordinary Play carries no server-owned Objective workspace.
            # The verified result remains in the ledger, but the governed Goal
            # read must not disclose it as scoped or award it credit.
            assert not actioned["metadata"].get("objective_environment_id")
            assert progress["verifiedWithoutReceipt"] == 0

        # 4. The governed Goal read chat and Voice use reports the same run's states.
        import asyncio

        from app.services.objective_progress_read import progress_read_is_current
        from app.services.tool_registry import ToolRegistry
        from app.services.tool_types import ToolContext
        from tests.db.test_objective_progress_assistant_read_pg import Client as ReadClient

        ctx = ToolContext(settings=settings, client=ReadClient(db), org_id=ORG, actor_id=REVIEWER,
                          environment_name="acceptance", conversation_id="voice-session", turn_id="turn-1")
        spoken = asyncio.run(ToolRegistry().execute_tool(ctx=ctx, tool_name="assistant_objective_progress",
                                                         args={"objectiveId": GOAL}))
        assert spoken["success"] is True, spoken
        read = spoken["result"]
        for state in ("attributedToObjective", "actionsAwaitingVerification", "verifiedWithoutReceipt"):
            assert read[state] == progress[state]
        assert progress_read_is_current(read, conversation_id="voice-session", turn_id="turn-1")
        assert not progress_read_is_current(read, conversation_id="voice-session", turn_id="turn-2")
