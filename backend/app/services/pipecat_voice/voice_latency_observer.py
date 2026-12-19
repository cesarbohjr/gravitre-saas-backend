"""Phase 6 (conversational-realism): live per-stage voice latency observer.

Pipecat ships ``UserBotLatencyObserver`` (measures user-stopped-speaking to
bot-started-speaking, plus a per-service TTFB/text-aggregation breakdown when
``enable_metrics=True``). Real, live-code finding: that observer only starts
its clock on ``VADUserStoppedSpeakingFrame`` — a frame Silero VAD emits. Our
live path uses Deepgram Flux's native end-of-turn detection with NO VAD
stacked (see ``pipeline.py``), so Flux never emits that frame, and the stock
observer's clock would never start on live traffic: ``on_latency_measured``/
``on_latency_breakdown`` would silently never fire for the path that actually
serves gravitre.app today.

This subclass fixes that gap the same way ``BackchannelAwareUserTurnStartStrategy``
(Phase 1) works with Flux: it also starts the clock on
``ProposedUserStoppedSpeakingFrame`` — the real, earliest signal that the
user's audio ended, emitted by Flux itself — while leaving every other stock
behavior (TTFB accumulation, text-aggregation, function-call metrics,
first-bot-speech measurement) untouched.
"""
from __future__ import annotations

import time
from array import array
from collections import deque
from typing import Any

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    EagerTranscriptionFrame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.observers.base_observer import FramePushed
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.processors.frame_processor import FrameDirection

# Input-onset stamp for acceptance timing: loud means a 16-bit peak at or above
# INPUT_ONSET_PEAK; an onset is the first loud frame after INPUT_ONSET_QUIET_S
# of input below it.
INPUT_ONSET_STAGE = "input.audio_onset"
INPUT_ONSET_PEAK = 1000
INPUT_ONSET_QUIET_S = 0.2


