"""Phase 6 (conversational-realism): GravitreVoiceLatencyObserver on the live Flux path.

Real, live-framework tests using actual Pipecat frame classes and the actual
``UserBotLatencyObserver`` base class - not a hand-rolled fake. Confirms the
root-cause fix: the stock observer only starts its clock on
``VADUserStoppedSpeakingFrame`` (a frame Flux, which has no VAD stacked, never
emits - see ``pipeline.py``), so without this subclass, live voice latency
signals would silently never fire.
"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import FramePushed
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineTask
from pipecat.processors.frame_processor import FrameDirection

from app.services.pipecat_voice.voice_latency_observer import GravitreVoiceLatencyObserver


def _named_processor(label: str) -> SimpleNamespace:
    """Pipecat observers read processor.name; None is not a processor."""
    return SimpleNamespace(name=label)


def _pushed(frame, *, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> FramePushed:
    return FramePushed(
        source=_named_processor("test-source"),  # type: ignore[arg-type]
        destination=_named_processor("test-destination"),  # type: ignore[arg-type]
        frame=frame,
        direction=direction,
        timestamp=0,
    )


async def _observer() -> GravitreVoiceLatencyObserver:
    obs = GravitreVoiceLatencyObserver()
    obs._register_event_handler("on_latency_measured")
    obs._register_event_handler("on_latency_breakdown")
    obs._register_event_handler("on_first_bot_speech_latency")
    return obs


@pytest.mark.asyncio
async def test_optional_interruption_trace_deduplicates_without_retaining_words():
    from pipecat.frames.frames import InterimTranscriptionFrame
    records = []
    session = SimpleNamespace(interruption_timing_sink=lambda stage, details: records.append((stage, details)))
    observer = GravitreVoiceLatencyObserver(voice_session=session)
    frame = InterimTranscriptionFrame('private synthetic words', '', '2026-10-30T00:00:00Z')
    await observer.on_push_frame(_pushed(frame))
    await observer.on_push_frame(_pushed(frame))
    assert records == [('pipeline.InterimTranscriptionFrame', {'characters': 23})]
    assert 'private' not in str(records)


@pytest.mark.asyncio
async def test_input_onset_is_stamped_once_per_loud_stretch_and_only_for_a_sink():
    import struct

    from pipecat.frames.frames import InputAudioRawFrame

    from app.services.pipecat_voice.voice_latency_observer import INPUT_ONSET_STAGE

    def frame(level: int) -> InputAudioRawFrame:
        return InputAudioRawFrame(struct.pack("<160h", *([level] * 160)), 16000, 1)  # 10 ms

    records = []
    session = SimpleNamespace(interruption_timing_sink=lambda stage, details: records.append((stage, details)))
    observer = GravitreVoiceLatencyObserver(voice_session=session)
    loud = frame(8000)
    await observer.on_push_frame(_pushed(loud))
    await observer.on_push_frame(_pushed(loud))  # the same frame at a later hop
    await observer.on_push_frame(_pushed(frame(8000)))  # still the same loud stretch
    assert records == [(INPUT_ONSET_STAGE, {})]
    for _ in range(10):  # 100 ms of quiet is a gap inside speech, not a new onset
        await observer.on_push_frame(_pushed(frame(0)))
    await observer.on_push_frame(_pushed(frame(8000)))
    assert len(records) == 1
    for _ in range(25):  # 250 ms of quiet, then sound again
        await observer.on_push_frame(_pushed(frame(0)))
    await observer.on_push_frame(_pushed(frame(8000)))
    assert records == [(INPUT_ONSET_STAGE, {}), (INPUT_ONSET_STAGE, {})]

    silent_session = SimpleNamespace()
    plain = GravitreVoiceLatencyObserver(voice_session=silent_session)
    await plain.on_push_frame(_pushed(frame(8000)))
    assert not hasattr(silent_session, "interruption_timing_sink") and plain._onset_stamped == 0


class TestFluxPathStartsTheClock:
    @pytest.mark.asyncio
    async def test_proposed_user_stopped_speaking_starts_measurement_stock_class_misses(self):
        """MUTATION PROOF: without the ProposedUserStoppedSpeakingFrame branch,
        _user_stopped_time stays None forever on the Flux path (no VAD stacked),
        so on_latency_measured/on_latency_breakdown would never fire live.
        """
        obs = await _observer()
        measured: list[float] = []
        obs.add_event_handler("on_latency_measured", lambda _o, secs: measured.append(secs))

        await obs.on_push_frame(_pushed(ProposedUserStoppedSpeakingFrame()))
        assert obs._user_stopped_time is not None

        await obs.on_push_frame(_pushed(BotStartedSpeakingFrame()))
        # on_latency_measured handlers run as spawned tasks (BaseObject's
        # non-sync event dispatch), not inline — yield once for it to run.
        await asyncio.sleep(0.05)
        assert len(measured) == 1
        assert measured[0] >= 0

    @pytest.mark.asyncio
    async def test_stock_vad_stopped_frame_still_works_unmodified(self):
        """Non-Flux (VAD) paths must keep behaving exactly as the stock class does."""
        obs = await _observer()
        measured: list[float] = []
        obs.add_event_handler("on_latency_measured", lambda _o, secs: measured.append(secs))

        frame = VADUserStoppedSpeakingFrame(stop_secs=0.4)
        frame.timestamp = time.time()
        await obs.on_push_frame(_pushed(frame))
        assert obs._user_stopped_time is not None

        await obs.on_push_frame(_pushed(BotStartedSpeakingFrame()))
        await asyncio.sleep(0.05)
        assert len(measured) == 1

    @pytest.mark.asyncio
    async def test_first_proposal_wins_not_overwritten_by_a_second(self):
        obs = await _observer()
        await obs.on_push_frame(_pushed(ProposedUserStoppedSpeakingFrame()))
        first = obs._user_stopped_time
        await obs.on_push_frame(_pushed(ProposedUserStoppedSpeakingFrame()))
        assert obs._user_stopped_time == first

    @pytest.mark.asyncio
    async def test_upstream_frames_are_ignored(self):
        obs = await _observer()
        await obs.on_push_frame(
            _pushed(ProposedUserStoppedSpeakingFrame(), direction=FrameDirection.UPSTREAM)
        )
        assert obs._user_stopped_time is None

    @pytest.mark.asyncio
    async def test_proposed_user_started_speaking_resets_stale_pending_state(self):
        """MUTATION PROOF: a fresh user turn beginning (e.g. after a suppressed
        backchannel - Phase 1) must discard a stale timestamp, or a later
        completed turn would report a bogus, inflated latency measured from
        the wrong starting point.
        """
        obs = await _observer()
        await obs.on_push_frame(_pushed(ProposedUserStoppedSpeakingFrame()))
        assert obs._user_stopped_time is not None

        await obs.on_push_frame(_pushed(ProposedUserStartedSpeakingFrame()))
        assert obs._user_stopped_time is None


def test_pipeline_task_accepts_the_subclass_as_an_observer():
    """Confirms GravitreVoiceLatencyObserver is a drop-in for PipelineTask's
    observers=[...] kwarg — the exact call shape used in pipeline.py — with a
    real Pipeline/PipelineTask construction, not a mock."""
    obs = GravitreVoiceLatencyObserver()
    task = PipelineTask(Pipeline([]), observers=[obs])
    assert obs in task._observer._observers  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_a_long_session_still_stamps_its_latest_interruption():
    # Core V3: the observer stopped stamping after 200 distinct frames.
    from pipecat.frames.frames import ProposedUserStartedSpeakingFrame

    records = []
    session = SimpleNamespace(interruption_timing_sink=lambda stage, details: records.append(stage))
    observer = GravitreVoiceLatencyObserver(voice_session=session)
    for _ in range(300):
        await observer.on_push_frame(_pushed(ProposedUserStartedSpeakingFrame()))
    latest = ProposedUserStartedSpeakingFrame()
    await observer.on_push_frame(_pushed(latest))
    await observer.on_push_frame(_pushed(latest))  # the same frame at a later hop
    assert len(records) == 301
