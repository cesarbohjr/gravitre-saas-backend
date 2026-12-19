"""voice_onset_hold_v1: the hold must silence audio already queued for the client.

The paired transport trace (tests/e2e/voice_scenarios/paired_transport_trace.py)
showed the frame gate alone held nothing audible: the TTS renders faster than
real time, so seconds of the reply already sit in the output transport's paced
queue when the caller starts talking, and they kept playing until the
interruption. These tests pin the transport-side pause and the hold's
reversibility:

- a hold keeps queued audio queued, in order, and writes it on release;
- a hold that ends in an interruption never writes what waited through it
  (stale audio), while the transport's own post-interruption writes go on;
- the wait is bounded;
- first words that read as a backchannel resume the reply at once without
  deciding the turn, and later words can still interrupt;
- a sound that ends with no turn started (noise) releases the hold at once.
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    ProposedUserStartedSpeakingFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.utils.asyncio.task_manager import TaskManager
from pipecat.utils.base_object import BaseObject

from app.services.pipecat_voice import onset_hold
from app.services.pipecat_voice.onset_hold import (
    ONSET_HOLD_MAX_S,
    WORDLESS_RELEASE_MIN_HOLD_S,
    OnsetHoldGate,
    SpeechOnsetDetector,
)
from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession
from tests.services.pipecat_voice.test_onset_hold import _held_session, _strategy

RATE = 16000


class _Output:
    """The output transport's write as the media sender calls it."""

    def __init__(self) -> None:
        self.written: list[str] = []

    async def write_audio_frame(self, frame: Any) -> bool:
        self.written.append(frame)
        return True


