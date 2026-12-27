"""The last thing a Voice client is told when its speaker's workspace access was removed."""
from __future__ import annotations

from collections.abc import Callable

from pipecat.frames.frames import EndFrame, Frame, OutputAudioRawFrame, OutputTransportMessageFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from app.workflows.policy import ACCESS_REMOVED_MESSAGE

_RATE = 16_000


class AccessRemovedNoticeProcessor(FrameProcessor):
    """Before the session's end, send the refusal the client treats as final (``forbidden``: no reconnect).

    The client stops playback as soon as it reads that message, so it is queued
    behind the spoken sentence and half a second of silence, never ahead of them.
    """

    def __init__(self, *, removed: Callable[[], bool]) -> None:
        super().__init__()
        self._removed = removed

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, EndFrame) and self._removed():
            await self.push_frame(OutputAudioRawFrame(b"\0" * _RATE, _RATE, 1))
            await self.push_frame(OutputTransportMessageFrame(
                message={"type": "error", "error": ACCESS_REMOVED_MESSAGE, "error_class": "forbidden"}
            ))
        await self.push_frame(frame, direction)
