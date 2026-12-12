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
