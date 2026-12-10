from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.auth import dependencies
from app.services import org_membership
from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["member", "platform_admin", "denied", "unavailable"])
async def test_fixed_workspace_uses_fresh_voice_grants(monkeypatch, decision):
    settings = SimpleNamespace(msp_parent_org_enabled=True)
    monkeypatch.setattr(dependencies, "_get_cached_service_client", lambda _: object())
    monkeypatch.setattr(dependencies, "is_platform_admin", lambda *_: decision == "platform_admin")

    def memberships(*args):
        if decision == "unavailable":
            raise OSError("fixture lookup unavailable")
        return ["workspace"] if decision == "member" else []

    monkeypatch.setattr(org_membership, "list_member_org_ids", memberships)
    delegated = Mock(side_effect=AssertionError("Voice must not use a delegated HTTP grant"))
    monkeypatch.setattr("app.services.msp_org_context.msp_parent_grants_access", delegated)
    if decision in ("member", "platform_admin"):
        await dependencies.require_current_voice_workspace(settings, "actor", "workspace")
    else:
        error = dependencies._OrgContextForbidden if decision == "denied" else dependencies._OrgContextUnavailable
        with pytest.raises(error):
            await dependencies.require_current_voice_workspace(settings, "actor", "workspace")
    delegated.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["confirmed", "speculative", "aside"])
@pytest.mark.parametrize("decision", [dependencies._OrgContextForbidden, dependencies._OrgContextUnavailable])
async def test_unavailable_history_is_never_used(entry, decision, monkeypatch):
    authority = AsyncMock(side_effect=decision())
    service = GravitreCognitiveLLMService(
        app_settings=SimpleNamespace(), org_id="workspace", user_id="actor",
        conversation_id="conversation", require_history_access=authority,
    )
    service._durable_history_loaded = True
    service._durable_history = [{"role": "assistant", "content": "synthetic cached history"}]
    rows = Mock(wraps=service._durable_rows)
    monkeypatch.setattr(service, "_durable_rows", rows)
    reasoning = Mock()
    monkeypatch.setattr("app.operators.agent_intelligence.get_agent_intelligence", lambda: reasoning)
    with pytest.raises(decision):
        if entry == "confirmed":
            await service._run_gravitre_turn(SimpleNamespace(messages=[]))
        elif entry == "speculative":
            await service.speculative_durable_context()
        else:
            await service._stream_explain_aside("Explain", None)
    authority.assert_awaited_once()
    rows.assert_not_called()
    reasoning.execute_task_streaming.assert_not_called()
