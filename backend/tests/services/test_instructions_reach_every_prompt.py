"""A workspace's custom instructions and guardrails are in what the model is sent, whichever path answers."""
from __future__ import annotations

import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.operators.agent_intelligence import AgentIntelligence
from app.services import training_service
from app.services.org_context_service import OrgContextService
from app.services.narrowed_tools import mark_narrowed
from app.services.unified_turn_reasoning_service import run_unified_turn_shadow

TEXTS = ["[Guardrail] Refunds: Never promise a refund.", "Tone: Use first names."]
HEADING = "## Custom Training Instructions"


@pytest.fixture
def asked():
    with patch.object(training_service, "load_active_instruction_texts", return_value=TEXTS) as load, \
         patch("app.workflows.repository.get_supabase_client", return_value=MagicMock()):
        yield load


def _prompt(context: dict, agent: dict | None = None) -> str:
    return AgentIntelligence(MagicMock())._build_system_prompt("agent", agent or {"id": "a1", "name": "Ana", "department": "sales"}, [], context)


def test_the_workspace_is_found_in_the_context_the_product_builds(asked):
    context = OrgContextService().get_snapshot(MagicMock(), "org-1")  # Its key for the workspace was never the one read here.
    prompt = _prompt(context)
    assert all(f"- {text}" in prompt for text in TEXTS)
    assert asked.call_args.args[1:] == ("org-1",) and asked.call_args.kwargs["agent_id"] == "a1" and asked.call_args.kwargs["department"] == "sales"


def test_a_workspace_that_told_nothing_gets_no_heading(asked):
    asked.return_value = []
    assert HEADING not in _prompt({"orgId": "org-1"})


def test_instructions_that_cannot_be_read_are_logged(asked):
    asked.side_effect = RuntimeError("down")
    with patch.object(training_service.logger, "warning") as told:
        assert HEADING not in _prompt({"orgId": "org-1"})
    assert told.call_args.args[0].startswith("custom_instructions_not_read")


@pytest.mark.asyncio
@pytest.mark.parametrize("spoken", [False, True])
async def test_live_chat_and_voice_send_them_too(asked, spoken):
    sent: list = []
    order: list[str] = []
    begun = threading.Event()

    def read(*_args, **_kwargs):
        begun.set()
        return TEXTS

    def choose(*_args, **_kwargs):
        order.append("read under way" if begun.wait(2) else "not begun")
        return mark_narrowed([], stats={}, source="narrow_tools_for_turn"), {}

    asked.side_effect = read

    async def stream(**kwargs):
        sent.append(kwargs["messages"])

        async def chunks():
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="ok", tool_calls=None))])
        return chunks()

    router = MagicMock()
    router._openai.chat.completions.create = AsyncMock(side_effect=stream)
    where = "app.services.unified_turn_reasoning_service."
    with patch(where + "get_tool_registry") as registry, patch(where + "get_model_router", return_value=router), \
         patch(where + "narrow_tools_for_turn", side_effect=choose):
        registry.return_value.get_tools_for_agent.return_value = []
        await run_unified_turn_shadow(
            org_id="org-1", user_id="u", conversation_id="c", message="What's our refund policy?", task_state={}, conversation_history=[],
            connected_integrations=[], agent={"id": "a1", "department": "sales"}, spoken_mode=spoken,
            settings=MagicMock(unified_turn_shadow_enabled=True, unified_turn_embedding_tool_retrieval=False, unified_turn_task_max_tools=16,
                               unified_turn_task_model_tier="", openai_api_key="sk-test", unified_turn_shadow_max_tools=24))
    assert set(order) <= {"read under way"} and (spoken or order)  # The reply doesn't wait for one after the other.
    system = sent[0][0]["content"]
    assert sent[0][0]["role"] == "system" and all(f"- {text}" in system for text in TEXTS)
    assert asked.call_args.args[1] == "org-1" and asked.call_args.kwargs["agent_id"] == "a1"


@pytest.mark.asyncio
async def test_an_agents_work_is_sent_its_whole_prompt(asked):
    """Through the tool loop, which every agent task and workflow agent step uses."""
    from app.operators.react_engine import ReActEngine
    from app.services.tool_types import ToolContext

    settings = SimpleNamespace(disable_ai=False, ai_pii_redaction_enabled=False)
    registry = MagicMock(list_connected_integrations=MagicMock(return_value=[]), get_available_tools=AsyncMock(return_value=[]))
    engine = ReActEngine(settings=settings, registry=registry)
    engine.router = MagicMock()
    ask = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Done.", tool_calls=None))], usage=None))
    with patch.object(engine, "_chat_with_tools", ask):
        await engine.run(ctx=ToolContext(settings=settings, client=MagicMock(), org_id="org-1", actor_id="u", agent_id="a1"), task="Help",
                         system_prompt=_prompt({"orgId": "org-1"}), connected_integrations=[])
    system = "\n".join(m["content"] for m in ask.call_args_list[0].args[0] if m["role"] == "system")
    assert all(f"- {text}" in system for text in TEXTS) and "## Rules" in system and "## Current Business Context" in system
