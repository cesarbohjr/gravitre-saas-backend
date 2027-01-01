"""Who may approve a run (owner ruling, #638 7681355679): one rule at every approval point.

Rules under test:
1. For the role check an owner counts as an admin, but never bypasses a list that leaves ``admin`` out,
   nor a separate-reviewer rule (an Objective run's requester).
2. With no list configured (the snapshot is only the safe default and no policy row applied), any
   current member whose role holds ``approve_writes`` may approve. A configured list is enforced exactly.
3. The same check runs at ``/runs/{id}/approve`` (and its ``/approvals`` alias), ``/runs/{id}/resume``
   and ``approval-batch/decide``. A removed member is refused at each.
"""
from __future__ import annotations

import asyncio
import contextlib
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.routers import workflows as wf
from app.services import run_approver_rules as rules
from app.workflows import policy
from app.workflows.constants import (
    RUN_STATUS_AWAITING_APPROVAL,
    RUN_STATUS_PENDING_APPROVAL,
    RUN_TYPE_EXECUTE,
)
from tests.support.approval_rules import rules_unchanged  # noqa: F401

POLICY = {rules.SOURCE_KEY: rules.SOURCE_POLICY}
UNCONFIGURED = {rules.SOURCE_KEY: rules.SOURCE_SAFE_DEFAULT}


class _Reached(Exception):
    """Raised by the stubbed next step, so a test stops once the decision would be recorded."""


def _run(status_: str, approver_roles, parameters, *, triggered_by="someone-else"):
    return {"id": "run-1", "org_id": "org-1", "run_type": RUN_TYPE_EXECUTE, "status": status_,
            "approver_roles": approver_roles, "triggered_by": triggered_by, "parameters": dict(parameters)}


@pytest.fixture
def point(monkeypatch):
    """``point(name, role, approver_roles, parameters)`` drives one approval point."""
    state: dict = {}
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: object())
    monkeypatch.setattr(wf, "require_feature", lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *a, **k: "enterprise")
    monkeypatch.setattr(wf, "get_run_with_steps", lambda *a, **k: state["run"])
    monkeypatch.setattr(wf, "get_user_role", lambda *a, **k: state["role"])
    monkeypatch.setattr(wf, "has_capability", lambda *a, **k: True)  # approve_writes held by every role here

    def reached(*_a, **_k):
        raise _Reached

    monkeypatch.setattr(wf, "insert_run_approval", reached)
    from app.workflows import approval_batch_service, execution_engine

    monkeypatch.setattr(execution_engine, "resume_workflow_graph", reached)
    monkeypatch.setattr(approval_batch_service, "get_active_batch_for_run", reached)
    user = {"user_id": "user-1"}
    settings = SimpleNamespace(disable_execute=False, disable_connectors=False)

    def call(name: str, role: str, approver_roles, parameters, **run_kw):
        state["role"] = role
        if name == "approve":
            state["run"] = _run(RUN_STATUS_PENDING_APPROVAL, approver_roles, parameters, **run_kw)
            return asyncio.run(wf.approve_run(uuid4(), SimpleNamespace(comment=None), user, "org-1",
                                              "production", settings))
        state["run"] = _run(RUN_STATUS_AWAITING_APPROVAL, approver_roles, parameters, **run_kw)
        if name == "resume":
            return wf.resume_graph_run(uuid4(), wf.ResumeGraphRunRequest(decision="approved"), user, "org-1",
                                       "production", settings)
        body = wf.ApprovalBatchDecideRequest(decisions=[{"itemKey": "a", "decision": "approved"}])
        return wf.decide_run_approval_batch(uuid4(), body, user, "org-1", "production", settings)

    return call


POINTS = ["approve", "resume", "batch"]


def _refused(exc_info) -> None:
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["code"] == rules.DENIED_CODE


@pytest.mark.parametrize("name", POINTS)
def test_an_owner_satisfies_an_admin_list(point, name):
    with pytest.raises(_Reached):
        point(name, "owner", ["admin"], POLICY)


@pytest.mark.parametrize("name", POINTS)
def test_an_owner_may_not_approve_against_a_list_without_admin(point, name):
    with pytest.raises(HTTPException) as exc:
        point(name, "owner", ["member"], POLICY)
    _refused(exc)


@pytest.mark.parametrize("name", POINTS)
def test_a_member_may_approve_when_no_list_was_configured(point, name):
    with pytest.raises(_Reached):
        point(name, "member", ["admin", "owner"], UNCONFIGURED)


@pytest.mark.parametrize("name", POINTS)
def test_a_configured_list_is_enforced_exactly(point, name):
    with pytest.raises(HTTPException) as exc:
        point(name, "member", ["admin", "owner"], POLICY)  # the same roles, but from a policy row
    _refused(exc)
    with pytest.raises(HTTPException) as exc:
        point(name, "admin", ["owner"], POLICY)
    _refused(exc)
    with pytest.raises(_Reached):
        point(name, "member", ["member"], POLICY)


@pytest.mark.parametrize("name", POINTS)
def test_an_unknown_source_never_widens_who_may_approve(point, name):
    # A run opened before the source was recorded, or by a path that does not record it.
    with pytest.raises(HTTPException) as exc:
        point(name, "member", ["admin", "owner"], {})
    _refused(exc)
    # A run marked safe-default whose snapshot is not the safe default keeps its list.
    with pytest.raises(HTTPException) as exc:
        point(name, "member", ["admin"], UNCONFIGURED)
    _refused(exc)


