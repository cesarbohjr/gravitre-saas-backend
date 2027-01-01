"""N2 (Nexus 7676939960): a caller can approve or reject an in-graph gate, never expire it.

Expiry revokes an Objective's unattended consent and is audited as the system's act, so only
the system path (``expire_approval_gate``) may pass it; the route and the public resume both
refuse it before the run is claimed.
"""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.routers import workflows
from app.workflows import execution_engine
from app.workflows import execution_engine_runtime as runtime
from app.workflows.execution_engine import GraphValidationError
from tests.support.approval_rules import rules_unchanged  # noqa: F401


@pytest.fixture
def route(monkeypatch):
    resumed: list[dict] = []
    monkeypatch.setattr(workflows, "get_supabase_client", lambda *_: object())
    monkeypatch.setattr(workflows, "require_feature", lambda *_: None)
    monkeypatch.setattr(workflows, "get_plan_for_org", lambda *_: "pro")
    monkeypatch.setattr(workflows, "get_run_with_steps", lambda *_a, **_k: {
        "run_type": workflows.RUN_TYPE_EXECUTE, "status": workflows.RUN_STATUS_AWAITING_APPROVAL})
    monkeypatch.setattr(workflows, "widen_to_member_role", lambda *_a, **_k: "admin")
    monkeypatch.setattr(workflows, "has_capability", lambda *_a, **_k: True)
    monkeypatch.setattr(execution_engine, "resume_workflow_graph",
                        lambda **kw: resumed.append(kw) or ("completed", [], [], False))

    def call(decision):
        return workflows.resume_graph_run(
            uuid4(), workflows.ResumeGraphRunRequest(decision=decision), {"user_id": "member-1"}, "org-1",
            "default", SimpleNamespace(disable_execute=False))

    call.resumed = resumed
    return call


@pytest.mark.parametrize("decision", ["expired", "EXPIRED", "skip", ""])
def test_the_route_refuses_any_decision_but_approve_or_reject(route, decision):
    with pytest.raises(HTTPException) as exc:
        route(decision)
    assert exc.value.status_code == 400 and route.resumed == []


@pytest.mark.parametrize("decision", ["approved", "Rejected"])
def test_the_route_passes_approve_and_reject_through(route, decision):
    route(decision)
    assert [r["decision"] for r in route.resumed] == [decision]


def test_the_public_resume_refuses_expired_before_reading_or_claiming_the_run(monkeypatch):
    def untouched(*_a, **_k):
        raise AssertionError("the run must not be read or claimed")

    monkeypatch.setattr(runtime, "get_run_with_steps", untouched)
    monkeypatch.setattr(runtime, "_claim_resume", untouched)
    with pytest.raises(GraphValidationError):
        runtime.resume_workflow_graph(SimpleNamespace(), "org-1", "member-1", "run-1", decision="expired",
                                      client=object())


def test_only_the_system_path_expires_and_it_acts_as_system(monkeypatch):
    seen: list[tuple] = []
    monkeypatch.setattr(runtime, "_resume_gate",
                        lambda _s, org, user, run, **kw: seen.append((org, user, run, kw["decision"])))
    runtime.expire_approval_gate(SimpleNamespace(), "org-1", "run-1", client=object())
    assert seen == [("org-1", "system", "run-1", runtime.GATE_EXPIRED)]
