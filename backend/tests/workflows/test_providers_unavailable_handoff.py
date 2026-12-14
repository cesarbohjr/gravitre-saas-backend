"""``providers_unavailable`` reaches the agent handoff from a real ReAct run (Nexus 7681307565, on 68a3c6ada).

The failover chain's ``AllProvidersFailedError`` is raised from ``_chat_with_tools`` and carried through
``ReActEngine`` (the tool loop and the reasoning-only path) and ``AgentIntelligence._agent_result_from_react``
into ``to_handoff_dict()["error_code"]``, the field the runtime reads to hand an Objective back.
Any other model failure stays an error with no code.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.config import Settings
from app.operators.agent_intelligence import AgentIntelligence
from app.operators.react_engine import ReActEngine, ReActStatus
from app.services.providers.base import AllProvidersFailedError
from app.services.tool_types import ToolContext

_TOOL = {"type": "function", "function": {"name": "web_search", "parameters": {}}}


def _settings() -> Settings:
    return Settings(
        app_env="dev",
        supabase_url="https://test.supabase.co",
        supabase_anon_key="anon-test",
        supabase_service_role_key="service-role-test",
        supabase_jwt_secret="jwt-secret-test",
        openai_api_key="sk-test-openai",
    )


async def _run(exc: BaseException, *, with_tools: bool):
    engine = ReActEngine(settings=_settings(), registry=MagicMock())
    engine.registry.get_available_tools = AsyncMock(return_value=[_TOOL] if with_tools else [])
    engine.registry.list_connected_integrations = MagicMock(return_value=["platform"])
    engine.registry.execute_tool = AsyncMock()
    ctx = ToolContext(settings=_settings(), client=MagicMock(), org_id="org-1", actor_id="user-1")
    with patch.object(engine, "_chat_with_tools", AsyncMock(side_effect=exc)), \
            patch("app.operators.react_engine.moderate_input", AsyncMock()):
        result = await engine.run(
            ctx=ctx, task="Find news", system_prompt="sys",
            permitted_tools=["web_search"] if with_tools else [],
            connected_integrations=["platform"], max_iterations=3,
        )
    engine.registry.execute_tool.assert_not_called()
    return result


def _handoff(react_result) -> dict:
    agent = AgentIntelligence._agent_result_from_react(
        react_result, agent_id="agent-1", agent_name="Analyst", task="Find news", model="gpt-test",
        briefing=None, rag_sources=[],
    )
    return agent.to_handoff_dict()


@pytest.mark.asyncio
@pytest.mark.parametrize("with_tools", [True, False], ids=["tool_loop", "reasoning_only"])
async def test_all_providers_failing_reaches_the_handoff_as_providers_unavailable(with_tools):
    result = await _run(AllProvidersFailedError([("openai", "timeout"), ("anthropic", "not-configured")]),
                        with_tools=with_tools)
    assert result.status == ReActStatus.ERROR
    assert result.error_code == "providers_unavailable"
    handoff = _handoff(result)
    assert handoff["error_code"] == "providers_unavailable"
    assert "All AI providers failed" in handoff["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("with_tools", [True, False], ids=["tool_loop", "reasoning_only"])
async def test_another_model_failure_carries_no_error_code(with_tools):
    result = await _run(RuntimeError("bad request"), with_tools=with_tools)
    assert result.status == ReActStatus.ERROR
    assert result.error_code is None
    assert "error_code" not in _handoff(result)
