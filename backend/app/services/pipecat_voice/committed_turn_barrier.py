"""Voice V2 commit barrier between speculative prefetch and the user aggregator.

Deepgram Flux may emit an EagerTranscriptionFrame with a provisional
ProposedUserStoppedSpeakingFrame before its authoritative final transcript.
The eager transcript can warm a scoped, read-only speculative computation, but
must never reach the user aggregator: it can otherwise start an assistant
response while the user is still talking.

Preserve normal frame order, except a provisional stop is held until the final
TranscriptionFrame. A resumed turn invalidates that pending stop. The original
final transcript and its stop proposal remain owned by Pipecat's turn strategy.
No provider call, tool action, approval or durable history mutation occurs here.
"""
from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from typing import Any

from pipecat.frames.frames import (
    EagerEndOfTurnCancelFrame,
    EagerTranscriptionFrame,
    Frame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor


class CommittedTurnBarrierProcessor(FrameProcessor):
    """Never promote probable-EOT into an aggregator-owned committed user turn."""

    def __init__(self, *, clock: Callable[[], float] = time.perf_counter,
                 evidence: Any | None = None, voice_session: Any | None = None,
                 dispatch_diagnostic_sink: Any | None = None,
                 speculative_coordinator: Any | None = None,
                 **kwargs):
        super().__init__(**kwargs)
        self._hold_clock = clock
        self._evidence = evidence
        self._voice_session = voice_session
        self._filler_at_start = 0
        self._speculative_coordinator = speculative_coordinator
        self._final_identity = None
        self._recent_provider_finals = deque(maxlen=128)
        self._pending_stop: Frame | None = None
        self._pending_stop_at: float | None = None
        self._last_stop_hold_ms: float | None = None
        self._final_seen = False
        self._stop_forwarded = False
        # Exact provider retransmission is not a second user turn. The
        # timestamp key avoids suppressing two legitimate identical replies.
        self._recent_final_keys: deque[tuple[str, str, str]] = deque(maxlen=32)
        self._suppressed_eager = 0
        self._dispatch_diagnostic_sink = dispatch_diagnostic_sink

    @property
    def suppressed_eager_count(self) -> int:
        return self._suppressed_eager

    @property
    def last_stop_hold_ms(self) -> float | None:
        """Measured hold of the last released stop; never contains user text."""
        return self._last_stop_hold_ms

    def _dispatch_note(self, stage: str, frame: Frame) -> None:
        if self._dispatch_diagnostic_sink is not None:
            try:
                self._dispatch_diagnostic_sink(stage, {"frame_id": frame.id, "frame_type": type(frame).__name__})
            except Exception:
                pass

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if direction != FrameDirection.DOWNSTREAM:
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, EagerTranscriptionFrame):
            if self._evidence is not None:
                self._evidence.eager()
            self._final_seen = False
            self._final_identity = None
            self._suppressed_eager += 1
            self._dispatch_note("eager_suppressed", frame)
            return

        if isinstance(frame, EagerEndOfTurnCancelFrame):
            if self._evidence is not None:
                self._evidence.eager_cancel()
            # The speaker continued. Never replay a provisional stop.
            self._pending_stop = None
            self._pending_stop_at = None
            self._final_seen = False
            self._final_identity = None
            if self._speculative_coordinator is not None:
                self._speculative_coordinator.invalidate_provider_candidate()
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, ProposedUserStartedSpeakingFrame):
            self._filler_at_start = int(getattr(
                self._voice_session, 'filler_finals_dropped', 0
            ) or 0)
            if self._evidence is not None:
                self._evidence.new_start()
            # A fresh utterance invalidates a stop from a previous candidate.
            self._pending_stop = None
            self._pending_stop_at = None
            self._final_seen = False
            self._stop_forwarded = False
            self._final_identity = None
            if self._speculative_coordinator is not None:
                self._speculative_coordinator.invalidate_provider_candidate()
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, ProposedUserStoppedSpeakingFrame):
            if (not self._final_seen and self._voice_session is not None
                    and int(getattr(self._voice_session, 'filler_finals_dropped', 0) or 0)
                    > self._filler_at_start):
                # The upstream utterance gate discarded the only final as
                # filler. Do not deadlock Pipecat waiting for an impossible
                # TranscriptionFrame. This is NOT a committed user request.
                self._pending_stop = None
                self._pending_stop_at = None
                self._stop_forwarded = True
                await self.push_frame(frame, direction)
                return
            if self._stop_forwarded:
                if self._evidence is not None:
                    self._evidence.duplicate_stop()
                # A duplicate native stop must never trigger a second answer.
                return
            if not self._final_seen:
                # Retain the earliest proposal time if Flux retries its stop.
                if self._pending_stop_at is None:
                    self._pending_stop_at = self._hold_clock()
                self._pending_stop = frame
                self._dispatch_note("stop_held", frame)
                return
            self._stop_forwarded = True
            if self._speculative_coordinator is not None:
                self._speculative_coordinator.commit_provider_candidate(self._final_identity if self._final_identity == getattr(frame, 'gravitre_provider_turn', None) else None)
            if self._evidence is not None:
                self._evidence.stop()
            self._dispatch_note("stop_forwarded", frame)
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, TranscriptionFrame):
            # A retransmitted provider final must not enter the LLM context
            # twice. Identical text at a NEW timestamp remains a new utterance.
            identity = getattr(frame, 'gravitre_provider_turn', None)
            if identity is not None and identity in self._recent_provider_finals:
                if self._evidence is not None:
                    self._evidence.duplicate_final()
                return
            timestamp = str(getattr(frame, "timestamp", "") or "")
            if timestamp:
                key = (
                    str(getattr(frame, "user_id", "") or ""),
                    timestamp,
                    str(getattr(frame, "text", "") or ""),
                )
                if key in self._recent_final_keys:
                    if self._evidence is not None:
                        self._evidence.duplicate_final()
                    return
                self._recent_final_keys.append(key)
            self._final_identity = identity
            if identity is not None:
                self._recent_provider_finals.append(identity)
            self._dispatch_note("final_forwarded", frame)
            # Pipecat must receive authoritative words before resolving stop.
            if self._evidence is not None:
                self._evidence.final()
            await self.push_frame(frame, direction)
            if self._pending_stop is not None:
                pending = self._pending_stop
                self._pending_stop = None
                if self._pending_stop_at is not None:
                    self._last_stop_hold_ms = max(
                        0.0, (self._hold_clock() - self._pending_stop_at) * 1000.0
                    )
                self._pending_stop_at = None
                self._dispatch_note("stop_forwarded", pending)
                if self._speculative_coordinator is not None:
                    self._speculative_coordinator.commit_provider_candidate(self._final_identity if self._final_identity == getattr(pending, 'gravitre_provider_turn', None) else None)
                await self.push_frame(pending, direction)
                self._stop_forwarded = True
                if self._evidence is not None:
                    self._evidence.stop()
            self._final_seen = True
            return

        await self.push_frame(frame, direction)
