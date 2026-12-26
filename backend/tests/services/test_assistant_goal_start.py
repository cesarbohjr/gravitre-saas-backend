"""Voice and chat may ask to start one saved Goal; they never start it unconfirmed or approve it."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.services import assistant_goal_start as starts
from app.services.conversational_execution_service import ConversationalExecutionService
from app.services.react_write_gate import (
    WRITE_APPROVAL_REQUIRED, block_react_write_execution, materialize_react_write_approval_turn,
)
from app.services.tool_registry import get_tool_registry

GOAL, OTHER, REVISION = (f"00000000-0000-4000-8000-00000000000{n}" for n in (1, 2, 3))
NAME = "Reduce SLA breaches by 20% this quarter"


@pytest.fixture
def world(monkeypatch):
    """One readable Goal; tests change the role, the list or the plan."""
    state = SimpleNamespace(role="operator", goals=[{"objectiveId": GOAL, "statement": NAME, "status": "active"}],
                            goal={"objective": NAME, "status": "active", "plan": {"id": REVISION}})
    monkeypatch.setattr("app.services.objective_continuation.current_execution_role", lambda *_a: state.role)
    monkeypatch.setattr(starts, "_readable_objectives", lambda *_a: state.goals)
    monkeypatch.setattr(starts, "authorize_objective_read", lambda *_a: state.goal)
    return state


def resolve(query="Start my goal: reduce SLA breaches by 20% this quarter.", **kw):
    return starts.resolve_goal_to_start(
        MagicMock(), org_id="org", environment_name="production", actor_id=kw.pop("actor_id", "user"), query=query, **kw)


def test_the_named_goal_and_its_current_revision_are_pinned(world):
    assert resolve() == {"objectiveId": GOAL, "revisionId": REVISION, "statement": NAME}
    assert resolve("start it", objective_id=GOAL)["revisionId"] == REVISION


def test_no_signed_in_member_or_no_execution_role_is_refused(world):
    assert resolve(actor_id=None) == {"error": starts.NOT_ALLOWED}
    world.role = None  # what current_execution_role answers for a viewer or a non-member
    assert resolve() == {"error": starts.NOT_ALLOWED}


def test_an_unreadable_unknown_or_ambiguous_goal_is_never_guessed(world):
    assert resolve("start it", objective_id=OTHER) == {"error": starts.WHICH_GOAL}  # e.g. another workspace's
    assert resolve("start my goal") == {"error": starts.WHICH_GOAL}
    world.goals = [*world.goals, {"objectiveId": OTHER, "statement": NAME, "status": "active"}]
    assert resolve() == {"error": starts.WHICH_GOAL}


@pytest.mark.parametrize("change", [{"plan": None}, {"status": "archived"}])
def test_a_goal_without_a_startable_plan_is_refused(world, change):
    world.goal.update(change)
    assert resolve() == {"error": starts.NOT_READY}


async def start(monkeypatch, execute, runs=("run",)):
    monkeypatch.setattr("app.routers.goals._execute_objective", execute)
    client = MagicMock()
    (client.table.return_value.select.return_value.eq.return_value.eq.return_value
     .limit.return_value.execute.return_value.data) = [{"workflow_run_ids": list(runs)}]
    return await starts.start_goal(client, SimpleNamespace(), org_id="org", environment_name="production",
                                   actor_id="user", objective_id=GOAL, revision_id=REVISION)


async def test_start_uses_the_goals_route_with_the_members_own_role_and_revision(world, monkeypatch):
    execute = AsyncMock(return_value={"steps": [{"state": "started", "playRunId": "play", "runStatus": "pending_approval"}]})
    out = await start(monkeypatch, execute)
    assert out["started"] and out["runId"] == "run" and out["playRunId"] == "play"
    objective, member, environment, *_rest, body = execute.await_args.args
    assert (objective, member, environment) == (GOAL, ({"user_id": "user"}, "org", "operator"), "production")
    assert body.revision_id == REVISION


async def test_a_repeat_reports_the_existing_run_not_a_new_start(world, monkeypatch):
    out = await start(monkeypatch, AsyncMock(return_value={"steps": [
        {"state": "existing_execution", "playRunId": "play", "runStatus": "completed"}]}))
    assert out["started"] is False and out["runId"] == "run"


async def test_an_earlier_start_that_left_no_run_is_not_called_started(world, monkeypatch):
    """The Play row is reserved before its workflow is refused, for example because one is already active."""
    out = await start(monkeypatch, AsyncMock(return_value={"steps": [
        {"state": "existing_execution", "playRunId": "play", "runStatus": "failed"}]}), runs=())
    assert out == {"error": starts.UNRESOLVED}


async def test_steps_that_did_not_start_are_counted(world, monkeypatch):
    out = await start(monkeypatch, AsyncMock(return_value={"steps": [
        {"state": "started", "playRunId": "play", "runStatus": "awaiting_approval"},
        {"state": "not_started", "reason": "x"}, {"state": "clarification_required"}]}))
    assert out["started"] and out["otherStepsNotStarted"] == 2


async def test_a_role_lost_after_the_question_stops_the_start(world, monkeypatch):
    execute = AsyncMock()
    world.role = None
    assert await start(monkeypatch, execute) == {"error": starts.NOT_ALLOWED}
    execute.assert_not_awaited()


async def test_a_changed_plan_is_refused_and_a_server_error_stays_unknown(world, monkeypatch):
    changed = AsyncMock(side_effect=HTTPException(409, "Objective revision changed; reload before executing"))
    assert await start(monkeypatch, changed) == {"error": starts.CHANGED}
    with pytest.raises(HTTPException):
        await start(monkeypatch, AsyncMock(side_effect=HTTPException(503, "unavailable")))


def test_the_tool_is_blocked_until_the_person_confirms():
    blocked = block_react_write_execution("assistant_start_goal", {"query": NAME}, get_tool_registry())
    assert blocked["pending_approval"] and blocked["error_code"] == WRITE_APPROVAL_REQUIRED


async def test_the_question_is_stored_with_the_pinned_revision_and_starts_nothing(world, monkeypatch):
    execute = AsyncMock()
    monkeypatch.setattr("app.routers.goals._execute_objective", execute)
    state = MagicMock(update_task_state=AsyncMock(), get_task_state=AsyncMock(return_value={}))
    react = SimpleNamespace(tool_calls=[{"tool": "assistant_start_goal", "args": {"query": f"Start my goal: {NAME}"}, "result": {
        "success": False, "pending_approval": True, "error_code": WRITE_APPROVAL_REQUIRED, "action": "assistant.start_goal"}}])
    with patch("app.services.conversation_state_service.get_conversation_state_service", return_value=state):
        turn = await materialize_react_write_approval_turn(
            settings=SimpleNamespace(), org_id="org", conversation_id="c", client=MagicMock(), react_result=react,
            message=f"Start my goal: {NAME}", actor_id="user")
    assert turn["dialogue_mode"] == "confirm" and NAME in turn["message"]
    saved = state.update_task_state.await_args.args[2]
    assert saved["pending_task"]["type"] == "start_goal" and saved["pending_task"]["status"] == "awaiting_confirm"
    assert (saved["clarified_params"]["objective_id"], saved["clarified_params"]["revision_id"]) == (GOAL, REVISION)
    execute.assert_not_awaited()


@pytest.mark.parametrize("status,started,others,expected", [
    ("pending_approval", True, 0, "waiting for approval"), ("completed", False, 3, "already started"),
    ("failed", False, 0, "That run didn't finish"), ("pending_approval", True, 1, "One other step in its plan didn't start"),
    ("pending_approval", True, 2, "2 other steps in its plan didn't start")])
async def test_the_answer_never_calls_a_start_an_outcome(monkeypatch, status, started, others, expected):
    module = "app.services.conversational_execution_service"
    monkeypatch.setattr(starts, "start_goal", AsyncMock(return_value={
        "started": started, "runId": "run", "otherStepsNotStarted": others}))
    monkeypatch.setattr(f"{module}._read_run_status", lambda *_a: status)
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda *_a, **_k: None)
    monkeypatch.setattr("app.services.conversation_write_guard.assert_org_write_allowed", lambda *_a, **_k: None)
    result = await ConversationalExecutionService(SimpleNamespace())._start_goal(
        "org", "user", {"objective_id": GOAL, "revision_id": REVISION, "goal_name": NAME}, MagicMock())
    assert result.success and not result.outcome_verified and expected in result.body