class GravitreVoiceLatencyObserver(UserBotLatencyObserver):
    """UserBotLatencyObserver, made to actually fire on the live Flux path.

    With a ``turn_trace`` (voice_turn_trace.VoiceTurnTrace) it also stamps the
    user-speech, TTS and first-audio-out moments of each turn onto that trace.
    """

    def __init__(self, *args: Any, turn_trace: Any | None = None,
                 voice_session: Any | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._turn_trace = turn_trace
        self._voice_session = voice_session
        # Recent frame ids only (an observer sees a frame once per hop). No
        # total cap: a long session must still stamp its latest interruption
        # (Core V3); the acceptance capture bounds what it keeps.
        self._interruption_seen: deque[int] = deque(maxlen=256)
        # Audio frames already counted (an observer sees a frame once per hop).
        self._audio_seen: set[int] = set()
        self._audio_order: deque[int] = deque()
        # Input-onset stamping (acceptance sink only): see _stamp_input_onset.
        self._onset_seen: deque[int] = deque(maxlen=64)
        self._onset_quiet_s = INPUT_ONSET_QUIET_S
        self._onset_stamped = 0

    def _count_audio(self, frame: Any) -> None:
        """Audio seconds for the turn's usage counters (TTS out, input to STT)."""
        trace = self._turn_trace
        if trace is None or not isinstance(frame, (TTSAudioRawFrame, InputAudioRawFrame)):
            return
        key = frame.id
        if key in self._audio_seen:
            return
        self._audio_seen.add(key)
        self._audio_order.append(key)
        if len(self._audio_order) > 512:
            self._audio_seen.discard(self._audio_order.popleft())
        rate = int(getattr(frame, "sample_rate", 0) or 0)
        channels = int(getattr(frame, "num_channels", 1) or 1)
        audio = getattr(frame, "audio", b"") or b""
        if rate <= 0 or not audio:
            return
        seconds = len(audio) / float(2 * channels * rate)
        if isinstance(frame, TTSAudioRawFrame):
            trace.on_tts_audio_seconds(seconds)
        else:
            trace.on_input_audio_seconds(seconds)

    def _stamp_input_onset(self, frame: Any) -> None:
        """Stamp when loud input audio first reaches the pipeline after a quiet stretch.

        Timing only, and only for a trusted acceptance controller's sink: the
        moment interrupting audio arrived at the server, which is where the
        work-cancel limit is measured from. The transport's inbound delay
        (codec framing, jitter buffer, network) is before this moment.
        """
        sink = getattr(self._voice_session, 'interruption_timing_sink', None)
        if not callable(sink) or not isinstance(frame, InputAudioRawFrame):
            return
        key = frame.id
        if key in self._onset_seen:
            return
        self._onset_seen.append(key)
        audio = getattr(frame, "audio", b"") or b""
        rate = int(getattr(frame, "sample_rate", 0) or 0)
        channels = int(getattr(frame, "num_channels", 1) or 1)
        if rate <= 0 or len(audio) < 2:
            return
        samples = array("h")
        samples.frombytes(audio[: len(audio) - (len(audio) % 2)])
        if max(max(samples), -min(samples)) < INPUT_ONSET_PEAK:
            self._onset_quiet_s += len(samples) / float(channels * rate)
            return
        was_quiet = self._onset_quiet_s >= INPUT_ONSET_QUIET_S
        self._onset_quiet_s = 0.0
        if was_quiet and self._onset_stamped < 50:
            self._onset_stamped += 1
            sink(INPUT_ONSET_STAGE, {})

    def _stamp_interruption(self, data: FramePushed) -> None:
        # Trusted acceptance controllers may attach a timing-only sink. Normal
        # sessions allocate no trace records and send no additional client data.
        sink = getattr(self._voice_session, 'interruption_timing_sink', None)
        if not callable(sink) or data.direction != FrameDirection.DOWNSTREAM:
            return
        frame = data.frame
        if not isinstance(frame, (ProposedUserStartedSpeakingFrame,
            ProposedUserStoppedSpeakingFrame, InterimTranscriptionFrame,
            TranscriptionFrame, InterruptionFrame, BotStoppedSpeakingFrame)):
            return
        key = frame.id
        if key in self._interruption_seen:
            return
        self._interruption_seen.append(key)
        text = getattr(frame, 'text', None)
        sink('pipeline.' + type(frame).__name__,
            {'characters': len(text) if isinstance(text, str) else None})

    def _stamp_turn_trace(self, frame: Any) -> None:
        trace = self._turn_trace
        if trace is None:
            return
        # Observers see a frame once per hop; the trace keeps the first stamp.
        if isinstance(frame, TTSAudioRawFrame):
            trace.on_tts_audio()
        elif isinstance(frame, InterimTranscriptionFrame):
            trace.on_interim()
        elif isinstance(frame, EagerTranscriptionFrame):
            trace.on_eager_end_of_turn()
        elif isinstance(frame, TranscriptionFrame):
            trace.on_stt_final()
        elif isinstance(frame, ProposedUserStoppedSpeakingFrame):
            trace.on_user_stopped()
        elif isinstance(frame, BotStartedSpeakingFrame):
            trace.on_bot_started_speaking()

    async def on_push_frame(self, data: FramePushed):
        try:
            self._stamp_interruption(data)
            self._stamp_input_onset(data.frame)
            self._stamp_turn_trace(data.frame)
            self._count_audio(data.frame)
        except Exception:  # noqa: BLE001 - latency evidence must never break the pipeline
            pass
        if data.direction == FrameDirection.DOWNSTREAM:
            if isinstance(data.frame, ProposedUserStartedSpeakingFrame):
                # Mirror the stock class's VADUserStartedSpeakingFrame reset:
                # a fresh user turn is beginning, discard any stale timestamp
                # from a prior proposal that never resolved into a bot reply
                # (e.g. a suppressed backchannel — Phase 1).
                self._user_stopped_time = None
                self._user_turn_start_time = None
                self._user_turn = None
                self._reset_accumulators()
            elif (
                isinstance(data.frame, ProposedUserStoppedSpeakingFrame)
                and self._user_stopped_time is None
            ):
                # Earliest real "user's audio ended" signal on the Flux path.
                # VAD-based paths (if ever reintroduced) still set this more
                # precisely via VADUserStoppedSpeakingFrame in the stock
                # class, so this only fills the gap Flux otherwise leaves
                # empty (Flux has no VAD stacked — see pipeline.py).
                now = time.time()
                self._user_stopped_time = now
                self._user_turn_start_time = now

        await super().on_push_frame(data)
