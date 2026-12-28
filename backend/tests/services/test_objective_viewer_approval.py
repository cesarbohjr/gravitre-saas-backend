"""Whose decision a waiting Goal run is, and what a rejected one does when asked for again."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.outcome_packs.memory_store import MemoryStore
from app.routers import workflows as wf
from app.services import objective_review_eligibility as rules
from app.services import run_approver_rules
from app.services.conversational_execution_service import ConversationalExecutionService, ExecutionResult

ORG, REQUESTER, REVIEWER, MEMBER, OUTSIDER = "org", "requester", "reviewer", "member", "outsider"


@pytest.fixture
def store():
    db = MemoryStore()
    for user, role in ((REQUESTER, "owner"), (REVIEWER, "admin"), (MEMBER, "member")):
        db.table("organization_members").insert({"org_id": ORG, "user_id": user, "role": role}).execute()
    return db


def _run(status="pending_approval", **over):
    return {"id": "run", "org_id": ORG, "status": status, "triggered_by": REQUESTER, "approver_roles": ["admin"],
            "parameters": {rules.OBJECTIVE_RUN_MARKER: "production",
                           run_approver_rules.SOURCE_KEY: run_approver_rules.SOURCE_SAFE_DEFAULT}, **over}


@pytest.mark.parametrize("viewer,expected", [(REVIEWER, True), (REQUESTER, False), (MEMBER, False), (OUTSIDER, False), (None, None)])
def test_only_someone_who_may_approve_is_told_the_decision_is_theirs(store, viewer, expected):
    assert rules.viewer_can_approve(store, ORG, _run(), viewer) is expected


@pytest.mark.parametrize("run", [_run("running"), _run("cancelled"), _run(parameters={})])
def test_a_run_that_waits_on_nobody_or_is_not_a_goal_run_is_not_answered(store, run):
    assert rules.viewer_can_approve(store, ORG, run, REVIEWER) is None


def test_someone_who_already_approved_is_waiting_for_another_approver(store):
    run = _run(required_approvals=2)
    assert rules.viewer_can_approve(store, ORG, run, REVIEWER) is True
    store.table("run_approvals").insert({"run_id": "run", "approver_id": REVIEWER, "status": "approved"}).execute()
    assert rules.viewer_can_approve(store, ORG, run, REVIEWER) is False
    # A gate inside the run is a new decision for the same person.
    assert rules.viewer_can_approve(store, ORG, {**run, "status": "awaiting_approval"}, REVIEWER) is True
    # Every approval is in but the run didn't start: approving again is how it is retried.
    store.table("organization_members").insert({"org_id": ORG, "user_id": "second", "role": "admin"}).execute()
    store.table("run_approvals").insert({"run_id": "run", "approver_id": "second", "status": "approved"}).execute()
    assert rules.viewer_can_approve(store, ORG, run, REVIEWER) is True


async def test_a_rejection_is_not_recorded_as_a_failed_execution(monkeypatch):
    learned = AsyncMock()
    service = ConversationalExecutionService(SimpleNamespace())
    monkeypatch.setattr(service, "_record_learning_outcome", learned)
    monkeypatch.setattr(service, "_state", SimpleNamespace(update_task_state=AsyncMock(), get_task_state=AsyncMock(return_value={})))
    monkeypatch.setattr(service, "_claim_pending", AsyncMock(return_value=None))
    monkeypatch.setattr(service, "_finalize_task_outcome", MagicMock())
    for code, calls in (("goal_run_rejected", 0), ("goal_not_started", 1)):
        refused = ExecutionResult(success=False, entity_type="workflow_run", entity_id="run", result_url="", title="Goal", body="No", error_code=code)
        monkeypatch.setattr(service, "_start_goal", AsyncMock(return_value=refused))
        await service.execute_task(org_id=ORG, user_id=REQUESTER, conversation_id="c", task_type="start_goal",
                                   clarified={}, client=MagicMock(), classification={})
        assert learned.await_count == calls


def test_a_failed_check_is_unknown_never_yes(store, monkeypatch):
    monkeypatch.setattr(rules, "reviewer_ineligibility", MagicMock(side_effect=RuntimeError("down")))
    assert rules.viewer_can_approve(store, ORG, _run(), REVIEWER) is None


@pytest.mark.parametrize("releases,expected", [(True, False), (False, True)])
def test_the_requester_may_only_consent_to_a_gate_that_releases_no_write(store, monkeypatch, releases, expected):
    monkeypatch.setattr("app.workflows.repository.get_run_with_steps", lambda *_a: _run("awaiting_approval"))
    monkeypatch.setattr("app.workflows.execution_engine_runtime.paused_gate_releases_write", lambda _run: releases)
    assert rules.viewer_can_approve(store, ORG, _run("awaiting_approval"), REQUESTER) is expected


@pytest.mark.parametrize("decision,success,expected", [
    ("rejected", False, "wasn't approved"), ("approved", True, "That run didn't finish")])
async def test_asking_again_for_a_rejected_run_says_it_was_not_approved(monkeypatch, decision, success, expected):
    store = MemoryStore()
    store.table("workflow_runs").insert({"id": "run", "org_id": ORG, "status": "cancelled", "approval_status": decision}).execute()
    monkeypatch.setattr("app.services.assistant_goal_start.start_goal",
                        AsyncMock(return_value={"started": False, "runId": "run", "otherStepsNotStarted": 0}))
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda *_a, **_k: None)
    monkeypatch.setattr("app.services.conversation_write_guard.assert_org_write_allowed", lambda *_a, **_k: None)
    result = await ConversationalExecutionService(SimpleNamespace())._start_goal(
        ORG, REQUESTER, {"objective_id": str(uuid4()), "revision_id": str(uuid4()), "goal_name": "Goal"}, store)
    assert result.success is success and expected in result.body and not result.outcome_verified


@pytest.mark.parametrize("decision,goal,refused", [("rejected", True, "wasn't approved"), ("approved", True, "started from a Goal"), ("approved", False, None)])
def test_a_goal_run_cannot_be_run_again_as_a_copy(store, decision, goal, refused):
    """The copy would lose its Goal, and with it the rule that the requester can't approve."""
    run_id = uuid4()
    store.table("workflow_runs").insert(_run("cancelled", id=str(run_id), environment="production", workflow_id="w",
                                             approval_status=decision, **({} if goal else {"parameters": {}}))).execute()
    with patch.object(wf, "get_supabase_client", return_value=store), \
         patch.object(wf, "_execute_workflow_with_context", return_value={"run_id": "new"}) as execute:
        def again():
            return wf.retry_run_alias(run_id, ({"user_id": REVIEWER}, ORG), "production", SimpleNamespace(disable_execute=False))
        if refused:
            with pytest.raises(HTTPException) as error:
                again()
            assert error.value.status_code == 409 and refused in error.value.detail
            execute.assert_not_called()
        else:
            assert again() == {"run_id": "new"}


