"""Nexus M-1: every refusal of a user who is no longer a member has the one ``not_a_member`` shape.

Covers the three sites that did not: compensate (``require_admin``'s plain
string), the approvals-alias ``connector_chat`` approve/reject branches (raw
``str(exc)``, and the "already resolved" 409 came first), and ``mcp_tool``
("Organization administrator required").
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.auth import dependencies as deps
from app.routers import workflows as wf
from app.workflows import policy

NOT_A_MEMBER = policy.not_a_member_detail()


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        return SimpleNamespace(data=list(self.rows))


class _Client:
    def __init__(self, tables):
        self.tables = tables

    def table(self, name):
        return _Rows(self.tables.get(name, []))


def _gone(*_a, **_k):
    raise policy.MembershipNotFound("User has no organization membership")


# --- compensate ------------------------------------------------------------------------------

@pytest.mark.parametrize("members, expected", [
    ([], NOT_A_MEMBER),
    ([{"role": "member"}], "Admin role required"),
])
def test_compensate_refuses_a_revoked_member_in_the_shared_shape(monkeypatch, members, expected):
    monkeypatch.setattr(deps, "_get_cached_service_client", lambda _s: _Client({"organization_members": members}))
    monkeypatch.setattr(deps, "is_platform_admin", lambda *_a: False)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(wf._require_admin_member({"user_id": "u1"}, "o1", SimpleNamespace()))
    assert exc.value.status_code == 403 and exc.value.detail == expected


def test_compensate_admits_a_current_admin(monkeypatch):
    monkeypatch.setattr(deps, "_get_cached_service_client",
                        lambda _s: _Client({"organization_members": [{"role": "admin"}]}))
    monkeypatch.setattr(deps, "is_platform_admin", lambda *_a: False)
    assert asyncio.run(wf._require_admin_member({"user_id": "u1"}, "o1", SimpleNamespace())) == (
        {"user_id": "u1"}, "o1")


def test_both_compensate_routes_use_the_member_shaped_dependency():
    from fastapi.routing import APIRoute

    routes = [r for router in (wf.router, wf.runs_router) for r in router.routes
              if isinstance(r, APIRoute) and r.path.endswith("/{run_id}/compensate")]
    assert len(routes) == 2
    for route in routes:
        calls = {d.call for d in route.dependant.dependencies}
        assert wf._require_admin_member in calls and deps.require_admin not in calls, route.path


# --- approvals alias: connector_chat --------------------------------------------------------

@pytest.mark.parametrize("route", ["approve_run_alias", "reject_run_alias"])
@pytest.mark.parametrize("approval_status", ["pending", "approved"])
def test_connector_chat_refuses_a_revoked_member_before_revealing_the_approval_state(
        monkeypatch, route, approval_status):
    client = _Client({"approvals": [{"id": "a1", "type": "connector_chat", "status": approval_status,
                                     "context": {"conversation_id": "c1"}}]})
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: client)
    monkeypatch.setattr(wf, "require_feature", lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *a, **k: "enterprise")
    monkeypatch.setattr(policy, "get_user_role", _gone)
    monkeypatch.setattr(policy, "get_member_role", _gone)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(getattr(wf, route)(uuid4(), SimpleNamespace(comment=None), {"user_id": "u1"}, "o1",
                                       "production", SimpleNamespace(disable_execute=False)))
    assert exc.value.status_code == 403 and exc.value.detail == NOT_A_MEMBER


# --- mcp_tool -------------------------------------------------------------------------------

def test_mcp_tool_decision_refuses_a_revoked_member_in_the_shared_shape(monkeypatch):
    from app.services import mcp_approval_service as mcp

    monkeypatch.setattr(policy, "get_user_role", _gone)
    monkeypatch.setattr(policy, "get_member_role", _gone)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(mcp.decide_mcp_approval(_Client({}), SimpleNamespace(), org_id="o1", approval_id="a1",
                                            reviewer_id="u1", approve=True))
    assert exc.value.status_code == 403 and exc.value.detail == NOT_A_MEMBER


# --- Nexus 7683112120 (B): decision surfaces, generic detail, orderings ---------------------

GENERIC = {"code": "role_not_permitted", "message": "Your role in this workspace doesn't allow this."}


def _bad_role(*_a, **_k):
    raise policy.PolicyResolutionError("Invalid or missing role: 'viewer'; allowed: ['admin', 'owner']")


@pytest.mark.parametrize("route", ["approve_run_alias", "reject_run_alias"])
def test_connector_chat_never_echoes_the_allowed_role_list(monkeypatch, route):
    client = _Client({"approvals": [{"id": "a1", "type": "connector_chat", "status": "pending",
                                     "context": {"conversation_id": "c1"}}]})
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: client)
    monkeypatch.setattr(wf, "require_feature", lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *a, **k: "enterprise")
    monkeypatch.setattr(policy, "get_user_role", _bad_role)
    monkeypatch.setattr(policy, "get_member_role", _bad_role)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(getattr(wf, route)(uuid4(), SimpleNamespace(comment=None), {"user_id": "u1"}, "o1",
                                       "production", SimpleNamespace(disable_execute=False)))
    assert exc.value.status_code == 403 and exc.value.detail == GENERIC
    assert "allowed" not in str(exc.value.detail)


@pytest.mark.parametrize("route", ["approve_run_alias", "reject_run_alias"])
def test_connector_chat_checks_capability_before_the_already_resolved_409(monkeypatch, route):
    client = _Client({"approvals": [{"id": "a1", "type": "connector_chat", "status": "approved",
                                     "context": {"conversation_id": "c1"}}]})
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: client)
    monkeypatch.setattr(wf, "require_feature", lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *a, **k: "enterprise")
    monkeypatch.setattr(policy, "get_user_role", lambda *a, **k: "member")
    monkeypatch.setattr(wf, "has_capability", lambda *a, **k: False)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(getattr(wf, route)(uuid4(), SimpleNamespace(comment=None), {"user_id": "u1"}, "o1",
                                       "production", SimpleNamespace(disable_execute=False)))
    from app.auth.org_role_permissions import capability_denied_detail

    assert exc.value.status_code == 403 and exc.value.detail == capability_denied_detail("approve_writes")


def test_a_platform_admin_passes_the_member_shaped_admin_dependency(monkeypatch):
    monkeypatch.setattr(deps, "_get_cached_service_client", lambda _s: _Client({"organization_members": []}))
    monkeypatch.setattr(deps, "is_platform_admin", lambda *_a: True)
    assert asyncio.run(wf._require_admin_member({"user_id": "u1"}, "o1", SimpleNamespace())) == (
        {"user_id": "u1"}, "o1")


@pytest.mark.parametrize("resolver, expected", [(_gone, NOT_A_MEMBER), (_bad_role, GENERIC)])
def test_decision_queue_refuses_with_the_shared_shapes(monkeypatch, resolver, expected):
    from app.services import decision_queue_actions as dqa

    monkeypatch.setattr(dqa, "get_user_role", resolver)
    monkeypatch.setattr(policy, "get_member_role", resolver)
    with pytest.raises(HTTPException) as exc:
        dqa._require_approver(_Client({}), "o1", "u1")
    assert exc.value.status_code == 403 and exc.value.detail == expected


@pytest.mark.parametrize("resolver, expected", [(_gone, NOT_A_MEMBER), (_bad_role, GENERIC)])
def test_assistant_pending_connector_write_refuses_with_the_shared_shapes(monkeypatch, resolver, expected):
    from app.routers import assistant
    from app.services import conversation_state_service as css

    class _State:
        async def get_task_state(self, *_a, **_k):
            return {"pending_task": {"type": "connector_action", "status": "awaiting_confirm"}}

    monkeypatch.setattr(assistant, "get_supabase_client",
                        lambda _s: _Client({"conversations": [{"id": "c1"}]}))
    monkeypatch.setattr(css, "get_conversation_state_service", lambda _s: _State())
    monkeypatch.setattr(policy, "get_user_role", resolver)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(assistant.execute_conversation_task(
            "c1", assistant.ConversationExecuteRequest(confirm=True), {"user_id": "u1"}, "o1", "default",
            SimpleNamespace()))
    assert exc.value.status_code == 403 and exc.value.detail == expected


def test_operators_refuse_a_revoked_member_with_403_not_500(monkeypatch):
    from app.operators import router as ops

    for name in ("list_operators", "list_operator_bindings", "list_active_operator_versions",
                 "list_operator_versions_by_ids"):
        if hasattr(ops, name):
            monkeypatch.setattr(ops, name, lambda *a, **k: [])
    monkeypatch.setattr(ops, "shared_service_client", lambda *a, **k: _Client({}))
    monkeypatch.setattr(ops, "get_user_role", _gone)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(ops.list_operators_route({"user_id": "u1"}, "o1", "default", SimpleNamespace()))
    assert exc.value.status_code == 403 and exc.value.detail == NOT_A_MEMBER


def test_operators_still_report_a_broken_role_as_a_server_error(monkeypatch):
    from app.operators import router as ops

    with pytest.raises(HTTPException) as exc:
        try:
            _bad_role()
        except policy.PolicyResolutionError as e:
            ops._refuse_revoked_member(e)
            raise HTTPException(status_code=500, detail="Role validation failed") from e
    assert exc.value.status_code == 500


def test_every_operators_role_failure_maps_a_revoked_member_first():
    import ast
    import inspect

    from app.operators import router as ops

    tree = ast.parse(inspect.getsource(ops))
    handlers = [h for h in ast.walk(tree) if isinstance(h, ast.ExceptHandler)
                and isinstance(h.type, ast.Name) and h.type.id == "PolicyResolutionError"]
    assert len(handlers) >= 10
    for h in handlers:
        first = h.body[0]
        assert isinstance(first, ast.Expr) and isinstance(first.value, ast.Call) \
            and getattr(first.value.func, "id", "") == "_refuse_revoked_member", ast.unparse(h)[:120]