@pytest.mark.parametrize("name", POINTS)
def test_a_removed_member_is_refused(point, name, monkeypatch):
    def gone(*_a, **_k):
        raise policy.MembershipNotFound("User has no organization membership")

    monkeypatch.setattr(wf, "get_user_role", gone)
    monkeypatch.setattr(policy, "get_member_role", gone)
    with pytest.raises(HTTPException) as exc:
        point(name, "admin", [], UNCONFIGURED)
    assert exc.value.status_code == 403 and exc.value.detail["code"] == "not_a_member"


# --- separate-reviewer rule: ownership never bypasses it (Objective runs) -------------------------

class _Members:
    """organization_members only, for objective_review_eligibility's live role read."""

    def __init__(self, role: str):
        self.role = role

    def table(self, _name):
        return self

    def select(self, *_a):
        return self

    def eq(self, *_a):
        return self

    def limit(self, *_a):
        return self

    def execute(self):
        return SimpleNamespace(data=[{"role": self.role}])


def _objective(approver_roles, *, triggered_by):
    from app.services.objective_review_eligibility import OBJECTIVE_RUN_MARKER

    return _run(RUN_STATUS_PENDING_APPROVAL, approver_roles, {OBJECTIVE_RUN_MARKER: "env-1", **POLICY},
                triggered_by=triggered_by)


def test_an_owner_who_requested_an_objective_run_cannot_approve_it():
    from app.services.objective_review_eligibility import reviewer_ineligibility

    run = _objective(["admin", "owner"], triggered_by="owner-1")
    assert reviewer_ineligibility(_Members("owner"), "org-1", run, "owner-1",
                                  has_capability=lambda *a: True) == "requester"


@pytest.mark.parametrize("approver_roles,expected", [(["admin"], None), (["member"], "role_not_selected")])
def test_an_objective_run_applies_the_same_owner_rule(approver_roles, expected):
    from app.services.objective_review_eligibility import reviewer_ineligibility

    run = _objective(approver_roles, triggered_by="someone-else")
    assert reviewer_ineligibility(_Members("owner"), "org-1", run, "owner-1",
                                  has_capability=lambda *a: True) == expected


def test_the_objective_route_refuses_its_requester_even_as_owner(point, monkeypatch):
    from app.services import objective_review_eligibility as objective_review

    monkeypatch.setattr(objective_review, "_current_role", lambda *a: "owner")
    with pytest.raises(HTTPException) as exc:
        point("approve", "owner", ["admin", "owner"],
              {objective_review.OBJECTIVE_RUN_MARKER: "env-1", **POLICY}, triggered_by="user-1")
    assert exc.value.status_code == 403
    assert "requested" in exc.value.detail["message"]


# --- where the snapshot came from -----------------------------------------------------------------

class _Policies:
    def __init__(self, rows_by_scope):
        self.rows_by_scope, self.scope = rows_by_scope, None

    def table(self, _name):
        return self

    def select(self, *_a):
        return self

    def eq(self, column, _value):
        if column == "workflow_id":
            self.scope = "workflow"
        return self

    def is_(self, *_a):
        self.scope = "org"
        return self

    def limit(self, *_a):
        return self

    def execute(self):
        scope, self.scope = self.scope, None
        return SimpleNamespace(data=self.rows_by_scope.get(scope, []))


@pytest.mark.parametrize("rows,source", [
    ({}, "safe_default"),
    ({"workflow": [{"required_approvals": 1, "approver_roles": ["member"], "run_types": ["execute"]}]}, "policy"),
    ({"org": [{"required_approvals": 1, "approver_roles": [], "run_types": ["execute"]}]}, "policy"),
    ({"org": [{"required_approvals": 1, "approver_roles": ["admin"], "run_types": ["dry_run"]}]}, "safe_default"),
])
def test_resolve_policy_reports_where_the_roles_came_from(rows, source):
    resolution = policy.resolve_policy(_Policies(rows), "org-1", "wf-1", "execute")
    required, roles = resolution  # still unpacks as the plain pair
    assert policy.resolution_source(resolution) == source
    assert policy.resolution_source((required, roles)) is None


class _Insert:
    def __init__(self):
        self.row = None

    def table(self, _name):
        return self

    def insert(self, row):
        self.row = row
        return self

    def execute(self):
        return SimpleNamespace(data=[{"id": "run-1", **self.row}])


def _create(source, parameters, *, status_="pending_approval"):
    from app.workflows import repository

    client = _Insert()
    # The contract mirror after the insert is not under test; only the inserted row is.
    with contextlib.suppress(Exception):
        repository.create_execute_run(
            client=client, org_id="org-1", workflow_id="wf-1", triggered_by="user-1", definition_snapshot={},
            parameters=parameters, run_hash="h", status=status_, approval_status=status_,
            required_approvals=1, approver_roles=["admin", "owner"], approver_roles_source=source)
    return client.row["parameters"]


def test_only_the_creation_argument_records_the_source():
    assert _create("safe_default", {"x": 1}) == {"x": 1, rules.SOURCE_KEY: "safe_default"}
    assert _create("policy", {}) == {rules.SOURCE_KEY: "policy"}
    # A caller cannot claim the looser source through run parameters.
    assert _create(None, {rules.SOURCE_KEY: "safe_default", "x": 1}) == {"x": 1}
    assert _create("policy", {rules.SOURCE_KEY: "safe_default"}) == {rules.SOURCE_KEY: "policy"}
    # Every new run records it, including one that needs no approval (Nexus F3, #638 7682413993),
    # so a later mid-run gate follows the same rule.
    assert _create("safe_default", {"x": 1}, status_="running") == {"x": 1, rules.SOURCE_KEY: "safe_default"}
    assert _create("policy", {}, status_="running") == {rules.SOURCE_KEY: "policy"}
