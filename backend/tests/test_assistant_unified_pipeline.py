"""Tests for assistant chat unified AgentIntelligence streaming pipeline."""
from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock
import asyncio

import pytest

import app.routers.assistant as assistant_module
from app.auth.dependencies import get_current_user, get_org_context
from app.config import Settings, get_settings
from app.main import app
from app.operators.assistant_mode_config import mode_includes_tool, resolve_assistant_tool_names
from app.operators.react_engine import ReActResult, ReActStatus
from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from app.services.model_router import TaskType


def _settings(**overrides) -> Settings:
    base = dict(
        app_env="dev",
        supabase_url="https://test.supabase.co",
        supabase_anon_key="anon-test",
        supabase_service_role_key="service-role-test",
        supabase_jwt_secret="jwt-secret-test",
        openai_api_key="sk-test-openai",
    )
    base.update(overrides)
    return Settings(**base)


def _authenticate(org_id: str = "org-1") -> None:
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-1", "email": "u@example.com"}
    app.dependency_overrides[get_org_context] = lambda: org_id
    app.dependency_overrides[get_settings] = lambda: _settings()


async def _fake_stream(**overrides):
    yield AssistantStreamEvent(sse_type="tool-input-available", payload={"toolCallId": "c1", "toolName": "searchKnowledgeBase", "input": {"query": "hi"}})
    yield AssistantStreamEvent(sse_type="tool-output-available", payload={"toolCallId": "c1", "output": {"totalResults": 1}})
    yield AssistantStreamEvent(sse_type="text-start", payload={"id": "t1"})
    yield AssistantStreamEvent(sse_type="text-delta", payload={"id": "t1", "delta": "hello "})
    yield AssistantStreamEvent(sse_type="text-delta", payload={"id": "t1", "delta": "world"})
    yield AssistantStreamEvent(sse_type="text-end", payload={"id": "t1"})
    yield AssistantStreamComplete(
        full_content=overrides.get("full_content", "hello world"),
        tool_results=overrides.get(
            "tool_results",
            [
                {
                    "name": "knowledge_base",
                    "displayName": "searchKnowledgeBase",
                    "input": {"query": "hi"},
                    "output": {"totalResults": 1},
                }
            ],
        ),
        react_result=ReActResult(status=ReActStatus.COMPLETED, answer="hello world"),
        model="gpt-5.5",
    )


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _mock_assistant_helpers(monkeypatch):
    assistant_module._RESPONSE_CACHE.clear()
    monkeypatch.setattr(
        assistant_module,
        "_build_assistant_system_prompt",
        lambda *args, **kwargs: "test system prompt",
    )
    monkeypatch.setattr(assistant_module, "_persist_conversation_turn", lambda *args, **kwargs: None)
    monkeypatch.setattr(assistant_module, "_generate_followup_suggestions", AsyncMock(return_value=["Next step A", "Next step B", "Next step C"]))
    monkeypatch.setattr(assistant_module, "_record_assistant_billing", AsyncMock())


def _mock_prepare_stream(monkeypatch):
    router = MagicMock()
    router.prepare_stream = AsyncMock(return_value=MagicMock())
    monkeypatch.setattr(assistant_module, "get_model_router", lambda: router)
    monkeypatch.setattr(assistant_module, "stream_should_stop", AsyncMock(return_value=False))
    return router


async def test_chat_endpoint_uses_agent_intelligence_streaming(async_client, monkeypatch):
    _authenticate()
    _mock_prepare_stream(monkeypatch)
    intelligence = MagicMock()
    intelligence.execute_task_streaming = _fake_stream
    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: intelligence)

    resp = await async_client.post(
        "/api/assistant/chat",
        headers={"Authorization": "Bearer token"},
        json={"messages": [{"role": "user", "content": "hello"}], "org_id": "org-1", "tools": []},
    )

    assert resp.status_code == 200
    body = resp.text
    assert "hello " in body
    assert "world" in body
    assert '"type":"data-suggestions"' in body
    assert "data: [DONE]" in body


