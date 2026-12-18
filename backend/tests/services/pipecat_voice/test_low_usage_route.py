"""Low-usage route prototype (voice_low_usage_route_v1, default off).

Pure lane decisions, the small-lane fallback wrapper, the brain's mode rule,
and the confirmed-turn wiring: flag off is today's call; flag on answers
phrase-bank turns without the brain, runs content-only turns on the small
model with a compact context, never adopts a run made for another lane, and
never runs a turn twice on cancellation or reconnect.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pipecat.frames.frames import AggregatedTextFrame

from app.config import MODEL_TIERS
from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from app.services.conversation_tier import (
    classify_conversation_tier,
    spoken_mode_for_turn,
)
from app.services.intent_gateway import GatewayDecision
from app.services.pipecat_voice import low_usage_route as lur
from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService
from app.services.pipecat_voice.speculative_generation import (
    SpeculativeGenerationCoordinator,
    start_speculative_run,
)
from app.services.pipecat_voice.voice_turn_usage import TurnUsage
from tests.services.pipecat_voice.speculation_helpers import (
    adoptable,
    confirmed_turn_sees_matching_versions,
    state_reads_return_nothing,
)

pytestmark = pytest.mark.usefixtures("scripted_voice_external_sources")

SMALL_MODEL = MODEL_TIERS["low"]["openai"]
REWRITE = (
    "Please rewrite this welcome note in a warmer tone: Welcome to the team, Alex."
)
REWRITE_ANSWER = "Welcome aboard, Alex! We're so glad you're here."


def _decide(
    text: str, history: list[dict[str, Any]] | None = None, *, pending: bool = False
) -> lur.LaneDecision:
    return lur.decide_lane(
        text,
        history,
        tier=classify_conversation_tier(text, history=history),
        has_pending=pending,
    )


# ---------------------------------------------------------------- decisions --
@pytest.mark.parametrize(
    ("text", "lane", "reason"),
    [
        ("thanks", lur.LOCAL, "phrase_bank"),
        ("Hello!", lur.LOCAL, "phrase_bank"),
        (REWRITE, lur.SMALL, "content_request"),
        ("Explain what a cohort analysis is.", lur.SMALL, "content_request"),
        (
            "Draft a short thank-you note to a customer for their feedback.",
            lur.SMALL,
            "content_request",
        ),
        (
            "Summarize this in one sentence: our offsite moved to Friday.",
            lur.SMALL,
            "content_request",
        ),
        ("Send that email to Sarah.", lur.CURRENT, "action"),
        ("Draft the email and send it to Sarah.", lur.CURRENT, "action"),
        ("How many deals closed last month in HubSpot?", lur.CURRENT, "named_app"),
        ("What is our churn rate?", lur.CURRENT, "business_data"),
        ("What is on my calendar?", lur.CURRENT, "business_data"),
        ("Can you translate good morning into Spanish?", lur.CURRENT, "multilingual"),
        ("¿Puedes resumir esto en una frase?", lur.CURRENT, "multilingual"),
        ("Explain what happened in the news today.", lur.CURRENT, "needs_grounding"),
        (
            "Explain whether this contract clause is enforceable.",
            lur.CURRENT,
            "high_stakes",
        ),
        (
            "Tell me a joke",
            lur.SMALL,
            "content_request",
        ),  # never the "Ha, fair enough." bank line
    ],
)
def test_lane_table(text, lane, reason):
    decision = _decide(text)
    assert (decision.lane, decision.reason) == (lane, reason), decision


def test_anything_pending_keeps_todays_path():
    assert _decide(REWRITE, pending=True) == lur.LaneDecision(
        lur.CURRENT, "pending_state"
    )
    assert _decide("thanks", pending=True).lane == lur.CURRENT


def test_short_ambiguous_or_continuing_turns_keep_todays_path():
    history = [
        {"role": "user", "content": "Give me two subject lines."},
        {"role": "assistant", "content": "Here are two. Which one do you like?"},
    ]
    assert _decide("No, the other one.", history).lane == lur.CURRENT
    assert _decide("yes", history).lane == lur.CURRENT


def test_a_revision_of_a_content_answer_stays_on_the_small_lane():
    history = [
        {"role": "user", "content": REWRITE},
        {"role": "assistant", "content": REWRITE_ANSWER},
    ]
    assert _decide("Actually make it shorter.", history) == lur.LaneDecision(
        lur.SMALL, "content_revision"
    )
    # The same words after a business read revise grounded work: today's path.
    grounded = [
        {"role": "user", "content": "What is our churn rate?"},
        {"role": "assistant", "content": "4%."},
    ]
    assert _decide("Actually make it shorter.", grounded).lane == lur.CURRENT


def test_compact_history_keeps_the_last_two_exchanges_bounded():
    history = [
        {
            "role": "user" if i % 2 == 0 else "assistant",
            "content": f"m{i} " + "x" * 2000,
        }
        for i in range(10)
    ]
    compact = lur.compact_history(history)
    assert [m["content"][:3] for m in compact] == ["m6 ", "m7 ", "m8 ", "m9 "]
    assert all(len(m["content"]) <= lur.SMALL_LANE_MESSAGE_CHARS for m in compact)
    assert [m["role"] for m in compact] == ["user", "assistant", "user", "assistant"]


def test_overrides_pin_fast_mode_and_the_small_model_only_on_the_small_lane():
    assert lur.brain_overrides(lur.LaneDecision(lur.SMALL, "x")) == {
        "mode": "fast",
        "model_override": SMALL_MODEL,
        "voice_lane": "small",
    }
    assert lur.brain_overrides(lur.LaneDecision(lur.CURRENT, "x")) == {}
    assert (
        lur.adoption_tier("medium", lur.LaneDecision(lur.SMALL, "x")) == "medium|small"
    )
    assert lur.adoption_tier("medium", None) == "medium"


# ------------------------------------------------------------ brain mode rule --
def test_brain_keeps_fast_mode_for_the_small_lane_only_with_nothing_pending():
    assert spoken_mode_for_turn(
        "fast", "deep", spoken_mode=True, voice_lane="small", task_state={}
    ) == ("fast", True)
    pending = {"pending_action": {"id": "pa-1", "status": "awaiting_user"}}
    assert spoken_mode_for_turn(
        "fast", "deep", spoken_mode=True, voice_lane="small", task_state=pending
    ) == (
        "agent",
        False,
    )
    # No lane, or text chat: exactly the old upgrade.
    assert spoken_mode_for_turn("fast", "deep", spoken_mode=True) == ("agent", False)
    assert spoken_mode_for_turn(
        "fast", "deep", spoken_mode=False, voice_lane="small"
    ) == ("fast", False)


# ---------------------------------------------------------- fallback wrapper --
def _delta(text: str) -> AssistantStreamEvent:
    return AssistantStreamEvent(sse_type="text-delta", payload={"delta": text})


async def _collect(stream) -> list[Any]:
    return [event async for event in stream]


@pytest.mark.asyncio
async def test_small_lane_falls_back_once_when_it_fails_before_answering():
    reasons: list[str] = []

    async def small():
        raise RuntimeError("policy refused the small model")
        yield  # pragma: no cover

    async def current():
        yield _delta("From the current path.")

    events = await _collect(
        lur.small_lane_events(small, current, on_fallback=reasons.append)
    )
    assert [e.payload["delta"] for e in events] == ["From the current path."]
    assert reasons == ["error:RuntimeError"]


@pytest.mark.asyncio
async def test_small_lane_falls_back_when_it_reaches_for_a_tool_first():
    reasons: list[str] = []

    async def small():
        yield AssistantStreamEvent(
            sse_type="tool-input-available",
            payload={"toolCallId": "c", "toolName": "crm"},
        )
        yield _delta("never used")

    async def current():
        yield _delta("Answered on the current path.")

    events = await _collect(
        lur.small_lane_events(small, current, on_fallback=reasons.append)
    )
    assert [getattr(e, "sse_type", "") for e in events] == ["text-delta"]
    assert events[0].payload["delta"] == "Answered on the current path."
    assert reasons == ["tool_requested"]


@pytest.mark.asyncio
async def test_small_lane_never_restarts_after_answer_text():
    current = MagicMock(
        side_effect=AssertionError("must not restart after an answer was heard")
    )

    async def small():
        yield _delta("Half an answer")
        raise RuntimeError("stream broke")

    seen: list[Any] = []
    with pytest.raises(RuntimeError):
        async for event in lur.small_lane_events(small, current):
            seen.append(event)
    assert len(seen) == 1


# -------------------------------------------------------- confirmed-turn wiring --
class _Context:
    def __init__(self, messages: list[dict[str, Any]]):
        self._messages = messages

    def get_messages(self) -> list[dict[str, Any]]:
        return list(self._messages)


class _Brain:
    """execute_task_streaming stand-in that records every call's kwargs."""

    def __init__(
        self,
        answer: str = "Done.",
        *,
        fail_small: bool = False,
        hold: asyncio.Event | None = None,
    ):
        self.calls: list[dict[str, Any]] = []
        self.answer = answer
        self.fail_small = fail_small
        self.hold = hold

    def execute_task_streaming(self, **kwargs: Any):
        self.calls.append(kwargs)
        return self._events(kwargs)

    async def _events(self, kwargs: dict[str, Any]):
        if self.fail_small and kwargs.get("voice_lane") == "small":
            raise RuntimeError("model not allowed by policy")
        yield _delta(self.answer)
        if self.hold is not None:
            await self.hold.wait()
        yield AssistantStreamComplete(
            full_content=self.answer, tool_results=[], react_result=None, model="stub"
        )