@pytest.mark.parametrize("status,parameters,step,receipt,refused", [
    ("completed", {"_core_opportunity_environment": "env"}, {}, {}, "started from an opportunity"),
    ("awaiting_approval", {}, {}, {}, "hasn't finished"),
    ("verifying", {}, {}, {}, "hasn't finished"),
    ("running", {}, {}, {}, "hasn't finished"),
    ("partial_success", {}, {"error_code": "outcome_uncertain"}, {}, "may already have made its change"),
    ("flagged_for_review", {}, {"error_code": "interrupted", "is_retryable": False}, {}, "may already have made its change"),
    ("cancelled", {}, {"status": "running"}, {}, "may already have made its change"),
    ("failed", {}, {}, {"status": "uncertain"}, "may already have made its change"),
    ("failed", {}, {"error_code": "interrupted", "is_retryable": True}, {"status": "completed"}, None),
    ("flagged_for_review", {}, {}, {}, None),
])
def test_a_run_is_not_run_again_while_that_could_repeat_a_change(store, status, parameters, step, receipt, refused):
    run_id = str(uuid4())
    store.table("workflow_runs").insert(_run(status, id=run_id, environment="production", workflow_id="w", parameters=parameters)).execute()
    store.table("workflow_steps").insert({"id": "s", "org_id": ORG, "run_id": run_id, "status": "failed", **step}).execute()
    if receipt:
        store.table("write_invoke_idempotency").insert({
            "id": "r", "org_id": ORG, "authority_run_id": run_id, "dispatch_committed_at": "2026-12-28T00:00:00Z", **receipt}).execute()
    with patch.object(wf, "get_supabase_client", return_value=store), \
         patch.object(wf, "_execute_workflow_with_context", return_value={"run_id": "new"}) as execute:
        def again():
            return wf.retry_run_alias(run_id, ({"user_id": REVIEWER}, ORG), "production", SimpleNamespace(disable_execute=False))
        if not refused:
            assert again() == {"run_id": "new"}
            return
        with pytest.raises(HTTPException) as error:
            again()
        assert error.value.status_code == 409 and refused in error.value.detail
        execute.assert_not_called()


def test_a_run_is_not_run_again_when_its_sent_changes_cannot_be_read(store):
    run_id = str(uuid4())
    store.table("workflow_runs").insert(_run("failed", id=run_id, environment="production", workflow_id="w", parameters={})).execute()
    with patch.object(wf, "get_supabase_client", return_value=store), \
         patch("app.services.run_stop_reason.unsettled_writes", side_effect=RuntimeError("down")), \
         patch.object(wf, "_execute_workflow_with_context") as execute, pytest.raises(RuntimeError):
        wf.retry_run_alias(run_id, ({"user_id": REVIEWER}, ORG), "production", SimpleNamespace(disable_execute=False))
    execute.assert_not_called()
