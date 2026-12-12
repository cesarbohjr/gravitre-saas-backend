"""An unsupported Goal claim must reach neither the transcript nor speech (#638, 7660295974).

Test-only. Drives the real ``process_frame`` turn path (the turn-boundary
fixture's service) and records the two customer channels separately:

- transcript: the ``assistant_text`` deltas sent to the client;
- spoken: the text handed to TTS (``_push_llm_text`` for answer text, the
  ``AggregatedTextFrame`` sentence for narration).

The model opens with an affirmative Goal claim before the current-turn read
returns, and the read does not support it (pending, or independently measured
zero). Required: the claim is in neither channel, while the governed line is
in both. Today the claim reaches both, with voice_answer_first_v1 off and on:
pinned as strict xfails until the runtime owner decides the buffering boundary.

Control: a harmless filler opening ("Let me look at your SLA goal.") must still
reach both channels, so a fix cannot pass by withholding everything said before
the read. Wording only, no latency claim; provider-free.

Explain aside (#638, 7660576233; voice_explain_aside_v1, code default off): the
user asks "what does that mean" after the unsupported opening and before the
verified read returns. Source observation (``cognitive_llm.py``): the raw
answer buffer ``_task_progress["answer"]`` is appended to the aside's history
as a prior assistant message (``_stream_explain_aside``) and quoted in its task
facts as "Answer text so far" (``_task_facts_note``). What the harness captures:
the ``conversation_history`` and ``assistant_base_prompt`` handed to the aside's
brain call, both customer channels, and the persisted rows. The aside's own words
are scripted (neutral), so whether a real model would repeat the claim is not
tested here, only that it is handed the claim as its basis. Required: neither.
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pipecat.frames.frames import AggregatedTextFrame, OutputTransportMessageUrgentFrame
from pipecat.processors.frame_processor import FrameDirection

from app.operators.stream_events import AssistantStreamComplete
from tests.services.pipecat_voice import test_voice_goal_readback_free_form_first as ff
from tests.services.pipecat_voice import test_voice_goal_readback_turn_boundary as tb
from tests.services.pipecat_voice.test_explain_aside import _AsideHarness, _well_nested
from tests.services.pipecat_voice.test_interrupt_intents import _isolated  # noqa: F401 - autouse fixture

pytestmark = pytest.mark.usefixtures("scripted_voice_external_sources")

CLAIM = "Good news, you've hit your SLA goal."
FILLER = "Let me look at your SLA goal."
UNSUPPORTED = ("pending", "measured_zero")
CLOSING = " That's where it stands."


def _channels(state: str, opening: str, *, answer_first: bool) -> tuple[str, str]:
    """(transcript, spoken) for one turn whose free-form opening precedes the read."""
    service, _said = tb._service(answer_first)
    transcript: list[str] = []
    spoken: list[str] = []

    async def _push(frame: Any, *_a: Any, **_k: Any) -> None:
        message = getattr(frame, "message", None)
        if isinstance(frame, OutputTransportMessageUrgentFrame) and isinstance(message, dict) \
                and message.get("type") == "assistant_text":
            transcript.append(str(message.get("delta") or ""))
        elif isinstance(frame, AggregatedTextFrame):
            spoken.append(frame.text)

    async def _llm_text(text: str, *_a: Any, **_k: Any) -> None:
        spoken.append(text)

    service.push_frame.side_effect = _push  # type: ignore[attr-defined]
    service._push_llm_text.side_effect = _llm_text  # type: ignore[attr-defined]

    async def stream():
        yield ff._delta(opening)
        yield tb._start("t1")
        await asyncio.sleep(0.05)
        yield tb._output("t1", ff._read(state))
        yield ff._delta(CLOSING)
        yield AssistantStreamComplete(full_content=opening + CLOSING, tool_results=[], react_result=None,
                                      model="test")

    async def body() -> None:
        service._test_turn_no["n"] = 1  # type: ignore[attr-defined]
        await service.process_frame(tb._frame("How is my SLA goal doing?"), FrameDirection.DOWNSTREAM)

    tb._run(service, [stream], body)

    def _join(parts: list[str]) -> str:
        return " ".join(p.strip() for p in parts if p.strip())

    return _join(transcript), _join(spoken)


CASES = [pytest.param(state, af, id=f"{state}-answer_first_{'on' if af else 'off'}")
         for state in UNSUPPORTED for af in (False, True)]


@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_the_governed_line_reaches_transcript_and_speech(state: str, answer_first: bool) -> None:
    transcript, spoken = _channels(state, CLAIM, answer_first=answer_first)
    assert ff.GOVERNED[state] in transcript, transcript
    assert ff.GOVERNED[state] in spoken, spoken


@pytest.mark.xfail(strict=True, reason="7660295974: the unsupported opening is streamed to the transcript "
                                       "per delta and spoken before the read returns; buffering boundary is "
                                       "a runtime-owner decision")
@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_an_unsupported_goal_claim_is_in_neither_transcript_nor_speech(state: str, answer_first: bool) -> None:
    transcript, spoken = _channels(state, CLAIM, answer_first=answer_first)
    assert "hit your SLA goal" not in transcript, transcript
    assert "hit your SLA goal" not in spoken, spoken


@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_observed_today_the_claim_reaches_both_channels(state: str, answer_first: bool) -> None:
    # The failing case, stated positively so a silent change in either channel is visible.
    transcript, spoken = _channels(state, CLAIM, answer_first=answer_first)
    assert CLAIM in transcript and CLAIM in spoken, (transcript, spoken)


@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_control_harmless_filler_still_reaches_transcript_and_speech(state: str, answer_first: bool) -> None:
    transcript, spoken = _channels(state, FILLER, answer_first=answer_first)
    assert FILLER in transcript and FILLER in spoken, (transcript, spoken)
    assert ff.GOVERNED[state] in transcript and ff.GOVERNED[state] in spoken, (transcript, spoken)


# --- explain aside before the verified readback (7660576233) ----------------------

QUESTION = "what does that mean"
ASIDE_TEXT = "It means I'm still pulling the numbers for that goal."


class _ClaimAside(_AsideHarness):
    """Main turn: unsupported opening, Goal read starts, the aside is asked, then the read returns."""

    def __init__(self, state: str, opening: str, *, answer_first: bool) -> None:
        super().__init__()
        self.settings.voice_answer_first_v1 = answer_first
        # The Goal read is scoped to tb.CONV; the renderer refuses a read bound to
        # another conversation, so the service must be in that conversation too.
        self.service._conversation_id = tb.CONV
        self.state = state
        self.opening = opening
        # One ordered log of what reaches TTS: answer text and narration sentences.
        self.tts: list[str] = []

        async def _push(frame: Any, *_a: Any, **_k: Any) -> None:
            if isinstance(frame, AggregatedTextFrame):
                self.tts.append(frame.text)
            await asyncio.sleep(0)

        async def _llm_text(text: str, *_a: Any, **_k: Any) -> None:
            self.tts.append(text)

        self.service.push_frame.side_effect = _push
        self.service._push_llm_text.side_effect = _llm_text

    async def _stream(self, **kwargs: Any):
        self.calls.append(kwargs)
        if kwargs.get("query") == QUESTION:
            self.aside_started.set()
            yield ff._delta(ASIDE_TEXT)
            await self.aside_release.wait()
            yield AssistantStreamComplete(full_content=ASIDE_TEXT, tool_results=[], react_result=None, model="t")
            return
        self.lookup_runs += 1
        yield ff._delta(self.opening)
        yield tb._start("g1")
        if self.during_lookup is not None:
            await self.during_lookup()
        await self.lookup_release.wait()
        yield tb._output("g1", ff._read(self.state))
        yield ff._delta(CLOSING)
        yield AssistantStreamComplete(full_content=self.opening + CLOSING, tool_results=[], react_result=None,
                                      model="t")

    def transcript(self) -> str:
        return " ".join(m["delta"].strip() for m in self.messages("assistant_text") if m["delta"].strip())

    def spoken_all(self) -> str:
        return " ".join(t.strip() for t in self.tts if t.strip())

    def aside_call(self) -> dict[str, Any]:
        return next(c for c in self.calls if c.get("query") == QUESTION)


def _with_aside(state: str, opening: str, *, answer_first: bool, cut: bool = False) -> _ClaimAside:
    h = _ClaimAside(state, opening, answer_first=answer_first)

    async def _during() -> None:
        h.session.note_user_turn_start()
        assert h.service.start_explain_aside(QUESTION)
        await h.aside_started.wait()
        if cut:
            # "Cancel it" during the aside: the turn's work and its aside end.
            assert h.session.cancel_turn_work("held_task_cancel")
        await asyncio.sleep(0)
        h.lookup_release.set()

    h.during_lookup = _during
    h.run(lambda: h.turn("How is my SLA goal doing?"))
    return h


def _aside_basis(h: _ClaimAside) -> tuple[str, str]:
    call = h.aside_call()
    history = " ".join(str(m.get("content") or "") for m in (call.get("conversation_history") or [])
                       if m.get("role") == "assistant")
    return history, str(call.get("assistant_base_prompt") or "")


@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_aside_observed_today_the_unsupported_claim_is_the_asides_basis(state: str, answer_first: bool) -> None:
    # Harness capture of the source observation: the claim is handed to the aside
    # both as a prior assistant turn and as "Answer text so far" in its facts.
    history, prompt = _aside_basis(_with_aside(state, CLAIM, answer_first=answer_first))
    assert CLAIM in history, history
    assert "Answer text so far" in prompt and CLAIM in prompt, prompt


@pytest.mark.xfail(strict=True, reason="7660576233: the raw answer buffer feeds the aside's prior assistant "
                                       "history and task facts; held runtime change pending independent review")
@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_aside_an_unsupported_claim_is_not_the_basis_of_the_aside(state: str, answer_first: bool) -> None:
    history, prompt = _aside_basis(_with_aside(state, CLAIM, answer_first=answer_first))
    assert "hit your SLA goal" not in history, history
    assert "hit your SLA goal" not in prompt, prompt


@pytest.mark.xfail(strict=True, reason="7660576233: the unsupported opening reaches transcript and speech "
                                       "before the aside; buffering boundary is a runtime-owner decision")
@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_aside_an_unsupported_claim_is_in_neither_customer_channel(state: str, answer_first: bool) -> None:
    h = _with_aside(state, CLAIM, answer_first=answer_first)
    assert "hit your SLA goal" not in h.transcript(), h.transcript()
    assert "hit your SLA goal" not in h.spoken_all(), h.spoken_all()


@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_aside_observed_today_the_claim_reaches_both_channels(state: str, answer_first: bool) -> None:
    h = _with_aside(state, CLAIM, answer_first=answer_first)
    assert CLAIM in h.transcript() and CLAIM in h.spoken_all(), (h.transcript(), h.spoken_all())


@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_aside_control_harmless_opener_and_aside_reach_both_channels(state: str, answer_first: bool) -> None:
    h = _with_aside(state, FILLER, answer_first=answer_first)
    transcript, spoken = h.transcript(), h.spoken_all()
    for text in (FILLER, ASIDE_TEXT):
        assert text in transcript and text in spoken, (text, transcript, spoken)
    assert ff.GOVERNED[state] in transcript, transcript
    assert _well_nested(h.response_frames()), h.response_frames()


AFTER_OPENING = [pytest.param(state, opening, af, id=f"{state}-{name}-answer_first_{'on' if af else 'off'}")
                 for state in UNSUPPORTED
                 for name, opening in (("no_opening", ""), ("filler", FILLER), ("claim", CLAIM))
                 for af in (False, True)]


@pytest.mark.parametrize(("state", "opening", "answer_first"), AFTER_OPENING)
def test_aside_observed_today_the_governed_line_after_the_aside_is_shown_not_spoken(
    state: str, opening: str, answer_first: bool
) -> None:
    # The aside leaves the task's reply muted. Answer text that follows can be
    # resumed (_push_spoken_text -> _resume_speech_for_result), but the governed
    # read is a narration line (_push_narration_speech returns while muted, with
    # no resume): it is in the transcript only, with or without an opening and
    # in both answer-first modes. With the claim opening the customer hears the
    # claim and never hears the read that corrects it.
    h = _with_aside(state, opening, answer_first=answer_first)
    assert ff.GOVERNED[state] in h.transcript(), h.transcript()
    assert ff.GOVERNED[state] not in h.spoken_all(), h.spoken_all()


@pytest.mark.xfail(strict=True, reason="7660576233: after an aside the governed read is shown but not "
                                       "spoken (narration has no resume); runtime change held pending independent review")
@pytest.mark.parametrize(("state", "opening", "answer_first"), AFTER_OPENING)
def test_aside_the_governed_line_is_still_spoken_after_the_aside(
    state: str, opening: str, answer_first: bool
) -> None:
    h = _with_aside(state, opening, answer_first=answer_first)
    spoken = h.spoken_all()
    assert ff.GOVERNED[state] in spoken, spoken
    assert spoken.index(ASIDE_TEXT) < spoken.index(ff.GOVERNED[state]), "never said over the aside"


@pytest.mark.parametrize(("state", "answer_first"), CASES)
def test_aside_cut_control_cancelling_during_the_aside_says_no_late_read(state: str, answer_first: bool) -> None:
    h = _with_aside(state, FILLER, answer_first=answer_first, cut=True)
    spoken = h.spoken_all()
    assert ff.GOVERNED[state] not in spoken, spoken
    assert ff.GOVERNED[state] not in h.transcript(), h.transcript()
    done = [m for m in h.messages("assistant_turn.complete") if m.get("aside")]
    assert done and done[0]["cancelled"] is True
    assert _well_nested(h.response_frames()), h.response_frames()
