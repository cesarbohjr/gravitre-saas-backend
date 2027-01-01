"""Opening voice must never run a turn, a tool or a CRM answer nobody asked for.

Drives the real UtteranceGateProcessor, TextTurnKickProcessor, Pipecat user
aggregator and GravitreCognitiveLLMService through a Pipecat test pipeline,
against ``FakeSupabase`` seeded with a conversation whose last message is a
CRM question that never got an answer. The brain is a fake that records every
call and every tool it was asked to run; a turn is "run" when it is called.
Synthetic: no Deepgram, no ElevenLabs, no model.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    LLMContextFrame,
    OutputTransportMessageUrgentFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.tests.utils import SleepFrame, run_test
from pipecat.turns.user_start.external_user_turn_start_strategy import (
    ExternalUserTurnStartStrategy,
)
from pipecat.turns.user_stop.external_user_turn_stop_strategy import (
    ExternalUserTurnStopStrategy,
)
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.utils.asyncio.task_manager import TaskManager
from pipecat.utils.base_object import BaseObject

from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from app.services import chat_turn_cancel_service
from app.services.pipecat_voice.backchannel_turn_strategy import BackchannelAwareUserTurnStartStrategy
from app.services.pipecat_voice.cognitive_llm import (
    VOICE_NO_VOLUNTEERED_DATA_NOTE,
    GravitreCognitiveLLMService,
)
from app.services.pipecat_voice.interrupt_reporter import ElevenLabsInterruptReporter
from app.services.pipecat_voice.llm_context_utils import bind_turn_words, messages_from_context, turn_from_context
from app.services.pipecat_voice.speculative_generation import (
    SpeculativeGenerationCoordinator,
)
from app.services.pipecat_voice.speculative_prefetch import SpeculativePrefetchProcessor
from app.services.pipecat_voice.text_turn_kick import TextTurnKickProcessor, TypedTextStopStrategy
from app.services.pipecat_voice.utterance_gate import (
    UtteranceGateProcessor,
    average_word_confidence,
    is_non_utterance,
)
from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession
from tests.support.fake_supabase import FakeSupabase

ORG = "00000000-0000-4000-8000-0000000000a1"
USER = "00000000-0000-4000-8000-0000000000c3"
SETTINGS = SimpleNamespace()
CRM_QUESTION = "How many companies do we have in HubSpot?"
# What the org context could carry if a connector snapshot ever lands in it.
TURN_SETTLE_S = 0.8
PROMPT_WITH_CRM_STATS = "You are Gravitre.\n## Current Business Context\n- HubSpot: 1,234 companies"


@pytest.fixture
def db(monkeypatch: pytest.MonkeyPatch) -> FakeSupabase:
    client = FakeSupabase()
    monkeypatch.setattr("app.workflows.repository.get_supabase_client", lambda _s: client)
    monkeypatch.setattr(chat_turn_cancel_service, "get_redis_client", lambda _s=None: None)
    monkeypatch.setattr(
        "app.services.shared_turn_preparation.build_turn_system_prompt",
        lambda *_a, **_k: PROMPT_WITH_CRM_STATS,
    )

    async def _no_guard(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr("app.services.shared_turn_preparation.guard_spoken_turn", _no_guard)
    chat_turn_cancel_service._local_stops.clear()
    return client


def _seed_unanswered_crm_question(db: FakeSupabase) -> str:
    conv = db.seed_conversation(org_id=ORG, user_id=USER)
    db.tables.setdefault("conversation_messages", []).extend(
        [
            {"id": "m1", "conversation_id": conv, "role": "user", "content": "Priority account is Acme.", "created_at": "2026-10-07T10:00:00Z"},
            {"id": "m2", "conversation_id": conv, "role": "assistant", "content": "Noted: Acme first.", "created_at": "2026-10-07T10:00:01Z"},
            # Typed before Talk opened; the text turn never answered it.
            {"id": "m3", "conversation_id": conv, "role": "user", "content": CRM_QUESTION, "created_at": "2026-10-07T10:05:00Z"},
        ]
    )
    return conv


class _Brain:
    """Records each brain call; a CRM question in the query would trigger a HubSpot read."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.tool_calls: list[str] = []

    def execute_task_streaming(self, **kwargs: Any):
        self.calls.append(kwargs)
        brain = self

        async def _stream():
            if "hubspot" in str(kwargs.get("query") or "").lower():
                brain.tool_calls.append("hubspot_search_companies")
                yield AssistantStreamEvent(
                    sse_type="tool-input-available",
                    payload={"toolCallId": "t1", "toolName": "hubspot_search_companies"},
                )
            reply = "Hey! What can I help with?"
            yield AssistantStreamEvent(sse_type="text-delta", payload={"delta": reply})
            yield AssistantStreamComplete(full_content=reply, tool_results=[], react_result=None, model="test")

        return _stream()


