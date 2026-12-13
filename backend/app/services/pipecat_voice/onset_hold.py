"""voice_onset_hold_v1: hold the reply the moment the caller starts talking over it.

Live paired runs (Flux) put the barge-in cutoff at roughly 0.5-0.8 s after the
caller's speech onset. The interruption itself fires within milliseconds of
Flux's start-of-turn, but Flux reports a start only with its first interim
transcript, around 700 ms into the speech. The backchannel strategy then needs
those words to tell "mm-hmm" from a real interruption, so it cannot simply cut
on sound.

This module splits the two decisions. A local voice-activity detector (Silero)
watches the caller's audio only while the reply is playing. On onset, the
reply is held: frames on their way to the output transport are kept in order
instead of sent, so what is audible stops within the detector's start window.
The words still decide what happens next:

  - a real interruption broadcasts ``InterruptionFrame``, which drops the
    held frames as it always dropped queued ones;
  - a backchannel, echo or anything else the strategy resolves without an
    interruption releases them, and the reply goes on from exactly where it
    stopped, nothing lost;
  - if nothing is decided within ``ONSET_HOLD_MAX_S`` (noise, a cough the
    utterance gate drops), the frames are released anyway.

Held frames were never sent, so heard-text accounting needs no change. The
browser's own playback buffer is not paused here; that is the client's half.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

from pipecat.frames.frames import (
    EndFrame,
    Frame,
    InputAudioRawFrame,
    InterruptionFrame,
    SystemFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from app.core.logging import get_logger

logger = get_logger(__name__)

# Long enough for Flux's start-of-turn (~0.7 s) plus classification; past it
# the reply goes on, which is the behaviour before this flag.
ONSET_HOLD_MAX_S = 1.5
# Silero start window. Pipecat's default is 0.2 s; a hold is cheap to undo, so
# reacting sooner is worth an occasional release.
ONSET_START_SECS = 0.15
ONSET_CONFIDENCE = 0.7


def onset_hold_enabled(settings: Any) -> bool:
    return getattr(settings, "voice_onset_hold_v1", False) is True


def make_silero_analyzer() -> Any | None:
    """Silero VAD tuned for onset, or None when onnxruntime is not installed."""
    try:
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.audio.vad.vad_analyzer import VADParams

        return SileroVADAnalyzer(
            params=VADParams(confidence=ONSET_CONFIDENCE, start_secs=ONSET_START_SECS, stop_secs=0.3)
        )
    except Exception as exc:  # noqa: BLE001 - the flag degrades to today's behaviour
        logger.warning("voice_onset_hold_vad_unavailable error=%s", exc)
        return None


class OnsetHoldGate(FrameProcessor):
    """Sits before the output transport; keeps outgoing frames while holding."""

    def __init__(
        self,
        *,
        max_hold_s: float = ONSET_HOLD_MAX_S,
        voice_session: Any | None = None,
        clock: Callable[[], float] = time.monotonic,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._max_hold_s = max_hold_s
        self._voice_session = voice_session
        self._clock = clock
        self._held: list[tuple[Frame, FrameDirection]] = []
        self._held_at: float | None = None
        self._timeout: asyncio.TimerHandle | None = None

    @property
    def holding(self) -> bool:
        return self._held_at is not None

    def _note(self, stage: str, **data: Any) -> None:
        if self._voice_session is not None:
            self._voice_session.onset_hold_active = self.holding
            settled = getattr(self._voice_session, "onset_settled_handler", None)
            if not self.holding and callable(settled):
                try:
                    settled()
                except Exception:  # state repair never blocks audio
                    logger.debug("voice_onset_hold_settle_failed", exc_info=True)
            sink = getattr(self._voice_session, "interruption_timing_sink", None)
            if callable(sink):
                try:
                    sink(stage, data)
                except Exception:  # diagnostics never block audio
                    logger.debug("voice_onset_hold_sink_failed", exc_info=True)

    def hold(self) -> bool:
        """Start holding. False if already holding."""
        if self.holding:
            return False
        self._held_at = self._clock()
        try:
            loop = asyncio.get_running_loop()
            self._timeout = loop.call_later(
                self._max_hold_s, lambda: loop.create_task(self.release("timeout"))
            )
        except RuntimeError:
            self._timeout = None
        self._note("onset_hold")
        logger.info("voice_onset_hold_started")
        return True

    def _stop(self) -> float | None:
        if self._timeout is not None:
            self._timeout.cancel()
            self._timeout = None
        started, self._held_at = self._held_at, None
        return None if started is None else round((self._clock() - started) * 1000, 1)

    async def release(self, reason: str) -> None:
        """Send the held frames in order and stop holding."""
        if not self.holding:
            return
        held_ms = self._stop()
        frames, self._held = self._held, []
        self._note("onset_release", reason=reason, held_ms=held_ms, frames=len(frames))
        logger.info("voice_onset_hold_released reason=%s held_ms=%s frames=%d", reason, held_ms, len(frames))
        for frame, direction in frames:
            await self.push_frame(frame, direction)

    def _drop(self) -> None:
        held_ms = self._stop()
        dropped = len(self._held)
        self._held = []
        self._note("onset_drop", held_ms=held_ms, frames=dropped)
        logger.info("voice_onset_hold_dropped held_ms=%s frames=%d", held_ms, dropped)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, InterruptionFrame) and self.holding:
            # A real interruption: what was held is cut with the rest.
            self._drop()
        elif isinstance(frame, EndFrame) and self.holding:
            await self.release("end")
        elif (
            self.holding
            and direction == FrameDirection.DOWNSTREAM
            and not isinstance(frame, SystemFrame)
        ):
            self._held.append((frame, direction))
            return
        await self.push_frame(frame, direction)


class SpeechOnsetDetector(FrameProcessor):
    """Sits after the input transport; calls ``on_onset`` when speech starts over the reply."""

    def __init__(
        self,
        *,
        analyzer: Any,
        reply_playing: Callable[[], bool],
        on_onset: Callable[[], Awaitable[None]],
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._analyzer = analyzer
        self._reply_playing = reply_playing
        self._on_onset = on_onset
        self._speaking = False
        self._disabled = analyzer is None

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        # The audio goes on to STT first: onset analysis never delays it.
        await self.push_frame(frame, direction)
        if self._disabled or not isinstance(frame, InputAudioRawFrame):
            return
        try:
            from pipecat.audio.vad.vad_analyzer import VADState

            rate = int(getattr(frame, "sample_rate", 0) or 0)
            if rate != self._analyzer.sample_rate:
                self._analyzer.set_sample_rate(rate)
            state = await self._analyzer.analyze_audio(frame.audio)
        except Exception as exc:  # noqa: BLE001 - e.g. an unsupported sample rate
            self._disabled = True
            logger.warning("voice_onset_hold_detector_disabled error=%s", exc)
            return
        speaking = state == VADState.SPEAKING
        started, self._speaking = speaking and not self._speaking, speaking
        if started and self._reply_playing():
            await self._on_onset()
