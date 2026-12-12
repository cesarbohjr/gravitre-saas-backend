"""C1 selection check: which persisted step the Objective execute route offers the reviewer (test only).

Drives the real ``POST /api/goals/objectives/{id}/execute`` route on a disposable PostgreSQL,
with the same fixture setup as ``test_goal_environment_handoff_pg`` and a fixture reviewer that
records the ``PendingGoalStep`` targets it is offered and returns no observation (so nothing is
registered). The rule under check, from #638: the reviewer is offered exactly the one approved
write of the persisted plan, pinned to its pre-created ``pending`` row; preceding reads are never
offered; zero or several eligible writes leave selection unresolved (nothing offered).

"Eligible write" uses the product's own classification, ``invoke_action_requires_write_approval``.
The selector today (``routers/workflows.py``) offers a target only when the run has exactly one
``invoke_tool`` step, so the valid multi-step case is kept as a strict expected failure: it starts
passing (and must then be un-marked) only when C1 changes the selector. Nothing here changes the
reviewer, registration, approval rules or defaults.
"""
from __future__ import annotations

from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.routers import goals, plays, workflows
from app.services import objective_capability_composer as composer
from app.services.catalog_write_authority import invoke_action_requires_write_approval
from app.workflows import repository
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import (
    ACTOR,
    DDL,
    ENV,
    GOAL,
    INSTALL,
    ORG,
    PLAN,
    VERSION,
    WF,
    Query,
    registration_dependencies,
)

pytestmark = requires_pg
GET, ACTIVITIES = "freshservice.tickets.get", "freshservice.tickets.activities"
WRITE, OTHER_WRITE = "freshservice.tickets.update_status", "freshservice.tickets.create"


def _steps(*actions):
    return [{"id": f"s{i}-{action.rsplit('.', 1)[-1]}", "name": action, "type": "invoke_tool",
             "config": {"action": action}} for i, action in enumerate(actions)]


def _execute(monkeypatch, steps):
    """Run the registered Objective execute route once; return (offered targets, persisted step rows)."""
    with pg_cluster(DDL, *registration_dependencies(),
                    (MIGRATIONS / "20261210004000_observed_pending_step_registration.sql").read_text(),
                    (MIGRATIONS / "20261206202000_bind_workflow_run_environment_at_insert.sql").read_text()) as pg, \
            psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,%s,%s,'planned')",
                   (GOAL, ORG, composer.GOAL_CATEGORY, Jsonb({"contract": {"environmentId": ENV}})))
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,%s)",
                   (PLAN, ORG, GOAL, Jsonb({"environmentId": ENV}), Jsonb([{"playKey": "sla-rescue"}])))

        def unexpected_rpc(name, *_a, **_k):
            raise AssertionError(f"Unexpected RPC: {name}")  # the fixture reviewer never registers

        client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=unexpected_rpc)
        settings = SimpleNamespace(policy_allowed_envs="", policy_max_steps=0, policy_max_runtime_seconds=0)
        definition = {"name": "SLA Rescue (synthetic)", "steps": steps}
        active = lambda *_: {"id": VERSION, "definition": definition}
        noop = lambda *_a, **_k: None
        for module, replacements in (
            (goals, {"shared_service_client": lambda *_: client}),
            (composer, {"org_context": lambda *_a, **_k: {"playInstallations": {}},
                        "execution_requests": lambda *_: [{"playKey": "sla-rescue", "installationId": INSTALL,
                                                                "state": "runnable", "capabilityVendors": {}}]}),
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
                         "check_concurrency": lambda *_a, **_k: None, "require_feature": lambda *_: None,
                         "evaluate_policy": lambda *_: SimpleNamespace(allowed=True, required_approvals=1,
                                                                       approver_roles=["admin"],
                                                                       approval_floor_applied=False),
                         **dict.fromkeys(["_record_workflow_run_usage", "emit_execute_created",
                                          "emit_execute_pending_approval"], noop)}),
            (repository, {"get_active_workflow_version": active, "mirror_legacy_run_to_contract": lambda *_: None}),
        ):
            for name, value in replacements.items():
                monkeypatch.setattr(module, name, value)
        for path, fn in {
            "app.workflows.definition_resolver.resolve_executable_definition": lambda _c, _o, _w, v, _e: v,
            "app.services.vertical_workflow_helper.enrich_vertical_workflow_parameters": lambda *_a, **_k: {},
            "app.services.work_loop_links.resolve_run_links": lambda *_a, **_k: (None, None),
            "app.services.org_approval_rules.required_approvals_for_definition": lambda *_: 1,
            "app.services.workflow_approval_scope.persist_run_approval_scope": lambda *_: None,
            "app.services.approval_record_service.sync_workflow_pending_approval": noop,
            "app.services.notification_emitter.emit_notification": noop,
        }.items():
            monkeypatch.setattr(path, fn)

        offered = []

        async def fixture_reviewer(target):
            offered.append(target)
            # no observation: nothing is registered

        app = FastAPI()
        app.state.goal_recommendation_reviewer = fixture_reviewer
        app.include_router(goals.router)
        app.dependency_overrides.update({goals.require_org_member: lambda: ({"user_id": ACTOR}, ORG, "admin"),
                                         goals.get_environment_context: lambda: "synthetic",
                                         goals.get_settings: lambda: settings})
        response = TestClient(app).post(f"/api/goals/objectives/{GOAL}/execute", json={})
        assert response.status_code == 200 and response.json()["started"] == ["sla-rescue"], response.text
        rows = db.execute("""SELECT s.id::text, s.run_id::text, s.step_id, s.status, s.step_index
                             FROM workflow_steps s ORDER BY s.step_index""").fetchall()
        assert db.execute("SELECT count(*) FROM core_planner_step_handoffs").fetchone() == (0,)
        return offered, rows