def _pipeline(conv: str, session: Any = None) -> tuple[Pipeline, GravitreCognitiveLLMService]:
    llm = GravitreCognitiveLLMService(app_settings=SETTINGS, org_id=ORG, user_id=USER, conversation_id=conv)
    llm._persist_completed_voice_turn = lambda **_k: (None, None)  # type: ignore[method-assign]
    params: dict[str, Any] = {
        "user_turn_strategies": UserTurnStrategies(
            start=[ExternalUserTurnStartStrategy()], stop=[ExternalUserTurnStopStrategy()]
        )
    }
    if "empty_user_turn" in getattr(LLMUserAggregatorParams, "__dataclass_fields__", {}):
        params["empty_user_turn"] = None
    user_agg, _assistant_agg = LLMContextAggregatorPair(LLMContext(), user_params=LLMUserAggregatorParams(**params))
    bind_turn_words(user_agg)
    after: list[Any] = []
    if session is not None:  # The stage that ends a reply somebody talks over.
        after = [ElevenLabsInterruptReporter(settings=SETTINGS, voice_session=session)]
        llm._interrupt_reporter = after[0]
        llm._voice_session = lambda: session  # type: ignore[method-assign]
    pipeline = Pipeline(
        [UtteranceGateProcessor(app_settings=SETTINGS, org_id=ORG), TextTurnKickProcessor(), user_agg, llm, *after]
    )
    return pipeline, llm


def _spoken(text: str, *, confidence: float | None = None) -> list[Any]:
    result = None
    if confidence is not None:
        result = {"words": [{"word": w, "confidence": confidence} for w in text.split()]}
    return [
        UserStartedSpeakingFrame(),
        TranscriptionFrame(text=text, user_id="flux", timestamp="", result=result, finalized=True),
        UserStoppedSpeakingFrame(),
        # ExternalUserTurnStopStrategy holds the stop up to 0.5 s for late text.
        SleepFrame(sleep=TURN_SETTLE_S),
    ]


async def _run(conv: str, frames: list[Any]) -> _Brain:
    brain = _Brain()
    pipeline, _llm = _pipeline(conv)
    with patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=brain):
        await run_test(pipeline, frames_to_send=[SleepFrame(sleep=0.05), *frames])
    return brain


@pytest.mark.asyncio
async def test_connect_with_unanswered_crm_question_runs_nothing_until_the_user_speaks(db: FakeSupabase) -> None:
    conv = _seed_unanswered_crm_question(db)
    brain = await _run(conv, [])
    assert brain.calls == [], "opening voice ran a brain turn with no user utterance"
    assert brain.tool_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("noise", ["Uh.", "um", "Hmm...", "mm-hmm", "uh huh", ".", "A"])
async def test_filler_or_noise_transcript_runs_no_turn(db: FakeSupabase, noise: str) -> None:
    conv = _seed_unanswered_crm_question(db)
    brain = await _run(conv, _spoken(noise))
    assert brain.calls == [], f"{noise!r} started a brain turn"
    assert brain.tool_calls == []


@pytest.mark.asyncio
async def test_low_confidence_short_transcript_runs_no_turn(db: FakeSupabase) -> None:
    conv = _seed_unanswered_crm_question(db)
    brain = await _run(conv, _spoken("yeah okay", confidence=0.2))
    assert brain.calls == []


@pytest.mark.asyncio
async def test_first_social_utterance_does_not_answer_the_stale_crm_question(db: FakeSupabase) -> None:
    conv = _seed_unanswered_crm_question(db)
    brain = await _run(conv, _spoken("Hey there", confidence=0.95))

    assert len(brain.calls) == 1
    call = brain.calls[0]
    assert call["query"] == "Hey there"
    history_text = " ".join(m["content"] for m in call["conversation_history"] or [])
    assert CRM_QUESTION not in history_text, "the pre-socket unanswered question was handed to the brain"
    assert [m["content"] for m in call["conversation_history"]] == ["Priority account is Acme.", "Noted: Acme first."]
    assert brain.tool_calls == [], "a connector call ran without the user asking for one"
    assert VOICE_NO_VOLUNTEERED_DATA_NOTE in str(call["assistant_base_prompt"])


