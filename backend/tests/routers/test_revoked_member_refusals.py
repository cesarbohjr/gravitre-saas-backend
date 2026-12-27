"""A member revoked after their page loaded is refused (403 ``not_a_member``) on every run write path.

Uses the real ``get_user_role`` / ``get_member_role`` against a client with no membership row,
so the ``MembershipNotFound`` raise itself is exercised (Nexus review of ``a121aef9d``). Also:
- H1: compensations are external writes; the compensate routes need a current admin (as retry).
- M1: the extension-approval path refused a revoked member only by downgrading them to a
  non-admin reviewer, which still let the proposer run their own write.
- M3: rollback checked membership only after writing its audit row.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.routers import workflows as wf
from app.workflows.constants import (
    RUN_STATUS_AWAITING_APPROVAL,
    RUN_STATUS_PENDING_APPROVAL,
    RUN_TYPE_EXECUTE,
)

SETTINGS = SimpleNamespace(disable_execute=False, disable_connectors=False)
USER = {"user_id": "user-revoked"}


class _Query:
    def __init__(self, rows):
        self._rows = rows

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        return SimpleNamespace(data=list(self._rows))


class _Client:
    """organization_members has no row for the caller; other tables answer from ``tables``."""

    def __init__(self, **tables):
        self.tables = {"organization_members": [], **tables}
        self.touched: list[str] = []

    def table(self, name):
        self.touched.append(name)
        return _Query(self.tables.get(name, []))


@pytest.fixture
def env(monkeypatch):
    state = SimpleNamespace(client=_Client(), run=None, side_effects=[])
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: state.client)
    monkeypatch.setattr(wf, "require_feature", lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *a, **k: "enterprise")
    monkeypatch.setattr(wf, "get_run_with_steps", lambda *a, **k: state.side_effects.append("run_lookup") or state.run)
    monkeypatch.setattr(wf, "insert_run_approval", lambda **k: state.side_effects.append("approval"))
    monkeypatch.setattr(wf, "write_audit_event", lambda *a, **k: state.side_effects.append("audit"))
    return state


def _refused(exc_info):
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["code"] == "not_a_member"


def _run(status):
    return {"id": "run-1", "org_id": "org-1", "run_type": RUN_TYPE_EXECUTE, "status": status,
            "approver_roles": ["admin"], "triggered_by": "someone-else", "parameters": {}, "workflow_id": "wf-1"}


def test_approve_refuses_a_revoked_member_through_the_real_role_lookup(env):
    env.run = _run(RUN_STATUS_PENDING_APPROVAL)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(wf.approve_run(uuid4(), SimpleNamespace(comment=None), USER, "org-1", "production", SETTINGS))
    _refused(exc)
    assert "approval" not in env.side_effects


def test_reject_refuses_a_revoked_member(env):
    env.run = _run(RUN_STATUS_PENDING_APPROVAL)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(wf.reject_run(uuid4(), SimpleNamespace(comment=None), USER, "org-1", "production", SETTINGS))
    _refused(exc)


def test_resume_refuses_a_revoked_member(env):
    env.run = _run(RUN_STATUS_AWAITING_APPROVAL)
    with pytest.raises(HTTPException) as exc:
        wf.resume_graph_run(uuid4(), SimpleNamespace(decision="approve", comment=None, node_id=None),
                            USER, "org-1", "production", SETTINGS)
    _refused(exc)


def test_rollback_refuses_before_the_run_lookup_and_the_audit_row(env):
    env.run = _run("failed")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(wf.rollback_run(uuid4(), USER, "org-1", "production", SETTINGS))
    _refused(exc)
    assert env.side_effects == []


@pytest.mark.parametrize("router,path", [(wf.router, "/runs/{run_id}/compensate"),
                                         (wf.runs_router, "/{run_id}/compensate")])
def test_compensate_routes_require_a_current_admin(router, path):
    # require_admin, through the wrapper that gives a revoked member the not_a_member shape (M-1).
    (route,) = [r for r in router.routes if getattr(r, "path", "").endswith(path) and "POST" in r.methods]
    calls = {d.call for d in route.dependant.dependencies}
    assert wf._require_admin_member in calls


def test_require_admin_refuses_a_caller_with_no_membership_row(monkeypatch):
    from app.auth import dependencies as deps

    monkeypatch.setattr(deps, "_get_cached_service_client", lambda _s: _Client())
    monkeypatch.setattr(deps, "is_platform_admin", lambda *a, **k: False)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(deps.require_admin(USER, "org-1", SETTINGS))
    assert exc.value.status_code == 403


def test_compensate_runs_compensations_only_for_an_admin(env, monkeypatch):
    calls = []
    monkeypatch.setattr("app.services.compensation_service.execute_compensations",
                        lambda *a, **k: calls.append(k) or {"compensated": 0, "failed": 0})
    env.run = _run("failed")
    out = asyncio.run(wf.compensate_run(uuid4(), ({"user_id": "admin-1"}, "org-1"), "production", SETTINGS))
    assert out == {"compensated": 0, "failed": 0} and calls[0]["actor_id"] == "admin-1"


def test_extension_approval_refuses_a_revoked_proposer_and_runs_nothing(monkeypatch):
    decided = []
    monkeypatch.setattr("app.services.extension_bridge_service.decide_extension_approval",
                        lambda *a, **k: decided.append(k))
    client = _Client(approvals=[{"id": "ap-1", "type": "extension_write"}])
    from app.services.extension_bridge_service import EXTENSION_APPROVAL_TYPES

    client.tables["approvals"] = [{"id": "ap-1", "type": min(EXTENSION_APPROVAL_TYPES)}]
    with pytest.raises(HTTPException) as exc:
        wf._decide_extension_approval_or_none(client, SETTINGS, org_id="org-1", approval_id="ap-1",
                                              current_user=USER, environment_name="production", approve=True)
    _refused(exc)
    assert decided == []


def test_assistant_execute_shows_the_structured_refusal_message(monkeypatch):
    from app.services import assistant_tools

    monkeypatch.setattr("app.workflows.repository.get_supabase_client", lambda _s: object())
    monkeypatch.setattr("app.workflows.repository.list_workflows", lambda *a, **k: [{"id": "wf-1", "name": "Hygiene"}])

    def refuse(**_k):
        wf._refuse_if_not_member(__import__("app.workflows.policy", fromlist=["x"]).MembershipNotFound("gone"))

    monkeypatch.setattr(wf, "_execute_workflow_with_context", refuse)
    out = assistant_tools.tool_execute_workflow("org-1", "hygiene", SETTINGS, user_id="user-revoked")
    assert out == {"error": "workflow_execute_failed", "message": "You no longer have access to this workspace. Nothing was done."}


@pytest.mark.parametrize("route", ["approve", "reject", "resume"])
def test_membership_is_checked_before_the_run_lookup(env, route):
    """A revoked member learns nothing about whether the run exists (Nexus low)."""
    env.run = None  # an unknown run would be a 404 if it were looked up first
    with pytest.raises(HTTPException) as exc:
        if route == "resume":
            wf.resume_graph_run(uuid4(), SimpleNamespace(decision="approve", comment=None, node_id=None),
                                USER, "org-1", "production", SETTINGS)
        else:
            fn = wf.approve_run if route == "approve" else wf.reject_run
            asyncio.run(fn(uuid4(), SimpleNamespace(comment=None), USER, "org-1", "production", SETTINGS))
    _refused(exc)
    assert "run_lookup" not in env.side_effects


def test_a_viewer_cannot_replan_a_goal_whose_action_waits():
    from app.routers.goals import replan_objective_route

    with pytest.raises(HTTPException) as refused:
        replan_objective_route("goal", ({"user_id": "u"}, "org", "viewer"), "production", None)
    assert refused.value.status_code == 403
