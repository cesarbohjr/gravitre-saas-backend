from __future__ import annotations

import asyncio
import base64
import json

import pytest
from starlette.websockets import WebSocket

from tests.e2e.voice_sender_probe import ObservedHarnessWebSocket, VoiceSenderProbe


def audio(*, reply_id: int, frames: int = 240) -> str:
    return json.dumps({"type": "audio", "reply_id": reply_id, "sample_rate": 24000,
                       "num_channels": 1, "pcm16_b64": base64.b64encode(b"ab" * frames).decode()})


@pytest.mark.asyncio
async def test_probe_brackets_actual_asgi_send_and_excludes_document_data() -> None:
    now = 40.0
    started = asyncio.Event()
    release = asyncio.Event()
    wire = []
    frame = audio(reply_id=7)

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        wire.append(message)
        if message.get("text") == frame:
            started.set()
            await release.wait()

    scope = {"type": "websocket", "path": "/", "headers": [], "query_string": b""}
    socket = WebSocket(scope, receive, send)
    await socket.accept()
    probe = VoiceSenderProbe(clock=lambda: now)
    wrapped = ObservedHarnessWebSocket(socket, probe)
    probe.produced(pcm=b"ab" * 2400, sample_rate=24000)
    now += 0.025
    pending = asyncio.create_task(wrapped.send_text(frame))
    await started.wait()
    await wrapped.send_text('{"type":"transcript","text":"do not retain"}')
    assert wrapped.client_state == socket.client_state
    now += 0.080
    release.set()
    await pending
    events = probe.snapshot()["events"]
    assert events == [
        {"event": "source_pcm_ready", "at_ms": pytest.approx(0), "pcm_frames": 2400, "sample_rate": 24000},
        {"event": "asgi_audio_send_started", "at_ms": pytest.approx(25), "reply_id": 7, "send_id": 0,
         "pcm_frames": 240, "sample_rate": 24000},
        {"event": "asgi_audio_send_returned", "at_ms": pytest.approx(105), "send_id": 0},
    ]
    assert wire[1]["text"] == frame
    assert wire[2]["text"] == '{"type":"transcript","text":"do not retain"}'
    assert "pcm16_b64" not in repr(events) and "do not retain" not in repr(events)


@pytest.mark.asyncio
async def test_cancelled_send_is_not_counted_as_asgi_return_and_trace_is_bounded() -> None:
    class Unavailable:
        async def send_text(self, data: str) -> None:
            raise asyncio.CancelledError

    probe = VoiceSenderProbe(limit=2)
    with pytest.raises(asyncio.CancelledError):
        await ObservedHarnessWebSocket(Unavailable(), probe).send_text(audio(reply_id=3, frames=1))
    probe.produced(pcm=b"ab" * 21, sample_rate=24000)
    snapshot = probe.snapshot()
    assert snapshot["truncated"] and snapshot["entry_count"] == 3
    assert [row["event"] for row in snapshot["events"]] == ["asgi_audio_send_started", "asgi_audio_send_aborted"]
    assert snapshot["events"][0]["pcm_frames"] == 1


@pytest.mark.asyncio
async def test_sdk_serializer_preserves_reply_id_on_observed_transport() -> None:
    from pipecat.frames.frames import OutputAudioRawFrame
    from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport

    from app.services.pipecat_voice.json_audio_serializer import GravitreJsonAudioSerializer, reply_audio_mark

    messages = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        messages.append(message)

    socket = WebSocket({"type": "websocket", "path": "/", "headers": [], "query_string": b""}, receive, send)
    await socket.accept()
    probe = VoiceSenderProbe()
    wrapped = ObservedHarnessWebSocket(socket, probe)
    transport = FastAPIWebsocketTransport(websocket=wrapped, params=FastAPIWebsocketParams(
        audio_out_enabled=True, audio_out_10ms_chunks=1, serializer=GravitreJsonAudioSerializer(),
    ))
    output = transport.output()
    await output.send_message(reply_audio_mark(19))
    probe.produced(pcm=b"ab" * 2400, sample_rate=24000)
    assert await output._write_frame(OutputAudioRawFrame(audio=b"ab" * 240, sample_rate=24000, num_channels=1))
    wire = json.loads(messages[-1]["text"])
    assert wire["reply_id"] == 19
    assert base64.b64decode(wire["pcm16_b64"]) == b"ab" * 240
    source, start, end = probe.snapshot()["events"]
    assert source["pcm_frames"] == 2400
    assert (start["pcm_frames"], start["reply_id"]) == (240, 19)
    assert start["send_id"] == end["send_id"]
    assert source["at_ms"] <= start["at_ms"] <= end["at_ms"]