@pytest.mark.asyncio
async def test_typed_text_in_this_socket_is_still_answered(db: FakeSupabase) -> None:
    conv = _seed_unanswered_crm_question(db)
    frames = [
        TranscriptionFrame(text=CRM_QUESTION, user_id="browser", timestamp="", finalized=True),
        SleepFrame(sleep=TURN_SETTLE_S),
    ]
    brain = await _run(conv, frames)
    assert len(brain.calls) == 1
    assert brain.calls[0]["query"] == CRM_QUESTION
    assert brain.tool_calls == ["hubspot_search_companies"]


@pytest.mark.asyncio
async def test_context_that_does_not_end_on_a_user_turn_is_not_answered(db: FakeSupabase) -> None:
    conv = _seed_unanswered_crm_question(db)
    llm = GravitreCognitiveLLMService(app_settings=SETTINGS, org_id=ORG, user_id=USER, conversation_id=conv)
    brain = _Brain()
    contexts = [
        # Re-pushed context after a finished turn.
        LLMContext(messages=[{"role": "user", "content": CRM_QUESTION}, {"role": "assistant", "content": "1,234."}]),
        # Pipecat empty-turn recovery note after an unanswered user message.
        LLMContext(messages=[{"role": "user", "content": CRM_QUESTION}, {"role": "developer", "content": "Ask them to repeat."}]),
        LLMContext(messages=[]),
    ]
    with patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=brain):
        for context in contexts:
            await llm._run_gravitre_turn(context)
    assert brain.calls == []


@pytest.mark.asyncio
async def test_provisional_speculation_context_frame_is_not_run(db: FakeSupabase) -> None:
    conv = _seed_unanswered_crm_question(db)
    llm = GravitreCognitiveLLMService(app_settings=SETTINGS, org_id=ORG, user_id=USER, conversation_id=conv)
    pushed: list[Any] = []

    async def _push(frame: Any, direction: Any = FrameDirection.DOWNSTREAM) -> None:
        pushed.append(frame)

    llm.push_frame = _push  # type: ignore[method-assign]
    frame = LLMContextFrame(context=LLMContext(messages=[{"role": "user", "content": CRM_QUESTION}]))
    frame.speculation = True  # type: ignore[attr-defined]
    brain = _Brain()
    with patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=brain):
        await llm.process_frame(frame, FrameDirection.DOWNSTREAM)
    assert brain.calls == []
    assert pushed == []


@pytest.mark.asyncio
async def test_filler_never_starts_a_speculative_run(db: FakeSupabase) -> None:
    conv = _seed_unanswered_crm_question(db)
    coordinator = SpeculativeGenerationCoordinator()
    proc = SpeculativePrefetchProcessor(
        app_settings=SETTINGS,
        org_id=ORG,
        user_id=USER,
        conversation_id=conv,
        min_chars=2,
        speculative_coordinator=coordinator,
    )
    await BaseObject.setup(proc, TaskManager())

    async def _swallow(*_a: Any, **_k: Any) -> None:
        return None

    proc.push_frame = _swallow  # type: ignore[method-assign]
    proc._prefetch = _swallow  # type: ignore[method-assign]
    from pipecat.frames.frames import ProposedUserStoppedSpeakingFrame

    await proc.process_frame(
        InterimTranscriptionFrame(text="um, uh, hmm", user_id="u1", timestamp="", language=None),
        FrameDirection.DOWNSTREAM,
    )
    await proc.process_frame(ProposedUserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    assert coordinator._run is None


def test_durable_seed_drops_only_the_trailing_unanswered_user_turns() -> None:
    drop = GravitreCognitiveLLMService._drop_trailing_unanswered_user_turns
    history = [
        {"role": "user", "content": "a"},
        {"role": "assistant", "content": "b"},
        {"role": "user", "content": "c"},
        {"role": "user", "content": "d"},
    ]
    assert drop(history) == history[:2]
    assert drop(history[:2]) == history[:2]
    assert drop([]) == []


@pytest.mark.parametrize(
    "text",
    ["", "  ", "...", "Uh.", "um", "Ummm", "hmm", "Hmmm...", "mm", "mhm", "mm-hmm", "uh huh", "uh-huh", "er", "ah", "oh", "a", "um, uh"],
)
def test_non_utterances(text: str) -> None:
    assert is_non_utterance(text)


@pytest.mark.parametrize(
    "text",
    ["hey", "Hi.", "yes", "no", "5", "huh?", "okay", "How many companies do we have?", "um, how many deals closed"],
)
def test_real_utterances(text: str) -> None:
    assert not is_non_utterance(text)


def test_confidence_floor_applies_to_short_transcripts_only() -> None:
    assert is_non_utterance("yeah okay", confidence=0.2)
    assert not is_non_utterance("yeah okay", confidence=0.9)
    assert not is_non_utterance("pull up the latest pipeline numbers please", confidence=0.2)
    assert average_word_confidence({"words": [{"confidence": 0.2}, {"confidence": 0.4}]}) == pytest.approx(0.3)
    assert average_word_confidence(None) is None


def test_messages_from_context_requires_a_trailing_user_turn() -> None:
    ctx = LLMContext(messages=[{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}])
    assert messages_from_context(ctx) == ("", [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}])
    ctx = LLMContext(messages=[{"role": "assistant", "content": "a"}, {"role": "user", "content": "q"}])
    assert messages_from_context(ctx) == ("q", [{"role": "assistant", "content": "a"}])