def _service(
    settings: Any, coordinator: SpeculativeGenerationCoordinator | None = None
):
    service = GravitreCognitiveLLMService(
        app_settings=settings,
        org_id="00000000-0000-4000-8000-000000000001",
        user_id="00000000-0000-4000-8000-000000000002",
        speculative_coordinator=coordinator,
    )
    spoken: list[str] = []

    async def push_frame(frame: Any, *_a: Any, **_k: Any) -> None:
        if isinstance(frame, AggregatedTextFrame):
            spoken.append(frame.text)

    async def push_llm_text(text: str) -> None:
        spoken.append(text)

    service.push_frame = AsyncMock(side_effect=push_frame)
    service._push_llm_text = AsyncMock(side_effect=push_llm_text)
    service.start_ttfb_metrics = AsyncMock()
    service.stop_ttfb_metrics = AsyncMock()
    service._turn_usage = TurnUsage()
    return service, spoken


ON = SimpleNamespace(voice_low_usage_route_v1=True)
OFF = SimpleNamespace(voice_low_usage_route_v1=False)


_REAL_GATE = object()
_REAL_GATE_METHOD = GravitreCognitiveLLMService._small_lane_block_reason


@pytest.fixture(autouse=True)
def _small_lane_gate_allows():
    """Wiring tests run with the agent/policy gate open unless they say otherwise."""
    with patch.object(
        GravitreCognitiveLLMService, "_small_lane_block_reason", AsyncMock(return_value=None)
    ):
        yield