def test_sender_timing_distinguishes_source_wait_from_asgi_await() -> None:
    from tests.e2e.voice_sender_probe import attribute_sender_timing

    now = 0.0
    probe = VoiceSenderProbe(clock=lambda: now)
    probe.produced(pcm=b"ab" * 240, sample_rate=24000)
    start = probe.start_send(audio(reply_id=1))
    now = 0.040
    probe.end_send(start, returned=True)
    now = 0.070
    probe.produced(pcm=b"ab" * 240, sample_rate=24000)
    now = 0.075
    start = probe.start_send(audio(reply_id=1))
    now = 0.077
    probe.end_send(start, returned=True)
    receipt = probe.snapshot()
    timing = attribute_sender_timing(receipt)
    assert timing["source_attribution"] == "reconciled_single_reply"
    assert timing["replies"][1]["asgi_await_ms"] == pytest.approx([40, 2])
    assert timing["replies"][1]["gaps"] == [pytest.approx({
        "upstream_ready_wait_ms": 30, "post_ready_pre_send_ms": 5,
    })]
    receipt["events"][-2]["reply_id"] = 2
    multi = attribute_sender_timing(receipt)
    assert multi["source_attribution"] == "unreconciled_source"
    assert multi["replies"][1]["gaps"] == multi["replies"][2]["gaps"] == []
    receipt["truncated"] = True
    assert attribute_sender_timing(receipt)["source_attribution"] == "incomplete_receipt"


@pytest.mark.parametrize("source", [b"xy" * 240 + b"ab" * 240, b"ab" * 240 + b"zz" * 240])
def test_equal_duration_reorder_or_substitution_does_not_attribute_source(source: bytes) -> None:
    from tests.e2e.voice_sender_probe import attribute_sender_timing

    probe = VoiceSenderProbe()
    probe.produced(pcm=source, sample_rate=24000)
    for pcm in (b"ab" * 240, b"xy" * 240):
        wire = json.loads(audio(reply_id=3))
        wire["pcm16_b64"] = base64.b64encode(pcm).decode()
        send_id = probe.start_send(json.dumps(wire))
        probe.end_send(send_id, returned=True)

    receipt = probe.snapshot()
    assert receipt["pcm_identity"] == "different_pcm"
    timing = attribute_sender_timing(receipt)
    assert timing["source_attribution"] == "unverified_pcm_identity"
    assert timing["replies"][3]["gaps"] == []
    assert len(timing["replies"][3]["asgi_await_ms"]) == 2
    assert "digest" not in repr(receipt) and "pcm16_b64" not in repr(receipt)


def test_one_source_chunk_can_reconcile_multiple_ordered_wire_packets() -> None:
    from tests.e2e.voice_sender_probe import attribute_sender_timing

    probe = VoiceSenderProbe()
    probe.produced(pcm=b"ab" * 240 + b"xy" * 240, sample_rate=24000)
    for pcm in (b"ab" * 240, b"xy" * 240):
        wire = json.loads(audio(reply_id=3))
        wire["pcm16_b64"] = base64.b64encode(pcm).decode()
        send_id = probe.start_send(json.dumps(wire))
        probe.end_send(send_id, returned=True)

    receipt = probe.snapshot()
    assert receipt["pcm_identity"] == "matched"
    assert attribute_sender_timing(receipt)["source_attribution"] == "reconciled_single_reply"


