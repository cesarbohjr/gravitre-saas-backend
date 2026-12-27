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


@pytest.mark.parametrize("decision,refused", [("rejected", True), ("approved", False)])
def test_a_rejected_goal_run_cannot_be_run_again(store, decision, refused):
    run_id = uuid4()
    store.table("workflow_runs").insert(_run("cancelled", id=str(run_id), environment="production", workflow_id="w",
                                             approval_status=decision)).execute()
    with patch.object(wf, "get_supabase_client", return_value=store), \
         patch.object(wf, "_execute_workflow_with_context", return_value={"run_id": "new"}) as execute:
        def again():
            return wf.retry_run_alias(run_id, ({"user_id": REVIEWER}, ORG), "production", SimpleNamespace(disable_execute=False))
        if refused:
            with pytest.raises(HTTPException) as error:
                again()
            assert error.value.status_code == 409
            execute.assert_not_called()
        else:
            assert again() == {"run_id": "new"}