async def _gate(**kwargs: Any) -> tuple[OnsetHoldGate, _Output]:
    gate = OnsetHoldGate(**kwargs)
    await BaseObject.setup(gate, TaskManager())

    async def _push(frame: Any, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
        return None

    gate.push_frame = _push  # type: ignore[method-assign]
    output = _Output()
    gate.pause_transport_output(output)
    return gate, output


@pytest.mark.asyncio
async def test_a_hold_pauses_audio_already_queued_in_the_output_transport() -> None:
    gate, output = await _gate()
    assert await output.write_audio_frame("a1") is True
    gate.hold()
    writing = asyncio.ensure_future(output.write_audio_frame("a2"))
    await asyncio.sleep(0.05)
    assert output.written == ["a1"], "queued reply audio must not reach the client while held"
    await gate.release("no_interruption")
    assert await writing is True
    assert output.written == ["a1", "a2"], "released in order, nothing lost"


@pytest.mark.asyncio
async def test_a_write_held_through_an_interruption_is_discarded() -> None:
    gate, output = await _gate()
    gate.hold()
    stale = asyncio.ensure_future(output.write_audio_frame("cut-reply"))
    await asyncio.sleep(0.02)
    await gate.process_frame(InterruptionFrame(), FrameDirection.DOWNSTREAM)
    assert await stale is False, "the interrupted reply's waiting frame is not written"
    # The transport's own writes after the interruption (silence, next reply).
    assert await asyncio.wait_for(output.write_audio_frame("after"), 0.1) is True
    assert output.written == ["after"]


@pytest.mark.asyncio
async def test_a_held_write_never_waits_past_the_hold_limit() -> None:
    gate, output = await _gate(max_hold_s=0.05)
    gate.hold()
    assert gate._timeout is not None
    gate._timeout.cancel()  # even if the release timer never fires
    started = asyncio.get_running_loop().time()
    assert await asyncio.wait_for(output.write_audio_frame("a"), 2.0) is True
    assert asyncio.get_running_loop().time() - started < 1.0


@pytest.mark.asyncio
async def test_interim_backchannel_words_resume_the_reply_without_deciding() -> None:
    session, releases = _held_session()
    strategy, started = await _strategy(session)
    await strategy.process_frame(BotStartedSpeakingFrame())
    session.onset_hold_active = True
    await strategy.process_frame(BotStoppedSpeakingFrame())
    await strategy.process_frame(ProposedUserStartedSpeakingFrame())
    await strategy.process_frame(InterimTranscriptionFrame(text="uh-huh", user_id="u", timestamp="t"))
    assert releases == ["no_interruption"], "a backchannel's first words end the pause"
    assert started == [], "the turn is still undecided"
    # The caller goes on: the words now ask for something, so the reply is cut.
    await strategy.process_frame(TranscriptionFrame(
        text="uh-huh, wait, stop, send it to Dana instead", user_id="u", timestamp="t"))
    assert started and started[-1].enable_interruptions is True
    await strategy.cleanup()


@pytest.mark.asyncio
async def test_interim_request_words_keep_the_hold() -> None:
    session, releases = _held_session()
    strategy, _ = await _strategy(session)
    await strategy.process_frame(BotStartedSpeakingFrame())
    session.onset_hold_active = True
    await strategy.process_frame(BotStoppedSpeakingFrame())
    await strategy.process_frame(ProposedUserStartedSpeakingFrame())
    await strategy.process_frame(InterimTranscriptionFrame(text="wait", user_id="u", timestamp="t"))
    assert releases == []
    await strategy.cleanup()


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.mark.asyncio
async def test_a_sound_that_ends_with_no_turn_releases_the_hold() -> None:
    session = VoicePipelineSession()
    clock = _Clock()
    gate, output = await _gate(voice_session=session, clock=clock)
    gate.hold()
    writing = asyncio.ensure_future(output.write_audio_frame("a"))
    clock.now += WORDLESS_RELEASE_MIN_HOLD_S
    await gate.release_if_wordless()
    assert gate.holding is False
    assert await writing is True


@pytest.mark.asyncio
async def test_quiet_early_in_a_hold_releases_only_once_the_hold_is_old_enough(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Live run 50439488845, WebRTC spoken cancel 1: 0.3 s of quiet inside the
    # caller's speech released the hold 375 ms in, 66 ms before Flux proposed
    # the turn, and the reply played on. A young hold now waits.
    monkeypatch.setattr(onset_hold, "WORDLESS_RELEASE_MIN_HOLD_S", 0.12)
    gate, _ = await _gate()
    gate.hold()
    await gate.release_if_wordless()
    assert gate.holding is True, "quiet 0 ms into the hold does not release it"
    await asyncio.sleep(0.05)
    assert gate.holding is True
    await asyncio.sleep(0.15)
    assert gate.holding is False, "a sound Flux never reports still releases"


@pytest.mark.asyncio
async def test_speech_starting_again_cancels_a_pending_quiet_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(onset_hold, "WORDLESS_RELEASE_MIN_HOLD_S", 0.08)
    gate, _ = await _gate(max_hold_s=0.5)
    gate.hold()
    await gate.release_if_wordless()
    gate.speech_resumed()
    await asyncio.sleep(0.15)
    assert gate.holding is True, "a pause between words is not the end of the sound"
    # The next quiet stretch, now past the minimum age, releases.
    await gate.release_if_wordless()
    assert gate.holding is False


@pytest.mark.asyncio
async def test_a_turn_starting_cancels_a_pending_quiet_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(onset_hold, "WORDLESS_RELEASE_MIN_HOLD_S", 0.08)
    gate, _ = await _gate(max_hold_s=0.5)
    gate.hold()
    await gate.release_if_wordless()
    await gate.process_frame(ProposedUserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.15)
    assert gate.holding is True, "the strategy decides once words are on their way"
    await gate.release("test")


@pytest.mark.asyncio
async def test_a_pending_quiet_release_never_outlives_its_hold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(onset_hold, "WORDLESS_RELEASE_MIN_HOLD_S", 0.08)
    gate, _ = await _gate(max_hold_s=0.5)
    gate.hold()
    await gate.release_if_wordless()
    await gate.process_frame(InterruptionFrame(), FrameDirection.DOWNSTREAM)
    assert gate.holding is False
    gate.hold()  # a later hold must not be ended by the earlier quiet
    await asyncio.sleep(0.15)
    assert gate.holding is True
    await gate.release("test")


@pytest.mark.asyncio
async def test_a_deferred_release_already_scheduled_cannot_end_the_next_hold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Core review of 513a138d4, O1: the timer's callback runs, hold A ends
    # before the scheduled task runs, hold B starts; B must stay held.
    monkeypatch.setattr(onset_hold, "WORDLESS_RELEASE_MIN_HOLD_S", 0.05)
    gate, _ = await _gate(max_hold_s=5.0)
    gate.hold()
    await gate.release_if_wordless()
    handle = gate._wordless
    assert handle is not None
    handle._run()  # the callback runs: the release task is now scheduled
    gate._stop()  # hold A ends before that task runs
    gate.hold()  # hold B
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert gate.holding is True, "a release armed for hold A must not end hold B"
    await gate.release_if_wordless()
    assert gate._wordless is not None, "hold B keeps its own pending release"
    await gate.release("test")


@pytest.mark.asyncio
async def test_a_timeout_already_scheduled_cannot_end_the_next_hold() -> None:
    gate, _ = await _gate(max_hold_s=5.0)
    gate.hold()
    handle = gate._timeout
    assert handle is not None
    handle._run()
    gate._stop()
    gate.hold()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert gate.holding is True, "hold A's timeout must not end hold B"
    await gate.release("test")


def test_the_minimum_hold_before_a_quiet_release_stays_inside_the_hold_limit() -> None:
    assert 0 < WORDLESS_RELEASE_MIN_HOLD_S < ONSET_HOLD_MAX_S


@pytest.mark.asyncio
async def test_a_sound_flux_reported_as_a_turn_stays_held_for_the_words() -> None:
    gate, _ = await _gate()
    gate.hold()
    await gate.process_frame(ProposedUserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    await gate.release_if_wordless()
    assert gate.holding is True, "the strategy decides once words are on their way"
    await gate.release("test")


class _Analyzer:
    def __init__(self, states: list[VADState]) -> None:
        self._states = list(states)
        self.sample_rate = RATE

    def set_sample_rate(self, rate: int) -> None:
        self.sample_rate = rate

    async def analyze_audio(self, _buffer: bytes) -> VADState:
        return self._states.pop(0)


@pytest.mark.asyncio
async def test_the_detector_reports_when_the_sound_ends() -> None:
    events: list[str] = []

    async def _onset() -> None:
        events.append("onset")

    async def _quiet() -> None:
        events.append("quiet")

    detector = SpeechOnsetDetector(
        analyzer=_Analyzer([VADState.SPEAKING, VADState.SPEAKING, VADState.QUIET, VADState.QUIET]),
        reply_playing=lambda: True, on_onset=_onset, on_quiet=_quiet,
    )
    await BaseObject.setup(detector, TaskManager())

    async def _push(frame: Any, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
        return None

    detector.push_frame = _push  # type: ignore[method-assign]
    for _ in range(4):
        await detector.process_frame(
            InputAudioRawFrame(audio=b"\x00" * 640, sample_rate=RATE, num_channels=1), FrameDirection.DOWNSTREAM)
    assert events == ["onset", "quiet"]


@pytest.mark.asyncio
async def test_the_detector_reports_every_speech_start_even_during_a_hold() -> None:
    events: list[str] = []
    playing = [True]

    async def _onset() -> None:
        events.append("onset")
        playing[0] = False  # e.g. the turn state moved on while the reply is held

    async def _quiet() -> None:
        events.append("quiet")

    detector = SpeechOnsetDetector(
        analyzer=_Analyzer([VADState.SPEAKING, VADState.QUIET, VADState.SPEAKING, VADState.QUIET]),
        reply_playing=lambda: playing[0], on_onset=_onset, on_quiet=_quiet,
        on_speech=lambda: events.append("speech"),
    )
    await BaseObject.setup(detector, TaskManager())

    async def _push(frame: Any, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
        return None

    detector.push_frame = _push  # type: ignore[method-assign]
    for _ in range(4):
        await detector.process_frame(
            InputAudioRawFrame(audio=b"\x00" * 640, sample_rate=RATE, num_channels=1), FrameDirection.DOWNSTREAM)
    assert events == ["speech", "onset", "quiet", "speech", "quiet"]


def test_the_pipeline_pauses_the_output_transport_and_wires_the_quiet_release() -> None:
    import inspect

    from app.services.pipecat_voice import pipeline

    source = inspect.getsource(pipeline.build_pipecat_voice_task)
    assert "onset_gate.pause_transport_output(transport.output())" in source
    assert "on_quiet=onset_gate.release_if_wordless" in source
    assert "on_speech=onset_gate.speech_resumed" in source


def test_longest_hold_wait_stays_inside_the_transport_write_timeout() -> None:
    # Core review of 40d8884d2: a write waiting on the hold sits inside
    # pipecat's own write timeout. Nothing else ties the two values, so pin
    # that every bound a held write can wait for is shorter than that timeout.
    from pipecat.transports.base_transport import TransportParams

    from app.services.pipecat_voice import onset_hold

    write_timeout = TransportParams().audio_out_write_timeout_secs
    longest_wait = onset_hold.ONSET_HOLD_MAX_S + onset_hold.HELD_WRITE_WAIT_MARGIN_S
    assert 0 < longest_wait < write_timeout


@pytest.mark.asyncio
async def test_speech_resuming_after_the_quiet_timer_fired_still_keeps_the_hold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Core note on 513a138d4: the timer's callback has run and the release task
    # is queued when speech resumes; cancelling the handle is then too late.
    monkeypatch.setattr(onset_hold, "WORDLESS_RELEASE_MIN_HOLD_S", 0.05)
    gate, _ = await _gate(max_hold_s=5.0)
    gate.hold()
    await gate.release_if_wordless()
    handle = gate._wordless
    assert handle is not None
    handle._run()  # the callback runs: the release task is now scheduled
    gate.speech_resumed()  # the caller speaks again before that task runs
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert gate.holding is True, "speech that resumed voids the queued quiet release"
    await asyncio.sleep(0.08)
    await gate.release_if_wordless()  # the next quiet stretch, now old enough
    assert gate.holding is False
