"""DEC-012 agent execution route: an agent-opened run never earns Objective credit.

The active agent surfaces (assistant chat ``execute_workflow`` tool, agent jobs,
operators, extension) open generic workflow runs. Only ``POST
/api/goals/objectives/{id}/execute`` opens an Objective-governed run. The one
registered way to rewrite a pending run's arguments afterwards is ``POST
/api/approvals/{id}/edit``; it must not be able to turn an agent run into an
Objective run (adding the marker or a Play's ``objective_id``), and it must not
rewrite a sealed Objective run at all.

Same disposable ledger and real downstream chain as the play-route proof:
approval route -> worker -> receipt RPCs -> real finalizer. Provider-free.
"""
from __future__ import annotations

from types import SimpleNamespace

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import goals, plays, workflows
from app.services import assistant_tools
from app.services import decision_queue_actions as queue
from app.services import execution_outcome as eo
from app.services import objective_capability_composer as composer
from app.services.connector_output_refs import collect_connector_output_refs
from app.workflows import repository
from app.workflows.step_outcome import step_outcome_rollup
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_play_route_objective_credit_pg as route
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import Query
from tests.db.test_objective_receipt_outcome_pg import TICKET, Client
from tests.db.test_objective_reviewer_eligibility_pg import _rpc

pytestmark = requires_pg
ORG, ENV, GOAL, WF, REQUESTER = route.ORG, route.ENV, route.GOAL, route.WF, route.REQUESTER
MARKER = "_core_objective_environment"
FORGED = {MARKER: ENV, "play": {"key": "sla-rescue", "version": "1", "objective_id": GOAL},
          "_core_objective_claim": "forged", "note": "edited by reviewer"}


def _app(monkeypatch, db, current):
    client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=_rpc(db))
    settings = SimpleNamespace(policy_allowed_envs="", policy_max_steps=0, policy_max_runtime_seconds=0,
                               disable_execute=False, disable_connectors=False)
    route._patch_entry_points(monkeypatch, client, settings)
    monkeypatch.setattr(repository, "get_supabase_client", lambda *_: client)
    monkeypatch.setattr(repository, "list_workflows", lambda *_: [{"id": WF, "name": "SLA rescue"}])
    monkeypatch.setattr(workflows, "_queue_action_context", lambda *_: client)
    monkeypatch.setattr(queue, "_require_approver", lambda *_: None)
    monkeypatch.setattr(queue, "write_audit_event", lambda *_a, **_k: None)
    app = FastAPI()
    for router in (goals.router, plays.router, workflows.router, workflows.approvals_router):
        app.include_router(router)
    member = lambda: ({"user_id": current["user_id"]}, ORG, "admin")  # noqa: E731

    async def no_observation(_target):
        return None
    app.state.goal_recommendation_reviewer = no_observation
    app.dependency_overrides.update({
        goals.require_org_member: member, goals.get_environment_context: lambda: "acceptance",
        goals.get_settings: lambda: settings,
        workflows.get_current_user: lambda: dict(current), workflows.get_org_context: lambda: ORG,
        workflows.get_environment_context: lambda: "acceptance", workflows.get_settings: lambda: settings,
    })
    return TestClient(app), client, settings