async def _turn(
    service: GravitreCognitiveLLMService,
    brain: _Brain,
    messages: list[dict[str, Any]],
    *,
    gate: Any = None,
) -> None:
    """One confirmed turn. ``gate`` stubs the small-lane agent/policy gate
    (None: allowed); pass ``_REAL_GATE`` to run the real one."""
    with (
        state_reads_return_nothing(),
        patch(
            "app.operators.agent_intelligence.get_agent_intelligence",
            return_value=brain,
        ),
        patch.object(
            GravitreCognitiveLLMService,
            "_small_lane_block_reason",
            _REAL_GATE_METHOD if gate is _REAL_GATE else AsyncMock(return_value=gate),
        ),
    ):
        await service._run_gravitre_turn(_Context(messages))


@pytest.mark.asyncio
async def test_flag_off_is_todays_call_for_every_lane_shape():
    for text in (REWRITE, "thanks"):
        brain = _Brain()
        service, _spoken = _service(OFF)
        await _turn(service, brain, [{"role": "user", "content": text}])
        assert len(brain.calls) == 1
        call = brain.calls[0]
        assert "voice_lane" not in call and "model_override" not in call
        assert call["mode"] in {"fast", "standard", "agent"}
        assert service._turn_usage.lane == "current"


@pytest.mark.asyncio
async def test_small_lane_runs_the_brain_once_in_fast_mode_on_the_small_model_with_compact_context():
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"earlier {i}"}
        for i in range(8)
    ]
    brain = _Brain(REWRITE_ANSWER)
    service, spoken = _service(ON)
    await _turn(service, brain, [*history, {"role": "user", "content": REWRITE}])
    assert len(brain.calls) == 1
    call = brain.calls[0]
    assert (call["mode"], call["model_override"], call["voice_lane"]) == (
        "fast",
        SMALL_MODEL,
        "small",
    )
    assert call["history_summary"] is None
    assert len(call["conversation_history"] or []) <= lur.SMALL_LANE_HISTORY_MESSAGES
    assert any("Alex" in s for s in spoken)
    assert (service._turn_usage.lane, service._turn_usage.lane_reason) == (
        "small",
        "content_request",
    )


