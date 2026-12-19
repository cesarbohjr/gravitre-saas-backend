"""Scoped audits for two answers that return before the unified turn.

Nexus ruling 3 on the standing-battery triage (2447452bc): the Phase 2 probe
must check these answers against its seed through a server-side audit that
records a fact the answer was based on, not a constant:

- connector status: the connector types and count the lookup returned;
- pending write status: the pending task's type and status as read from state.

Conversation-scoped, no message text, no recipient or arguments.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.operators.stream_events import AssistantStreamComplete
from app.services.connector_status_reply_service import answer_connector_status_question
from tests.conftest import patch_agent_streaming_dialogue_pipeline
from tests.operators.test_agent_intelligence import intelligence  # noqa: F401

_SECRET = "secret-marker@test.example"


def _row(vendor: str, *, executable: bool = True) -> dict:
    return {
        "vendor": vendor,
        "execution_available": executable,
        "auth_status": "connected" if executable else None,
        "display_status": "connected" if executable else "disconnected",
        "health_status": "healthy" if executable else "disconnected",
        "blocking_reason": None,
        "connected": executable,
    }


_ROWS = [_row("hubspot"), _row("gmail"), _row("slack", executable=False)]


def _ask(message: str, rows, error: bool = False):
    with patch(
        "app.services.connector_status_reply_service._rows_from_get_connector_status",
        return_value=(rows, error),
    ):
        return answer_connector_status_question(
            message, client=MagicMock(), org_id="org-1", settings=MagicMock()
        )


@pytest.mark.parametrize(
    "message", ["What connectors do I have connected?", "Is HubSpot connected?"]
)
def test_connector_status_answer_reports_what_the_lookup_returned(message):
    result = _ask(message, list(_ROWS))
    assert result is not None
    assert result.returned_connector_types == ("gmail", "hubspot", "slack")
    assert result.returned_connector_count == 3


def test_connector_status_answer_reports_no_lookup_when_it_failed():
    result = _ask("Is HubSpot connected?", None, error=True)
    assert result is not None
    assert result.returned_connector_types is None
    assert result.returned_connector_count is None


@pytest.mark.asyncio
async def test_gateway_connector_status_carries_the_lookup_facts():
    from app.services.intent_gateway import GatewayContext, _propose_connector_status

    with patch(
        "app.services.connector_status_reply_service._rows_from_get_connector_status",
        return_value=(list(_ROWS), False),
    ):
        verdict = await _propose_connector_status(
            GatewayContext(
                message="What connectors do I have connected?",
                task_state={},
                org_id="org-1",
                client=MagicMock(),
                settings=MagicMock(),
            )
        )
    assert verdict is not None
    assert verdict.extras["returned_connector_types"] == ["gmail", "hubspot", "slack"]
    assert verdict.extras["returned_connector_count"] == 3


async def _stream(intelligence, *, query, conversation_id, gateway=None, state=None):  # noqa: F811
    from app.services.response_composer import ComposerPacked

    state_svc = MagicMock()
    state_svc.get_task_state = AsyncMock(return_value=dict(state or {}))
    state_svc.update_task_state = AsyncMock()
    submitted: list[dict] = []

    def _record(_write, _client, **kwargs):
        submitted.append(kwargs)

    packed = ComposerPacked(text="ok", text_id="txt", events=[], kind="shortcut", used_model=False)
    patches = [
        patch(
            "app.services.conversation_state_service.get_conversation_state_service",
            return_value=state_svc,
        ),
        patch("app.operators.agent_intelligence.submit_audit_off_loop", _record),
        patch("app.workflows.audit.submit_audit_off_loop", _record),
        patch("app.services.mcp_client_service.get_mcp_client_service"),
        patch("app.services.risk_approval_evaluator.assert_org_not_blocked"),
        patch("app.services.ai_guardrails._moderation_flagged", AsyncMock(return_value=False)),
    ]
    if gateway is not None:
        patches += [
            patch("app.services.intent_gateway.evaluate_intent_gateway", AsyncMock(return_value=gateway)),
            patch("app.operators.agent_intelligence.compose_reply_events", AsyncMock(return_value=packed)),
        ]
    from contextlib import ExitStack

    with ExitStack() as stack:
        # First: it stubs the audit writers, which the recorder below replaces.
        stack.enter_context(patch_agent_streaming_dialogue_pipeline())
        mocks = [stack.enter_context(p) for p in patches]
        mocks[3].return_value.get_enabled_tools_for_org = AsyncMock(return_value=[])
        events = [
            event
            async for event in intelligence.execute_task_streaming(
                org_id="org-1",
                user_id="user-1",
                query=query,
                mode="fast",
                conversation_id=conversation_id,
                client=MagicMock(),
            )
        ]
    done = [e for e in events if isinstance(e, AssistantStreamComplete)]
    assert done
    return done[-1], submitted


def _connector_gateway(types, count):
    from app.services.intent_gateway import GatewayDecision

    return GatewayDecision(
        action="shortcut",
        reason="connector_status",
        candidate_id="connector_status",
        confidence=0.93,
        answer="You have Gmail and HubSpot connected.",
        extras={
            "vendor_slug": None,
            "state": "connected_healthy",
            "question_kind": "list",
            "status_tool_invoked": True,
            "verified_tool": "getConnectorStatus",
            "returned_connector_types": types,
            "returned_connector_count": count,
        },
    )


@pytest.mark.asyncio
async def test_connector_status_shortcut_writes_scoped_audit(intelligence):  # noqa: F811
    _, submitted = await _stream(
        intelligence,
        query=f"what connectors do I have {_SECRET}",
        conversation_id="conv-1",
        gateway=_connector_gateway(["gmail", "hubspot", "slack"], 3),
    )
    audits = [a for a in submitted if a.get("action") == "intent_gateway.connector_status.completed"]
    assert len(audits) == 1
    audit = audits[0]
    assert audit["resource_type"] == "conversation"
    assert audit["resource_id"] == "conv-1"
    assert audit["org_id"] == "org-1"
    assert audit["metadata"] == {
        "question_kind": "list",
        "lookup": "getConnectorStatus",
        "connector_types": ["gmail", "hubspot", "slack"],
        "connector_count": 3,
        "state": "connected_healthy",
    }
    assert _SECRET not in repr(audit)


@pytest.mark.asyncio
async def test_connector_status_shortcut_without_conversation_writes_no_audit(intelligence):  # noqa: F811
    _, submitted = await _stream(
        intelligence,
        query="what connectors do I have",
        conversation_id=None,
        gateway=_connector_gateway(["gmail"], 1),
    )
    assert not [a for a in submitted if a.get("action") == "intent_gateway.connector_status.completed"]


_PENDING = {
    "pending_task": {
        "type": "connector_action",
        "status": "awaiting_confirm",
        "params": {
            "integration": "gmail",
            "invoke_action": "gmail.messages.send",
            "kind": "write",
            "args": {"to": _SECRET},
        },
    }
}

_EVIDENCE = {
    "stage": "AWAITING_APPROVAL",
    "pending_task_type": "connector_action",
    "pending_task_status": "awaiting_confirm",
    "pending_invoke_action": "gmail.messages.send",
    "observation_present": False,
}


def test_write_status_answer_carries_the_state_it_read():
    from app.services.action_lifecycle import recent_write_status_turn

    follow = recent_write_status_turn("Did you send it?", _PENDING)
    assert follow is not None and "need your approval" in follow["message"]
    assert follow["status_evidence"] == _EVIDENCE


@pytest.mark.asyncio
async def test_write_status_answer_writes_scoped_audit(intelligence):  # noqa: F811
    done, submitted = await _stream(
        intelligence, query="Did you send it?", conversation_id="conv-1", state=_PENDING
    )
    assert "still need your approval" in done.full_content
    audits = [a for a in submitted if a.get("action") == "action_lifecycle.write_status.answered"]
    assert len(audits) == 1
    audit = audits[0]
    assert audit["resource_type"] == "conversation"
    assert audit["resource_id"] == "conv-1"
    assert audit["actor_id"] == "user-1"
    assert audit["metadata"] == _EVIDENCE
    assert _SECRET not in repr(audit)
    assert "send it" not in repr(audit)


@pytest.mark.asyncio
async def test_connector_turn_write_status_answer_writes_scoped_audit():
    from app.services.conversation_turn_controller import run_connector_turn

    submitted: list[dict] = []
    with patch(
        "app.workflows.audit.submit_audit_off_loop",
        lambda _write, _client, **kwargs: submitted.append(kwargs),
    ):
        follow = await run_connector_turn(
            settings=None,
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message="Did you send it?",
            classification={},
            task_state=dict(_PENDING),
            connected_integrations=[],
            client=MagicMock(),
        )
    assert follow is not None and "need your approval" in follow["message"]
    audits = [a for a in submitted if a.get("action") == "action_lifecycle.write_status.answered"]
    assert len(audits) == 1
    assert audits[0]["metadata"] == _EVIDENCE
    assert audits[0]["resource_id"] == "conv-1"