@pytest.mark.parametrize("before", [{}, {"environment_name": "production", "clarified_params": {"goal": "check ads"}}])
async def test_what_a_message_brings_is_kept_for_the_environment_it_was_sent_in(async_client, monkeypatch, before):
    """The file and address in the first message after a switch are still there for the next one, and on the page that reads them back."""
    from types import SimpleNamespace

    from app.services import connected_files_service, conversation_state_service
    from app.services.parameter_ledger import get_ledger
    from tests.services.fake_supabase_db import FakeSupabaseDB

    conversation = "00000000-0000-4000-8000-000000000001"
    db = FakeSupabaseDB()
    db.tables["conversations"] = [{"id": conversation, "org_id": "org-1", "user_id": "user-1", "task_state": before}]
    service = conversation_state_service.ConversationStateService(SimpleNamespace())
    monkeypatch.setattr(conversation_state_service, "get_supabase_client", lambda *_a: db)
    monkeypatch.setattr(assistant_module, "get_supabase_client", lambda *_a: db)
    monkeypatch.setattr(assistant_module, "get_conversation_state_service", lambda *_a: service)
    monkeypatch.setattr(conversation_state_service, "get_conversation_state_service", lambda *_a: service)
    monkeypatch.setattr(connected_files_service, "prefetch_connected_file_attachments",
                        AsyncMock(return_value=([{"file_id": "F1", "name": "Late orders", "vendor": "google_drive"}], "")))
    _authenticate()
    _mock_prepare_stream(monkeypatch)
    read = []

    async def turn(**kwargs):
        from app.services.approval_expectation import bind_environment

        with bind_environment(kwargs["environment_name"]):  # As the real turn is.
            state = await service.get_task_state(conversation, "org-1")
            await service.update_task_state(conversation, "org-1", {"preferred_tone": "brief"})
        read.append((state["clarified_params"], get_ledger(state).get("file_id")))
        async for event in _fake_stream():
            yield event

    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: MagicMock(execute_task_streaming=turn))
    staging = {"Authorization": "Bearer token", "x-environment": "staging"}
    for said, files in (("Look at this file for alex@example.com", [{"vendor": "google_drive", "file_id": "F1", "name": "Late orders"}]), ("Open that file", [])):
        resp = await async_client.post("/api/assistant/chat", headers=staging, json={
            "messages": [{"role": "user", "content": said}], "org_id": "org-1", "tools": [], "conversation_id": conversation, "connected_file_refs": files})
        assert resp.status_code == 200
    assert [params for params, _ in read] == [{}, {}]
    assert all("F1" in str(slot) for _, slot in read), read
    path = f"/api/assistant/conversation/{conversation}/state"
    shown = (await async_client.get(path, headers=staging)).json()["task_state"]
    assert len(shown["recent_user_messages"]) == 2 and "F1" in str(shown["parameter_ledger"])
    assert "F1" not in str((await async_client.get(path, headers={"Authorization": "Bearer token"})).json()["task_state"])


async def test_continue_takes_up_only_what_was_stopped_in_the_same_environment(async_client, monkeypatch):
    from app.services import chat_interrupt_resume_service as stopped

    monkeypatch.setattr(stopped, "get_redis_client", lambda *_a: None)
    _authenticate()
    _mock_prepare_stream(monkeypatch)
    asked = []

    async def turn(**kwargs):
        asked.append(str(kwargs))
        async for event in _fake_stream():
            yield event

    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: MagicMock(execute_task_streaming=turn))
    conversation = "00000000-0000-4000-8000-000000000001"
    for here in ("production", "staging"):
        stopped.reset_local_interrupts_for_tests()
        stopped.store_interrupted_turn("org-1", conversation, user_text="Update the Acme deal", assistant_text="", environment_name="staging",
                                       extra={"parameter_ledger": {"deal_id": "staging-deal-77"}})
        resp = await async_client.post("/api/assistant/chat", headers={"Authorization": "Bearer token", "x-environment": here}, json={
            "messages": [{"role": "user", "content": "continue"}], "org_id": "org-1", "tools": [], "conversation_id": conversation})
        assert resp.status_code == 200
    in_production, in_staging = asked
    assert "Acme" not in in_production and "staging-deal-77" not in in_production
    assert "Acme" in in_staging and "staging-deal-77" in in_staging
    # One stopped before the mark is Production's.
    stopped.store_interrupted_turn("org-1", conversation, user_text="Old", assistant_text="")
    assert stopped.load_interrupted_turn("org-1", conversation) and not stopped.load_interrupted_turn("org-1", conversation, environment_name="staging")
    stopped.reset_local_interrupts_for_tests()


