"""What was prepared in one environment is approved, changed or started only there. Typed Chat, Voice and the buttons share these guards."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.operators.stream_events import AssistantStreamComplete
from app.services import approval_expectation as environments
from app.services import conversation_state_service, spoken_write_approval
from app.services.chat_orchestration_service import ChatOrchestrationService
from tests.operators.test_agent_intelligence import intelligence  # noqa: F401
from tests.services.pipecat_voice.test_interrupt_intents import _Harness

CONV, ORG, USER = (f"00000000-0000-4000-8000-00000000000{n}" for n in (1, 3, 4))


def _pending(environment: str | None = "staging", status: str = "awaiting_confirm") -> dict:
    return {"id": "p1", "type": "connector_action", "status": status, "approval_action_id": "a1", "params": {"kind": "write"},
            **({"environment_name": environment} if environment else {})}


@pytest.mark.parametrize("prepared, here, elsewhere", [
    ("staging", "production", True), ("staging", "staging", False), ("production", "staging", True),
    # Before anything was marked, everything was Production, which is also called default.
    (None, "staging", True), (None, "production", False), ("default", "production", False), ("production", "default", False),
    ("staging", None, False),  # Work outside a turn, with no environment to compare.
])
def test_only_its_own_environment_may_take_it_up(prepared, here, elsewhere):
    with environments.bind_environment(here):
        waiting = _pending(prepared)
        assert environments.from_other_environment(waiting) is elsewhere
        refusal = spoken_write_approval.confirm_target_refusal(waiting, "p1")
        assert (refusal == environments.OTHER_ENVIRONMENT) is elsewhere
        assert (environments.pending_approval_from_state({"pending_task": waiting}) is None) is elsewhere
        if elsewhere:
            assert spoken_write_approval.CONFIRM_TARGET_REFUSAL_MESSAGES[refusal] == environments.OTHER_ENVIRONMENT_MESSAGE


def test_a_mark_is_set_once_and_never_moved():
    with environments.bind_environment("staging"):
        kept = environments.with_environment({"pending_task": _pending(None), "offered_action": {"x": 1}, "goal": {"y": 2}})
    assert kept["pending_task"]["environment_name"] == kept["offered_action"]["environment_name"] == "staging" and kept["goal"] == {"y": 2}
    with environments.bind_environment("production"):
        assert environments.with_environment(kept)["pending_task"]["environment_name"] == "staging"
    assert "environment_name" not in environments.with_environment({"pending_task": _pending(None)})["pending_task"]


@pytest.mark.asyncio
async def test_a_turn_keeps_its_environment_in_every_step_and_leaves_none_behind():
    seen, closed = [], []

    @environments.in_its_environment
    async def turn(*, environment_name: str = "production"):
        try:
            for _ in range(3):
                seen.append((environment_name, environments.bound_environment()))
                yield environment_name
        finally:
            closed.append(environments.bound_environment())

    staging, production = turn(environment_name="staging"), turn()
    for _ in range(2):  # Voice asks for each step in a new task; two people's turns take turns.
        await asyncio.create_task(anext(staging))
        await asyncio.create_task(anext(production))
    await staging.aclose()
    await production.aclose()
    assert seen == [("staging", "staging"), ("production", "production")] * 2 and closed == ["staging", "production"]
    assert environments.bound_environment() is None


def _state(monkeypatch, **kept) -> SimpleNamespace:
    service = SimpleNamespace(get_task_state=AsyncMock(return_value=kept), update_task_state=AsyncMock())
    monkeypatch.setattr(conversation_state_service, "get_conversation_state_service", lambda *_a: service)
    return service


@pytest.mark.asyncio
@pytest.mark.parametrize("said", ["Yes", "cancel that", "change the subject to hello"])
async def test_a_turn_elsewhere_leaves_what_is_waiting_alone_and_says_where_it_is(monkeypatch, intelligence, said):  # noqa: F811
    from app.services import model_router

    monkeypatch.setattr(model_router, "get_model_router", lambda *_a, **_k: pytest.fail("asked a model"))
    state = _state(monkeypatch, pending_task=_pending())
    events = [e async for e in intelligence.execute_task_streaming(
        org_id=ORG, user_id=USER, query=said, conversation_id=CONV, client=MagicMock(), environment_name="production")]
    assert isinstance(events[-1], AssistantStreamComplete) and environments.OTHER_ENVIRONMENT_MESSAGE in events[-1].full_content
    assert not any("pending_task" in call.args[2] for call in state.update_task_state.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["_start_execution", "_execute_current_step"])
async def test_a_plan_made_elsewhere_starts_nothing(step):
    service = ChatOrchestrationService.__new__(ChatOrchestrationService)
    kept = {"pending_task": {**_pending(), "type": "connector_orchestration"}}
    with environments.bind_environment("production"):  # Anything it went on to do would need what this one doesn't have.
        out = await getattr(service, step)(org_id=ORG, user_id=USER, conversation_id=CONV, task_state=kept, classification={}, client=None)
    assert out["message"] == environments.OTHER_ENVIRONMENT_MESSAGE and out["task_state"] is kept


@pytest.mark.asyncio
async def test_a_late_save_after_early_speech_is_marked_with_the_turns_environment(monkeypatch):
    """Voice starts on a sentence before it is final and saves once it is, outside the turn."""
    from app.services import speculative_execution

    saved, late = [], []
    service = conversation_state_service.ConversationStateService.__new__(conversation_state_service.ConversationStateService)
    scope = SimpleNamespace(task_state_overlay={}, defer=lambda _n, replay: late.append(replay),
                            defer_queued=lambda _n, replay: late.append(replay) or True)
    monkeypatch.setattr(speculative_execution, "current_scope", lambda: scope)
    monkeypatch.setattr(service, "_client", lambda *_a: MagicMock(), raising=False)
    monkeypatch.setattr(service, "_read_task_state_sync", lambda *_a, **_k: {}, raising=False)
    with environments.bind_environment("staging"):
        service._persist_state_sync(CONV, ORG, {"pending_task": _pending(None)}, client=MagicMock())

    async def persist(*_a, **_k):
        saved.append(environments.bound_environment())

    monkeypatch.setattr(service, "_persist_state", persist, raising=False)
    assert len(late) == 1 and environments.bound_environment() is None
    await late[0]()
    assert saved == ["staging"]


@pytest.mark.asyncio
@pytest.mark.parametrize("here", ["staging", "production"])
async def test_an_admin_is_asked_for_a_write_in_the_environment_it_was_asked_for_in(monkeypatch, here):
    from app.services import approval_record_service
    from app.services.chat_connector_execution_service import ChatConnectorExecutionService
    from app.services.chat_connector_models import ConnectorActionPlan

    asked = []
    monkeypatch.setattr(approval_record_service, "create_contract_approval", lambda _c, **k: asked.append(k) or {})
    plan = ConnectorActionPlan(tool_name="slack", invoke_action="slack.post_message", integration="slack", kind="write", label="Post", args={}, requires_approval=True)
    service = ChatConnectorExecutionService.__new__(ChatConnectorExecutionService)
    with environments.bind_environment(here):
        service._queue_chat_write_for_admins(MagicMock(), org_id=ORG, user_id=USER, conversation_id=CONV, plan=plan, pending_params={})
    assert [a["context"]["environment_name"] for a in asked] == [here]


@pytest.mark.asyncio
async def test_a_confirmed_write_resumes_with_the_turns_environment(monkeypatch):
    from app.services import pending_write_resume, unified_turn_pending_live

    resumed = AsyncMock(return_value=None)
    monkeypatch.setattr(pending_write_resume, "resume_frozen_write_on_confirm", resumed)
    waiting = {**_pending(), "params": {"kind": "write", "invoke_action": "slack.post_message"}}
    with environments.bind_environment("staging"):
        await unified_turn_pending_live._execute_governed_pending_confirm(
            message="Yes", task_state={"pending_task": waiting}, org_id=ORG, user_id=USER, conversation_id=CONV, client=None, settings=SimpleNamespace())
    assert resumed.await_args.kwargs["environment_name"] == "staging"


def test_every_voice_turn_asks_in_the_connections_environment():
    h = _Harness(False, conversation_id=CONV)
    h.service._environment_name = "staging"
    h.run(lambda: h.turn("how are we doing?"))
    assert h.calls and {call["environment_name"] for call in h.calls} == {"staging"}


def _chat(**notes):
    """A saved chat, with the app's own state service over it."""
    from tests.services.fake_supabase_db import FakeSupabaseDB

    db = FakeSupabaseDB()
    db.tables["conversations"] = [{"id": CONV, "org_id": ORG, "task_state": notes}]
    return db, conversation_state_service.ConversationStateService(SimpleNamespace())