def test_agent_run_cannot_be_edited_into_objective_credit(monkeypatch):
    with pg_cluster(*route._schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        route._seed(db)
        db.execute("SET request.jwt.claim.role='service_role'")
        current = {"user_id": REQUESTER}
        http, client, settings = _app(monkeypatch, db, current)

        # 1. The assistant agent opens a workflow run through its execute_workflow tool.
        opened = assistant_tools.tool_execute_workflow(
            ORG, "SLA rescue", settings, user_id=REQUESTER, environment_name="acceptance", conversation_id="c-1")
        assert opened.get("pending_approval") is True, opened
        run_id = opened["runId"]
        stored, = db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run_id,)).fetchone()
        assert MARKER not in stored and "play" not in stored and stored["source"] == "assistant_chat"

        # 2. An approver edits it and tries to add the Objective marker and a Play objective.
        edited = http.post(f"/api/approvals/{run_id}/edit", json={"parameters": {**FORGED, "source": "objective"}})
        assert edited.status_code == 200, edited.text
        stored, = db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run_id,)).fetchone()
        assert stored == {"source": "assistant_chat", "conversation_id": "c-1", "note": "edited by reviewer"}

        # 3. The generic approval runs the real worker write with a durable receipt.
        monkeypatch.setattr(worker, "ACTION", route.ACTION)
        monkeypatch.setattr(worker, "RUN", run_id)
        monkeypatch.setattr(worker.PgClient, "table", lambda _, t: client.table(t), raising=False)
        writes, snapshots = [], []

        def freshservice(ctx, args):
            db.execute("UPDATE fixture_tickets SET status=%s WHERE id=%s", (args["status"], TICKET))
            writes.append(ctx.run_id)
            return worker.NormalizedResult(success=True, action=route.ACTION, data={"ticket": {"id": TICKET, "status": 4}})

        def step_engine(*_args):
            done = worker.child_worker(pg.host, pg.port, "", "lineage", "", lineage=True, local_executor=freshservice,
                                       write_params=dict(route.WRITE),
                                       check_result=lambda _c, r, p: snapshots.append(
                                           {"action": route.ACTION, "success": True, "params": p, **r.to_step_output()}))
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
        approved = http.post(f"/api/workflows/runs/{run_id}/approve", json={})
        assert approved.status_code == 200 and approved.json()["status"] == "completed", approved.text
        assert writes == [run_id]
        assert db.execute("SELECT status FROM write_invoke_idempotency WHERE authority_run_id=%s",
                          (run_id,)).fetchone() == ("completed",)

        # 4. Real finalizer: a receipted write, but no Play and no Objective credit.
        step_row = {"status": "completed", "step_name": "Write", "step_type": "invoke_tool",
                    "output_snapshot": snapshots[0]}
        refs = collect_connector_output_refs([step_row])
        final = eo.finalize_execution_outcome(
            Client(db), org_id=ORG, status="completed", source="api", run_id=run_id, workflow_id=WF,
            persist_run=False, metadata={"path": "execute_workflow_steps", "environment": "acceptance",
                                         "step_results": refs, "connector_output_refs": refs,
                                         "outcome_rollup": step_outcome_rollup([step_row]).as_dict()})
        assert final.status == "completed" and not final.fanout.get("play_actioned_recorded")
        assert db.execute("""SELECT count(*) FROM intelligence_outcome_events
                             WHERE metadata->>'objective_id'=%s""", (GOAL,)).fetchone() == (0,)
        progress = composer.objective_progress(Client(db), ORG, GOAL)
        assert progress["attributedToObjective"] == {} and progress["verifiedWithoutReceipt"] == 0


def test_objective_run_is_sealed_against_approval_edits(monkeypatch):
    with pg_cluster(*route._schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        route._seed(db)
        db.execute("SET request.jwt.claim.role='service_role'")
        http, _client, _settings = _app(monkeypatch, db, {"user_id": REQUESTER})
        started = http.post(f"/api/goals/objectives/{GOAL}/execute", json={})
        assert started.status_code == 200 and started.json()["started"] == ["sla-rescue"], started.text
        (run_id, before), = db.execute("SELECT id::text, parameters FROM workflow_runs").fetchall()
        assert before[MARKER] == ENV

        other_goal = {**before["play"], "objective_id": "another-objective"}
        refused = http.post(f"/api/approvals/{run_id}/edit", json={"parameters": {"play": other_goal, "status": 5}})
        assert refused.status_code == 409 and "Objective runs can't be edited" in refused.text
        after, = db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run_id,)).fetchone()
        assert after == before
