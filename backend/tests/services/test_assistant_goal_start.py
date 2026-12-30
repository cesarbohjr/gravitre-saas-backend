"""Voice and chat may ask to start one saved Goal; they never start it unconfirmed or approve it."""
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.services import assistant_goal_start as starts
from app.services.approval_expectation import APPROVAL_REVISION_STALE, bind_expected_approval, pending_approval_from_state
from app.services.conversational_execution_service import ConversationalExecutionService, ExecutionResult
from app.services.conversation_state_service import ConversationStateService
from app.services.react_write_gate import (
    WRITE_APPROVAL_REQUIRED, block_react_write_execution, materialize_react_write_approval_turn, same_work,
    stage_platform_write,
)
from app.services.pending_write_revision import apply_staged_write_revision
from app.services.tool_registry import get_tool_registry
from app.services.unified_turn_reasoning_service import UnifiedTurnShadowResult, apply_unified_turn_live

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


@pytest.mark.parametrize("said", [
    "Um, so, start my goal, uh, reduce, um, SLA SLA breaches by 20 percent this quarter", "start reduce reduce SLA breaches by, hmm, 20% this quarter"])
def test_hesitating_or_repeating_a_word_still_names_the_goal(world, said):
    assert resolve(said)["objectiveId"] == GOAL


def test_hesitation_never_turns_one_goal_into_another(world):
    assert resolve("start my goal, um, reduce SLA breaches by 25% this quarter") == {"error": starts.WHICH_GOAL}
    assert resolve("start my goal, reduce breaches, um, by 20% this quarter") == {"error": starts.WHICH_GOAL}
    world.goals = [{"objectiveId": GOAL, "statement": "Reduce wait times", "status": "active"}]
    assert resolve("start my goal reduce ER wait times") == {"error": starts.WHICH_GOAL}


@pytest.mark.parametrize("saved,said", [
    ("Grow revenue by 5% this quarter", "start my goal grow revenue by 5.5% this quarter"),
    ("Grow revenue by 5.5% this quarter", "start my goal grow revenue by 5% this quarter"),
    ("Launch by 1/1/2027", "start my goal launch by 1/2027")])
def test_a_repeated_digit_is_part_of_the_number(world, saved, said):
    world.goals = [{"objectiveId": GOAL, "statement": saved, "status": "active"}]
    assert resolve(said) == {"error": starts.WHICH_GOAL}
    assert resolve(f"start my goal {saved}").get("error") != starts.WHICH_GOAL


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


class Saved:
    """A conversation's saved state."""

    def __init__(self, **state):
        self.state = state

    async def update_task_state(self, _conversation, _org, patch, **_kw):
        self.state = ConversationStateService._merge_task_state(self.state, patch)

    async def update_task_state_from(self, conversation, org, build, **_kw):
        patch = build(dict(self.state))
        if patch:
            await self.update_task_state(conversation, org, patch)

    async def get_task_state(self, *_a, **_kw):
        return dict(self.state)

    @property
    def waiting(self):
        return self.state["pending_task"]


OTHER_NAME = "Cut churn by 15% this year"


@pytest.fixture
def asked(world, monkeypatch):
    """The first Goal waits for a yes, and there is a second one."""
    world.goals = [*world.goals, {"objectiveId": OTHER, "statement": OTHER_NAME, "status": "active"}]
    monkeypatch.setattr(starts, "authorize_objective_read", lambda *a: {
        **world.goal, "objective": next(g["statement"] for g in world.goals if g["objectiveId"] == a[3])})
    params = {"objective_id": GOAL, "revision_id": "old", "goal_name": NAME, "approval_action_id": "first",
              "environment_name": "production"}
    saved = Saved(pending_task={"type": "start_goal", "status": "awaiting_confirm", "params": params}, clarified_params=params)
    monkeypatch.setattr("app.services.conversation_state_service.get_conversation_state_service", lambda *_a: saved)
    return saved


def correct(saved, message):
    return apply_staged_write_revision(message, saved.state, org_id="org", conversation_id="c", client=MagicMock(), user_id="user")