def test_standard_mode_includes_web_search_tool():
    tools = resolve_assistant_tool_names("standard", None)
    assert "search_web" in tools


def test_fast_mode_excludes_web_search_tool():
    tools = resolve_assistant_tool_names("fast", None)
    assert "search_web" not in tools


async def test_sse_event_types_match_existing_contract(async_client, monkeypatch):
    _authenticate()
    _mock_prepare_stream(monkeypatch)
    intelligence = MagicMock()
    intelligence.execute_task_streaming = _fake_stream
    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: intelligence)

    resp = await async_client.post(
        "/api/assistant/chat",
        headers={"Authorization": "Bearer token"},
        json={"messages": [{"role": "user", "content": "hello"}], "org_id": "org-1"},
    )
    body = resp.text
    for event_type in (
        "start",
        "start-step",
        "tool-input-available",
        "tool-output-available",
        "text-start",
        "text-delta",
        "text-end",
        "data-suggestions",
        "finish-step",
        "finish",
    ):
        assert f'"type":"{event_type}"' in body
    assert "data: [DONE]" in body


async def test_tool_chip_summary_format_unchanged(async_client, monkeypatch):
    _authenticate()
    _mock_prepare_stream(monkeypatch)
    intelligence = MagicMock()
    intelligence.execute_task_streaming = _fake_stream
    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: intelligence)

    resp = await async_client.post(
        "/api/assistant/chat",
        headers={"Authorization": "Bearer token"},
        json={"messages": [{"role": "user", "content": "hello"}], "org_id": "org-1"},
    )
    assert '"toolName":"searchKnowledgeBase"' in resp.text
    assert '"totalResults":1' in resp.text


async def test_conversation_persistence_still_works(async_client, monkeypatch):
    _authenticate()
    _mock_prepare_stream(monkeypatch)
    intelligence = MagicMock()
    intelligence.execute_task_streaming = _fake_stream
    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: intelligence)
    persist = MagicMock(return_value="conv-1")
    monkeypatch.setattr(assistant_module, "_persist_conversation_turn", persist)

    resp = await async_client.post(
        "/api/assistant/chat",
        headers={"Authorization": "Bearer token"},
        json={"messages": [{"role": "user", "content": "hello"}], "org_id": "org-1", "conversation_id": "conv-1"},
    )
    resp.text
    persist.assert_called_once()
    assert persist.call_args.kwargs["assistant_text"] == "hello world"


async def test_followup_suggestions_still_generated(async_client, monkeypatch):
    _authenticate()
    _mock_prepare_stream(monkeypatch)
    intelligence = MagicMock()
    intelligence.execute_task_streaming = _fake_stream
    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: intelligence)
    suggest = AsyncMock(return_value=["Ask about agents", "Check connectors", "Review workflows"])
    monkeypatch.setattr(assistant_module, "_generate_followup_suggestions", suggest)

    resp = await async_client.post(
        "/api/assistant/chat",
        headers={"Authorization": "Bearer token"},
        json={"messages": [{"role": "user", "content": "hello"}], "org_id": "org-1"},
    )
    body = resp.text
    resp.text
    suggest.assert_awaited_once()
    assert "Ask about agents" in body


def test_react_loop_not_duplicated():
    from app.operators import react_engine as react_module

    source = open(react_module.__file__, encoding="utf-8").read()
    assert source.count("async def _react_loop(") == 1
    assert "async def run(" in source
    assert "async def run_streaming(" in source
    assert "run_legacy_removed" not in source


def test_mode_includes_search_web_for_standard_backend_default():
    assert mode_includes_tool("standard", "search_web")