@pytest.mark.asyncio
async def test_a_revision_keeps_the_answer_it_revises_in_context():
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"older {i}"}
        for i in range(10)
    ]
    history += [
        {"role": "user", "content": REWRITE},
        {"role": "assistant", "content": REWRITE_ANSWER},
    ]
    brain = _Brain("Welcome aboard, Alex!")
    service, _spoken = _service(ON)
    await _turn(
        service,
        brain,
        [*history, {"role": "user", "content": "Actually make it shorter."}],
    )
    assert len(brain.calls) == 1
    contents = [m["content"] for m in brain.calls[0]["conversation_history"]]
    assert REWRITE in contents and REWRITE_ANSWER in contents
    assert service._turn_usage.lane_reason == "content_revision"


@pytest.mark.asyncio
async def test_small_lane_failure_falls_back_to_todays_call_once():
    brain = _Brain("Here it is.", fail_small=True)
    service, spoken = _service(ON)
    await _turn(service, brain, [{"role": "user", "content": REWRITE}])
    assert [c.get("voice_lane") for c in brain.calls] == ["small", None]
    assert brain.calls[1]["mode"] != "fast" or "model_override" not in brain.calls[1]
    assert sum("Here it is" in s for s in spoken) == 1
    assert service._turn_usage.lane_fallbacks == 1


def _gateway(answer: str | None, category: str = "thanks"):
    if answer is None:
        decision = GatewayDecision(action="fallthrough", reason="below_threshold")
    else:
        decision = GatewayDecision(
            action="shortcut",
            reason="candidate_accepted",
            candidate_id="phrase_bank",
            confidence=0.93,
            answer=answer,
            extras={"category": category},
        )
    return AsyncMock(return_value=decision)


@pytest.mark.asyncio
async def test_local_lane_speaks_the_gateway_answer_without_the_brain():
    brain = _Brain()
    service, spoken = _service(ON)
    gateway = _gateway("You're welcome.")
    with (
        patch("app.services.intent_gateway.evaluate_intent_gateway", gateway),
        patch("app.workflows.repository.get_supabase_client", return_value=object()),
    ):
        await _turn(service, brain, [{"role": "user", "content": "thanks"}])
    assert brain.calls == []
    assert any("welcome" in s.lower() for s in spoken)
    assert gateway.await_args.args[0].spoken_mode is True
    assert service._turn_usage.model_calls == 0 and service._turn_usage.lane == "local"