@pytest.mark.parametrize("message", [
    "No, start my goal cut churn by 15 percent this year instead.", "Actually I meant Cut churn by 15% this year"])
async def test_a_correction_asks_about_the_other_goal_and_starts_nothing(asked, message):
    text, state = await correct(asked, message)
    assert OTHER_NAME in text and NAME not in text and "**yes**" in text
    params = asked.waiting["params"]
    assert (params["objective_id"], params["revision_id"], params["goal_name"]) == (OTHER, REVISION, OTHER_NAME)
    assert params["approval_action_id"] not in ("", "first") and asked.state["clarified_params"] == params
    assert state["pending_task"] == asked.waiting


async def test_taking_one_back_and_naming_another_is_a_correction(asked):
    text, _ = await correct(asked, f"Don't start that, start my goal {OTHER_NAME}")
    assert OTHER_NAME in text and asked.waiting["params"]["objective_id"] == OTHER


@pytest.mark.parametrize("message", ["No, start the other one", f"No, not {NAME}, start {OTHER_NAME}"])
async def test_a_correction_that_names_no_single_goal_takes_the_first_one_back(asked, message):
    text, _ = await correct(asked, message)
    assert text == starts.WHICH_GOAL and asked.waiting is None


@pytest.mark.parametrize("message", ["Yes", "Yes, start it", f"Start my goal: {NAME}", "What does that goal change?",
    f"How is my goal {OTHER_NAME} doing?", "Wait, how is this goal doing?", "Actually, what does that goal change?", "Actually yes, start it",
    f"What happens if I start {OTHER_NAME} instead?", f"No, I meant how is my goal {OTHER_NAME} doing?",
    f"Tell me about {OTHER_NAME} instead", "Yes, start it instead of waiting", "Don't worry, start it"])
async def test_anything_else_leaves_the_question_as_it_was(asked, message):
    before = dict(asked.waiting)
    assert await correct(asked, message) is None and asked.waiting == before


async def test_the_same_correction_with_the_live_path_off(asked, monkeypatch):
    service = ConversationalExecutionService(SimpleNamespace())
    monkeypatch.setattr(service, "_state", asked)
    turn = await service.process_turn(
        org_id="org", user_id="user", conversation_id="c", message=f"No, start {OTHER_NAME}", understanding={},
        classification={}, task_state=asked.state, client=MagicMock())
    assert turn["dialogue_mode"] == "confirm" and OTHER_NAME in turn["message"] and NAME not in turn["message"]
    assert turn["pending_task"] == asked.waiting and asked.waiting["params"]["approval_action_id"] != "first"


async def test_a_yes_to_the_first_question_does_not_start_the_second_goal(asked, monkeypatch):
    start = AsyncMock()
    monkeypatch.setattr(ConversationalExecutionService, "_start_goal", start)
    service = ConversationalExecutionService(SimpleNamespace())
    monkeypatch.setattr(service, "_state", asked)
    await correct(asked, f"No, start {OTHER_NAME}")
    with bind_expected_approval("first"):
        result = await service.execute_task(
            org_id="org", user_id="user", conversation_id="c", task_type="start_goal",
            clarified={"objective_id": GOAL, "revision_id": "old"}, client=MagicMock(), classification={})
    assert not result.success and result.error_code == APPROVAL_REVISION_STALE and asked.waiting["status"] == "awaiting_confirm"
    start.assert_not_awaited()


@pytest.mark.parametrize("message", [
    "Don't start it, I'll start it myself later", "Don't start it.", "Don't start it, thanks", "No, don't start it", "Do not start that goal"])
async def test_saying_dont_start_it_drops_the_question_even_when_nothing_replaces_it(asked, message):
    text, _ = await correct(asked, message)
    assert text == "Okay, I won't start that goal." and asked.waiting is None


