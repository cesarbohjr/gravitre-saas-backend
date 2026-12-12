"""A Goal read from the previous turn is never spoken after a barge-in or a new turn.

Drives the real ``GravitreCognitiveLLMService.process_frame`` turn path (the
same LLMContextFrame entry Pipecat uses) with a scripted brain, with
voice_answer_first_v1 off and on. Turn 1 starts a governed Goal read; the user
cuts in before (or just after) its result arrives; turn 2 then makes its own
read. Turn 1's read carries numbers turn 2's does not (7 measurements pending, 40 measured),
so any leak into what is said is visible. A current-turn read must still be
spoken. Disposable and provider-free: an unverified case, not an observed one.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pipecat.frames.frames import LLMContextFrame, OutputTransportMessageUrgentFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection

from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService

pytestmark = pytest.mark.usefixtures("scripted_voice_external_sources")

CONV = "00000000-0000-4000-8000-0000000000c1"
TURN1_LINE = "7 measurements are still being confirmed"
TURN1_MEASURE = "stands at 40"
TURN2_LINE = "1 measurement is still being confirmed"


def _goal_read(turn: str, *, pending: int, current: Any) -> dict[str, Any]:
    return {"success": True, "tool": "assistant_objective_progress", "result": {
        "objectiveId": "00000000-0000-0000-0000-000000000004", "statement": None, "status": "active",
        "metricKey": "tickets_resolved_within_sla", "target": None, "period": "month", "current": current,
        "attributedToObjective": {}, "actionsAwaitingVerification": 1, "measurementsAwaitingVerification": pending,
        "measurementsClosedWithoutCredit": 0, "verifiedWithoutReceipt": 0,
        "scope": {"environment": "synthetic", "conversationId": CONV, "turnId": turn, "cached": False}}}


def _start(call_id: str) -> AssistantStreamEvent:
    return AssistantStreamEvent(sse_type="tool-input-available",
                                payload={"toolCallId": call_id, "toolName": "getObjectiveProgress", "input": {}})


def _output(call_id: str, output: dict[str, Any]) -> AssistantStreamEvent:
    return AssistantStreamEvent(sse_type="tool-output-available", payload={"toolCallId": call_id, "output": output})


def _service(answer_first: bool) -> tuple[GravitreCognitiveLLMService, list[tuple[int, str]]]:
    service = GravitreCognitiveLLMService(
        app_settings=SimpleNamespace(voice_slow_tool_notice_seconds=0, voice_deep_ack_seconds=0,
                                     voice_answer_first_v1=answer_first),
        org_id="00000000-0000-4000-8000-000000000001",
        user_id="00000000-0000-4000-8000-000000000002",
        conversation_id=CONV,
    )
    said: list[tuple[int, str]] = []
    turn_no = {"n": 0}
    service._test_turn_no = turn_no  # type: ignore[attr-defined]

    async def _push(frame: Any, *_a: Any, **_k: Any) -> None:
        message = getattr(frame, "message", None)
        if isinstance(frame, OutputTransportMessageUrgentFrame) and isinstance(message, dict) \
                and message.get("type") == "assistant_text":
            said.append((turn_no["n"], str(message.get("delta") or "")))

    service.push_frame = AsyncMock(side_effect=_push)
    for name in ("start_ttfb_metrics", "stop_ttfb_metrics", "start_processing_metrics", "stop_processing_metrics"):
        setattr(service, name, AsyncMock())
    service._push_llm_text = AsyncMock()  # type: ignore[method-assign]
    return service, said


async def _noop(*_a: Any, **_k: Any) -> None:
    return None


def _run(service: GravitreCognitiveLLMService, streams: list[Any], body: Any) -> None:
    calls = {"n": 0}

    async def _stream(**_kwargs: Any):
        idx = calls["n"]
        calls["n"] += 1
        async for event in streams[idx]():
            yield event

    fake = type("FakeIntelligence", (), {"execute_task_streaming": staticmethod(_stream)})()
    with patch("pipecat.services.llm_service.LLMService.process_frame", new=_noop), patch(
        "app.operators.agent_intelligence.get_agent_intelligence", return_value=fake
    ), patch("app.services.shared_turn_preparation.guard_spoken_turn", new=AsyncMock(return_value=None)), patch(
        "app.services.shared_turn_preparation.build_turn_system_prompt", return_value=""
    ), patch("app.services.pipecat_voice.cognitive_llm.is_stop_requested", return_value=False), patch(
        "app.routers.assistant._persist_conversation_turn", return_value=None
    ):
        asyncio.run(body())


def _frame(text: str) -> LLMContextFrame:
    return LLMContextFrame(context=LLMContext(messages=[{"role": "user", "content": text}]))


async def _turn2_stream():
    yield _start("t2")
    yield _output("t2", _goal_read("turn-2", pending=1, current=None))
    yield AssistantStreamComplete(full_content="", tool_results=[], react_result=None, model="test")


def _assert_turn1_never_heard_and_turn2_read_back(said: list[tuple[int, str]]) -> None:
    everything = " ".join(text for _n, text in said)
    assert TURN1_LINE not in everything and TURN1_MEASURE not in everything, said
    turn2 = " ".join(text for n, text in said if n == 2)
    assert TURN2_LINE in turn2, said


@pytest.mark.parametrize("answer_first", [False, True])
def test_a_barge_in_before_the_read_returns_never_speaks_it_later(answer_first: bool) -> None:
    """Pipecat cancels the in-flight turn; turn 1's read then 'arrives' late."""
    service, said = _service(answer_first)
    release = asyncio.Event()

    async def _turn1_stream():
        yield _start("t1")
        await release.wait()  # the tool is still running when the user cuts in
        yield _output("t1", _goal_read("turn-1", pending=7, current=40))
        yield AssistantStreamComplete(full_content="", tool_results=[], react_result=None, model="test")

    async def body() -> None:
        service._test_turn_no["n"] = 1  # type: ignore[attr-defined]
        task = asyncio.create_task(service.process_frame(_frame("How is my SLA goal doing?"), FrameDirection.DOWNSTREAM))
        await asyncio.sleep(0.2)
        task.cancel()  # what Pipecat's interruption does to the in-flight turn
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()  # turn 1's result is now ready, late
        await asyncio.sleep(0.05)
        service._test_turn_no["n"] = 2  # type: ignore[attr-defined]
        await service.process_frame(_frame("Actually, how is it doing now?"), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(1.3 if answer_first else 0.05)

    _run(service, [_turn1_stream, _turn2_stream], body)
    _assert_turn1_never_heard_and_turn2_read_back(said)


@pytest.mark.parametrize("answer_first", [False, True])
def test_a_cancelled_turn_drops_a_read_that_returns_after_the_cut(answer_first: bool) -> None:
    """In-process cut (barge-in / "cancel it" while thinking): the read lands after it."""
    service, said = _service(answer_first)

    async def _turn1_stream():
        yield _start("t1")
        assert service._turn_work is not None
        service._turn_work.cancel("barge_in")
        yield _output("t1", _goal_read("turn-1", pending=7, current=40))
        yield AssistantStreamComplete(full_content="", tool_results=[], react_result=None, model="test")

    async def body() -> None:
        service._test_turn_no["n"] = 1  # type: ignore[attr-defined]
        await service.process_frame(_frame("How is my SLA goal doing?"), FrameDirection.DOWNSTREAM)
        service._test_turn_no["n"] = 2  # type: ignore[attr-defined]
        await service.process_frame(_frame("Actually, how is it doing now?"), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(1.3 if answer_first else 0.05)

    _run(service, [_turn1_stream, _turn2_stream], body)
    _assert_turn1_never_heard_and_turn2_read_back(said)


def test_answer_first_held_read_is_dropped_when_the_turn_is_cut_before_release() -> None:
    """Answer-first holds a result line (grace) — the cut comes inside that hold."""
    service, said = _service(True)

    async def _turn1_stream():
        yield _start("t1")
        yield _output("t1", _goal_read("turn-1", pending=7, current=40))
        await asyncio.sleep(10)  # still generating; the line is held, not yet released
        yield AssistantStreamComplete(full_content="", tool_results=[], react_result=None, model="test")

    async def body() -> None:
        service._test_turn_no["n"] = 1  # type: ignore[attr-defined]
        task = asyncio.create_task(service.process_frame(_frame("How is my SLA goal doing?"), FrameDirection.DOWNSTREAM))
        await asyncio.sleep(0.3)  # inside RESULT_LINE_GRACE_S (1.0 s)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(1.2)  # past the grace: a leaked hold would release now
        service._test_turn_no["n"] = 2  # type: ignore[attr-defined]
        await service.process_frame(_frame("Actually, how is it doing now?"), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(1.3)

    _run(service, [_turn1_stream, _turn2_stream], body)
    _assert_turn1_never_heard_and_turn2_read_back(said)


def test_without_answer_first_a_current_read_is_spoken_inside_its_own_turn() -> None:
    """Control: a read that returns before any cut is said in turn 1, never after turn 2 starts."""
    service, said = _service(False)

    async def _turn1_stream():
        yield _start("t1")
        yield _output("t1", _goal_read("turn-1", pending=7, current=40))
        yield AssistantStreamComplete(full_content="", tool_results=[], react_result=None, model="test")

    async def body() -> None:
        service._test_turn_no["n"] = 1  # type: ignore[attr-defined]
        await service.process_frame(_frame("How is my SLA goal doing?"), FrameDirection.DOWNSTREAM)
        service._test_turn_no["n"] = 2  # type: ignore[attr-defined]
        await service.process_frame(_frame("And now?"), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0.05)

    _run(service, [_turn1_stream, _turn2_stream], body)
    assert any(TURN1_LINE in text for n, text in said if n == 1), said
    assert not any(TURN1_LINE in text for n, text in said if n == 2), said
    assert any(TURN2_LINE in text for n, text in said if n == 2), said
