"""Founder decision 2026-12-20: connect-first on the LIVE write path.

A LIVE ``connector_tool_proposal`` for a connector that is not connected must
answer with the same ``connector_connect_to_run`` message the classical path
uses, stage nothing and write no approval. Connectivity uses the same registry
check as classical (``list_connected_integrations`` with ``force_live=True``).
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.chat_connector_models import ConnectorActionPlan
from app.services.unified_turn_reasoning_service import (
    UnifiedTurnShadowResult,
    apply_unified_turn_live,
)

PLAIN = "Create an Apollo contact list named gravitre-task-ttft-abc123"
MIXED = "hey — also create an Apollo contact list named ConvPath TaskTTFT"


def _plan(name: str) -> ConnectorActionPlan:
    return ConnectorActionPlan(
        tool_name="apollo_lists_create",
        invoke_action="apollo.lists.create",
        integration="apollo",
        kind="write",
        label="Create Apollo list",
        args={"name": name, "modality": "contacts"},
        requires_approval=True,
    )


async def _run(message: str, name: str, *, passed: list[str], live: list[str]):
    proposal = UnifiedTurnShadowResult(
        outcome_kind="connector_tool_proposal",
        tool_name="apollo_lists_create",
        tool_invoke_action="apollo.lists.create",
        tool_arguments={"name": name},
        requires_write_approval=True,
        connected_integrations=list(passed),
        model="test",
    )
    registry = MagicMock()
    registry.get_spec.return_value = MagicMock(always_available=False, integration="apollo")
    registry.list_connected_integrations.return_value = list(live)
    state = MagicMock()
    state.update_task_state = AsyncMock()
    state.get_task_state = AsyncMock(return_value={
        "pending_task": {"type": "connector_action", "status": "awaiting_confirm",
                         "params": {"invoke_action": "apollo.lists.create"}},
    })
    client = MagicMock()
    with (
        patch("app.services.unified_turn_reasoning_service.run_unified_turn_shadow",
              new=AsyncMock(return_value=proposal)),
        patch("app.services.unified_turn_reasoning_service.emit_unified_turn_shadow_audit") as audit,
        patch("app.services.react_write_gate.plan_from_react_tool_call", return_value=_plan(name)),
        patch("app.services.tool_registry.get_tool_registry", return_value=registry),
        patch("app.services.conversation_state_service.get_conversation_state_service", return_value=state),
        patch("app.services.connector_parameter_inference.infer_missing_parameters",
              side_effect=lambda p, _ctx: p),
        patch("app.services.connector_action_workflows.missing_params_stage_patch", return_value=None),
    ):
        out = await apply_unified_turn_live(
            org_id="org", user_id="user", conversation_id="conv", message=message,
            task_state={}, conversation_history=[], connected_integrations=list(passed),
            client=client, settings=MagicMock(unified_turn_live_enabled=True, openai_api_key="sk-test"),
            environment_name="production",
        )
    return out, state, registry, client, audit


def _expected_connect_message() -> str:
    from app.services.gravitre_voice import format_operator_message

    return format_operator_message(
        "connector_connect_to_run", integration="apollo",
        confidence_register="blocked", allow_humor=False,
    )


def _approval_writes(client: MagicMock) -> list[str]:
    return [c.args[0] for c in client.table.call_args_list
            if c.args and c.args[0] in {"approvals", "run_approvals"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("message,name", [(PLAIN, "gravitre-task-ttft-abc123"), (MIXED, "ConvPath TaskTTFT")])
async def test_disconnected_write_answers_connect_first_and_stages_nothing(message, name):
    out, state, registry, client, audit = await _run(message, name, passed=[], live=[])
    assert out is not None and out["stop_pipeline"] is True
    assert out["dialogue_mode"] == "answer"
    assert out["message"] == _expected_connect_message()
    assert out.get("pending_task") is None
    assert out.get("unified_outcome_kind") == "connector_connect_to_run"
    assert audit.call_args.kwargs["result"].outcome_kind == "connector_connect_to_run"
    state.update_task_state.assert_not_called()
    assert _approval_writes(client) == []
    # The same live check as classical: force_live, this org and environment.
    registry.list_connected_integrations.assert_called_once_with(
        client, "org", "production", force_live=True, action_key="apollo.lists.create",
    )
    assert audit.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("message,name", [(PLAIN, "gravitre-task-ttft-abc123"), (MIXED, "ConvPath TaskTTFT")])
async def test_connected_write_still_stages_awaiting_confirm(message, name):
    out, state, registry, _client, _audit = await _run(message, name, passed=["apollo"], live=["apollo"])
    assert out["dialogue_mode"] == "confirm"
    assert out["pending_task"]["status"] == "awaiting_confirm"
    state.update_task_state.assert_called()
    # Already connected in the turn's own snapshot: no extra lookup.
    registry.list_connected_integrations.assert_not_called()


@pytest.mark.asyncio
async def test_stale_snapshot_is_rechecked_live_before_refusing():
    out, _state, registry, _client, _audit = await _run(
        PLAIN, "gravitre-task-ttft-abc123", passed=[], live=["apollo"],
    )
    assert out["pending_task"]["status"] == "awaiting_confirm"
    registry.list_connected_integrations.assert_called_once()


@pytest.mark.parametrize("connected", [[], ["hubspot"]])
def test_pack_common_list_shortcut_needs_the_vendor_connected(connected):
    from app.services.pack_common_intent_defaults import (
        try_pack_common_list_create_plan,
    )

    assert try_pack_common_list_create_plan(PLAIN, connected_integrations=connected) is None
    assert try_pack_common_list_create_plan(PLAIN, connected_integrations=["apollo"]).invoke_action == (
        "apollo.lists.create"
    )


async def _run_text_turn(message: str, *, live: list[str]):
    """The real run's shape (50582443695): the model answers in text, no proposal.

    Nothing below the shadow call is mocked except the registry and state, so the
    pack-common shortcut, the connect-first check and the classical defer all run.
    """
    text = UnifiedTurnShadowResult(
        outcome_kind="conversational_reply",
        user_message="I can help with that list.",
        connected_integrations=[],
        model="test",
    )
    registry = MagicMock()
    registry.get_spec.return_value = MagicMock(always_available=False, integration="apollo")
    registry.list_connected_integrations.return_value = list(live)
    state = MagicMock()
    state.update_task_state = AsyncMock()
    state.get_task_state = AsyncMock(return_value={})
    client = MagicMock()
    with (
        patch("app.services.unified_turn_reasoning_service.run_unified_turn_shadow",
              new=AsyncMock(return_value=text)),
        patch("app.services.unified_turn_reasoning_service.emit_unified_turn_shadow_audit") as audit,
        patch("app.services.tool_registry.get_tool_registry", return_value=registry),
        patch("app.services.conversation_state_service.get_conversation_state_service", return_value=state),
    ):
        out = await apply_unified_turn_live(
            org_id="org", user_id="user", conversation_id=None, message=message,
            task_state={}, conversation_history=[], connected_integrations=[],
            client=client, settings=MagicMock(unified_turn_live_enabled=True, openai_api_key="sk-test"),
            environment_name="production",
        )
    return out, state, registry, client, audit


@pytest.mark.asyncio
@pytest.mark.parametrize("message", [PLAIN, MIXED])
async def test_text_turn_for_unconnected_list_write_answers_connect_first_before_defer(message):
    out, state, registry, client, audit = await _run_text_turn(message, live=[])
    assert out is not None and out["stop_pipeline"] is True
    assert out["message"] == _expected_connect_message()
    assert out["unified_outcome_kind"] == "connector_connect_to_run"
    assert out.get("pending_task") is None
    state.update_task_state.assert_not_called()
    assert _approval_writes(client) == []
    recorded = audit.call_args.kwargs["result"]
    assert recorded.outcome_kind == "connector_connect_to_run"
    assert recorded.live_served is True and not recorded.fallthrough_reason
    registry.list_connected_integrations.assert_called_once_with(
        client, "org", "production", force_live=True, action_key="apollo.lists.create",
    )


@pytest.mark.asyncio
async def test_text_turn_with_stale_snapshot_is_not_refused():
    out, _state, registry, _client, audit = await _run_text_turn(PLAIN, live=["apollo"])
    registry.list_connected_integrations.assert_called_once()
    assert (out or {}).get("message") != _expected_connect_message()
    assert all(c.kwargs["result"].outcome_kind != "connector_connect_to_run" for c in audit.call_args_list)


def test_list_create_intent_needs_a_named_vendor():
    from app.services.pack_common_intent_defaults import pack_common_list_create_intent

    assert pack_common_list_create_intent(PLAIN).invoke_action == "apollo.lists.create"
    assert pack_common_list_create_intent(MIXED).invoke_action == "apollo.lists.create"
    assert pack_common_list_create_intent("Create a contact list named Q1") is None
    assert pack_common_list_create_intent("Search Apollo for Acme contacts") is None
