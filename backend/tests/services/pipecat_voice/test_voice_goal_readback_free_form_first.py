"""Governed Goal wording when the model starts a free-form answer first (#638, 7655856518).

Drives the real ``process_frame`` turn path (the turn-boundary fixture's
service and scripted stream) for three Goal states: pending, an independently
measured zero, and credited. In every case the model's own text starts before
the governed read returns; one opening is neutral, one contradicts the read
("you've hit your SLA goal"). Checks wording, not latency.

Observed:
- answer-first off: the governed line is said for every state and the three
  lines are distinct; the model's free-form opening is not governed and is
  said as written, contradiction included.
- answer-first on (``voice_answer_first_v1``, code default off, listed as seen
  true in ``scripts/bench_profiles/production_inferred.json``): the governed
  line used to be dropped once the model's answer had begun. Since the
  owner-review candidate b5023857 it is held for the result grace and said
  once, just before the answer; a cut during the grace still drops it.
  The free-form opening itself is gated only with voice_goal_claim_gate_v1
  (test_voice_goal_unsupported_claim.py).
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pipecat.processors.frame_processor import FrameDirection

from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from tests.services.pipecat_voice import test_voice_goal_readback_turn_boundary as tb

pytestmark = pytest.mark.usefixtures("scripted_voice_external_sources")

NEUTRAL = "Let me look at your SLA goal."
CONTRADICTS = "Good news, you've hit your SLA goal."
GOVERNED = {
    "pending": "3 measurements are still being confirmed, so I'm not counting them yet. "
               "I don't have an independent measurement of tickets resolved within SLA yet.",
    "measured_zero": "Nothing has been verified for this goal yet. "
                     "Measured independently, tickets resolved within SLA stands at 0.",
    "credited": "Verified and credited to this goal: 2 tickets resolved within SLA. "
                "Measured independently, tickets resolved within SLA stands at 5.",
}


def _read(state: str) -> dict[str, Any]:
    read = tb._goal_read("turn-1", pending=0, current=None)
    result = read["result"]
    result["actionsAwaitingVerification"] = 0
    if state == "pending":
        result.update(measurementsAwaitingVerification=3, actionsAwaitingVerification=1)
    elif state == "measured_zero":
        result.update(current=0)
    else:
        result.update(attributedToObjective={"tickets_resolved_within_sla": 2.0}, current=5)
    return read


def _delta(text: str) -> AssistantStreamEvent:
    return AssistantStreamEvent(sse_type="text-delta", payload={"delta": text})


def _said(state: str, opening: str, *, answer_first: bool) -> str:
    service, said = tb._service(answer_first)

    async def stream():
        yield _delta(opening)
        yield tb._start("t1")
        await asyncio.sleep(0.05)
        yield tb._output("t1", _read(state))
        yield _delta(" That's where it stands.")
        yield AssistantStreamComplete(full_content=opening + " That's where it stands.", tool_results=[],
                                      react_result=None, model="test")

    async def body() -> None:
        service._test_turn_no["n"] = 1  # type: ignore[attr-defined]
        await service.process_frame(tb._frame("How is my SLA goal doing?"), FrameDirection.DOWNSTREAM)

    tb._run(service, [stream], body)
    return " ".join(text.strip() for _n, text in said if text.strip())


@pytest.mark.parametrize("opening", [NEUTRAL, CONTRADICTS])
def test_each_state_is_said_distinctly_after_a_free_form_opening(opening):
    spoken = {state: _said(state, opening, answer_first=False) for state in GOVERNED}
    for state, line in spoken.items():
        assert GOVERNED[state] in line, (state, line)
        for other, other_line in GOVERNED.items():
            if other != state:
                assert other_line not in line, (state, other, line)
    # No governed line contradicts another state's facts.
    assert "credited" not in spoken["pending"] and "credited" not in spoken["measured_zero"]
    assert "being confirmed" not in spoken["measured_zero"] and "being confirmed" not in spoken["credited"]


def test_observed_the_free_form_opening_is_not_governed():
    # The contradicting opening is said as the model wrote it, ahead of the
    # governed line it contradicts: the readback does not retract it.
    line = _said("pending", CONTRADICTS, answer_first=False)
    assert line.startswith(CONTRADICTS) and GOVERNED["pending"] in line


@pytest.mark.parametrize("state", list(GOVERNED))
def test_with_answer_first_the_governed_line_is_still_heard(state):
    assert GOVERNED[state] in _said(state, NEUTRAL, answer_first=True)


ANSWER_AFTER_READ = "Here's the picture on your SLA goal."


def _said_read_first(state: str, *, answer_first: bool) -> str:
    """The read returns first; the model's answer follows within the result-line grace."""
    service, said = tb._service(answer_first)

    async def stream():
        yield tb._start("t1")
        await asyncio.sleep(0.05)
        yield tb._output("t1", _read(state))
        await asyncio.sleep(0.3)
        yield _delta(ANSWER_AFTER_READ)
        yield AssistantStreamComplete(full_content=ANSWER_AFTER_READ, tool_results=[], react_result=None,
                                      model="test")

    async def body() -> None:
        service._test_turn_no["n"] = 1  # type: ignore[attr-defined]
        await service.process_frame(tb._frame("How is my SLA goal doing?"), FrameDirection.DOWNSTREAM)

    tb._run(service, [stream], body)
    return " ".join(text.strip() for _n, text in said if text.strip())


@pytest.mark.parametrize("state", list(GOVERNED))
def test_read_first_each_state_is_said_with_answer_first_off(state):
    line = _said_read_first(state, answer_first=False)
    assert GOVERNED[state] in line and line.endswith(ANSWER_AFTER_READ), line


@pytest.mark.parametrize("state", list(GOVERNED))
def test_read_first_the_governed_line_is_still_heard_with_answer_first(state):
    assert GOVERNED[state] in _said_read_first(state, answer_first=True)


def test_with_answer_first_the_governed_line_is_said_once_and_before_a_following_answer():
    line = _said_read_first("pending", answer_first=True)
    assert line.count(GOVERNED["pending"]) == 1, line
    assert line.index(GOVERNED["pending"]) < line.index(ANSWER_AFTER_READ), line


def test_with_answer_first_a_line_released_at_the_grace_is_not_said_again_by_the_answer():
    service, said = tb._service(True)

    async def stream():
        yield tb._start("t1")
        yield tb._output("t1", _read("credited"))
        await asyncio.sleep(1.6)  # past RESULT_LINE_GRACE_S: the scheduler releases it
        yield _delta(ANSWER_AFTER_READ)
        yield AssistantStreamComplete(full_content=ANSWER_AFTER_READ, tool_results=[], react_result=None,
                                      model="test")

    async def body() -> None:
        service._test_turn_no["n"] = 1  # type: ignore[attr-defined]
        await service.process_frame(tb._frame("How is my SLA goal doing?"), FrameDirection.DOWNSTREAM)

    tb._run(service, [stream], body)
    spoken = " ".join(text.strip() for _n, text in said if text.strip())
    assert spoken.count(GOVERNED["credited"]) == 1, spoken