async def test_a_yes_to_a_question_taken_back_meanwhile_starts_nothing(asked, monkeypatch):
    start = AsyncMock()
    monkeypatch.setattr(ConversationalExecutionService, "_start_goal", start)
    service = ConversationalExecutionService(SimpleNamespace())
    monkeypatch.setattr(service, "_state", asked)
    await correct(asked, "No, start the other one")
    with bind_expected_approval("first"):
        result = await service.execute_task(
            org_id="org", user_id="user", conversation_id="c", task_type="start_goal",
            clarified={"objective_id": GOAL, "revision_id": "old"}, client=MagicMock(), classification={})
    assert result.error_code == APPROVAL_REVISION_STALE and asked.waiting is None
    start.assert_not_awaited()


def voice(monkeypatch, saved, task_type, ran):
    """Say something on a connection that heard ``heard``: a spoken yes is tied to the question read back."""
    monkeypatch.setattr(ConversationalExecutionService, "_" + task_type, ran)
    service = ConversationalExecutionService(SimpleNamespace())
    monkeypatch.setattr(service, "_state", saved)
    monkeypatch.setattr(service, "resolve_task_type", lambda *_a, **_kw: task_type)
    monkeypatch.setattr("app.services.pending_reply_classifier.classify_pending_reply", AsyncMock(return_value="confirm"))

    async def say(message, heard):
        with bind_expected_approval(heard):
            return await service.process_turn(
                org_id="org", user_id="user", conversation_id="c", message=message, understanding={},
                classification={}, task_state=saved.state, client=MagicMock())
    return say


TASKS = {
    "create_agent": {"agent_name": "Ada", "agent_purpose": "triage"},
    "create_workflow": {"workflow_goal": "send a weekly report", "workflow_name": "Weekly"},
    "execute_workflow": {"workflow_id": "w", "workflow_name": "Weekly report"},
}


@pytest.mark.parametrize("bound", [True, False])
@pytest.mark.parametrize("may_have_run", [False, True])
@pytest.mark.parametrize("task_type", TASKS)
async def test_talking_about_running_work_never_offers_or_starts_it_again(monkeypatch, task_type, may_have_run, bound):
    claim = {"type": task_type, "status": "executing", "params": TASKS[task_type],
             "claimed_at": "2020-01-01T00:00:00+00:00" if may_have_run else datetime.now(UTC).isoformat(),
             "main_call_started_at": "2020-01-01T00:00:00+00:00"}
    saved = Saved(pending_task=claim, clarified_params=TASKS[task_type])
    run = AsyncMock()
    say = voice(monkeypatch, saved, task_type, run)
    noun = "agent" if task_type == "create_agent" else "workflow"
    for message in ("yes please", "what's happening with it?", f"Did you create the {noun}?", f"Please create that {noun} now",
                    "Create a new agent for billing" if noun == "agent" else "Create a new workflow",
                    f"Did you create another {noun} for billing?", 'Create an agent called "Ada"' if noun == "agent" else "Create a workflow",
                    f'Did you create the "Weekly" {noun}?' if noun == "workflow" else "Is Ada there?", "yes"):
        await say(message, "" if bound else None)
    run.assert_not_awaited()
    assert saved.waiting == claim
    if not may_have_run:
        said = await say("cancel it", None)
        assert "already running" in said["message"] and saved.waiting == claim


@pytest.mark.parametrize("may_have_run", [False, True])
@pytest.mark.parametrize("task_type,message,expected", [
    ("create_agent", 'Create an agent called "Bob" for billing', "Bob"),
    ("create_assignment", "Create an assignment to call Bob about renewal", "Bob"),
    ("create_workflow", 'Create a workflow "send invoices"', "send invoices"),
    ("create_workflow", "Create another workflow that chases Bob's invoices", "chases Bob's invoices"),
])
async def test_a_new_request_is_still_heard_while_other_work_runs(monkeypatch, task_type, message, expected, may_have_run):
    old = {**TASKS, "create_assignment": {"assignment_task": "file the report", "environment_name": "production"}}[task_type]
    claim = {"type": task_type, "status": "executing", "params": old, "main_call_started_at": "2020-01-01T00:00:00+00:00",
             "claimed_at": "2020-01-01T00:00:00+00:00" if may_have_run else datetime.now(UTC).isoformat()}
    saved = Saved(pending_task=claim, clarified_params=old)
    monkeypatch.setattr("app.services.conversational_execution_service._assignment_jobs_since", lambda *_a: [{"id": "job"}])
    asked = await voice(monkeypatch, saved, task_type, AsyncMock())(message, None)
    assert expected in asked["message"] and saved.waiting["status"] == "awaiting_confirm"


