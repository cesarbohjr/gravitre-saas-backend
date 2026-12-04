"""Synthetic native-STT frames through real stability and cognitive services."""
import asyncio
from unittest.mock import AsyncMock, Mock

from pipecat.frames.frames import (
    LLMContextFrame, ProposedUserStartedSpeakingFrame, ProposedUserStoppedSpeakingFrame, TranscriptionFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.utils.base_object import BaseObject
from pipecat.utils.asyncio.task_manager import TaskManager

from app.services.governed_opportunity_handoff import OpportunityReadback
from app.services.pipecat_voice import cognitive_llm
from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService
from app.services.pipecat_voice.final_turn_stability import FinalTurnStabilityProcessor
from app.services.pipecat_voice.offline_play_offer import OfflineVoicePlayOffer
from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession
from app.services.shared_turn_preparation import TurnGuardrailBlocked

READBACK = "Should I submit the sales review Play for separate approval?"


async def drive_finalized_offer(monkeypatch, *, settings, submission, member,
                                opportunity_id, assess_current, case="confirmed"):
    reviewed = OpportunityReadback.from_assessment(assess_current(
        user=member[0], org_id=member[1], environment_name="synthetic", settings=settings,
    ), opportunity_id)
    session = VoicePipelineSession(reply_id=3)
    session.remember_completed_reply(3, READBACK)
    session.offline_play_offer = controller = OfflineVoicePlayOffer(
        settings=settings, session=session, submission=submission, environment_name="synthetic",
        reviewed_opportunity=reviewed, readback=READBACK, expected_reply_id=3, resolve_member=lambda: (
            None if case == "membership_revoked" else member
        ),
        assess_current=assess_current,
    )
    assert controller.attest_readback()
    if case == "clipped":
        session.cancel_reply_audio(3)
    read_state = AsyncMock(return_value=(
        {"pending_task": {"status": "awaiting_confirm"}} if case == "pending" else {}
    ))
    guard = AsyncMock()
    if case == "guardrail":
        guard.side_effect = TurnGuardrailBlocked("rate_limit")
    with monkeypatch.context() as m:
        m.setattr(cognitive_llm, "is_stop_requested", lambda *_a, **_kw: False)
        m.setattr(cognitive_llm, "load_revision_task_state", read_state)
        m.setattr("app.services.shared_turn_preparation.guard_spoken_turn", guard)
        m.setattr("app.operators.agent_intelligence.get_agent_intelligence",
                  Mock(side_effect=AssertionError("Play confirmation cannot enter the ordinary brain")))
        m.setattr(cognitive_llm, "confirmation_hold_seconds",
                  lambda _settings: 0.0 if case == "hold_disabled" else 0.001)
        service = GravitreCognitiveLLMService(
            app_settings=settings, org_id=submission.org_id, user_id=submission.actor_id,
            conversation_id=str(submission.conversation_id),
        )
        service._voice_session = lambda: session
        service._ensure_durable_context = AsyncMock()
        service._prepare_conversation = AsyncMock()
        service._refresh_durable_tail = AsyncMock()
        service._lost_ownership = AsyncMock(side_effect=(
            [False, True] if case == "lost_during_guard" else None
        ), return_value=False)
        service._speak_narration_now = AsyncMock()
        service._hold_bare_confirmation = AsyncMock(wraps=service._hold_bare_confirmation)
        service.push_frame = AsyncMock()
        service.push_error = AsyncMock()
        service.start_processing_metrics = AsyncMock()
        service.stop_processing_metrics = AsyncMock()
        await BaseObject.setup(service, TaskManager())

        processor = FinalTurnStabilityProcessor(voice_session=session, normal_window_ms=0, approval_window_ms=0)
        await BaseObject.setup(processor, TaskManager())
        direction = FrameDirection.DOWNSTREAM
        released = []
        processor.push_frame = AsyncMock(side_effect=lambda frame, *_: released.append(frame))

        session.note_user_turn_start()
        await processor.process_frame(ProposedUserStartedSpeakingFrame(), direction)
        text = TranscriptionFrame(
            "go ahead" if case == "mismatched_context" else "yes",
            "native-test", "stable", finalized=case != "not_finalized",
        )
        stop = ProposedUserStoppedSpeakingFrame()
        text.gravitre_provider_turn = ("native-test-connection", 41)
        stop.gravitre_provider_turn = ("native-test-connection", 42 if case == "wrong_stop" else 41)
        if case == "browser":
            text.user_id = "browser"
        session.note_user_turn_stop()
        await processor.process_frame(text, direction)
        await processor.process_frame(stop, direction)
        for _ in range(12):
            await asyncio.sleep(0)
        assert released[-2:] == [text, stop]
        frame = LLMContextFrame(context=LLMContext(messages=[{"role": "user", "content": "yes"}]))
        if case == "provisional":
            frame.speculation = True
        await service.process_frame(frame, direction)
        service.push_error.assert_not_awaited()
        if case == "provisional":
            service._speak_narration_now.assert_not_awaited()
            return None
        service._speak_narration_now.assert_awaited_once()
        if case != "hold_disabled":
            service._hold_bare_confirmation.assert_awaited_once()
        return service._speak_narration_now.await_args.args[0]
