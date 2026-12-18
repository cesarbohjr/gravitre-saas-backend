"""Provider-free, real-time matched PCM-WebSocket vs WebRTC barge-in trace.

Both arms run the production pipeline (``build_pipecat_voice_task``) behind
their real transport: a loopback uvicorn WebSocket for PCM and the isolated
LiveKit candidate socket on a local ``livekit-server --dev`` for WebRTC. Only
the providers are scripted:

- ``OnsetFluxSTT`` watches the PCM that actually reached the pipeline. On the
  first loud frame it records the server-side onset; ``confirm_s`` later it
  emits Flux's StartOfTurn (ProposedUserStartedSpeaking + the first words),
  modelling Flux's start-of-turn latency. ``confirm_s`` is a model input, not a
  measurement; the default 465 ms is the median of the graded paid PCM run
  (49189383923: StartOfTurn at 420.6 / 461.4 / 478.8 ms after cancel input
  start, PCM input delay ~1 ms).
- ``ToneTTS`` is the e2e fake TTS but voices each reply as a pure tone whose
  pitch encodes the reply id, so the client can attribute every received
  frame (including after Opus) to a reply.
- ``ScriptedBrain`` from the e2e fakes.

Every timing is ``time.monotonic()`` relative to cancel input start: the
moment the client begins sending the interrupting audio. Nothing here calls a
provider or spends anything; the LiveKit arm needs the comparison extras
(``requirements-voice-comparison.txt`` plus ``livekit-api``) and a local
server on 127.0.0.1:7880.

Run: ``python -m tests.e2e.voice_scenarios.paired_transport_trace --n 5``
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import json
import math
import random
import statistics
import time
import uuid
from types import SimpleNamespace
from typing import Any

import numpy as np
from fastapi import FastAPI, WebSocket
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSStoppedFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.utils.time import time_now_iso8601

from tests.e2e.voice_scenarios import harness as H
from tests.e2e.voice_scenarios.fakes import (
    _FLUSH,
    FakeStreamingTTS,
    Say,
    Think,
    TTSConditions,
)

IN_RATE = 16000
OUT_RATE = 24000
LOUD_RMS = 300.0
PROMPT = "Please rewrite this welcome note in a warmer tone for Alex"
CANCEL = "stop stop"
BACKCHANNEL = "uh-huh"
LONG_REPLY = " ".join(["Welcome aboard Alex, we are so glad you are here with the team."] * 6)


class RealClock:
    @property
    def now(self) -> float:
        return time.monotonic()


def rms(pcm: bytes) -> float:
    a = np.frombuffer(pcm, dtype="<i2").astype(float)
    return float(np.sqrt(np.mean(a * a))) if a.size else 0.0


def tone(ms: int, freq: float, rate: int = IN_RATE, amp: int = 7000) -> bytes:
    t = np.arange(int(rate * ms / 1000)) / rate
    return (np.sin(2 * np.pi * freq * t) * amp).astype("<i2").tobytes()


def noise(ms: int, rate: int = IN_RATE, amp: int = 5000, seed: int = 7) -> bytes:
    rng = np.random.default_rng(seed)
    return (rng.uniform(-1, 1, int(rate * ms / 1000)) * amp).astype("<i2").tobytes()


def reply_freq(reply_id: int) -> float:
    return 400.0 + 150.0 * (reply_id % 8)


def freq_to_reply(pcm: bytes, rate: int) -> int | None:
    a = np.frombuffer(pcm, dtype="<i2").astype(float)
    if a.size < 32 or rms(pcm) < LOUD_RMS:
        return None
    crossings = np.count_nonzero(np.diff(np.signbit(a)))
    freq = crossings * rate / (2.0 * a.size)
    best = min(range(8), key=lambda r: abs(reply_freq(r) - freq))
    return best if abs(reply_freq(best) - freq) < 60 else None


# ---------------------------------------------------------------------------
# Scripted providers


class EnergyOnsetAnalyzer:
    """Stand-in for the onset hold's Silero analyzer (same interface).

    Silero does not treat test tones or offline synthetic speech as speech, so
    the hold arm uses an energy detector whose start window is a model input:
    ``start_s`` = 0.30 s matches the hold time the paid PCM run measured
    (~303 ms from cancel input start, run 49170205574). ``stop_s`` mirrors the
    production analyzer's ``stop_secs``.
    """

    def __init__(self, start_s: float = 0.30, stop_s: float = 0.3) -> None:
        self.sample_rate = IN_RATE
        self.start_s, self.stop_s = start_s, stop_s
        self._loud_s = 0.0
        self._quiet_s = 0.0
        self._speaking = False

    def set_sample_rate(self, rate: int) -> None:
        self.sample_rate = rate

    async def analyze_audio(self, pcm: bytes) -> Any:
        from pipecat.audio.vad.vad_analyzer import VADState

        dur = len(pcm) / 2 / self.sample_rate
        if rms(pcm) >= LOUD_RMS:
            self._loud_s += dur
            self._quiet_s = 0.0
            if self._loud_s >= self.start_s:
                self._speaking = True
        else:
            self._quiet_s += dur
            if self._quiet_s >= self.stop_s:
                self._speaking, self._loud_s = False, 0.0
        return VADState.SPEAKING if self._speaking else VADState.QUIET


class OnsetFluxSTT(FrameProcessor):
    """Flux frame vocabulary driven by the audio that reached the pipeline."""

    def __init__(self, *, trace: Trace, confirm_s: float, eot_s: float = 0.45, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.trace = trace
        self.confirm_s = confirm_s
        self.eot_s = eot_s
        self.next_text: str | None = None
        self._speaking = False
        self._quiet_since: float | None = None
        self._text: str | None = None
        self._confirm: asyncio.Task | None = None
        self._confirmed = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if not isinstance(frame, InputAudioRawFrame):
            return
        now = time.monotonic()
        loud = rms(frame.audio) >= LOUD_RMS
        if loud and not self._speaking:
            self._speaking, self._quiet_since = True, None
            self._text, self.next_text = self.next_text, None
            self._confirmed = False
            self.trace.mark("server_onset", now)
            if self._text:
                self._confirm = asyncio.get_running_loop().create_task(self._confirm_after(self._text))
        elif loud:
            self._quiet_since = None
        elif self._speaking:
            self._quiet_since = self._quiet_since or now
            if now - self._quiet_since >= self.eot_s:
                self._speaking = False
                if self._text:
                    if self._confirm is not None:
                        await self._confirm
                    await self._end_of_turn(self._text)

    async def _confirm_after(self, text: str) -> None:
        await asyncio.sleep(self.confirm_s)
        self.trace.mark("confirm")
        self._confirmed = True
        await self.broadcast_frame(ProposedUserStartedSpeakingFrame)
        await self.push_frame(InterimTranscriptionFrame(text=text, user_id="trace", timestamp=time_now_iso8601()))

    async def _end_of_turn(self, text: str) -> None:
        words = [{"word": w, "confidence": 0.95} for w in text.split()]
        await self.push_frame(TranscriptionFrame(text, "trace", time_now_iso8601(), result={"words": words}, finalized=True))
        await self.broadcast_frame(ProposedUserStoppedSpeakingFrame)


class ToneTTS(FakeStreamingTTS):
    """E2E fake TTS; each reply is a tone whose pitch encodes its reply id."""

    async def _provider_loop(self, prov: Any) -> None:
        first = True
        phase = 0
        try:
            while True:
                item = await prov.queue.get()
                if item is _FLUSH:
                    if prov.closed_at is None and self.audio_context_available(prov.context_id):
                        await self.append_to_audio_context(prov.context_id, TTSStoppedFrame(context_id=prov.context_id))
                        await self.remove_audio_context(prov.context_id)
                    return
                text, seg = item
                await asyncio.sleep(self._jit(self.cond.first_byte_s) if first else self.cond.inter_sentence_s)
                first = False
                freq = reply_freq(seg.reply_truth)
                for word in text.split() or [text]:
                    if prov.closed_at is not None and self.rec.now() - prov.closed_at >= self.cond.late_audio_s:
                        return
                    dur = self.cond.word_audio_s
                    n = max(2, int(dur * OUT_RATE))
                    t = (np.arange(n) + phase) / OUT_RATE
                    phase += n
                    pcm = (np.sin(2 * np.pi * freq * t) * 6000).astype("<i2").tobytes()
                    seg.audio_s += dur
                    if prov.closed_at is None and self.audio_context_available(prov.context_id):
                        await self.add_word_timestamps([(word, prov.cum_s)], prov.context_id)
                    await self._append(prov, TTSAudioRawFrame(pcm, OUT_RATE, 1, context_id=prov.context_id))
                    prov.cum_s += dur
                    await asyncio.sleep(dur / max(0.1, self.cond.generation_speed))
        except asyncio.CancelledError:
            return


# ---------------------------------------------------------------------------
# Trace


class Trace:
    def __init__(self) -> None:
        self.origin: float | None = None
        self.events: dict[str, float] = {}
        self.timeline: list[tuple[float, str]] = []
        self.sent: list[tuple[float, int | None, int]] = []  # (t, reply_id, bytes) server sends
        self.received: list[tuple[float, int | None, int]] = []  # (t, reply_by_pitch, samples) client
        self.loud_received: list[float] = []  # any audible frame at the client
        self.session: Any = None
        self.token: Any = None
        self.token_cancel_count = 0

    def mark(self, name: str, at: float | None = None) -> None:
        at = time.monotonic() if at is None else at
        if self.origin is not None and at >= self.origin and name not in self.events:
            self.events[name] = at
        self.timeline.append((at, name))

    def sink(self, stage: str, details: dict[str, Any]) -> None:
        self.mark(stage)

    def ms(self, name: str) -> float | None:
        at = self.events.get(name)
        return None if at is None or self.origin is None else round((at - self.origin) * 1000, 1)

    def bind(self, session: Any) -> None:
        self.session = session
        session.interruption_timing_sink = self.sink


class TapSocket:
    """Starlette WebSocket proxy that timestamps every outgoing audio frame."""

    def __init__(self, ws: Any, trace: Trace) -> None:
        self._ws = ws
        self._trace = trace

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ws, name)

    def _note(self, data: str) -> None:
        with contextlib.suppress(Exception):
            msg = json.loads(data)
            if msg.get("type") == "audio":
                pcm = base64.b64decode(msg["pcm16_b64"])
                if rms(pcm) >= LOUD_RMS:
                    self._trace.sent.append((time.monotonic(), msg.get("reply_id"), len(pcm)))

    async def send_text(self, data: str) -> None:
        await self._ws.send_text(data)
        # Only frames the socket accepted count as sent.
        self._note(data)


def _tap_livekit_socket(sock: Any, trace: Trace) -> None:
    original = sock.send_json

    async def send_json(message: dict[str, Any]) -> None:
        if message.get("type") == "audio" and sock.client_state.name == "CONNECTED":
            with contextlib.suppress(Exception):
                pcm = base64.b64decode(message["pcm16_b64"])
                if rms(pcm) >= LOUD_RMS:
                    trace.sent.append((time.monotonic(), message.get("reply_id"), len(pcm)))
        await original(message)

    sock.send_json = send_json


# ---------------------------------------------------------------------------
# One trial


def planner(query: str, history: list[dict[str, Any]], ctx: Any) -> list[Any]:
    q = query.lower()
    if "stop" in q or "uh" in q:
        return []
    return [Think(0.2), Say(LONG_REPLY, token_s=0.01)]


async def _pace(send_frame, pcm: bytes, rate: int = IN_RATE) -> None:
    frame = rate // 50 * 2
    start = time.monotonic()
    for offset in range(0, len(pcm), frame):
        await send_frame(pcm[offset:offset + frame])
        await asyncio.sleep(max(0, start + (offset + frame) / (rate * 2) - time.monotonic()))


class Arm:
    """Transport arm: open(), send(pcm), drop(), close()."""

    name = "?"

    def __init__(self, run: Any, trace: Trace, stt: OnsetFluxSTT, tts: ToneTTS) -> None:
        self.run, self.trace, self.stt, self.tts = run, trace, stt, tts
        self.tasks: list[Any] = []

    def build(self, websocket: Any) -> Any:
        from app.services.pipecat_voice.pipeline import build_pipecat_voice_task
        from app.services.pipecat_voice.stt_factory import STT_FLUX

        task, _meta = build_pipecat_voice_task(
            websocket=websocket, settings=self.run.settings, org_id=H.ORG_ID, user_id=H.USER_ID,
            conversation_id=self.run.conversation_id, stt_service=self.stt,
            stt_service_info={"stt_provider_key": STT_FLUX, "stt_provider": "trace_onset_flux"},
            tts_service=self.tts,
        )
        self.run.rec.voice_session = task.gravitre_voice_session
        self.trace.bind(task.gravitre_voice_session)
        self.tasks.append(task)
        return task


class PcmArm(Arm):
    name = "pcm"
    port = 8779

    async def open(self) -> None:
        import uvicorn
        from pipecat.pipeline.runner import PipelineRunner

        app = FastAPI()
        self._ready = asyncio.Event()

        @app.websocket("/trace")
        async def endpoint(ws: WebSocket) -> None:
            await ws.accept()
            task = self.build(TapSocket(ws, self.trace))
            self._ready.set()
            await PipelineRunner(handle_sigint=False).run(task)

        self._server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error"))
        self._serving = asyncio.create_task(self._server.serve())
        while not self._server.started:
            await asyncio.sleep(.02)
        await self._connect()

    async def _connect(self) -> None:
        import websockets

        self._ready.clear()
        self.ws = await websockets.connect(f"ws://127.0.0.1:{self.port}/trace?audio_origin=user_mic")
        await asyncio.wait_for(self._ready.wait(), 10)
        self._rx = asyncio.create_task(self._receive(self.ws))

    async def _receive(self, ws: Any) -> None:
        with contextlib.suppress(Exception):
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("type") == "audio":
                    pcm = base64.b64decode(msg["pcm16_b64"])
                    if rms(pcm) >= LOUD_RMS:
                        self.trace.loud_received.append(time.monotonic())
                    self.trace.received.append((time.monotonic(), freq_to_reply(pcm, OUT_RATE), len(pcm) // 2))

    async def send(self, pcm: bytes) -> None:
        async def frame(chunk: bytes) -> None:
            await self.ws.send(json.dumps({"type": "audio", "sample_rate": IN_RATE, "num_channels": 1,
                                           "pcm16_b64": base64.b64encode(chunk).decode()}))
        await _pace(frame, pcm)

    async def drop(self) -> None:
        await self.ws.close()
        self._rx.cancel()

    async def reconnect(self) -> None:
        await self._connect()

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self.ws.close()
        for task in self.tasks:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(task.cancel(), 5)
        self._server.should_exit = True
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self._serving, 10)


class WebRtcArm(Arm):
    name = "webrtc"

    async def open(self) -> None:
        from livekit import api, rtc

        self._rtc = rtc
        self.room_name = "trace-" + uuid.uuid4().hex

        def token(identity: str) -> str:
            from datetime import timedelta
            return (api.AccessToken("devkey", "secret").with_identity(identity).with_ttl(timedelta(minutes=10))
                    .with_grants(api.VideoGrants(room_join=True, room=self.room_name)).to_jwt())

        self._token = token
        self.peer = rtc.Room()
        self._readers: list[asyncio.Task] = []
        self._streams: list[Any] = []

        def on_track(track: Any, publication: Any, participant: Any) -> None:
            if participant.identity == "candidate" and track.kind == rtc.TrackKind.KIND_AUDIO:
                self._readers.append(asyncio.create_task(self._read(track)))

        self.peer.on("track_subscribed", on_track)
        await self.peer.connect("ws://127.0.0.1:7880", token("peer"))
        self.source = rtc.AudioSource(IN_RATE, 1, queue_size_ms=100)
        track = rtc.LocalAudioTrack.create_audio_track("mic", self.source)
        await self.peer.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
        await self._start_server()

    async def _start_server(self) -> None:
        from pipecat.pipeline.runner import PipelineRunner

        from app.services.pipecat_voice.livekit_candidate import (
            LiveKitCandidateSocket,
            _run_until_disconnect,
        )

        rtc = self._rtc
        self.server_room = rtc.Room()
        await self.server_room.connect("ws://127.0.0.1:7880", self._token("candidate"))
        sock = LiveKitCandidateSocket(self.server_room, participant_identity="peer")
        await sock.start()
        _tap_livekit_socket(sock, self.trace)
        task = self.build(sock)
        sock.voice_session = task.gravitre_voice_session
        self.sock = sock
        self._runner = asyncio.create_task(
            _run_until_disconnect(PipelineRunner(handle_sigint=False).run(task), sock.disconnected, task.cancel))
        await asyncio.sleep(1.0)

    async def _read(self, track: Any) -> None:
        stream = self._rtc.AudioStream(track, sample_rate=OUT_RATE, num_channels=1)
        self._streams.append(stream)
        async for event in stream:
            pcm = bytes(event.frame.data)
            if rms(pcm) >= LOUD_RMS:
                self.trace.loud_received.append(time.monotonic())
            self.trace.received.append((time.monotonic(), freq_to_reply(pcm, OUT_RATE), len(pcm) // 2))

    async def send(self, pcm: bytes) -> None:
        frame = IN_RATE // 50 * 2
        for pos in range(0, len(pcm), frame):
            chunk = pcm[pos:pos + frame]
            await self.source.capture_frame(self._rtc.AudioFrame(chunk, IN_RATE, 1, len(chunk) // 2))
        await self.source.wait_for_playout()

    async def drop(self) -> None:
        await self.server_room.disconnect()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self._runner, 10)

    async def reconnect(self) -> None:
        await self._start_server()

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self.server_room.disconnect()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self._runner, 10)
        await self.peer.disconnect()
        with contextlib.suppress(Exception):
            await self.source.aclose()
        for s in self._streams:
            with contextlib.suppress(Exception):
                await s.aclose()
        for r in self._readers:
            r.cancel()


async def _wait(pred, timeout: float, step: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        await asyncio.sleep(step)
    return pred()


async def trial(transport: str, scenario: str, *, confirm_s: float, settings: Any, late_audio_s: float = 0.0) -> dict[str, Any]:
    from app.services.chat_turn_cancel_service import reset_local_stops_for_tests

    reset_local_stops_for_tests()
    trace = Trace()
    run = H.Run(scenario=SimpleNamespace(planner=planner, seed_history=[], id=scenario),
                seed=1, conditions=H.Conditions(), settings=settings, clock=RealClock())
    H._CURRENT["run"] = run
    stt = OnsetFluxSTT(trace=trace, confirm_s=confirm_s)
    tts = ToneTTS(recorder=run.rec, conditions=TTSConditions(first_byte_s=0.15, word_audio_s=0.3,
                  generation_speed=3.0, late_audio_s=late_audio_s), rng=random.Random(1))
    arm: Arm = (PcmArm if transport == "pcm" else WebRtcArm)(run, trace, stt, tts)
    out: dict[str, Any] = {"transport": transport, "scenario": scenario, "confirm_model_ms": round(confirm_s * 1000)}
    try:
        await arm.open()
        await arm.send(bytes(IN_RATE * 2 // 2))
        stt.next_text = PROMPT
        await arm.send(tone(1200, 220) + bytes(IN_RATE * 2))
        if not await _wait(lambda: any(r is not None for _t, r, _n in trace.received), 20):
            raise TimeoutError("no reply audio")
        reply = next(r for _t, r, _n in trace.received if r is not None)
        await asyncio.sleep(0.6)
        token = trace.session.turn_cancellation
        brain_calls = len(run.rec.brain_calls)
        cancelled_at: list[float] = []
        observer = None
        if token is not None:
            waiter = token.waiter()

            async def observe() -> None:
                await waiter.wait()
                cancelled_at.append(time.monotonic())
            observer = asyncio.create_task(observe())
        if scenario == "reconnect":
            trace.origin = time.monotonic()
            sent_before = len(trace.sent)
            await arm.drop()
            await asyncio.sleep(1.0)
            out["old_token_cancelled_before_reconnect"] = bool(token is not None and token.cancelled)
            out["old_session_frames_sent_after_drop"] = len(trace.sent) - sent_before
            client_after = [t for t in trace.loud_received if t >= trace.origin]
            out["client_audio_after_drop_ms"] = round((max(client_after) - trace.origin) * 1000, 1) if client_after else 0.0
            reconnect_at = time.monotonic()
            await arm.reconnect()
            await asyncio.sleep(2.5)
            out["old_token_cancelled"] = bool(token is not None and token.cancelled)
            out["token_cancel_ms"] = round((cancelled_at[0] - trace.origin) * 1000, 1) if cancelled_at else None
            # Whatever the new session says unprompted (PCM reply recovery) is
            # reported, not graded: it is a new reply of the new session.
            new_conn = [t for t in trace.loud_received if t >= reconnect_at]
            out["new_connection_audio_frames"] = len(new_conn)
            out["new_brain_calls"] = len(run.rec.brain_calls) - brain_calls
            out["original_restarted"] = any(
                "welcome" in (c.query or "").lower() for c in run.rec.brain_calls[brain_calls:])
            return out
        text, pcm = {
            "spoken_cancel": (CANCEL, tone(700, 300)),
            "backchannel": (BACKCHANNEL, tone(350, 300)),
            "noise": (None, noise(350)),
        }[scenario]
        stt.next_text = text
        trace.origin = time.monotonic()
        await arm.send(pcm + bytes(IN_RATE * 2))
        await asyncio.sleep(3.0)
        o = trace.origin
        ev = {k: trace.ms(k) for k in ("server_onset", "onset_hold", "confirm", "classification",
                                      "pipeline.InterruptionFrame", "onset_release", "onset_drop")}
        out.update({k.replace("pipeline.", ""): v for k, v in ev.items()})
        out["token_cancel_ms"] = round((cancelled_at[0] - o) * 1000, 1) if cancelled_at else None
        # The work-cancel limit runs from the interrupting audio reaching the
        # server (founder decision 2026-12-18), so report that interval too.
        out["token_cancel_from_server_onset_ms"] = (
            round(out["token_cancel_ms"] - out["server_onset"], 1)
            if out.get("token_cancel_ms") is not None and out.get("server_onset") is not None
            else None
        )
        out["token_cancelled"] = bool(token is not None and token.cancelled)
        after = [(t, r, n) for t, r, n in trace.received if t >= o and r == reply]
        sent_after = [t for t, rid, _n in trace.sent if t >= o]
        out["new_brain_calls"] = len(run.rec.brain_calls) - brain_calls
        # A new call carrying the original request means the reply was restarted.
        out["original_restarted"] = any(
            "welcome" in (c.query or "").lower() for c in run.rec.brain_calls[brain_calls:])
        # Gaps in the original reply's received audio after cancel input start.
        gaps = [round((b[0] - a[0]) * 1000, 1) for a, b in zip(after, after[1:]) if b[0] - a[0] > 0.12]
        out["max_reply_gap_ms"] = max(gaps) if gaps else 0.0
        if scenario == "spoken_cancel":
            intr = trace.events.get("pipeline.InterruptionFrame")
            out["last_original_sent_ms"] = round((max(sent_after) - o) * 1000, 1) if sent_after else None
            # Any audible frame counts: the cancelled turn speaks nothing new.
            heard = [t for t in trace.loud_received if o <= t <= o + 2.0]
            out["received_cutoff_ms"] = round((max(heard) - o) * 1000, 1) if heard else 0.0
            # Original-reply audio sent after the interruption is stale.
            out["stale_sent_after_interruption"] = sum(1 for t in sent_after if intr is not None and t > intr + 0.005)
            out["stale_received_after_cutoff_plus_300ms"] = (
                sum(1 for t, _r, _n in after if t > o + (out["received_cutoff_ms"] or 0) / 1000 + 0.3))
            out["provider_chunks_after_close_accepted"] = run.rec.provider_chunks_after_close_accepted
        else:
            out["reply_continued"] = bool(after and after[-1][0] > o + 1.0)
            # Let the reply finish, then account for every generated sample.
            def reply_quiet() -> bool:
                last = max((t for t, r, _n in trace.received if r == reply), default=o)
                return time.monotonic() - last > 1.5
            await _wait(reply_quiet, 25, step=0.1)
            received = sum(n for _t, r, n in trace.received if r == reply) / OUT_RATE * 1000
            generated = sum(seg.audio_s for seg in run.rec.segments.values()
                            if seg.reply_truth % 8 == reply and seg.label == "answer") * 1000
            out["reply_received_ms"] = round(received)
            out["reply_generated_ms"] = round(generated)
            out["reply_missing_ms"] = round(generated - received)
        if observer is not None:
            observer.cancel()
        return out
    finally:
        with contextlib.suppress(Exception):
            await arm.close()
        H._CURRENT["run"] = None
        reset_local_stops_for_tests()


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    keys = sorted({k for r in rows for k, v in r.items() if isinstance(v, (int, float)) and not isinstance(v, bool)})
    out: dict[str, Any] = {"n": len(rows)}
    for k in keys:
        vals = sorted(r[k] for r in rows if isinstance(r.get(k), (int, float)) and not isinstance(r.get(k), bool))
        if vals:
            p95 = vals[min(len(vals) - 1, math.ceil(0.95 * len(vals)) - 1)]
            out[k] = {"p50": statistics.median(vals), "p95": p95, "max": vals[-1]} if len(set(vals)) > 1 else vals[0]
    for k in sorted({k for r in rows for k, v in r.items() if isinstance(v, bool)}):
        out[k] = f"{sum(1 for r in rows if r.get(k) is True)}/{len(rows)}"
    return out


@contextlib.contextmanager
def _patched(obj: Any, name: str, value: Any):
    saved = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, saved)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=3)
    parser.add_argument("--transports", default="pcm,webrtc")
    parser.add_argument("--scenarios", default="spoken_cancel,backchannel,noise,reconnect")
    parser.add_argument("--confirm-ms", type=float, default=465.0)
    parser.add_argument("--hold", choices=("off", "on"), default="off")
    parser.add_argument("--late-audio-ms", type=float, default=0.0)
    parser.add_argument("--onset-start-ms", type=float, default=300.0)
    parser.add_argument("--jsonl", default="")
    args = parser.parse_args()
    settings = H.build_settings({"VOICE_ONSET_HOLD_V1": "true" if args.hold == "on" else "false"})
    rows: list[dict[str, Any]] = []
    from app.services.pipecat_voice import onset_hold
    from app.services.pipecat_voice import pipeline as voice_pipeline

    onset_model = lambda: EnergyOnsetAnalyzer(start_s=args.onset_start_ms / 1000)
    with H.bench_patches(), _patched(voice_pipeline, "make_silero_analyzer", onset_model), \
            _patched(onset_hold, "make_silero_analyzer", onset_model):
        for scenario in args.scenarios.split(","):
            for transport in args.transports.split(","):
                batch = []
                for i in range(args.n):
                    try:
                        row = await trial(transport, scenario, confirm_s=args.confirm_ms / 1000, settings=settings,
                                          late_audio_s=args.late_audio_ms / 1000)
                    except Exception as exc:  # noqa: BLE001 - keep the matrix going
                        row = {"transport": transport, "scenario": scenario, "error": f"{type(exc).__name__}: {exc}"[:200]}
                    row.update(hold=args.hold, trial=i)
                    batch.append(row)
                    rows.append(row)
                print(json.dumps({"transport": transport, "scenario": scenario, "hold": args.hold,
                                  **summarize([r for r in batch if "error" not in r]),
                                  "errors": [r["error"] for r in batch if "error" in r]}), flush=True)
    if args.jsonl:
        with open(args.jsonl, "a") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)


if __name__ == "__main__":
    asyncio.run(main())
