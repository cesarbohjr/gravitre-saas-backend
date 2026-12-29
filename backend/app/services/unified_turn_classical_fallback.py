"""When unified-turn live must defer to the classical ReAct/governed pipeline.

Wave 6–7 and retrieval A/B probes expect tool-input SSE, strategic plan metadata,
react_write_gate chips, and researchCascade events. Unified-turn text-only outcomes
must fall through so classical routing can run.

Wording never picks the path (ECO-011, DEC-001, DEC-018). LIVE says so with ``needs_tool_sse``, and why with a
``ToolPathReason``, which is saved with the turn's audit record. The one question recognised from the message is whether an
app is connected, because its answer must be read from the connection records, not written by the model.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Any


class ToolPathReason(StrEnum):
    """Why a turn goes to the path that streams tool events."""

    CONNECTOR_STATUS = "connector_status"  # The connection records answer it.
    KNOWLEDGE_NOT_SEARCHED = "knowledge_not_searched"  # "I don't have that" from a turn whose documents nobody searched.
    TOOL_PROPOSED = "tool_proposed"  # The model chose a tool.
    ORCHESTRATION = "orchestration"  # Several steps, planned together.
    OPERATOR_TASK = "operator_task"  # Work in a connected app.


def message_requires_classical_tool_sse(message: str) -> bool:
    """A question about which apps are connected, or whether one is."""
    text = (message or "").strip()
    if not text:
        return False
    from app.services.pack_common_intent_defaults import (
        try_pack_common_msp_enrich_workflow_plan,
    )

    if try_pack_common_msp_enrich_workflow_plan(text) is not None:
        return False
    from app.services.connector_status_reply_service import is_connector_status_question

    return is_connector_status_question(text)


def should_defer_unified_turn_live_to_classical(
    *,
    mode_key: str | None,
    outcome_kind: str,
    message: str,
    classification: dict[str, Any] | None = None,
    needs_tool_sse: bool | None = None,
) -> bool:
    """Return True to skip unified live and run the classical pipeline.

    Text kinds (greeting/thanks/clarify) stay on LIVE even when connectors upgrade
    ``standard`` → ``agent`` via ``resolve_effective_intelligence_mode``. Only
    tool-shaped utterances defer — primarily via LIVE ``needs_tool_sse``.
    """
    kind = str(outcome_kind or "").strip().lower()
    msg = message or ""
    _ = (mode_key, classification)  # mode no longer blankets text-kind defer

    if kind == "connector_tool_proposal":
        # Unified LIVE stages write approval + pending_task; classical was misrouting
        # Gmail sends into HubSpot clarify (defer_connector_tool_proposal bug).
        return False

    if kind not in {
        "conversational_reply",
        "knowledge_boundary",
        "confirmation_request",
        "clarifying_question",
    }:
        return False

    # Rule 10: frustration/urgency without an explicit ask must stay on LIVE text —
    # never defer into classical tool SSE (Marketing HubSpot derail class).
    from app.services.conversational_turn_gate import is_human_moment_venting_no_ask

    if is_human_moment_venting_no_ask(msg):
        return False

    # LIVE's own decision.
    if needs_tool_sse is not None:
        # A non-boolean value (for example the string "false") must not
        # silently become a truthy routing vote. Fail closed instead.
        if type(needs_tool_sse) is not bool:
            raise TypeError("needs_tool_sse must be a boolean or None")
        return needs_tool_sse

    # A caller with no decision from LIVE.
    return message_requires_classical_tool_sse(msg)
