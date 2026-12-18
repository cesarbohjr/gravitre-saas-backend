"""Spoken Goal-progress requests land in a mode that carries the Goal read (#638, 7660443547).

Provider-free phrase table through the registered voice routing and tool
resolution chain, in the order ``execute_task_streaming`` runs it:

  resolve_voice_turn_routing (voice entry: tier -> pinned mode)
  -> upgrade_spoken_mode_for_tier (the brain's re-classification)
  -> resolve_effective_intelligence_mode (connectors)
  -> resolve_assistant_tool_names (+ the existing fast escalations)

Explicit progress phrasings must make ``objective_progress`` available; light
social controls must not. Availability is not permission: the read keeps its
own gate (current turn, org member, org-scoped objective, freshness), which
this test neither exercises nor changes. No tool list, default or authorization
is modified here.
"""
from __future__ import annotations

import pytest

from app.operators.assistant_mode_config import (
    resolve_assistant_tool_names,
    resolve_effective_intelligence_mode,
)
from app.services.conversation_tier import (
    classify_conversation_tier,
    upgrade_spoken_mode_for_tier,
)
from app.services.factual_claim_honesty import (
    should_escalate_fast_for_run_history,
    should_escalate_fast_for_schedules,
)
from app.services.operator_task_intent import resolve_voice_turn_routing

PROGRESS = [
    "How is my goal doing?",
    "What's the progress on my objective?",
    "Did the SLA rescue goal get credit?",
    "Any update on my goal?",
    "goal progress",
    "Is my objective on track?",
    "How many tickets has the goal resolved so far?",
    "Show me progress on reducing SLA breaches",
]
SOCIAL = ["thanks!", "how are you?", "hi there", "okay, cool"]
CONNECTORS = pytest.mark.parametrize("connected", [[], ["freshservice"]], ids=["no_connector", "freshservice"])


def _spoken_tools(message: str, connected: list[str]) -> tuple[str, str, list[str]]:
    tier, mode = resolve_voice_turn_routing(message)
    brain_tier = classify_conversation_tier(message).tier
    mode = upgrade_spoken_mode_for_tier(mode, brain_tier, spoken_mode=True)
    mode_key = resolve_effective_intelligence_mode(mode, connected)
    tools = resolve_assistant_tool_names(mode_key, None, connected)
    if should_escalate_fast_for_run_history(mode_key, message, tools) or should_escalate_fast_for_schedules(
        mode_key, message, tools
    ):
        mode_key = "standard"
        tools = resolve_assistant_tool_names(mode_key, None, connected)
    return tier.tier, mode_key, tools


@CONNECTORS
@pytest.mark.parametrize("message", PROGRESS)
def test_an_explicit_progress_request_has_the_goal_read_available(message: str, connected: list[str]) -> None:
    tier, mode_key, tools = _spoken_tools(message, connected)
    assert tier in {"medium", "deep"}, (message, tier)
    assert mode_key in {"standard", "agent"}, (message, mode_key)
    assert "objective_progress" in tools, (message, mode_key, tools)


@CONNECTORS
@pytest.mark.parametrize("message", SOCIAL)
def test_a_social_control_gets_no_goal_read(message: str, connected: list[str]) -> None:
    tier, mode_key, tools = _spoken_tools(message, connected)
    assert tier == "light", (message, tier)
    assert mode_key == "fast", (message, mode_key)
    assert "objective_progress" not in tools, (message, mode_key, tools)
