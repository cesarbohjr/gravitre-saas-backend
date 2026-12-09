"""Synthetic server-frame evidence, without a browser or an acoustic claim."""
import asyncio
import math
import struct

import pytest
from pipecat.frames.frames import InputAudioRawFrame, InterruptionFrame, OutputAudioRawFrame, StartFrame
from pipecat.processors.frame_processor import FrameDirection
from pipecat.utils.asyncio.task_manager import TaskManager
from pipecat.utils.base_object import BaseObject

from tests.e2e import native_reference_harness as harness


def marker(frequency=0, peak=8000):
    sample_rate = 24000
    pcm = struct.pack(
        "<480h",
        *(int(peak * math.sin(2 * math.pi * frequency * sample / sample_rate)) for sample in range(480)),
    )
    return InputAudioRawFrame(audio=pcm, sample_rate=sample_rate, num_channels=1)


@pytest.mark.asyncio
@pytest.mark.parametrize("confirmations", (2, 3))
async def test_native_reference_requires_consecutive_markers_and_orders_synthetic_hops(monkeypatch, confirmations):
    observed, sent = [], []
    monkeypatch.setattr(harness, "observations", observed)
    processor = harness.ScriptedAudio(confirmation_frames=confirmations)
    await BaseObject.setup(processor, TaskManager())
    direction = FrameDirection.DOWNSTREAM

    async def downstream(frame, _direction=direction):
        sent.append(frame)

    monkeypatch.setattr(processor, "push_frame", downstream)

    async def feed(*frames):
        for frame in frames:
            await processor.process_frame(frame, direction)

    def stages():
        return [
            (row["boundary"], row.get("generation"), row.get("frequency"))
            for row in observed if row["boundary"] != "server_input"
        ]

    try:
        await feed(StartFrame())
        for _ in range(confirmations):
            await feed(marker(440), marker())
        assert not stages(), "silent gaps break a consecutive-marker run"
        assert not any(isinstance(frame, OutputAudioRawFrame) for frame in sent)

        await feed(*(marker(440) for _ in range(confirmations)))
        await asyncio.sleep(0)
        assert stages() == [("marker_committed", None, None), ("server_output", 1, 1100)]
        old = processor.active
        assert old is not None and not old.done()

        await feed(marker(800), marker(800, peak=500))
        await feed(*(marker(800) for _ in range(confirmations - 1)))
        assert processor.active is old, "under-threshold audio resets the replacement marker too"
        await feed(marker(800))
        await asyncio.sleep(0)

        assert old.cancelled()
        assert stages() == [
            ("marker_committed", None, None), ("server_output", 1, 1100),
            ("marker_committed", None, None), ("cancel_requested", 1, None),
            ("producer_cancelled", 1, None), ("interrupt_forwarded", 1, None),
            ("server_output", 2, 1700),
        ]
        media = [frame for frame in sent if isinstance(frame, (OutputAudioRawFrame, InterruptionFrame))]
        assert [type(frame) for frame in media] == [
            OutputAudioRawFrame, InterruptionFrame, OutputAudioRawFrame,
        ]
    finally:
        if processor.active is not None:
            processor.active.cancel()
            await asyncio.gather(processor.active, return_exceptions=True)
        await processor.cleanup()