def test_gate_is_wired_ahead_of_every_transcript_reader_and_silence_is_never_answered() -> None:
    import inspect

    from app.services.pipecat_voice import pipeline as pipeline_module

    source = inspect.getsource(pipeline_module.build_pipecat_voice_task)
    listing = source[source.index("pipeline = Pipeline(") :]
    gate = listing.index("UtteranceGateProcessor(")
    assert listing.index("stt,") < gate < listing.index("TranscriptRelayProcessor(")
    assert gate < listing.index("speculative,") < listing.index("user_agg,")
    assert 'user_params_kwargs["empty_user_turn"] = None' in source


async def _seconds_to_answer(frames: list[Any], *, wait_for_more: float = 0.5) -> float:
    """From the words reaching the turn strategy the product uses to the brain being asked."""
    from app.services.pipecat_voice.text_turn_kick import TypedTextStopStrategy

    asked: list[float] = []
    loop = asyncio.get_running_loop()

    class _Clocked(_Brain):
        def execute_task_streaming(self, **kwargs: Any):
            asked.append(loop.time())
            return super().execute_task_streaming(**kwargs)

    with patch(f"{__name__}.ExternalUserTurnStopStrategy", lambda: TypedTextStopStrategy(timeout=wait_for_more)):
        pipeline, _llm = _pipeline(str(uuid.uuid4()))
    sent: list[float] = []

    class _Sent(FrameProcessor):
        async def process_frame(self, frame: Any, direction: FrameDirection) -> None:
            await super().process_frame(frame, direction)
            if isinstance(frame, TranscriptionFrame):
                sent.append(loop.time())
            await self.push_frame(frame, direction)

    with patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=_Clocked()):
        await run_test(Pipeline([_Sent(), pipeline]), frames_to_send=[SleepFrame(sleep=0.05), *frames, SleepFrame(sleep=TURN_SETTLE_S + wait_for_more)])
    assert len(asked) == 1, "the words were not answered exactly once"
    return asked[0] - sent[-1]


@pytest.mark.asyncio
async def test_typed_words_are_answered_without_waiting_for_more(db: FakeSupabase) -> None:
    typed = [TranscriptionFrame(text="Hey there", user_id="browser", timestamp="", finalized=True)]
    await _seconds_to_answer(typed)  # The first turn of a process is slower, whatever it waits for.
    assert await _seconds_to_answer(typed, wait_for_more=3.0) < 0.4


@pytest.mark.asyncio
async def test_words_heard_after_the_stop_still_wait_for_the_rest(db: FakeSupabase) -> None:
    late = [UserStartedSpeakingFrame(), UserStoppedSpeakingFrame(), SleepFrame(sleep=0.05),
            TranscriptionFrame(text="Hey there", user_id="flux", timestamp="", finalized=True)]
    assert await _seconds_to_answer(late) >= 0.4


