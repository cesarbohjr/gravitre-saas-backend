"""What the live path chose to read is read, once, without asking the model again (measured 2026-12-29: it never was)."""
from __future__ import annotations

import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.config import Settings
from app.operators import agent_intelligence, react_engine
from app.operators.react_engine import ReActEngine, ReActStatus
from app.services import live_classical_handoff as choice
from app.services import unified_turn_reasoning_service
from app.services.narrowed_tools import NarrowedTools, assert_tools_narrowed
from app.services.progressive_tool_schemas import STATUS_READS, apply_progressive_disclosure, payload_bytes
from app.services.tool_types import ToolContext

SETTINGS = Settings(app_env="dev", supabase_url="https://test.supabase.co", supabase_anon_key="a", supabase_service_role_key="s",
                    supabase_jwt_secret="j", openai_api_key="sk-test")


def tool(name: str, **parameters) -> dict:
    return {"type": "function", "function": {"name": name, "description": name, "parameters": {"type": "object", "properties": parameters}}}


def picked(name: str, state: dict, arguments: dict | None = None) -> dict:
    choice.stash_live_classical_handoff(state, SimpleNamespace(tool_name=name, tool_invoke_action="", tool_arguments=arguments or {"limit": 2}), reason="read_tool_classical")
    return state


# ---------------------------------------------------------------- the choice survives reading the conversation again
def test_reading_the_state_again_keeps_this_turns_choice_and_nothing_else_of_it():
    state = picked("assistant_objective_progress", {"pending_task": {"status": "old"}})
    fresh = choice.carry_choice(state, {"pending_task": {"status": "confirmed elsewhere"}})
    assert fresh["pending_task"] == {"status": "confirmed elsewhere"}
    choice.arm_from_task_state(fresh)
    assert choice.consume_handoff()["tool_arguments"] == {"limit": 2}
    assert choice.consume_handoff() is None and fresh == {"pending_task": {"status": "confirmed elsewhere"}}


def test_an_evidence_plans_reads_survive_too():
    state: dict = {}
    choice.stash_handoff_queue(state, [{"tool_name": "a"}, {"tool_name": "b"}])
    choice.arm_from_task_state(choice.carry_choice(state, {}))
    assert [choice.consume_handoff()["tool_name"], choice.consume_handoff()["tool_name"]] == ["a", "b"]


@pytest.mark.parametrize("this_turn", [None, {}, {"pending_task": None}])
def test_a_choice_saved_by_an_earlier_turn_is_never_used(this_turn):
    saved = picked("slack_messages_list", {"turns": 3})
    assert choice.carry_choice(this_turn, saved) == {"turns": 3}


def test_the_turn_reads_its_state_again_through_that():
    """The re-read before the connector step is what lost it, and the prefetched context must not be redone for it."""
    source = inspect.getsource(agent_intelligence)
    after = source[source.index("# Refresh before preflight so confirm/decline"):]
    assert "task_state = carry_choice(" in after[:500]
    assert "*TURN_CHOICE_KEYS)" in source[source.index("def _context_inputs_fingerprint"):][:2500]


def get_tool_registry_copy(tools) -> MagicMock:
    """The real registry's definitions, with nothing that reaches a database or an app."""
    from app.services.tool_registry import get_tool_registry

    registry = MagicMock(wraps=get_tool_registry())
    registry._specs = get_tool_registry()._specs
    registry.get_available_tools = AsyncMock(return_value=[tool(t) for t in tools])
    registry.list_connected_integrations = MagicMock(return_value=["platform", "slack"])
    return registry


# ---------------------------------------------------------------- it runs, and the model then answers
async def answer(name: str, *, plan: bool = False, tools=("web_search", "assistant_connector_status"), arguments: dict | None = None, real_gate: bool = False) -> tuple:
    engine = ReActEngine(settings=SETTINGS, registry=MagicMock())
    engine.registry.get_available_tools = AsyncMock(return_value=[tool(t) for t in tools])
    engine.registry.list_connected_integrations = MagicMock(return_value=["platform"])
    if real_gate:
        engine.registry = get_tool_registry_copy(tools)
    engine.registry.execute_tool = AsyncMock(return_value={"success": True, "tool": name, "results": [1]})
    asked = []

    async def model(*args, **kwargs):
        attached = next(v for v in [*args, *kwargs.values()] if isinstance(v, list) and v and "function" in v[0])
        assert_tools_narrowed(attached, where="test")  # The product's own guard, which refused every call after a hand-over.
        asked.append({t["function"]["name"] for t in attached})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="It is connected.", tool_calls=[]))])

    state: dict = {}
    if plan:
        choice.stash_handoff_queue(state, [{"tool_name": name, "fallthrough_reason": "evidence_plan_required_read"}])
    else:
        picked(name, state, arguments)
    choice.arm_from_task_state(state)
    with patch.object(engine, "_chat_with_tools", model), patch.object(react_engine, "moderate_input", AsyncMock()):
        result = await engine.run(ctx=ToolContext(settings=SETTINGS, client=MagicMock(), org_id="org-1", actor_id="user-1"), task="Is Slack connected?",
                                  system_prompt="s", permitted_tools=list(tools), connected_integrations=["platform"], max_iterations=3)
    choice.arm_handoff(None)
    result.executed = engine.registry.execute_tool.await_count
    return result, asked


@pytest.mark.asyncio
async def test_the_picked_tool_runs_and_the_model_is_asked_only_for_the_answer():
    result, asked = await answer("web_search")
    assert result.status == ReActStatus.COMPLETED and result.answer == "It is connected."
    assert [c["tool"] for c in result.tool_calls] == ["web_search"] and result.tool_calls[0]["args"] == {"limit": 2}
    assert len(asked) == 1