@pytest.mark.parametrize("may_have_run", [False, True])
@pytest.mark.parametrize("tool,task_type", [("assistant_execute_workflow", "execute_workflow"), ("assistant_create_workflow", "create_workflow")])
async def test_the_model_cannot_offer_running_work_again(monkeypatch, tool, task_type, may_have_run):
    claim = {"type": task_type, "status": "executing", "params": TASKS[task_type], "main_call_started_at": "2020-01-01T00:00:00+00:00",
             "claimed_at": "2020-01-01T00:00:00+00:00" if may_have_run else datetime.now(UTC).isoformat()}
    saved = Saved(pending_task=claim, clarified_params=TASKS[task_type])
    monkeypatch.setattr("app.services.conversation_state_service.get_conversation_state_service", lambda *_a: saved)
    monkeypatch.setattr("app.services.react_write_gate._resolve_workflow_for_approval", lambda *_a, workflow_id, **_kw: {
        "id": workflow_id, "name": "Weekly report"})

    async def propose(**args):
        call = {"tool": tool, "args": args, "result": {"pending_approval": True, "error_code": WRITE_APPROVAL_REQUIRED}}
        return await materialize_react_write_approval_turn(
            settings=None, org_id="org", conversation_id="c", client=MagicMock(),
            react_result=SimpleNamespace(tool_calls=[call]), message="yes please", task_state=saved.state)

    same, other = {
        "execute_workflow": ({"workflowId": "w"}, {"workflowId": "w2"}),
        "create_workflow": ({"goal": "Send a weekly report", "name": "Weekly"}, {"goal": "send invoices", "name": "Invoices"}),
    }[task_type]
    turn = await propose(**same)
    assert turn["dialogue_mode"] == "answer" and saved.waiting == claim
    turn = await propose(**other)
    assert turn["dialogue_mode"] == "confirm" and saved.waiting["status"] == "awaiting_confirm"


@pytest.mark.parametrize("no", ["cancel it", "Don't do it."])
@pytest.mark.parametrize("task_type", TASKS)
async def test_a_typed_yes_after_a_refusal_never_runs_what_was_refused(monkeypatch, task_type, no):
    saved = Saved(pending_task=None, clarified_params={})
    await stage_platform_write(saved, "c", "org", task_type, TASKS[task_type], client=None)
    run = AsyncMock()
    say = voice(monkeypatch, saved, task_type, run)
    monkeypatch.setattr("app.services.pending_reply_classifier.classify_pending_reply", AsyncMock(return_value="cancel"))
    assert "No problem" in (await say(no, None))["message"] and saved.waiting is None
    await say("yes", None)
    run.assert_not_awaited()


def test_the_same_task_for_another_agent_is_other_work():
    task = {"task": "Summarise tickets", "agent_id": "a1"}
    assert same_work("run_agent_task", dict(task), task) and not same_work("run_agent_task", {**task, "agent_id": "a2"}, task)


async def test_asking_again_never_replaces_a_task_another_device_restarted():
    old, now = ({"type": "create_agent", "status": "executing", "claimed_at": at, "params": {}} for at in ("2020", "2026"))
    saved = Saved(pending_task=now, clarified_params={})
    await stage_platform_write(saved, "c", "org", "create_agent", {}, client=None, only_over=old)
    assert saved.waiting == now


def heard(saved):
    waiting = pending_approval_from_state(saved.state)
    return waiting.approval_action_id if waiting else ""


