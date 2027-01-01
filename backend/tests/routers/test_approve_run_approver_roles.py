"""Approve-route membership refusals.

The approver_roles enforcement cases were removed with the revert of 5ef571ce3 (held for the
owner's decision, #638). The route checks ``approve_writes`` only until that change is reapplied.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.routers import workflows as wf
from app.workflows.constants import RUN_STATUS_PENDING_APPROVAL, RUN_TYPE_EXECUTE
from tests.support.approval_rules import rules_unchanged  # noqa: F401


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


# --- Front interface request 4: a revoked member is refused (403), not a server error ----------

def test_a_member_revoked_after_the_page_loaded_gets_403_before_any_approval_is_recorded(approve, monkeypatch):
    from app.workflows import policy

    def gone(*_a, **_k):
        raise policy.MembershipNotFound("User has no organization membership")

    monkeypatch.setattr(wf, "get_user_role", gone)
    monkeypatch.setattr(policy, "get_member_role", gone)
    with pytest.raises(HTTPException) as exc:
        approve("admin", ["admin"])  # insert_run_approval would raise _Recorded if reached
    assert exc.value.status_code == 403 and exc.value.detail["code"] == "not_a_member"


def test_another_role_resolution_failure_is_still_a_server_error(approve, monkeypatch):
    from app.workflows import policy

    def broken(*_a, **_k):
        raise policy.PolicyResolutionError("Invalid or missing role: 'x'")

    monkeypatch.setattr(wf, "get_user_role", broken)
    monkeypatch.setattr(policy, "get_member_role", broken)
    with pytest.raises(HTTPException) as exc:
        approve("admin", ["admin"])
    assert exc.value.status_code == 500


# --- The approval queue's record follows the decision that won, not each person's own --------------

@pytest.mark.parametrize("votes, needed, won, told", [
    ((1, False), 1, True, [("approved", "user-1")]),
    ((1, False), 2, None, []),  # The first of two.
    ((1, True), 1, None, [("rejected", "boss")]),  # Someone rejected it in another process meanwhile.
    ((1, False), 1, False, []),  # The same, before their vote was saved: their process writes the record.
])
def test_the_record_says_approved_only_when_the_run_was_won(approve, monkeypatch, votes, needed, won, told):
    from app.services import approval_record_service, execution_outcome, interrupted_start_recovery

    said = []
    monkeypatch.setattr(wf, "insert_run_approval", lambda **_k: {})
    for name in ("emit_execute_approval_recorded", "emit_execute_rejected", "emit_execute_approved", "emit_execute_started", "_refuse_if_unpaid"):
        monkeypatch.setattr(wf, name, lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_approval_counts", lambda *a: votes)
    monkeypatch.setattr(interrupted_start_recovery, "rejected_by", lambda *a: "boss")
    monkeypatch.setattr(execution_outcome, "finalize_execution_outcome", lambda *a, **k: None)
    monkeypatch.setattr(approval_record_service, "finalize_contract_approval", lambda _c, **k: said.append((k["status"], k["reviewed_by"])))

    def claim(*_a):
        assert won is not None and not said
        return won

    monkeypatch.setattr(wf, "try_mark_run_running", claim)
    real = wf.get_run_with_steps
    monkeypatch.setattr(wf, "execute_workflow_steps", lambda *a, **k: ("completed", [], None, False))
    monkeypatch.setattr(wf, "get_run_with_steps", lambda *a, **k: {**real(), "required_approvals": needed, "approval_status": "approved"})
    approve("admin", ["admin"])
    assert said == told