@pytest.mark.asyncio
async def test_local_lane_declined_by_the_gateway_takes_todays_path():
    for gateway in (_gateway(None), _gateway("Ha, fair enough.", category="banter")):
        brain = _Brain("You're welcome!")
        service, _spoken = _service(ON)
        with (
            patch("app.services.intent_gateway.evaluate_intent_gateway", gateway),
            patch(
                "app.workflows.repository.get_supabase_client", return_value=object()
            ),
        ):
            await _turn(service, brain, [{"role": "user", "content": "thanks"}])
        assert len(brain.calls) == 1 and "voice_lane" not in brain.calls[0]
        assert service._turn_usage.lane_reason == "gateway_declined"


@pytest.mark.asyncio
async def test_a_speculative_run_made_for_another_lane_is_never_adopted():
    coordinator = SpeculativeGenerationCoordinator()

    async def runner():
        yield _delta("Speculated on the current path.")

    run = start_speculative_run(
        text=REWRITE, runner=runner, create_task=asyncio.ensure_future
    )
    run.lane = "current"
    coordinator.set_run(adoptable(run))
    await run.task
    brain = _Brain(REWRITE_ANSWER)
    service, spoken = _service(ON, coordinator)
    with (
        confirmed_turn_sees_matching_versions(),
        patch(
            "app.operators.agent_intelligence.get_agent_intelligence",
            return_value=brain,
        ),
    ):
        await service._run_gravitre_turn(
            _Context([{"role": "user", "content": REWRITE}])
        )
    assert run.outcome == "discarded"
    assert len(brain.calls) == 1 and brain.calls[0]["voice_lane"] == "small"
    assert not any("Speculated" in s for s in spoken)


@pytest.mark.asyncio
async def test_a_speculative_run_made_for_the_same_lane_is_adopted_without_a_second_call():
    coordinator = SpeculativeGenerationCoordinator()

    async def runner():
        yield _delta("Welcome aboard, Alex!")

    run = start_speculative_run(
        text=REWRITE, runner=runner, create_task=asyncio.ensure_future
    )
    run.lane = "small"
    coordinator.set_run(adoptable(run))
    await run.task
    brain = MagicMock()
    brain.execute_task_streaming = MagicMock(
        side_effect=AssertionError("must adopt, not re-run")
    )
    service, spoken = _service(ON, coordinator)
    with (
        confirmed_turn_sees_matching_versions(),
        patch(
            "app.operators.agent_intelligence.get_agent_intelligence",
            return_value=brain,
        ),
    ):
        await service._run_gravitre_turn(
            _Context([{"role": "user", "content": REWRITE}])
        )
    assert run.outcome == "adopted"
    assert any("Alex" in s for s in spoken)


@pytest.mark.asyncio
async def test_a_cancelled_small_lane_turn_is_not_run_again():
    hold = asyncio.Event()
    brain = _Brain("Welcome aboard,", hold=hold)
    service, spoken = _service(ON)
    with (
        state_reads_return_nothing(),
        patch(
            "app.operators.agent_intelligence.get_agent_intelligence",
            return_value=brain,
        ),
    ):
        task = asyncio.create_task(
            service._run_gravitre_turn(_Context([{"role": "user", "content": REWRITE}]))
        )
        for _ in range(200):
            if brain.calls and spoken:
                break
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert len(brain.calls) == 1  # a barge-in is not a failure: no fallback run
    assert service._turn_usage.lane_fallbacks == 0


@pytest.mark.asyncio
async def test_a_request_repeated_after_a_reconnect_runs_once_and_keeps_the_request():
    earlier = [
        {"role": "user", "content": REWRITE},
        {"role": "assistant", "content": "As I said, it's above."},
    ]
    brain = _Brain(REWRITE_ANSWER)
    service, _spoken = _service(ON)
    service.replaced_connection = True
    await _turn(service, brain, [*earlier, {"role": "user", "content": REWRITE}])
    assert len(brain.calls) == 1
    contents = [m["content"] for m in brain.calls[0]["conversation_history"] or []]
    assert "As I said, it's above." not in contents  # the repeat is answered afresh
    assert brain.calls[0]["query"] == REWRITE