async def test_a_spoken_yes_runs_an_installed_workflow_once(monkeypatch):
    from app.services import retrieve_plan_gate as gate

    saved = Saved(pending_task=None, clarified_params={})
    monkeypatch.setattr("app.services.conversation_state_service.get_conversation_state_service", lambda *_a: saved)
    run = AsyncMock(return_value=ExecutionResult(
        success=True, entity_type="workflow_run", entity_id="r", result_url="/runs/r", title="Weekly report", body="Started."))
    say = voice(monkeypatch, saved, "execute_workflow", run)
    plan = gate.RetrievedPlan(
        kind="installed_workflow", user_message="I'll run your existing workflow **Weekly report**. Reply **yes**.",
        dialogue_mode="confirm", source="test", pending_type="execute_workflow", pending_status="awaiting_confirm",
        params={"workflow_id": "w", "workflow_name": "Weekly report"})
    await gate.stage_retrieved_plan_turn(
        plan, org_id="org", conversation_id="c", message="run weekly report", task_state=saved.state, client=None, settings=None)
    assert heard(saved) and saved.state["recent_user_messages"] == ["run weekly report"]
    await say("yes", heard(saved))
    run.assert_awaited_once()


async def test_a_question_saved_without_an_identity_is_asked_again_then_runs(monkeypatch):
    saved = Saved(clarified_params={"workflow_id": "w"}, pending_task={
        "type": "execute_workflow", "status": "awaiting_confirm", "params": {"workflow_id": "w", "workflow_name": "Weekly report"}})
    run = AsyncMock(return_value=ExecutionResult(
        success=True, entity_type="workflow_run", entity_id="r", result_url="/runs/r", title="Weekly report", body="Started."))
    say = voice(monkeypatch, saved, "execute_workflow", run)
    assert (await say("yes", heard(saved)))["dialogue_mode"] == "confirm"
    run.assert_not_awaited()
    await say("yes", heard(saved))
    run.assert_awaited_once()


@pytest.mark.parametrize("may_have_run", [False, True])
async def test_a_claim_that_ran_out_is_asked_about_again_unless_it_may_have_run(monkeypatch, may_have_run):
    saved = Saved(clarified_params={"workflow_id": "w"}, pending_task={
        "type": "execute_workflow", "status": "executing", "claimed_at": "2020-01-01T00:00:00+00:00",
        "params": {"workflow_id": "w", "approval_action_id": "first"},
        **({"main_call_started_at": "2020-01-01T00:00:00+00:00"} if may_have_run else {})})
    run = AsyncMock(return_value=ExecutionResult(
        success=True, entity_type="workflow_run", entity_id="r", result_url="/runs/r", title="Weekly report", body="Started."))
    say = voice(monkeypatch, saved, "execute_workflow", run)
    first = await say("yes", heard(saved))  # Nothing was read back: this yes may answer something else.
    run.assert_not_awaited()
    assert (first["dialogue_mode"] == "confirm") is not may_have_run
    await say("yes", heard(saved))
    assert run.await_count == (0 if may_have_run else 1)


async def test_a_yes_never_starts_a_goal_another_running_task_replaced(asked, monkeypatch):
    start = AsyncMock()
    monkeypatch.setattr(ConversationalExecutionService, "_start_goal", start)
    service = ConversationalExecutionService(SimpleNamespace())
    monkeypatch.setattr(service, "_state", asked)
    running = {"type": "create_workflow", "status": "executing", "claimed_at": "2020-01-01T00:00:00+00:00", "params": {}}
    for heard_id in ("", "first"):
        asked.state["pending_task"] = dict(running)
        with bind_expected_approval(heard_id):
            result = await service.execute_task(
                org_id="org", user_id="user", conversation_id="c", task_type="start_goal",
                clarified={"objective_id": GOAL, "revision_id": "old"}, client=MagicMock(), classification={})
        assert result.error_code == APPROVAL_REVISION_STALE and asked.waiting == running
    start.assert_not_awaited()


async def test_what_the_assistant_asks_itself_can_be_answered_by_voice(monkeypatch):
    """Ask, yes, created once: a spoken yes is tied to the question read back, so every question needs an identity."""
    saved = Saved(pending_task=None, clarified_params={})
    create = AsyncMock(return_value=ExecutionResult(
        success=True, entity_type="agent", entity_id="a", result_url="/agents/a", title="Ada", body="Created."))
    say = voice(monkeypatch, saved, "create_agent", create)
    saved.state["clarified_params"] = {"agent_name": "Ada", "agent_purpose": "triage"}
    asked = await say("yes", "")  # Nothing was read back yet: this yes is answered with the question.
    assert "Ada" in asked["message"] and asked["dialogue_mode"] == "confirm"
    create.assert_not_awaited()
    done = await say("yes", pending_approval_from_state(saved.state).approval_action_id)
    assert "couldn't complete" not in done["message"]
    create.assert_awaited_once()