@pytest.mark.asyncio
async def test_a_plain_question_may_pick_gravitres_own_status_tool():
    result, asked = await answer("assistant_connector_status")
    assert result.tool_calls[0]["result"].get("error_code") != "tool_not_available"
    assert "assistant_connector_status" in asked[0]


@pytest.mark.asyncio
async def test_an_evidence_plan_still_keeps_status_tools_away_from_the_model():
    _, asked = await answer("web_search", plan=True)
    assert asked and "assistant_connector_status" not in asked[0] and "web_search" in asked[0]


@pytest.mark.asyncio
async def test_a_tool_this_agent_may_not_use_is_not_run_because_it_was_picked():
    result, asked = await answer("hubspot_contacts_search")
    assert result.status == ReActStatus.COMPLETED and result.answer == "It is connected."
    assert result.tool_calls == [] and len(asked) == 1 and "hubspot_contacts_search" not in asked[0]


@pytest.mark.asyncio
async def test_an_evidence_plan_says_so_when_a_source_it_needs_is_not_allowed():
    result, asked = await answer("hubspot_contacts_search", plan=True)
    assert result.tool_calls[0]["result"]["error_code"] == "tool_not_available" and not asked
    assert "isn't connected or isn't allowed" in result.answer


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{}, {"approval_id": "made-up"}])
async def test_a_picked_change_still_waits_for_approval(monkeypatch, extra):
    """The live path can pick a change too. Being picked is no permission."""
    monkeypatch.setattr("app.services.react_write_gate.resolve_user_write_approval_required", lambda *a, **k: (True, "slack.messages.send", "slack", "Send a message"))
    result, asked = await answer("slack_messages_send", tools=("slack_messages_send", "web_search"), arguments={"channel": "C1", "text": "hello", **extra}, real_gate=True)
    seen = result.tool_calls[0]["result"]
    assert seen["error_code"] == "write_approval_required" and seen["pending_approval"] is True
    assert result.status == ReActStatus.NEEDS_HUMAN_INPUT and not result.executed and not asked


# ---------------------------------------------------------------- which definitions are sent whole
def test_only_reads_of_gravitres_own_records_are_sent_whole_and_they_are_small():
    """Measured on the real registry: 76% of its definitions are under 800 bytes, so size alone would send most of them."""
    from app.services.react_write_gate import tool_requires_user_write_approval
    from app.services.tool_registry import get_tool_registry

    registry = get_tool_registry()
    real = [registry._specs[name].to_openai_tool() for name in sorted(registry._specs)]
    assert len(real) > 500 and STATUS_READS <= {t["function"]["name"] for t in real}
    assert not [name for name in STATUS_READS if tool_requires_user_write_approval(name, registry)[0]]
    held, *_ = apply_progressive_disclosure(real)
    sent, _, loaded = apply_progressive_disclosure(real, loaded_names=set(STATUS_READS))
    assert loaded == STATUS_READS and isinstance(sent, NarrowedTools)
    assert 0 < payload_bytes(list(sent)) - payload_bytes(list(held)) < 2000


def test_the_live_turn_sends_only_those_whole():
    source = inspect.getsource(unified_turn_reasoning_service.run_unified_turn_shadow)
    assert "if preload_n > 0:" in source and "preload_names |= STATUS_READS & {" in source


# ---------------------------------------------------------------- a Goal read that left out which Goal
@pytest.mark.asyncio
@pytest.mark.parametrize("found, given, sent", [
    ("goal-1", {}, {"objectiveId": "goal-1"}), (None, {}, {}), (RuntimeError("down"), {}, {}), ("goal-1", {"objectiveId": "goal-2"}, {"objectiveId": "goal-2"})])
async def test_the_goal_the_person_named_is_read_at_once(monkeypatch, found, given, sent):
    """Without this the model was asked a second time only to copy the ID out of the list."""
    from app.services import goal_status_reply_service

    looked = MagicMock(side_effect=found) if isinstance(found, Exception) else MagicMock(return_value=found)
    monkeypatch.setattr(goal_status_reply_service, "goal_named_in", looked)
    ctx = ToolContext(settings=SETTINGS, client=MagicMock(), org_id="org-1", actor_id="user-1", conversation_id="c", turn_id="t")
    handed = {"tool_name": "assistant_objective_progress", "tool_arguments": given}
    got = await ReActEngine(settings=SETTINGS, registry=MagicMock())._with_the_goal_named(ctx, handed, "How is my goal X doing?")
    assert got == {**handed, "tool_arguments": sent}
    assert [(c.kwargs["org_id"], c.kwargs["user_id"], c.kwargs["turn_id"]) for c in looked.call_args_list] == ([] if given else [("org-1", "user-1", "t")])


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed", [True, False])
async def test_the_loop_reads_that_goal_and_asks_the_model_once(monkeypatch, allowed):
    looked = MagicMock(return_value="goal-1")
    monkeypatch.setattr("app.services.goal_status_reply_service.goal_named_in", looked)
    streaming = ReActEngine.run_streaming

    async def as_chat_runs_it(self, *, agent=None, plan_runtime=None, conversation_history=None, **given):
        async for event in streaming(self, tool_query="How is my goal X doing?", **given):
            if event.kind == "done":
                return event.react_result

    monkeypatch.setattr(ReActEngine, "run", as_chat_runs_it)
    tools = ("web_search", "assistant_objective_progress") if allowed else ("web_search",)
    result, asked = await answer("assistant_objective_progress", tools=tools, arguments={"detail": "x"})
    assert [c["args"] for c in result.tool_calls] == ([{"detail": "x", "objectiveId": "goal-1"}] if allowed else [])
    assert len(asked) == 1 and looked.call_count == int(allowed)
