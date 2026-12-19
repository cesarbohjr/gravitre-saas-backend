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
  - when the first words already read as a backchannel the hold ends there
    (the classification itself stays open);
  - when the detector hears the sound end and no turn has started since the
    hold (noise, a cough Flux never reports), the frames are released, but
    never before the hold is ``WORDLESS_RELEASE_MIN_HOLD_S`` old, and not if
    the caller starts speaking again in the meantime (a pause between words
    is not the end of a sound Flux will never report);
  - if nothing is decided within ``ONSET_HOLD_MAX_S``, they are released anyway.

Held frames were never sent, so heard-text accounting needs no change. The
browser's own playback buffer is not paused here; that is the client's half.

Holding frames before the output transport is not enough on its own: the TTS
renders faster than real time, so by the time the caller speaks, seconds of
the reply already sit in the output transport's paced audio queue. The gate
therefore also pauses that queue's writes (``pause_transport_output``): queued
audio stays queued, in order, and is either written on release or discarded by
the transport's own interruption handling. The paired transport trace
(tests/e2e/voice_scenarios/paired_transport_trace.py) showed the frame gate
alone held nothing audible: the reply kept playing until the interruption.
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
    ProposedUserStartedSpeakingFrame,
    SystemFrame,
    UserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from app.core.logging import get_logger

logger = get_logger(__name__)

