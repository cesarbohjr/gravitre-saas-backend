"""The start of a reply goes to the browser at once; the rest keeps its pace."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

pytest.importorskip("pipecat")

from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams  # noqa: E402

from app.services.pipecat_voice import browser_audio_pace as pace  # noqa: E402

CHUNK_S = 0.01


@pytest.fixture()
def clock(monkeypatch):
    now = [100.0]

    async def sleep(seconds):
        now[0] += seconds

    monkeypatch.setattr(pace.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(pace.asyncio, "sleep", sleep)
    return now


def _output():
    output = pace.BrowserAudioOutput(MagicMock(), AsyncMock(), FastAPIWebsocketParams())
    output._audio_chunk_size, output._sample_rate = int(24000 * CHUNK_S) * 2, 24000
    output._send_interval = output.audio_chunk_size / output.sample_rate / 2  # The SDK's own sum: bytes, so real time.
    assert output._send_interval == CHUNK_S
    return output


def _send(output, clock, seconds):
    """How long sending this much audio takes, and how much was sent before the first wait."""
    async def run():
        began, first = clock[0], None
        for n in range(round(seconds / CHUNK_S)):
            await output._write_audio_sleep()
            if first is None and clock[0] > began:
                first = n * CHUNK_S
        return clock[0] - began, first

    return asyncio.new_event_loop().run_until_complete(run())


def test_the_start_of_a_reply_is_sent_at_once_and_the_rest_as_fast_as_it_plays(clock):
    took, at_once = _send(_output(), clock, 4.0)
    assert at_once == pytest.approx(pace.HEAD_START_S, abs=2 * CHUNK_S)
    assert took == pytest.approx(4.0 - pace.HEAD_START_S, abs=2 * CHUNK_S)


def test_a_long_reply_gets_one_head_start_even_when_a_little_late(clock):
    output = _output()
    _send(output, clock, 2.0)
    clock[0] += 0.05  # A busy moment: it catches up on that, and no more.
    _, at_once = _send(output, clock, 2.0)
    assert at_once == pytest.approx(0.05, abs=2 * CHUNK_S)


@pytest.mark.parametrize("pause", ["quiet", "interrupted"])
def test_the_next_reply_gets_its_own_head_start(clock, pause):
    output = _output()
    _send(output, clock, 2.0)
    if pause == "quiet":
        clock[0] += 5
    else:
        output._next_send_time = 0  # What the SDK does when the person interrupts.
    _, at_once = _send(output, clock, 2.0)
    assert at_once == pytest.approx(pace.HEAD_START_S, abs=2 * CHUNK_S)


def test_what_is_sent_at_once_is_just_enough_to_start():
    from pathlib import Path
    import re

    page = (Path(__file__).parents[4] / "apps/web/lib/voice-pcm-player.ts").read_text()
    assert "PCM_WORKLET_READY_S = PCM_WORKLET_CANDIDATE_LEAD_S\n" in page
    ready = float(re.search(r"CANDIDATE_LEAD_S = ([\d.]+)", page)[1])
    assert ready < pace.HEAD_START_S <= ready + 0.05


def test_voice_sends_through_it():
    transport = pace.BrowserAudioTransport(websocket=MagicMock(), params=FastAPIWebsocketParams())
    assert isinstance(transport.output(), pace.BrowserAudioOutput)