@pytest.mark.parametrize("query,named", [(OTHER_NAME, True), ("some other goal", False)])
async def test_the_live_path_asks_the_same_question_and_pins_the_plan(asked, monkeypatch, query, named):
    proposed = UnifiedTurnShadowResult(
        outcome_kind="connector_tool_proposal", tool_name="assistant_start_goal", tool_invoke_action="assistant.start_goal",
        tool_arguments={"query": query}, requires_write_approval=True, model="test")
    live = "app.services.unified_turn_reasoning_service"
    monkeypatch.setattr(f"{live}.run_unified_turn_shadow", AsyncMock(return_value=proposed))
    monkeypatch.setattr(f"{live}._record_turn", AsyncMock())
    turn = await apply_unified_turn_live(
        org_id="org", user_id="user", conversation_id="c", message=f"Start my goal {query}", task_state={}, conversation_history=[],
        connected_integrations=[], client=MagicMock(), settings=MagicMock(unified_turn_live_enabled=True, openai_api_key="x"))
    assert turn["stop_pipeline"]
    if named:
        params = asked.waiting["params"]
        assert OTHER_NAME in turn["message"] and turn["workflow_status"] == "awaiting_confirm"
        assert asked.waiting["type"] == "start_goal" and (params["objective_id"], params["revision_id"]) == (OTHER, REVISION)
    else:
        assert starts.WHICH_GOAL in turn["message"] and asked.waiting is None


def said_by(monkeypatch, saved):
    """Say something to the real task and detail reading, on one conversation."""
    service = ConversationalExecutionService(SimpleNamespace())
    monkeypatch.setattr(service, "_state", saved)
    monkeypatch.setattr("app.services.pending_reply_classifier.classify_pending_reply", AsyncMock(return_value="confirm"))

    async def say(message):
        return await service.process_turn(org_id="org", user_id="user", conversation_id="c", message=message, understanding={},
                                          classification={}, task_state=saved.state, client=MagicMock())
    return say


@pytest.mark.parametrize("message", [
    "Can you create a workflow that sends a weekly report?", "Create a workflow to send a weekly report, please",
    "Please create a workflow for the weekly report", "Create a new workflow for the weekly reports", 'Create a workflow for "the weekly report"',
])
async def test_running_work_said_in_other_words_is_never_offered_again(monkeypatch, message):
    running = {"type": "create_workflow", "status": "executing", "claimed_at": datetime.now(UTC).isoformat(),
               "params": {"workflow_goal": "send a weekly report"}}
    saved = Saved(pending_task=dict(running), clarified_params={})
    assert await said_by(monkeypatch, saved)(message) is None and saved.waiting == running


@pytest.mark.parametrize("question", [
    "Did you create the assignment?", "Did you already create an assignment to call Bob?", "Have you made the assignment yet?",
    'Did you build an agent called "Bob" for sales?', "Was the agent you created for sales finished?", "Why did you create a workflow for billing?",
    "Who created the workflow for billing?", "Ok, and when did we make the agent for triage?", "Hasn't anyone created that assignment?",
    "How exactly was the workflow for billing created?", "Which workflow did you make, and when?",
    "How long ago did you create the workflow?", "How come you didn't create the workflow?", "Why on earth did you create the workflow?",
    "How many agents did you create for the workflow?", "Where in Gravitre did you create the assignment?",
    "Did you create the assignment, and create the workflow?", "Did you make the agent, build the workflow and test it?",
])
async def test_asking_what_was_done_never_offers_to_do_it(monkeypatch, question):
    saved = Saved(pending_task=None, clarified_params={})
    assert await said_by(monkeypatch, saved)(question) is None and saved.waiting is None


