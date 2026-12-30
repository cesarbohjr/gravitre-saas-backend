"""Synthetic user-turn bookends for text ingress (smoke / hybrid FE).

Pipecat's user aggregator only runs the LLM after a user turn starts and stops.
Browser text ingress sends a finalized TranscriptionFrame without VAD audio, so
we emit UserStarted/Stopped around those frames (user_id=browser).
"""
from __future__ import annotations

from pipecat.frames.frames import (
    Frame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.turns.user_stop import ExternalUserTurnStopStrategy


def is_typed(frame: Frame) -> bool:
    return (
        isinstance(frame, TranscriptionFrame)
        and bool(getattr(frame, "finalized", False))
        and str(getattr(frame, "user_id", "") or "") == "browser"
    )


class TypedTextStopStrategy(ExternalUserTurnStopStrategy):
    """Ends a typed turn as soon as its words arrive.

    The stop below is a system frame, so it overtakes the words it follows. The base strategy then waits half a second in case
    more speech is still being recognised. Typed words are complete when they come; what is said keeps that wait.
    """

    async def _handle_transcription(self, frame: TranscriptionFrame):
        await super()._handle_transcription(frame)
        if self._turn_open and is_typed(frame):
            await self._maybe_trigger_user_turn_stopped()


class TextTurnKickProcessor(FrameProcessor):
    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if is_typed(frame):
            await self.push_frame(UserStartedSpeakingFrame(), direction)
            await self.push_frame(frame, direction)
            await self.push_frame(UserStoppedSpeakingFrame(), direction)
            return
        await self.push_frame(frame, direction)
