"""Core review of the low-usage route (#638, comment 7687162710).

M1  the small attempt runs in a SpeculativeScope: its durable writes commit at
    its first answer text and are dropped when it falls back, so today's path
    never runs on top of them; a refused side effect falls back instead of
    happening.
M2  the small lane is only for agents on auto with no fine-tuned model, and
    only when org policy allows the small model.
L1  an unreadable task state is not "nothing pending": the pin is not kept.
L2  barge-in closes the small run at once.
L3  a tool asked for after answer text is passed through (no fallback).
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.operators.stream_events import AssistantStreamEvent
from app.services.conversation_tier import spoken_mode_for_turn
from app.services.pipecat_voice import low_usage_route as lur
from app.services.speculative_execution import block_if_speculative, run_or_defer
from tests.services.pipecat_voice.test_low_usage_route import (
    _REAL_GATE,
    ON,
    REWRITE,
    _Brain,
    _service,
    _turn,
)

pytestmark = pytest.mark.usefixtures("scripted_voice_external_sources")

SMALL_MODEL = lur.small_lane_model()


def _delta(text: str) -> AssistantStreamEvent:
    return AssistantStreamEvent(sse_type="text-delta", payload={"delta": text})


def _tool() -> AssistantStreamEvent:
    return AssistantStreamEvent(sse_type="tool-input-start", payload={"toolName": "search_knowledge"})


async def _collect(stream: Any) -> list[Any]:
    return [event async for event in stream]


def _texts(events: list[Any]) -> list[str]:
    return [e.payload["delta"] for e in events if getattr(e, "sse_type", "") == "text-delta"]


# ------------------------------------------------------------------------ M1 --
@pytest.mark.asyncio
async def test_m1_a_small_attempt_that_falls_back_at_a_tool_leaves_no_durable_write():
    writes: list[str] = []

    async def _write(tag: str) -> None:
        writes.append(tag)

    async def small():
        await run_or_defer("task_state", lambda: _write("small"))
        yield _tool()

    async def current():
        await run_or_defer("task_state", lambda: _write("current"))
        yield _delta("From today's path.")

    events = await _collect(lur.small_lane_events(small, current))
    assert _texts(events) == ["From today's path."]
    assert writes == ["current"]  # the thrown-away attempt wrote nothing


@pytest.mark.asyncio
async def test_m1_a_small_attempt_commits_its_writes_once_at_its_first_answer_text():
    writes: list[str] = []
    seen_before_text: list[list[str]] = []

    async def _write(tag: str) -> None:
        writes.append(tag)

    async def small():
        await run_or_defer("task_state", lambda: _write("small"))
        seen_before_text.append(list(writes))
        yield _delta("Welcome aboard.")

    async def current():
        raise AssertionError("no fallback expected")
        yield  # pragma: no cover

    events = await _collect(lur.small_lane_events(small, current))
    assert _texts(events) == ["Welcome aboard."]
    assert seen_before_text == [[]]  # deferred while unconfirmed
    assert writes == ["small"]  # replayed exactly once on adoption


@pytest.mark.asyncio
async def test_m1_a_refused_side_effect_before_text_falls_back_instead_of_happening():
    effects: list[str] = []

    async def small():
        block_if_speculative("connector_write")
        effects.append("wrote")
        yield _delta("Sent!")

    async def current():
        yield _delta("Today's path, with its approval gates.")

    fallbacks: list[str] = []
    events = await _collect(lur.small_lane_events(small, current, on_fallback=fallbacks.append))
    assert effects == []
    assert _texts(events) == ["Today's path, with its approval gates."]
    assert fallbacks == ["side_effect_blocked"]


# ------------------------------------------------------------------------ L2 --
@pytest.mark.asyncio
async def test_l2_barge_in_closes_the_small_run_immediately():
    closed: list[bool] = []

    async def small():
        try:
            yield _delta("Half an answer")
            await asyncio.sleep(30)
            yield _delta(" and the rest")
        finally:
            closed.append(True)

    async def current():
        raise AssertionError("no fallback expected")
        yield  # pragma: no cover

    stream = lur.small_lane_events(small, current)
    first = await stream.__anext__()
    assert _texts([first]) == ["Half an answer"]
    await stream.aclose()  # the consumer stops: barge-in
    assert closed == [True]


# ------------------------------------------------------------------------ L3 --
@pytest.mark.asyncio
async def test_l3_a_tool_asked_for_after_answer_text_is_passed_through():
    async def small():
        yield _delta("Let me check that.")
        yield _tool()

    async def current():
        raise AssertionError("a tool after text must not restart the turn")
        yield  # pragma: no cover

    events = await _collect(lur.small_lane_events(small, current))
    assert [e.sse_type for e in events] == ["text-delta", "tool-input-start"]


# ------------------------------------------------------------------------ M2 --
class _OrgClient:
    """organizations.settings read for load_org_model_policy."""

    def __init__(self, settings: dict[str, Any] | None = None, *, fail: bool = False):
        self._settings = settings or {}
        self._fail = fail

    def table(self, _name: str) -> Any:
        query = MagicMock()
        query.select.return_value = query
        query.eq.return_value = query
        query.limit.return_value = query
        if self._fail:
            query.execute.side_effect = RuntimeError("db down")
        else:
            query.execute.return_value = SimpleNamespace(data=[{"settings": self._settings}])
        return query


ORG = "00000000-0000-4000-8000-000000000001"
BLOCK_SMALL = {"modelPolicy": {"mode": "blocklist", "models": [SMALL_MODEL]}}


@pytest.mark.parametrize(
    ("agent", "client", "reason"),
    [
        ({"id": "a", "model": "auto"}, _OrgClient(), None),
        ({"id": "a"}, _OrgClient(), "agent_model_unknown"),
        ({"id": "a", "model": "gpt-5.5"}, _OrgClient(), "agent_model_pinned"),
        ({"id": "a", "config": {"model": "claude-sonnet-4-5"}}, _OrgClient(), "agent_model_pinned"),
        ({"id": "a", "trained_model_id": "tm-1"}, _OrgClient(), "agent_fine_tuned"),
        ({"id": "a", "config": {"trained_model_id": "tm-1"}}, _OrgClient(), "agent_fine_tuned"),
        ({"id": "a", "model": "auto"}, _OrgClient(BLOCK_SMALL), "policy_blocked"),
        (
            {"id": "a", "model": "auto"},
            _OrgClient({"modelPolicy": {"mode": "allowlist", "models": ["gpt-5.5"]}}),
            "policy_blocked",
        ),
        ({"id": "a", "model": "auto"}, _OrgClient(fail=True), "policy_unreadable"),
    ],
)
def test_m2_small_lane_gate(agent, client, reason):
    assert lur.small_lane_block_reason(agent, client=client, org_id=ORG) == reason


def test_m2_a_blocked_small_lane_takes_todays_path():
    small = lur.LaneDecision(lur.SMALL, "content_request")
    assert lur.gate_small_lane(small, None) == small
    assert lur.gate_small_lane(small, "policy_blocked") == lur.LaneDecision(
        lur.CURRENT, "small_blocked:policy_blocked"
    )
    local = lur.LaneDecision(lur.LOCAL, "phrase_bank")
    assert lur.gate_small_lane(local, "policy_blocked") == local


@pytest.mark.asyncio
async def test_m2_a_pinned_agent_keeps_its_own_model_on_a_small_shaped_turn():
    brain = _Brain("Welcome aboard, Alex!")
    service, _spoken = _service(ON)
    service._agent = {"id": "agent-1", "model": "gpt-5.5"}
    await _turn(service, brain, [{"role": "user", "content": REWRITE}], gate=_REAL_GATE)
    assert len(brain.calls) == 1
    assert "model_override" not in brain.calls[0] and "voice_lane" not in brain.calls[0]
    assert service._turn_usage.lane_reason == "small_blocked:agent_model_pinned"


@pytest.mark.asyncio
async def test_m2_a_policy_that_blocks_the_small_model_keeps_todays_path():
    brain = _Brain("Welcome aboard, Alex!")
    service, _spoken = _service(ON)
    service._agent = {"id": "agent-1", "model": "auto"}
    with patch(
        "app.workflows.repository.get_supabase_client", return_value=_OrgClient(BLOCK_SMALL)
    ):
        await _turn(service, brain, [{"role": "user", "content": REWRITE}], gate=_REAL_GATE)
    assert len(brain.calls) == 1
    assert "model_override" not in brain.calls[0] and "voice_lane" not in brain.calls[0]
    assert service._turn_usage.lane_reason == "small_blocked:policy_blocked"


@pytest.mark.asyncio
async def test_m2_an_auto_agent_under_an_open_policy_uses_the_small_lane():
    brain = _Brain("Welcome aboard, Alex!")
    service, _spoken = _service(ON)
    service._agent = {"id": "agent-1", "model": "auto"}
    with patch("app.workflows.repository.get_supabase_client", return_value=_OrgClient()):
        await _turn(service, brain, [{"role": "user", "content": REWRITE}], gate=_REAL_GATE)
    assert brain.calls[0]["model_override"] == SMALL_MODEL
    assert brain.calls[0]["voice_lane"] == "small"


# ------------------------------------------------------------------------ L1 --
def test_l1_an_unreadable_task_state_does_not_keep_the_pin():
    assert spoken_mode_for_turn(
        "fast", "deep", spoken_mode=True, voice_lane="small", task_state=None
    ) == ("agent", False)
    # A state that was read and holds nothing pending still keeps it.
    assert spoken_mode_for_turn(
        "fast", "deep", spoken_mode=True, voice_lane="small", task_state={}
    ) == ("fast", True)


class _Stop(Exception):
    pass


@pytest.mark.asyncio
async def test_l1_the_brain_passes_an_unreadable_state_as_unknown_on_the_small_lane():
    """A failed strict read reaches the pin rule as None, not as {}."""
    from tests.services.test_speculative_brain_side_effects import (
        CONV,
        USER,
        _intelligence,
    )
    from tests.services.test_speculative_brain_side_effects import ORG as BRAIN_ORG

    seen: list[Any] = []

    def spy(mode, tier, **kwargs):
        seen.append(kwargs)
        raise _Stop

    state_service = MagicMock()
    state_service.get_task_state = AsyncMock(side_effect=RuntimeError("read failed"))
    intel = _intelligence()
    with (
        patch("app.services.conversation_state_service.get_conversation_state_service", return_value=state_service),
        patch("app.services.conversation_tier.spoken_mode_for_turn", spy),
        patch("app.services.mcp_client_service.get_mcp_client_service") as mcp_svc,
        patch("app.services.chat_turn_cancel_service.is_stop_requested", return_value=False),
    ):
        mcp_svc.return_value.get_enabled_tools_for_org = AsyncMock(return_value=[])
        with pytest.raises(_Stop):
            async for _event in intel.execute_task_streaming(
                org_id=BRAIN_ORG,
                user_id=USER,
                query=REWRITE,
                mode="fast",
                conversation_id=CONV,
                client=MagicMock(),
                spoken_mode=True,
                voice_lane="small",
                model_override=SMALL_MODEL,
            ):
                pass
    assert seen and seen[0]["task_state"] is None
    assert state_service.get_task_state.await_args.kwargs.get("strict") is True