def _eligible(steps):
    return [s for s in steps if invoke_action_requires_write_approval(s["config"]["action"])]


def _pinned(target):
    return (target.run_id, target.step_row_id, target.step_key, target.action_key)


def test_product_classification_matches_the_plan_shapes():
    """The cases below rely on this classification, so check it first."""
    assert [invoke_action_requires_write_approval(a) for a in (GET, ACTIVITIES, WRITE, OTHER_WRITE)] == [
        False, False, True, True]


@pytest.mark.xfail(strict=True, reason=(
    "C1 blocked: the execute route offers a reviewer target only when the run has exactly one "
    "invoke_tool step, so two reads before the approved write offer nothing"))
def test_two_reads_then_one_approved_write_offers_exactly_that_write(monkeypatch):
    steps = _steps(GET, ACTIVITIES, WRITE)
    write, = _eligible(steps)
    offered, rows = _execute(monkeypatch, steps)
    row_id, run_id = next((r[0], r[1]) for r in rows if r[2] == write["id"])
    assert [_pinned(t) for t in offered] == [(run_id, row_id, write["id"], WRITE)]


def test_a_lone_write_is_offered_on_its_pending_row(monkeypatch):
    """Today's supported shape: the one invoke_tool step is the write, pinned to its pre-created row."""
    steps = _steps(WRITE)
    offered, rows = _execute(monkeypatch, steps)
    (row_id, run_id, step_key, status, _index), = rows
    assert status == "pending"
    assert [_pinned(t) for t in offered] == [(run_id, row_id, step_key, WRITE)]


def test_no_eligible_write_leaves_selection_unresolved(monkeypatch):
    offered, rows = _execute(monkeypatch, _steps(GET, ACTIVITIES))
    assert offered == [] and len(rows) == 2


def test_several_eligible_writes_leave_selection_unresolved(monkeypatch):
    steps = _steps(GET, WRITE, OTHER_WRITE)
    assert len(_eligible(steps)) == 2
    offered, rows = _execute(monkeypatch, steps)
    assert offered == [] and len(rows) == 3


def test_reads_before_the_write_are_not_offered(monkeypatch):
    offered, _rows = _execute(monkeypatch, _steps(GET, ACTIVITIES, WRITE))
    assert not [t for t in offered if not invoke_action_requires_write_approval(t.action_key)], offered


@pytest.mark.xfail(strict=True, reason=(
    "C1 gap: a run whose only invoke_tool step is a read offers that read to the reviewer; "
    "the selector counts invoke_tool steps and does not check write eligibility"))
def test_a_lone_read_is_never_offered(monkeypatch):
    offered, _rows = _execute(monkeypatch, _steps(GET))
    assert offered == []


def test_current_selector_outcomes_are_recorded(monkeypatch):
    """What the two expected failures above observe today, asserted exactly (so they fail for that reason)."""
    sla, _rows = _execute(monkeypatch, _steps(GET, ACTIVITIES, WRITE))
    assert sla == []
    lone_read = _steps(GET)
    offered, rows = _execute(monkeypatch, lone_read)
    (row_id, run_id, step_key, _status, _index), = rows
    assert [_pinned(t) for t in offered] == [(run_id, row_id, step_key, GET)]
