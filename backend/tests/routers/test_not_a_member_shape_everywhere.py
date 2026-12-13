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