# Long enough for Flux's start-of-turn (~0.7 s) plus classification; past it
# the reply goes on, which is the behaviour before this flag.
ONSET_HOLD_MAX_S = 1.5
# A write waiting on the hold gives up this long after the hold's own limit.
# The sum must stay below the transport's write timeout (pinned in a test).
HELD_WRITE_WAIT_MARGIN_S = 0.5
# Silero start window. Pipecat's default is 0.2 s; a hold is cheap to undo, so
# reacting sooner is worth an occasional release.
ONSET_START_SECS = 0.15
ONSET_CONFIDENCE = 0.7
# A quiet stretch with no turn yet releases the hold only once the hold is this
# old. Live run 50439488845 (WebRTC spoken cancel, repetition 1): the detector
# heard 0.3 s of quiet inside the caller's speech and released 375 ms into the
# hold; Flux proposed the turn 66 ms later, so the reply played again and the
# audio cutoff missed its 500 ms limit. In that run Flux's start of turn came
# 131-441 ms after the hold began. A sound Flux never reports now pauses the
# reply for at least this long, still well inside ``ONSET_HOLD_MAX_S``.
WORDLESS_RELEASE_MIN_HOLD_S = 0.7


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
        # A quiet release waiting for the hold to reach its minimum age.
        self._wordless: asyncio.TimerHandle | None = None
        # Counts holds. A timer's callback only schedules a task, so cancelling
        # the timer cannot stop a task already scheduled: each deferred release
        # carries the number of the hold it was armed for and does nothing once
        # that hold has ended (Core review of 513a138d4, O1).
        self._hold_seq = 0
        # Bumped whenever speech resumes; a deferred quiet release armed under an
        # older value is void even if its timer already fired.
        self._wordless_epoch = 0
        # A turn (Flux start of turn) began since the hold started.
        self._turn_started = False
        # Set while not holding; transport writes wait on it.
        self._open = asyncio.Event()
        self._open.set()
        # Bumped when a hold ends in an interruption: a write that waited
        # through that hold carries the interrupted reply and is discarded.
        self._dropped = 0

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
        self._hold_seq += 1
        seq = self._hold_seq
        self._turn_started = False
        self._open.clear()
        try:
            loop = asyncio.get_running_loop()
            self._timeout = loop.call_later(
                self._max_hold_s, lambda: loop.create_task(self._release_if_same_hold(seq, "timeout"))
            )
        except RuntimeError:
            self._timeout = None
        self._note("onset_hold")
        logger.info("voice_onset_hold_started")
        return True

    def _cancel_wordless(self) -> None:
        if self._wordless is not None:
            self._wordless.cancel()
            self._wordless = None

    def _stop(self) -> float | None:
        if self._timeout is not None:
            self._timeout.cancel()
            self._timeout = None
        self._cancel_wordless()
        started, self._held_at = self._held_at, None
        self._open.set()
        return None if started is None else round((self._clock() - started) * 1000, 1)

    async def wait_until_released(self) -> bool:
        """Wait while holding; True if the frame may still be written.

        False when the hold ended in an interruption: the waiting frame belongs
        to the reply that was cut, and writing it before the transport clears
        its queue would play stale audio. Bounded: never longer than the hold
        itself may last.
        """
        if self._open.is_set():
            return True
        dropped = self._dropped
        try:
            await asyncio.wait_for(self._open.wait(), self._max_hold_s + HELD_WRITE_WAIT_MARGIN_S)
        except TimeoutError:
            logger.warning("voice_onset_hold_write_wait_expired")
        return self._dropped == dropped

    def pause_transport_output(self, output: Any) -> None:
        """Make ``output``'s paced audio writes wait while the reply is held.

        The output transport's media sender takes one frame at a time from its
        queue and writes it; a write that waits keeps the rest queued in
        order. An interruption cancels that wait together with the queue.
        """
        write = output.write_audio_frame

        async def write_audio_frame(frame: Any) -> bool:
            if not await self.wait_until_released():
                return False
            return await write(frame)

        output.write_audio_frame = write_audio_frame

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

    async def release_if_wordless(self) -> None:
        """The detector heard the sound end. With no turn started, it was not speech.

        A young hold is not released at once: the quiet may be a pause between
        words that Flux has not reported yet. The release is deferred until the
        hold is ``WORDLESS_RELEASE_MIN_HOLD_S`` old and is dropped if the caller
        speaks again (``speech_resumed``) or a turn starts before then.
        """
        held_at = self._held_at
        if held_at is None or self._turn_started:
            return
        self._cancel_wordless()
        wait = WORDLESS_RELEASE_MIN_HOLD_S - (self._clock() - held_at)
        if wait <= 0:
            await self.release("no_speech")
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        seq = self._hold_seq
        epoch = self._wordless_epoch
        handle: asyncio.TimerHandle | None = None

        def _fire() -> None:
            nonlocal handle
            if self._wordless is handle:
                self._wordless = None
            loop.create_task(self._release_if_same_hold(seq, "no_speech", wordless=True, epoch=epoch))

        handle = loop.call_later(wait, _fire)
        self._wordless = handle

    async def _release_if_same_hold(
        self, seq: int, reason: str, *, wordless: bool = False, epoch: int | None = None
    ) -> None:
        if not self.holding or seq != self._hold_seq:
            return  # the hold this was armed for has ended
        if wordless and (self._turn_started or epoch != self._wordless_epoch):
            return  # a turn started, or speech resumed after the timer fired
        await self.release(reason)

    def speech_resumed(self) -> None:
        """The detector heard speech start again: a pending quiet release is void."""
        self._wordless_epoch += 1
        self._cancel_wordless()

    def _drop(self) -> None:
        self._dropped += 1
        held_ms = self._stop()
        dropped = len(self._held)
        self._held = []
        self._note("onset_drop", held_ms=held_ms, frames=dropped)
        logger.info("voice_onset_hold_dropped held_ms=%s frames=%d", held_ms, dropped)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, (ProposedUserStartedSpeakingFrame, UserStartedSpeakingFrame)) and self.holding:
            # Words are on their way; the strategy decides, not the detector.
            self._turn_started = True
            self._cancel_wordless()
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
        on_quiet: Callable[[], Awaitable[None]] | None = None,
        on_speech: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._analyzer = analyzer
        self._reply_playing = reply_playing
        self._on_onset = on_onset
        self._on_quiet = on_quiet
        # Every speech start, whether or not a reply is playing.
        self._on_speech = on_speech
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
        started = speaking and not self._speaking
        stopped = self._speaking and not speaking
        self._speaking = speaking
        if started and self._on_speech is not None:
            self._on_speech()
        if started and self._reply_playing():
            await self._on_onset()
        elif stopped and self._on_quiet is not None:
            await self._on_quiet()
