"""voice_onset_hold_v1: hold the reply on local speech onset; the words decide.

Live paired runs measured the barge-in cutoff at ~0.5-0.8 s because Flux
reports a start only with its first interim. These tests pin the hold gate
(held frames kept in order, dropped by an interruption, released otherwise or
on timeout), the onset detector, and the strategy's side: a hold counts as the
reply still playing, and a turn resolved without an interruption releases it.
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    InputAudioRawFrame,
    InterruptionFrame,
    ProposedUserStartedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.utils.asyncio.task_manager import TaskManager
from pipecat.utils.base_object import BaseObject

from app.services.pipecat_voice.backchannel_turn_strategy import (
    BackchannelAwareUserTurnStartStrategy,
)
from app.services.pipecat_voice.onset_hold import (
    OnsetHoldGate,
    SpeechOnsetDetector,
    onset_hold_enabled,
)
from app.services.pipecat_voice.voice_audio_origin import (
    LISTENING,
    SPEAKING,
    VoicePipelineSession,
    get_turn_state,
)

RATE = 16000


def _audio(tag: int) -> TTSAudioRawFrame:
    frame = TTSAudioRawFrame(audio=bytes([tag]) * 640, sample_rate=RATE, num_channels=1)
    frame.tag = tag  # type: ignore[attr-defined]
    return frame


async def _gate(**kwargs: Any) -> tuple[OnsetHoldGate, list[Frame]]:
    gate = OnsetHoldGate(**kwargs)
    await BaseObject.setup(gate, TaskManager())
    sent: list[Frame] = []

    async def _push(frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
        sent.append(frame)

    gate.push_frame = _push  # type: ignore[method-assign]
    return gate, sent


def _tags(frames: list[Frame]) -> list[int]:
    return [f.tag for f in frames if hasattr(f, "tag")]


def test_flag_is_off_unless_set_true() -> None:
    from types import SimpleNamespace

    assert onset_hold_enabled(SimpleNamespace()) is False
    assert onset_hold_enabled(SimpleNamespace(voice_onset_hold_v1="true")) is False
    assert onset_hold_enabled(SimpleNamespace(voice_onset_hold_v1=True)) is True


@pytest.mark.asyncio
async def test_held_audio_is_released_in_order_with_nothing_lost() -> None:
    session = VoicePipelineSession()
    gate, sent = await _gate(voice_session=session)
    await gate.process_frame(_audio(1), FrameDirection.DOWNSTREAM)
    assert gate.hold() is True
    assert session.onset_hold_active is True
    for tag in (2, 3, 4):
        await gate.process_frame(_audio(tag), FrameDirection.DOWNSTREAM)
    assert _tags(sent) == [1], "audio leaves while holding"
    await gate.release("no_interruption")
    assert _tags(sent) == [1, 2, 3, 4]
    assert session.onset_hold_active is False
    await gate.process_frame(_audio(5), FrameDirection.DOWNSTREAM)
    assert _tags(sent) == [1, 2, 3, 4, 5]


@pytest.mark.asyncio
async def test_an_interruption_drops_what_was_held() -> None:
    gate, sent = await _gate()
    gate.hold()
    await gate.process_frame(_audio(1), FrameDirection.DOWNSTREAM)
    await gate.process_frame(_audio(2), FrameDirection.DOWNSTREAM)
    interruption = InterruptionFrame()
    await gate.process_frame(interruption, FrameDirection.DOWNSTREAM)
    assert sent == [interruption], "the interruption passes; the held reply never plays"
    assert gate.holding is False
    await gate.release("late")
    assert sent == [interruption]


@pytest.mark.asyncio
async def test_system_frames_pass_while_holding() -> None:
    gate, sent = await _gate()
    gate.hold()
    start = BotStartedSpeakingFrame()  # a SystemFrame
    await gate.process_frame(start, FrameDirection.DOWNSTREAM)
    await gate.process_frame(_audio(1), FrameDirection.DOWNSTREAM)
    assert sent == [start]


@pytest.mark.asyncio
async def test_an_undecided_hold_is_released_after_the_limit() -> None:
    gate, sent = await _gate(max_hold_s=0.05)
    gate.hold()
    await gate.process_frame(_audio(1), FrameDirection.DOWNSTREAM)
    await asyncio.sleep(0.15)
    assert _tags(sent) == [1]
    assert gate.holding is False


class _FakeAnalyzer:
    def __init__(self, states: list[VADState]) -> None:
        self._states = list(states)
        self.sample_rate = RATE

    def set_sample_rate(self, rate: int) -> None:
        self.sample_rate = rate

    async def analyze_audio(self, _buffer: bytes) -> VADState:
        return self._states.pop(0) if self._states else VADState.QUIET


async def _detector(states: list[VADState], playing: bool) -> tuple[SpeechOnsetDetector, list[Frame], list[int]]:
    onsets: list[int] = []

    async def _onset() -> None:
        onsets.append(1)

    detector = SpeechOnsetDetector(
        analyzer=_FakeAnalyzer(states), reply_playing=lambda: playing, on_onset=_onset
    )
    await BaseObject.setup(detector, TaskManager())
    forwarded: list[Frame] = []

    async def _push(frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
        forwarded.append(frame)

    detector.push_frame = _push  # type: ignore[method-assign]
    return detector, forwarded, onsets


def _mic() -> InputAudioRawFrame:
    return InputAudioRawFrame(audio=b"\x00" * 640, sample_rate=RATE, num_channels=1)


@pytest.mark.asyncio
async def test_onset_over_a_playing_reply_fires_once() -> None:
    states = [VADState.QUIET, VADState.STARTING, VADState.SPEAKING, VADState.SPEAKING, VADState.QUIET]
    detector, forwarded, onsets = await _detector(states, playing=True)
    frames = [_mic() for _ in states]
    for frame in frames:
        await detector.process_frame(frame, FrameDirection.DOWNSTREAM)
    assert forwarded == frames, "every mic frame still reaches STT"
    assert onsets == [1]


@pytest.mark.asyncio
async def test_onset_while_nothing_plays_does_nothing() -> None:
    detector, _, onsets = await _detector([VADState.SPEAKING], playing=False)
    await detector.process_frame(_mic(), FrameDirection.DOWNSTREAM)
    assert onsets == []


@pytest.mark.asyncio
async def test_a_detector_without_an_analyzer_only_forwards() -> None:
    async def _onset() -> None:
        raise AssertionError("never")

    detector = SpeechOnsetDetector(analyzer=None, reply_playing=lambda: True, on_onset=_onset)
    await BaseObject.setup(detector, TaskManager())
    forwarded: list[Frame] = []

    async def _push(frame: Frame, direction: FrameDirection = FrameDirection.DOWNSTREAM) -> None:
        forwarded.append(frame)

    detector.push_frame = _push  # type: ignore[method-assign]
    frame = _mic()
    await detector.process_frame(frame, FrameDirection.DOWNSTREAM)
    assert forwarded == [frame]


# --- the strategy's side ------------------------------------------------


async def _strategy(session: VoicePipelineSession) -> tuple[BackchannelAwareUserTurnStartStrategy, list[Any]]:
    strategy = BackchannelAwareUserTurnStartStrategy(
        enable_interruptions=True, grace_period_s=5.0, max_wordless_wait_s=0.0, voice_session=session
    )
    await BaseObject.setup(strategy, TaskManager())
    started: list[Any] = []

    async def _on_started(_strategy: Any, params: Any) -> None:
        started.append(params)

    async def _noop(*_args: Any, **_kwargs: Any) -> None:
        return None

    strategy.add_event_handler("on_user_turn_started", _on_started)
    strategy.add_event_handler("on_reset_aggregation", _noop)
    strategy.add_event_handler("on_push_frame", _noop)
    strategy.add_event_handler("on_broadcast_frame", _noop)
    return strategy, started


def _held_session() -> tuple[VoicePipelineSession, list[str]]:
    session = VoicePipelineSession()
    releases: list[str] = []

    async def _release(reason: str) -> None:
        releases.append(reason)
        session.onset_hold_active = False

    session.onset_release_handler = _release
    return session, releases


@pytest.mark.asyncio
async def test_a_backchannel_during_a_hold_releases_the_reply() -> None:
    session, releases = _held_session()
    strategy, started = await _strategy(session)
    await strategy.process_frame(BotStartedSpeakingFrame())
    session.onset_hold_active = True
    # The output went quiet because of the hold: not a real stop.
    await strategy.process_frame(BotStoppedSpeakingFrame())
    assert get_turn_state(session) == SPEAKING
    await strategy.process_frame(ProposedUserStartedSpeakingFrame())
    assert started == [], "held open for classification, as while the reply plays"
    await strategy.process_frame(TranscriptionFrame(text="uh-huh", user_id="u", timestamp="t"))
    assert started and started[-1].enable_interruptions is False
    assert releases == ["no_interruption"]
    await strategy.cleanup()


@pytest.mark.asyncio
async def test_a_real_interruption_during_a_hold_does_not_release() -> None:
    session, releases = _held_session()
    strategy, started = await _strategy(session)
    await strategy.process_frame(BotStartedSpeakingFrame())
    session.onset_hold_active = True
    await strategy.process_frame(BotStoppedSpeakingFrame())
    await strategy.process_frame(ProposedUserStartedSpeakingFrame())
    await strategy.process_frame(TranscriptionFrame(text="wait, stop, send it to Dana instead", user_id="u", timestamp="t"))
    assert started and started[-1].enable_interruptions is True
    assert releases == [], "the interruption drops the held reply in the gate"
    await strategy.cleanup()


@pytest.mark.asyncio
async def test_a_settled_hold_restores_listening_when_the_reply_had_stopped() -> None:
    session = VoicePipelineSession()
    strategy, _ = await _strategy(session)
    gate, _ = await _gate(voice_session=session)
    await strategy.process_frame(BotStartedSpeakingFrame())
    gate.hold()
    await strategy.process_frame(BotStoppedSpeakingFrame())
    assert get_turn_state(session) == SPEAKING
    gate._drop()  # an interruption elsewhere ended it
    assert get_turn_state(session) == LISTENING
    await strategy.cleanup()