FOUND_THERE = {
    "environment_name": "staging", "preferred_tone": "brief", "conversation_memory": {"preferences": {"units": "metric"}},
    "clarified_params": {"workflow_goal": "refund late orders", "workflow_id": "w1"}, "current_plan": {"steps": [1]},
    "execution_observations": [{"summary": "I looked at 1 deal in HubSpot"}], "work_artifacts": [{"id": "r1"}], "durable_deliverable": {"id": "d1"},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [None, {"status": "blocked"}, {"status": "running", "step_failed": True}, {"status": "executed"}])
async def test_figures_and_details_from_elsewhere_are_not_used_here(over):
    from app.services.conversational_execution_service import ConversationalExecutionService

    db, service = _chat(**FOUND_THERE, pending_task={**_pending(), **over} if over else None)
    read = lambda: service.get_task_state(CONV, ORG, client=db)  # noqa: E731
    with environments.bind_environment("staging"):
        there = await read()
    with environments.bind_environment("production"):
        here = await read()
    assert there["execution_observations"] and there["clarified_params"]
    for key in ("clarified_params", "current_plan", "execution_observations", "work_artifacts", "durable_deliverable", "pending_task"):
        assert not here[key], key
    # What is about the person stays.
    assert here["preferred_tone"] == "brief"
    # The next question isn't taken for the workflow made there.
    decide = ConversationalExecutionService.__new__(ConversationalExecutionService).resolve_task_type
    asked = "What changed today?"
    assert decide(asked, {}, {**there, "pending_task": None}) == "create_workflow" != decide(asked, {}, here)
    with environments.bind_environment("production"):
        await service.update_task_state(CONV, ORG, {"clarified_params": {"goal": "check ads"}}, client=db)
    kept = db.tables["conversations"][0]["task_state"]
    assert kept["environment_name"] == "production" and kept["clarified_params"] == {"goal": "check ads"} and not kept["execution_observations"]
    assert kept["conversation_memory"]["preferences"]