def _typed(text: str) -> TranscriptionFrame:
    return TranscriptionFrame(text=text, user_id="browser", timestamp="", finalized=True)


def _flux(text: str) -> TranscriptionFrame:
    return TranscriptionFrame(text=text, user_id="flux", timestamp="", finalized=True)


async def _asked(frames: list[Any], *, session: Any = None, before: Any = None, told: list[dict] | None = None,
                 cut: list[Any] | None = None) -> list[str]:
    """What the brain was asked, one entry a turn, with the turn strategies the product uses."""
    brain, start = _Brain(), BackchannelAwareUserTurnStartStrategy(gravitre_settings=SETTINGS, voice_session=session)
    with (patch(f"{__name__}.ExternalUserTurnStopStrategy", TypedTextStopStrategy),
          patch(f"{__name__}.ExternalUserTurnStartStrategy", lambda: start)):
        pipeline, llm = _pipeline(str(uuid.uuid4()))
    if session is not None:
        llm._voice_session = lambda: session  # type: ignore[method-assign]
    if before:
        before(start)
    with patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=brain):
        down, _up = await run_test(pipeline, frames_to_send=[SleepFrame(sleep=0.05), *frames, SleepFrame(sleep=TURN_SETTLE_S)])
    if told is not None:
        told += [f.message for f in down if isinstance(f, OutputTransportMessageUrgentFrame) and str(f.message.get("type")).startswith("assistant_turn.")]
    if cut is not None:
        cut += [f for f in down if isinstance(f, InterruptionFrame)]
    return [str(c["query"]) for c in brain.calls]


@pytest.mark.asyncio
async def test_lines_typed_together_are_each_answered(db: FakeSupabase) -> None:
    asked = await _asked([_typed("What is waiting for me?"), _typed("Which tickets are late?"), SleepFrame(sleep=0.3), _typed("Who is on call today?")])
    assert asked == ["What is waiting for me?", "Which tickets are late?", "Who is on call today?"]