@pytest.mark.parametrize("message,task,holds", [
    ("Did you create the assignment? If not, create an assignment to call Bob", "create_assignment", "call Bob"),
    ("Create an assignment to ask whether Ann did her review", "create_assignment", "Ann did her review"),
    ("Can you create an agent called Bob for sales?", "create_agent", "sales"),
    ("Have the team make an assignment to call Bob", "create_assignment", "call Bob"),
    ("Create a workflow that checks what was sold", "create_workflow", "what was sold"),
    ("When a deal was won, create a workflow that sends a thank-you", "create_workflow", "thank-you"),
    ("When a deal was closed create an assignment to call them", "create_assignment", "call them"),
    ("Did you create the assignment, and if not can you create an assignment to call Bob?", "create_assignment", "call Bob"),
    ("Was wondering if you could create an agent named Bob for sales", "create_agent", "sales"),
    ("Was hoping you'd create a workflow that emails invoices", "create_workflow", "emails invoices"),
    ("How did it go - create an assignment to ask Bob", "create_assignment", "ask Bob"),
    ("Did you create the assignment, and if not create an assignment to call Bob", "create_assignment", "call Bob"),
])
async def test_a_request_beside_or_about_the_past_is_still_a_request(monkeypatch, message, task, holds):
    saved = Saved(pending_task=None, clarified_params={})
    asked = await said_by(monkeypatch, saved)(message)
    assert saved.waiting["type"] == task and holds in asked["message"] and asked["dialogue_mode"] == "confirm"


async def test_what_was_refused_or_finished_never_comes_back(monkeypatch):
    saved = Saved(pending_task=None, clarified_params={})
    say = said_by(monkeypatch, saved)
    assert "**Ada** to help with **triage**" in (await say('Create an agent named "Ada" for triage'))["message"]
    await say("no")
    assert await say("What's the weather like?") is None and saved.waiting is None and saved.state["clarified_params"] == {}
    for status in ("completed", "executed", "failed", "cancelled"):
        old = {"agent_name": "Ada", "agent_purpose": "triage", "plan_id": "old"}
        saved.state = {"pending_task": {"type": "create_agent", "status": status, "params": old}, "clarified_params": dict(old)}
        await say("Create an agent named Bob")  # Not "Bob for triage".
        assert saved.state["clarified_params"] == {"agent_name": "Bob"} and saved.waiting["status"] == "collecting"
        assert await say("What should it do?") is None and saved.state["clarified_params"] == {"agent_name": "Bob"}
        assert "**Bob** to help with **billing questions**" in (await say("billing questions"))["message"]


async def test_a_waiting_question_carries_only_its_own_details():
    saved = Saved(pending_task=None, clarified_params={"goal_name": "Old", "agent_purpose": "old"})
    state = await stage_platform_write(saved, "c", "org", "create_agent", {"agent_name": "Ada"}, client=None)
    assert set(state["clarified_params"]) == {"agent_name", "approval_action_id"} and "only_these_params" not in state


@pytest.mark.parametrize("message,name,purpose", [
    ("Create an agent called Bob's helper for sales", "Bob's helper", "sales"),
    ("Create an agent called 'Bob's helper' to answer tickets", "Bob's helper", "answer tickets"),
    ("Create an agent called “Ada” that sorts email", "Ada", "sorts email"),
    ('Create an agent named Bob for the "Acme" account', "Bob", 'the "Acme" account'),
    ('Create an agent "Ada" for a client called Acme to chase invoices', "Ada", "a client called Acme to chase invoices"),
    ('Create an agent named "Bob" for the team called Support', "Bob", "the team called Support"),
    ("Create an agent called Dr. Watson for triage", "Dr. Watson", "triage"),
    ("Make an agent for Ann's team when it's busy", None, "Ann's team when it's busy"),
])
def test_an_apostrophe_is_not_a_quote_and_a_name_is_not_the_whole_sentence(message, name, purpose):
    read = ConversationalExecutionService(SimpleNamespace()).extract_param_updates(message, "create_agent", {})
    assert (read.get("agent_name"), read.get("agent_purpose")) == (name, purpose)