@pytest.mark.asyncio
async def test_what_still_waits_elsewhere_keeps_everything_it_needs():
    db, service = _chat(**FOUND_THERE, pending_task=_pending())
    with environments.bind_environment("production"):
        assert (await service.get_task_state(CONV, ORG, client=db))["pending_task"] == _pending()
        await service.update_task_state(CONV, ORG, {"preferred_tone": "warm"}, client=db)
    kept = db.tables["conversations"][0]["task_state"]
    assert {key: kept[key] for key in FOUND_THERE} == {**FOUND_THERE, "preferred_tone": "warm"} and kept["pending_task"] == _pending()


@pytest.mark.asyncio
async def test_notes_from_before_the_mark_are_productions():
    old = {key: value for key, value in FOUND_THERE.items() if key != "environment_name"}
    db, service = _chat(**old)
    with environments.bind_environment("production"):
        assert (await service.get_task_state(CONV, ORG, client=db))["execution_observations"]
    with environments.bind_environment("staging"):
        assert not (await service.get_task_state(CONV, ORG, client=db))["execution_observations"]


@pytest.mark.asyncio
@pytest.mark.parametrize("here", ["staging", "production"])
async def test_a_write_approved_in_the_queue_runs_and_is_recorded_where_it_was_asked(monkeypatch, here):
    """The queue isn't a turn, so nothing else says where the file is checked or whose the outcome is."""
    from app.services import object_resolution, tool_service
    from app.services.chat_connector_execution_service import ChatConnectorExecutionService
    from app.services.chat_connector_models import ConnectorActionPlan

    db, notes = _chat()
    looked = []
    monkeypatch.setattr(tool_service, "invoke_tool", lambda ctx, *_a: looked.append(ctx.environment_name))
    service = ChatConnectorExecutionService.__new__(ChatConnectorExecutionService)

    async def execute(**kwargs):
        ctx = SimpleNamespace(org_id=ORG, actor_id=USER, client=db, settings=SimpleNamespace(), conversation_id=CONV)
        object_resolution.revalidate_bound_targets(ctx, dict(kwargs["plan"].args))
        await notes.update_task_state(CONV, ORG, {"pending_task": _pending(None, "verifying")}, client=db)

    monkeypatch.setattr(service, "_execute_plan", execute)
    plan = ConnectorActionPlan(tool_name="gmail", invoke_action="gmail.send", integration="gmail", kind="write", label="Send",
                               args={"file_id": "f1", "file_source": "google_drive"}, requires_approval=True)
    await service.execute_plan(org_id=ORG, user_id=USER, conversation_id=CONV, plan=plan, environment_name=here, approved_params={})
    assert looked and set(looked) == {here}
    assert db.tables["conversations"][0]["task_state"]["pending_task"]["environment_name"] == here
    assert environments.bound_environment() is None