@pytest.mark.asyncio
async def test_someone_who_cut_in_can_cut_in_again(db: FakeSupabase) -> None:
    """The final words cut the assistant off while the end of their turn is right behind them. Both must arrive."""
    def cut_in(words: str) -> list[Any]:
        return [BotStartedSpeakingFrame(), SleepFrame(sleep=0.05), ProposedUserStartedSpeakingFrame(), SleepFrame(sleep=0.05),
                InterimTranscriptionFrame(text=words, user_id="flux", timestamp=""), SleepFrame(sleep=0.05),
                _flux(words), ProposedUserStoppedSpeakingFrame(), SleepFrame(sleep=0.3)]

    cut: list[Any] = []
    assert await _asked([*cut_in("Yes start it"), *cut_in("Use Tuesday")], session=VoicePipelineSession(), cut=cut) == ["Yes start it", "Use Tuesday"]
    assert len(cut) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(("stalls", "first", "then", "answered"), [
    (0.0, "Yes start it", None, ["Yes start it"]),
    (0.7, "Yes start it", None, ["Yes start it"]),
    (0.3, "Yes start it", "and tell Sam please", ["Yes start it", "tell Sam"]),
    (0.3, "Yes go ahead", "send it", ["send it"]),
    (0.3, "cancel it", "Which tickets need me?", ["Which tickets need me?"]),
    (0.0, "cancel it", "and tell Sam please", ["tell Sam please"]),  # Cut off while it was being answered.
])
async def test_cutting_in_ends_the_old_reply_and_never_the_new_turn(
    db: FakeSupabase, stalls: float, first: str, then: str | None, answered: list[str]) -> None:
    """The new turn starts on the same instant the old reply is cut off. The stop must reach the old one only, even when it is handled
    late, and what they said isn't lost when they speak again before that."""
    session, works, late = VoicePipelineSession(), [], asyncio.Event()
    bind = session.bind_turn_work
    session.bind_turn_work = lambda work: (works.append(work), bind(work))  # type: ignore[method-assign]

    class _Slow(_Brain):
        def execute_task_streaming(self, **kwargs: Any):
            first, inner = not self.calls, super().execute_task_streaming(**kwargs)

            async def _stream():
                async for event in inner:
                    yield event
                    if first:
                        await late.wait()  # Still being answered when they cut in.
            return _stream()

    with (patch(f"{__name__}.ExternalUserTurnStopStrategy", TypedTextStopStrategy),
          patch(f"{__name__}.ExternalUserTurnStartStrategy", lambda: BackchannelAwareUserTurnStartStrategy(gravitre_settings=SETTINGS, voice_session=session))):
        pipeline, llm = _pipeline(str(uuid.uuid4()), session)
    handle = llm._interrupt_reporter._process

    async def _late(frame: Any, direction: FrameDirection) -> None:
        if isinstance(frame, InterruptionFrame) and direction == FrameDirection.DOWNSTREAM:
            await asyncio.sleep(stalls)
        await handle(frame, direction)

    llm._interrupt_reporter._process = _late
    more = [SleepFrame(sleep=0.1), ProposedUserStartedSpeakingFrame(), SleepFrame(sleep=0.05), InterimTranscriptionFrame(text=then, user_id="flux", timestamp=""),
            SleepFrame(sleep=0.05), _flux(then), ProposedUserStoppedSpeakingFrame()] if then else []
    checked: list[str] = []

    async def _which_draft(text: str) -> None:
        checked.append(text)

    llm._approval_expectation_for_yes = _which_draft  # type: ignore[method-assign]
    brain, said, order = _Slow(), [], []
    speak = llm._speak_narration_now

    async def _speak(text: str, **kwargs: Any) -> Any:
        said.append(text)
        return await speak(text, **kwargs)

    async def _withdraw(_only: set[str] | None = None) -> dict[str, Any]:
        order.append(len(brain.calls))
        if not stalls and len(order) == 1:
            await asyncio.sleep(5)
        return {"params": {"action": "messages.send"}}

    llm._speak_narration_now = _speak  # type: ignore[method-assign]
    llm._withdraw_pending_write = _withdraw  # type: ignore[method-assign]
    if first == "cancel it" and not stalls:
        llm._interrupt_intents_enabled = lambda: True  # type: ignore[method-assign]
    sent = [{"action": "gmail.messages.send", "status": "completed", "started_at": time.monotonic()}]
    with (patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=brain),
          patch("app.services.voice_barge_in_write.write_effects_since", side_effect=lambda _o, _c, since: [e for e in sent if e["started_at"] + 0.3 >= since])):
        await run_test(pipeline, frames_to_send=[
            SleepFrame(sleep=0.05), _typed("Which tickets are late?"), SleepFrame(sleep=0.4),
            ProposedUserStartedSpeakingFrame(), SleepFrame(sleep=0.05), InterimTranscriptionFrame(text=first, user_id="flux", timestamp=""),
            SleepFrame(sleep=0.05), _flux(first), ProposedUserStoppedSpeakingFrame(), *more, SleepFrame(sleep=TURN_SETTLE_S + 2 * stalls)])
    last = str(brain.calls[-1]["query"])
    assert all(words in last for words in answered) and "cancel" not in last
    # A go-ahead is always tied to the draft they heard, also after one that was cut off.
    if then:
        assert checked == (["send it"] if then == "send it" else [])
    assert works[0].cancelled and not works[-1].cancelled and len(works) == (3 if first == "cancel it" and not stalls else 2)
    if first == "cancel it":
        # Nobody had answered the cancel, so the next answer starts with it: the draft is withdrawn before anything new runs, and what
        # had gone out is said, never "nothing had been sent".
        assert order == ([1] if stalls else [1, 1]) and len(said) == 1 and "can't confirm" in said[0] and "Nothing had been sent" not in said[0]
        assert said[0] in brain.calls[-1]["assistant_base_prompt"] and llm._open_cancel_since is None
    else:
        assert not order


@pytest.mark.asyncio
async def test_the_same_line_twice_never_joins_the_next_question(db: FakeSupabase) -> None:
    asked = await _asked([_typed("Which tickets are late?"), _typed("Which tickets are late?"), SleepFrame(sleep=0.3), _typed("Who is on call today?")])
    assert set(asked) == {"Which tickets are late?", "Who is on call today?"} and asked[-1] == "Who is on call today?"