async def test_chat_omitted_tools_uses_mode_config_defaults(async_client, monkeypatch):
    """When the client omits `tools`, backend MODE_CONFIG selects tools for `mode`."""
    _authenticate()
    _mock_prepare_stream(monkeypatch)
    captured: dict[str, object] = {}

    async def fake_execute(**kwargs):
        captured.update(kwargs)
        async for event in _fake_stream():
            yield event

    intelligence = MagicMock()
    intelligence.execute_task_streaming = fake_execute
    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: intelligence)

    resp = await async_client.post(
        "/api/assistant/chat",
        headers={"Authorization": "Bearer token"},
        json={
            "messages": [{"role": "user", "content": "hello"}],
            "org_id": "org-1",
            "mode": "standard",
        },
    )

    assert resp.status_code == 200
    resp.text
    assert captured.get("requested_tools") is None
    assert captured.get("mode") == "standard"
    assert "search_web" in resolve_assistant_tool_names("standard", captured.get("requested_tools"))


async def test_stream_finishes_when_complete_payload_empty_but_text_streamed(async_client, monkeypatch):
    _authenticate()
    _mock_prepare_stream(monkeypatch)

    async def stream_empty_complete(**kwargs):
        yield AssistantStreamEvent(sse_type="text-start", payload={"id": "t1"})
        yield AssistantStreamEvent(sse_type="text-delta", payload={"id": "t1", "delta": "visible answer"})
        yield AssistantStreamEvent(sse_type="text-end", payload={"id": "t1"})
        yield AssistantStreamComplete(
            full_content="",
            tool_results=[],
            react_result=None,
            model="gpt-5.5",
        )

    intelligence = MagicMock()
    intelligence.execute_task_streaming = stream_empty_complete
    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: intelligence)

    resp = await async_client.post(
        "/api/assistant/chat",
        headers={"Authorization": "Bearer token"},
        json={"messages": [{"role": "user", "content": "hello"}], "org_id": "org-1"},
    )

    assert resp.status_code == 200
    body = resp.text
    assert "visible answer" in body
    assert '"type":"error"' not in body
    assert "data: [DONE]" in body


async def test_followup_suggestion_timeout_still_finishes_stream(async_client, monkeypatch):
    _authenticate()
    _mock_prepare_stream(monkeypatch)
    intelligence = MagicMock()
    intelligence.execute_task_streaming = _fake_stream
    monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda: intelligence)

    async def slow_suggestions(**kwargs):
        await asyncio.sleep(assistant_module.FOLLOWUP_SUGGESTIONS_TIMEOUT_SECONDS + 2)
        return ["Never shown"]

    monkeypatch.setattr(assistant_module, "_generate_followup_suggestions", slow_suggestions)

    resp = await async_client.post(
        "/api/assistant/chat",
        headers={"Authorization": "Bearer token"},
        json={"messages": [{"role": "user", "content": "hello"}], "org_id": "org-1"},
    )

    assert resp.status_code == 200
    body = resp.text
    assert '"type":"finish"' in body
    assert '"type":"error"' not in body
    assert "Never shown" not in body
    assert "data: [DONE]" in body


async def test_chat_surfaces_still_function_with_new_models(async_client, monkeypatch):
    """Assistant chat SSE contract holds for each default mode model mapping."""
    _authenticate()
    _mock_prepare_stream(monkeypatch)

    for mode, expected_model in (
        ("fast", "gpt-5.4-mini"),
        ("standard", "gpt-5.5"),
        ("reasoning", "gpt-5.5"),
        ("agent", "gpt-5.5"),
    ):
        async def fake_execute(**kwargs):
            async for event in _fake_stream(model=expected_model):
                yield event

        intelligence = MagicMock()
        intelligence.execute_task_streaming = fake_execute
        monkeypatch.setattr(assistant_module, "get_agent_intelligence", lambda intel=intelligence: intel)

        resp = await async_client.post(
            "/api/assistant/chat",
            headers={"Authorization": "Bearer token"},
            json={
                "messages": [{"role": "user", "content": f"hello-{mode}"}],
                "org_id": "org-1",
                "mode": mode,
            },
        )
        assert resp.status_code == 200, mode
        body = resp.text
        assert '"type":"text-start"' in body, mode
        assert '"type":"text-delta"' in body, mode
        assert '"type":"text-end"' in body, mode
        assert "data: [DONE]" in body, mode