@pytest.mark.asyncio
async def test_an_agents_job_works_in_its_environment(monkeypatch, intelligence):  # noqa: F811
    from app.operators import agent_intelligence

    class Far(Exception):
        """Far enough to see where it works."""

    seen = []

    def look(*_a):
        seen.append(environments.bound_environment())
        raise Far

    monkeypatch.setattr(agent_intelligence, "_permission_scoped_agent_id", look)
    with pytest.raises(Far):
        await intelligence.execute_task(org_id=ORG, agent={"id": "a"}, task="x", client=MagicMock(), environment_name="staging")
    assert seen == ["staging"] and environments.bound_environment() is None


APPROVED = {
    "execute_workflow": {"workflow_id": "w1", "workflow_name": "Weekly report"},
    "run_agent_task": {"agent_id": "a1", "agent_name": "Finance", "task": "Close the late orders"},
    "create_assignment": {"assignment_task": "Close the late orders"},
    "start_goal": {"objective_id": "g1", "revision_id": "r1", "goal_name": "Fewer late orders"},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("here", ["staging", "production"])
@pytest.mark.parametrize("work", APPROVED)
async def test_approved_work_that_does_not_name_an_environment_runs_where_the_yes_was(monkeypatch, intelligence, work, here):  # noqa: F811
    from app.operators import agent_intelligence, agent_jobs
    from app.services import assistant_goal_start, assistant_tools, conversation_write_guard, handoff_service
    from app.services.conversational_execution_service import ConversationalExecutionService
    from app.workflows import audit

    ran_in = []

    class Far(Exception):
        """It has started: how it goes on is tested elsewhere."""

    def started(*_a, **kwargs):
        ran_in.append(environments.normalize_environment_name(kwargs.get("environment_name") or kwargs.get("environment")))
        raise Far

    def agent_started(*_a):
        ran_in.append(environments.bound_environment())
        raise Far

    monkeypatch.setattr(assistant_tools, "tool_execute_workflow", started)
    monkeypatch.setattr(agent_jobs, "create_job", started)
    monkeypatch.setattr(assistant_goal_start, "start_goal", started)
    # The agent's task goes through the real hand-off, to the agent itself.
    monkeypatch.setattr(assistant_tools, "get_supabase_client", lambda *_a: MagicMock())
    monkeypatch.setattr(handoff_service, "get_supabase_client", lambda *_a: MagicMock())
    monkeypatch.setattr(assistant_tools, "_resolve_agent_for_task", lambda *_a, **_k: {"id": "a1", "name": "Finance"})
    monkeypatch.setattr(agent_intelligence, "get_agent_intelligence", lambda *_a: intelligence)
    monkeypatch.setattr(agent_intelligence, "_permission_scoped_agent_id", agent_started)
    monkeypatch.setattr(audit, "write_audit_event", lambda *_a, **_k: None)
    monkeypatch.setattr(conversation_write_guard, "assert_org_write_allowed", lambda *_a, **_k: None)
    service = ConversationalExecutionService.__new__(ConversationalExecutionService)
    service.settings = SimpleNamespace()
    with environments.bind_environment(here):
        try:
            await getattr(service, f"_{work}")(ORG, USER, dict(APPROVED[work]), MagicMock())
        except Far:
            pass
    assert ran_in == [here]


def test_a_workflows_agent_step_works_in_the_runs_environment(monkeypatch, intelligence):  # noqa: F811
    from app.operators import agent_intelligence
    from app.services import handoff_service
    from app.workflows.handlers import AgentStepHandler, StepContext

    class Far(Exception):
        """Far enough to see where it works."""

    seen = []

    def look(*_a):
        seen.append(environments.bound_environment())
        raise Far

    monkeypatch.setattr(handoff_service, "get_agent", lambda *_a: {"id": "a1", "name": "Finance", "status": "active"})
    monkeypatch.setattr(handoff_service, "get_supabase_client", lambda *_a: MagicMock())
    monkeypatch.setattr(agent_intelligence, "get_agent_intelligence", lambda *_a: intelligence)
    monkeypatch.setattr(agent_intelligence, "_permission_scoped_agent_id", look)
    context = StepContext(settings=SimpleNamespace(), client=MagicMock(), org_id=ORG, user_id=USER, run_id="r1", step_id="s1", step_type="agent", step_index=0, is_dry_run=False, environment_name="staging",
                          parameters={}, step_outputs={}, config={"agent_id": "a1", "task": "x"})
    with pytest.raises(Far):
        AgentStepHandler().execute(context)
    assert seen == ["staging"] and environments.bound_environment() is None


def test_an_answer_kept_in_one_environment_is_not_given_in_another():
    from app.services import intent_gateway

    question = "hey"
    intent_gateway.response_cache_clear()
    intent_gateway.response_cache_put(ORG, CONV, question, "Hello from Staging", user_id=USER, environment_name="staging")
    with environments.bind_environment("production"):
        assert intent_gateway.response_cache_get(ORG, CONV, question, user_id=USER) is None
    with environments.bind_environment("staging"):
        assert intent_gateway.response_cache_get(ORG, CONV, question, user_id=USER) == ("Hello from Staging", [])
    intent_gateway.response_cache_clear()


@pytest.mark.parametrize("made_in, here, sent", [
    ("staging", "production", False), ("production", "staging", False), ("staging", "staging", True), ("default", "production", True), (None, "production", True),
])
def test_an_assignment_is_sent_only_from_the_environment_it_was_made_in(monkeypatch, made_in, here, sent):
    from app.operators import agent_jobs
    from app.services import tool_service
    from app.services.tool_types import NormalizedResult
    from tests.operators.test_agent_jobs import _single_job_client, _slack_job_row

    client, store = _single_job_client({**_slack_job_row(), **({"environment": made_in} if made_in else {})})
    monkeypatch.setattr(agent_jobs, "get_job", lambda *_a: store["agent_jobs"][0])
    sent_in = []

    def invoke(ctx, action, _params):
        sent_in.append(ctx.environment_name)
        return NormalizedResult(success=True, action=action)

    monkeypatch.setattr(tool_service, "invoke_tool", invoke)

    def push():
        return agent_jobs.push_job_deliverable(client, "org-1", "job-slack", user_id="u", settings=SimpleNamespace(), environment_name=here)

    if sent:
        push()
        assert sent_in == [here]
    else:
        with pytest.raises(agent_jobs.DeliveryBlocked, match="your other environment. Switch to that environment to send it"):
            push()
        assert not sent_in and "push_status" not in store["agent_jobs"][0]["result"]


@pytest.mark.parametrize("here, listed", [("staging", {"in staging"}), ("production", {"in production", "in default"})])
def test_runs_are_answered_from_the_environment_asked_in(monkeypatch, here, listed):
    from app.services import assistant_tools
    from tests.services.test_connector_stop_reason import _Table

    runs = [{"id": f"in {name}", "org_id": ORG, "status": "completed", "environment": name} for name in ("staging", "production", "default")]
    db = SimpleNamespace(table=lambda name: _Table(runs if name == "workflow_runs" else []))
    monkeypatch.setattr(assistant_tools, "get_supabase_client", lambda *_a: db)
    with environments.bind_environment(here):
        assert {run["id"] for run in assistant_tools.tool_workflow_runs(ORG, SimpleNamespace())["runs"]} == listed


def _reads(monkeypatch, module: str) -> list[str]:
    """Where a read path's tool context says it reads."""
    import importlib

    from app.services.tool_types import ToolContext

    seen: list[str] = []

    def record(*args, **kwargs):
        ctx = ToolContext(*args, **kwargs)
        seen.append(ctx.environment_name)
        return ctx

    monkeypatch.setattr(importlib.import_module(f"app.services.{module}"), "ToolContext", record)
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("module, test_file, test_name", [
    ("diagnostic_parallel_execution", "test_diagnostic_parallel_execution", "test_why_pipeline_parallel_read_binds_fact_labels_and_missing_source"),
    ("operational_read_execution", "test_operational_read_execution", "test_pipeline_health_uses_deals_list_not_search"),
    ("computer_browser_interact_turn", "test_computer_browser_interact_turn", "test_interact_compile_stages_hmac_pending_without_submit"),
    ("computer_browser_interact_turn", "test_computer_browser_interact_turn", "test_interact_confirm_invokes_playwright_with_hmac"),
])
async def test_connected_tools_are_read_in_the_turns_environment(monkeypatch, module, test_file, test_name):
    """Each path's own test, as a Staging turn."""
    import importlib

    seen = _reads(monkeypatch, module)
    with environments.bind_environment("staging"):
        await getattr(importlib.import_module(f"tests.services.{test_file}"), test_name)()
    assert seen and set(seen) == {"staging"}


def test_connected_accounts_and_tools_are_this_environments(monkeypatch):
    from app.connectors import repository
    from app.services import connector_snapshot_cache, object_resolution
    from app.services.tool_registry import ToolRegistry

    asked = []
    monkeypatch.setattr(repository, "list_connectors", lambda _c, _o, environment, *_a, **_k: asked.append(environment) or [])
    monkeypatch.setattr(connector_snapshot_cache, "list_connected_integrations_cached",
                        lambda _c, _o, *, environment_name, **_k: asked.append(environment_name) or [])
    for here in ("staging", None):  # Nothing bound is work outside a turn, which was always Production.
        with environments.bind_environment(here):
            object_resolution.connected_accounts(MagicMock(), ORG, "gmail")
            ToolRegistry.list_connected_integrations(MagicMock(), ORG)
            ToolRegistry.list_connected_integrations(MagicMock(), ORG, "production")
    assert asked == ["staging", "staging", "production"] + ["production"] * 3


def test_no_turn_path_names_production_itself():
    """A read made for a turn asks where the turn is."""
    from pathlib import Path

    services = Path(environments.__file__).parent
    for name in ("analytics_traffic_overview_service", "computer_browser_interact_turn", "diagnostic_parallel_execution", "listing_f2_read_turn",
                 "object_resolution", "operational_read_execution", "recipient_resolution", "website_source_status"):
        assert 'environment_name="production"' not in (services / f"{name}.py").read_text(), name


@pytest.mark.asyncio
@pytest.mark.parametrize("steps", [1, 2])  # Two reads run side by side and save their own way.
@pytest.mark.parametrize("success", [True, False])
async def test_a_failed_step_is_saved_as_over(monkeypatch, steps, success):
    from app.services import chat_orchestration_service as chat
    from app.services.conversational_execution_service import ExecutionResult

    read = {"segment": "Look", "label": "Look", "kind": "read", "supported": True, "requires_approval": False, "plan": {
        "tool_name": "slack_search", "invoke_action": "slack.search", "integration": "slack", "kind": "read", "label": "Look", "args": {}}}
    params = {"steps": [{**read, "step_id": f"s{n}"} for n in range(steps)], "current_step_index": 0, "step_results": [], "total_steps": steps}
    kept = {"clarified_params": params, "pending_task": {"type": "connector_orchestration", "status": "running", "params": params}}

    async def save(_c, _o, patch, **_k):
        kept.update(patch)

    async def save_from(_c, _o, build, **_k):
        kept.update(build(dict(kept)) or {})

    async def put_away(*_a, **_k):
        return {"message": "done"}

    service = ChatOrchestrationService()
    service._state = SimpleNamespace(update_task_state=save, update_task_state_from=save_from, get_task_state=AsyncMock(side_effect=lambda *_a, **_k: dict(kept)))
    service._connector = SimpleNamespace(execute_plan=AsyncMock(return_value=ExecutionResult(
        success=success, entity_type="slack", entity_id=None, result_url="", title="Look", body="No luck")))
    monkeypatch.setattr(service, "_finalize_orchestration", put_away)
    monkeypatch.setattr(chat, "finalize_orchestration_failure", lambda *_a, **_k: None)
    monkeypatch.setattr(chat, "sync_orchestration_step", lambda *_a, **_k: None)
    go = service._execute_current_step if steps == 1 else service._advance_orchestration
    out = await go(org_id=ORG, user_id=USER, conversation_id=CONV, task_state=dict(kept), classification={}, client=MagicMock())
    assert ("failed" in out["message"]) is not success
    assert spoken_write_approval.is_unfinished(kept["pending_task"]) is success