@pytest.mark.asyncio
@pytest.mark.parametrize("gap", [0.0, 0.3, 1.2])
async def test_a_line_typed_while_speaking_leaves_the_spoken_request_whole(db: FakeSupabase, gap: float) -> None:
    asked = await _asked([
        ProposedUserStartedSpeakingFrame(), SleepFrame(sleep=0.05), InterimTranscriptionFrame(text="email sarah", user_id="flux", timestamp=""),
        SleepFrame(sleep=0.05), _typed("Which tickets are late?"), SleepFrame(sleep=gap), _flux("Email Sarah the deck"),
        ProposedUserStoppedSpeakingFrame(), SleepFrame(sleep=TURN_SETTLE_S), _typed("Who is on call today?")])
    assert asked == ["Which tickets are late?", "Email Sarah the deck", "Who is on call today?"]


@pytest.mark.asyncio
async def test_a_murmur_cut_across_by_a_typed_line_is_not_a_question(db: FakeSupabase) -> None:
    asked = await _asked([ProposedUserStartedSpeakingFrame(), SleepFrame(sleep=0.05), _typed("Which tickets are late?"), SleepFrame(sleep=0.2),
                          _flux("got it"), ProposedUserStoppedSpeakingFrame(), SleepFrame(sleep=TURN_SETTLE_S), _typed("Who is on call today?")])
    assert asked == ["Which tickets are late?", "Who is on call today?"]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["yes", "okay", "Which tickets are late?"])
@pytest.mark.parametrize("held", ["_held_thinking", "_held_speech_stop", "_held_pause", "_held_aside", "_held_wordless"])
async def test_a_typed_answer_is_never_taken_for_a_murmur(db: FakeSupabase, answer: str, held: str) -> None:
    def murmured(start: Any) -> None:  # "okay", said while the assistant was thinking.
        start._held_turn, start._held_text = True, "okay"
        setattr(start, held, True)

    assert await _asked([_typed(answer)], before=murmured) == [answer]


@pytest.mark.asyncio
async def test_the_bots_own_words_typed_back_are_an_answer_and_heard_back_are_an_echo(db: FakeSupabase) -> None:
    words, told = "start the goal reduce SLA breaches by 20 percent this quarter", []
    session = VoicePipelineSession()
    session.note_bot_speech(f"Do you want me to {words}?")
    assert await _asked([_typed(words)], session=session, told=told) == [words]
    assert [(m["type"], m["user_text"]) for m in told] == [("assistant_turn.complete", words)] and session.typed_lines == []
    # The same words from the microphone are the bot's own voice. The page is told not to wait for an answer.
    context, frames = LLMContext([{"role": "user", "content": words}]), []
    _pipe, llm = _pipeline(str(uuid.uuid4()))
    llm._voice_session = lambda: session  # type: ignore[method-assign]
    llm.push_frame = AsyncMock(side_effect=lambda f, *_a, **_k: frames.append(f))  # type: ignore[method-assign]
    frame = LLMContextFrame(context=context)
    frame.gravitre_asked = words
    await llm.process_frame(frame, FrameDirection.DOWNSTREAM)
    assert [f.message for f in frames if isinstance(f, OutputTransportMessageUrgentFrame)] == [{"type": "assistant_turn.ended", "user_text": words}]


@pytest.mark.asyncio
@pytest.mark.parametrize("said,stops", [("Stop, cancel it", True), ("Email Sarah the deck", False)])
async def test_a_stop_said_across_a_typed_line_stops_the_work_at_once(db: FakeSupabase, said: str, stops: bool) -> None:
    session = VoicePipelineSession()
    session.cancel_turn_work = MagicMock()  # type: ignore[method-assign]
    await _asked([ProposedUserStartedSpeakingFrame(), SleepFrame(sleep=0.05), _typed("Which tickets are late?"), SleepFrame(sleep=0.2),
                  _flux(said), ProposedUserStoppedSpeakingFrame()],
                 session=session, before=lambda start: setattr(start, "_assistant_thinking", lambda: True))
    assert session.cancel_turn_work.called is stops


def test_a_turn_answers_the_words_it_was_started_for() -> None:
    first, second, reply = ({"role": "user", "content": "One?"}, {"role": "user", "content": "Two?"}, {"role": "assistant", "content": "First answer."})
    assert turn_from_context(LLMContext([first, second]), "One?") == ("One?", [])
    assert turn_from_context(LLMContext([first, second]), "Two?") == ("Two?", [first])
    assert turn_from_context(LLMContext([first, second, reply]), "Two?") == ("Two?", [first, reply])
    assert turn_from_context(LLMContext([first, reply]), None) == ("", [first, reply])


