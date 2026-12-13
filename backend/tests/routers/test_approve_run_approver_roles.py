"""approver_roles are enforced when a run is approved (owner decision, #638 7678893728).

Before: the approve route checked ``approve_writes`` only, so any role holding it could approve
a non-Objective run whatever roles the run's approval policy selected. The run's snapshot
(``workflow_runs.approver_roles``) was recorded and never read. Objective runs keep their own
eligibility rules, which already enforce the snapshot.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.routers import workflows as wf
from app.workflows.constants import RUN_STATUS_PENDING_APPROVAL, RUN_TYPE_EXECUTE


class _Recorded(Exception):
    """Raised by the stubbed insert so a test stops once the approval would be recorded."""


@pytest.fixture
def approve(monkeypatch):
    state = {"run": None, "role": "member"}
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: object())
    monkeypatch.setattr(wf, "require_feature", lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *a, **k: "enterprise")
    monkeypatch.setattr(wf, "get_run_with_steps", lambda *a, **k: state["run"])
    monkeypatch.setattr(wf, "get_user_role", lambda *a, **k: state["role"])
    monkeypatch.setattr(wf, "has_capability", lambda *a, **k: True)  # approve_writes held by every role here

    def insert(**_k):
        raise _Recorded

    monkeypatch.setattr(wf, "insert_run_approval", insert)

    def call(role: str, approver_roles, *, parameters=None):
        state["role"] = role
        state["run"] = {"id": "run-1", "org_id": "org-1", "run_type": RUN_TYPE_EXECUTE,
                        "status": RUN_STATUS_PENDING_APPROVAL, "approver_roles": approver_roles,
                        "triggered_by": "someone-else", "parameters": parameters or {}}
        return asyncio.run(wf.approve_run(
            uuid4(), SimpleNamespace(comment=None), {"user_id": "user-1"}, "org-1", "production",
            SimpleNamespace(disable_execute=False, disable_connectors=False)))

    return call


@pytest.mark.parametrize("role,roles", [("member", ["admin", "owner"]), ("admin", ["owner"]),
                                        ("member", []), ("member", None)])
def test_a_role_outside_the_runs_approver_roles_cannot_approve(approve, role, roles):
    with pytest.raises(HTTPException) as exc:
        approve(role, roles)
    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "approver_role_not_selected"


@pytest.mark.parametrize("role,roles", [("admin", ["admin", "owner"]), ("member", ["admin", "member"]),
                                        ("owner", []), ("Admin", ["ADMIN"])])
def test_a_selected_role_records_its_approval(approve, role, roles):
    with pytest.raises(_Recorded):
        approve(role, roles)