@pytest.mark.asyncio
async def test_real_asgi_burst_replay_shows_source_accumulation_during_blocked_write() -> None:
    from pipecat.frames.frames import OutputAudioRawFrame
    from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport

    from app.services.pipecat_voice.json_audio_serializer import GravitreJsonAudioSerializer, reply_audio_mark
    from tests.e2e.voice_sender_probe import attribute_sender_timing

    now = 0.0
    stalled = asyncio.Event()
    release = asyncio.Event()
    packets = [bytes((i, i + 1)) * 240 for i in range(4)]
    wire = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        if message["type"] != "websocket.send":
            return
        wire.append(json.loads(message["text"]))
        if len(wire) == 1:
            stalled.set()
            await release.wait()

    socket = WebSocket({"type": "websocket", "path": "/", "headers": [], "query_string": b""}, receive, send)
    await socket.accept()
    probe = VoiceSenderProbe(clock=lambda: now)
    transport = FastAPIWebsocketTransport(websocket=ObservedHarnessWebSocket(socket, probe),
        params=FastAPIWebsocketParams(audio_out_enabled=True, audio_out_10ms_chunks=1,
                                    serializer=GravitreJsonAudioSerializer()))
    output = transport.output()
    await output.send_message(reply_audio_mark(17))

    async def write(pcm):
        return await output._write_frame(OutputAudioRawFrame(audio=pcm, sample_rate=24000, num_channels=1))

    probe.produced(pcm=b"".join(packets[:2]), sample_rate=24000)
    first = asyncio.create_task(write(packets[0]))
    try:
        await asyncio.wait_for(stalled.wait(), timeout=2)
        now = .020
        probe.produced(pcm=b"".join(packets[2:]), sample_rate=24000)
        now = .060
        release.set()
        assert await asyncio.wait_for(first, timeout=2)
    finally:
        if not first.done():
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)

    for packet in packets[1:]:
        now += .005
        assert await write(packet)

    assert [base64.b64decode(row["pcm16_b64"]) for row in wire] == packets
    timing = attribute_sender_timing(probe.snapshot())
    assert timing["source_attribution"] == "reconciled_single_reply"
    result = timing["replies"][17]
    assert result["asgi_await_ms"] == pytest.approx([60, 0, 0, 0])
    assert result["verified_not_yet_written"] == [
        {"send_id": 0, "before_send_ms": 20, "on_send_return_ms": 30, "source_ready_during_send_ms": 20},
        {"send_id": 1, "before_send_ms": 30, "on_send_return_ms": 20, "source_ready_during_send_ms": 0},
        {"send_id": 2, "before_send_ms": 20, "on_send_return_ms": 10, "source_ready_during_send_ms": 0},
        {"send_id": 3, "before_send_ms": 10, "on_send_return_ms": 0, "source_ready_during_send_ms": 0},
    ]
    assert all(gap["upstream_ready_wait_ms"] == 0 for gap in result["gaps"])


def test_equal_clock_values_do_not_hide_overlapping_asgi_writes() -> None:
    from tests.e2e.voice_sender_probe import attribute_sender_timing

    probe = VoiceSenderProbe(clock=lambda: 0.0)
    probe.produced(pcm=b"ab" * 480, sample_rate=24000)
    first = probe.start_send(audio(reply_id=2))
    second = probe.start_send(audio(reply_id=2))
    probe.end_send(first, returned=True)
    probe.end_send(second, returned=True)
    timing = attribute_sender_timing(probe.snapshot())
    assert timing["source_attribution"] == "inconsistent_order"
    assert timing["replies"][2] == {"asgi_await_ms": [0, 0], "gaps": []}


def test_nominal_media_credit_covers_long_await_but_partitions_late_return() -> None:
    from tests.e2e.voice_sender_probe import attribute_sender_timing

    now = 0.0
    probe = VoiceSenderProbe(clock=lambda: now)

    def write(frames, start, end):
        nonlocal now
        now = start
        send = probe.start_send(audio(reply_id=5, frames=frames))
        now = end
        probe.end_send(send, returned=True)

    probe.produced(pcm=b"ab" * (24 * 110), sample_rate=24000)
    write(24 * 100, 0, .040)
    # 60 ms ASGI await, but first return already supplied 100 ms of media
    # so this subsequent return has no nominal deadline miss.
    write(24 * 10, .055, .115)
    # Third packet needs to return by .150. It misses by 40 ms, in each
    # of the three separable stages; no stage is counted twice.
    now = .160
    probe.produced(pcm=b"ab" * 240, sample_rate=24000)
    write(240, .165, .190)

    reply = attribute_sender_timing(probe.snapshot())["replies"][5]
    assert reply["asgi_await_ms"] == pytest.approx([40, 60, 25])
    budget = reply["nominal_asgi_continuity"]
    assert budget["worst_return_lateness_ms"] == pytest.approx(40)
    assert budget["late_returns"] == [pytest.approx({
        "send_id": 2, "return_lateness_ms": 40, "source_not_ready_ms": 10,
        "ready_not_sending_ms": 5, "awaiting_asgi_ms": 25,
    })]