@pytest.mark.parametrize("words", ["yes", "send it", "yes send the email", "Yes, please send the email.", "looks good, send it", "go ahead", "looks good send it",
                                   "approve it", "confirm", "yes start it", "ok do it", "sure, go ahead", "Yes, how is my goal?", "email Sarah the deck", "no"])
def test_whatever_can_approve_a_draft_is_tied_to_the_one_they_heard(words: str) -> None:
    """If the approval rules would accept the words, Voice must first check which draft was read back."""
    from app.services.pipecat_voice.cognitive_llm import says_go_ahead
    from app.services.spoken_write_approval import classify_spoken_write_approval

    draft = {"pending_task": {"type": "connector_write", "status": "awaiting_confirm", "params": {
        "integration": "slack", "action": "chat.post_message", "approval_action_id": "draft-2", "pending_action_id": "draft-2"}}}
    accepted = classify_spoken_write_approval(words, task_state=draft)
    if accepted.invoke_allowed or accepted.decision == "confirm":
        assert says_go_ahead(words)
    assert says_go_ahead(words) == (words not in {"yes start it", "Yes, how is my goal?", "email Sarah the deck", "no"})


@pytest.mark.asyncio
async def test_a_cancel_on_a_new_connection_reaches_back_to_the_old_ones_work(db: FakeSupabase) -> None:
    """Cut off before it is answered, a cancel is still open: with no turn before it, and with an older connection's start."""
    for older in (None, 5.0):
        _, llm = _pipeline(str(uuid.uuid4()))

        async def _cut_off(_since: float | None) -> str:
            raise asyncio.CancelledError

        llm._report_cancelled = _cut_off  # type: ignore[method-assign]
        with patch("app.services.pipecat_voice.voice_connection_recovery.cancel_superseded_work", return_value=older), pytest.raises(asyncio.CancelledError):
            await llm._answer_task_cancel("cancel it", since=None if older is None else 50.0)
        assert llm._open_cancel_since is not None and (older is None or llm._open_cancel_since == older)
        assert not llm._active_user_text  # Never joined to the next request.


@pytest.mark.asyncio
@pytest.mark.parametrize(("when_said", "later", "waited", "withdrawn"), [
    ("draft-1", "draft-1", 60, True),  # The one they meant.
    ("draft-1", "draft-2", 60, False),  # Made in Chat since, for something else.
    ("draft-1", "draft-1 changed", 60, False),  # Changed since: they haven't cancelled this one.
    ("", "draft-2", 60, False),
    ("", "draft-1", 1, True),  # The cancelled work was just saving it.
    (None, "draft-1", 60, True),  # What was waiting couldn't be read: nothing may be sent by mistake.
])
async def test_an_unanswered_cancel_withdraws_only_what_was_waiting_when_it_was_said(
    db: FakeSupabase, when_said: str | None, later: str, waited: int, withdrawn: bool) -> None:
    def _state(draft: str) -> dict[str, Any]:
        return {"pending_task": {"type": "connector_action", "status": "awaiting_confirm", "params": {"approval_action_id": draft}}} if draft else {}

    now = {} if when_said is None else _state(when_said)

    class _States:
        async def get_task_state(self, *_a: Any, **_k: Any) -> dict[str, Any]:
            if when_said is None:
                raise RuntimeError("down")
            return dict(now)

        async def update_task_state_from(self, _conv: str, _org: str, build: Any, **_k: Any) -> None:
            now.update(build(dict(now)) or {})

    _, llm = _pipeline(str(uuid.uuid4()))
    newer = {"action": "slack.chat.post_message", "status": "completed", "started_at": time.monotonic() + 30}  # Sent from Chat since.
    with (patch("app.services.conversation_state_service.get_conversation_state_service", return_value=_States()),
          patch("app.services.voice_barge_in_write.write_effects_since", return_value=[newer])):
        llm._carry_unstarted("cancel it")
        await asyncio.gather(*llm._cancelled_drafts)
        now.clear()
        now.update(_state(later))
        llm._cancel_said_at -= waited
        report = await llm._report_cancelled(llm._open_cancel_since)
    assert (now.get("pending_task") is None) == withdrawn
    assert ("dropped" in report) == withdrawn and "slack" not in report
    assert llm._open_cancel_since is None and not llm._cancelled_drafts
