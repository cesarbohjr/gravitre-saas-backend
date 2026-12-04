"""Offline, one-session test transport for PCM approval and a real Core callback."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
import base64
import json
import math
import os
from pathlib import Path
import subprocess
import socket
import struct
import tempfile
import threading
import urllib.parse
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

import uvicorn
import websockets
from fastapi import FastAPI, WebSocket
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.pipeline.runner import PipelineRunner
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.utils.time import time_now_iso8601

from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService
from app.services.pipecat_voice.pipeline import build_pipecat_voice_task
from app.services.pipecat_voice.stt_factory import STT_FLUX
from tests.e2e.pipecat_voice_harness_server import ToneTTS


class PcmApprovalSTT(FrameProcessor):
    """Finalize yes only after enough real PCM energy and a silence boundary."""

    def __init__(self, user_id):
        super().__init__()
        self.user_id = user_id
        self.turns = self.active = self.quiet = self.discarded_unfinalized = 0

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if not isinstance(frame, InputAudioRawFrame) or not frame.audio:
            return
        samples = tuple(v for (v,) in struct.iter_unpack("<h", frame.audio))
        if sum(x*x for x in samples) > len(samples) * 200**2:
            if not self.active:
                await self.broadcast_frame(ProposedUserStartedSpeakingFrame)
            self.active += len(samples)
            self.quiet = 0
        elif self.active:
            self.quiet += len(samples)
            if self.quiet < frame.sample_rate // 8:
                return
            enough = self.active >= frame.sample_rate // 5
            self.active = self.quiet = 0
            if enough:
                self.turns += 1
                await self.push_frame(TranscriptionFrame("yes", self.user_id, time_now_iso8601(), finalized=True))
            await self.broadcast_frame(ProposedUserStoppedSpeakingFrame)
            if not enough:
                self.discarded_unfinalized += 1


# Fixture-only fingerprints; neither spoken words nor live TTS quality are inferred.
_APPROVAL_TONES = (("Superseded QA", 700), ("Joined QA", 1400), ("Received for independent verification", 2400))


class JoinedApprovalToneTTS(ToneTTS):
    def __init__(self, *, stt: PcmApprovalSTT):
        super().__init__(sample_rate=24000)
        self._approval_stt = stt

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        turn = self._approval_stt.turns
        assert 1 <= turn <= len(_APPROVAL_TONES), "unexpected approval synthesis turn"
        match = [(index, hz) for index, (label, hz) in enumerate(_APPROVAL_TONES, 1) if label in text]
        if not match:
            async for frame in super().run_tts(text, context_id):
                yield frame
            return
        assert len(match) == 1 and match[0][0] == turn, "crossed approval synthesis stages"
        hz = match[0][1]
        rate = self.sample_rate or 24000
        pcm = b"".join(
            struct.pack("<h", round(6000 * math.sin(2 * math.pi * hz * i / rate)))
            for i in range(rate // 5)
        )
        await self.stop_ttfb_metrics()
        yield TTSAudioRawFrame(pcm, rate, 1, context_id=context_id)


def _require_one_joined_chromium_pass(report):
    """Only a single exact, non-skipped Chromium test can qualify the fixture."""
    target = "joined Chromium PCM approval keeps one scoped Core write"

    def all_specs(suites):
        for suite in suites:
            yield from suite.get("specs", [])
            yield from all_specs(suite.get("suites", []))

    specs = list(all_specs(report.get("suites", [])))
    stats = report.get("stats", {})
    assert not report.get("errors") and all(
        stats.get(key) == value
        for key, value in {"expected": 1, "unexpected": 0, "flaky": 0, "skipped": 0}.items()
    ), "joined Chromium reporter did not return exactly one clean pass"
    assert len(specs) == 1 and specs[0].get("title") == target, "wrong joined browser spec"
    assert specs[0].get("file") == "voice-duplex-browser.spec.ts", "wrong joined browser test file"
    tests = specs[0].get("tests", [])
    assert len(tests) == 1 and tests[0].get("projectName") == "chromium", "wrong browser project"
    test = tests[0]
    attempts = test.get("results", [])
    assert test.get("expectedStatus") == "passed" and test.get("status") == "expected", "joined browser test did not pass"
    assert len(attempts) == 1 and attempts[0].get("status") == "passed" and attempts[0].get("retry") == 0, (
        "joined browser journey must pass on its first attempt"
    )


def _validate_joined_render_receipt(receipt):
    """Check the bounded stage summary without exposing raw browser PCM."""
    assert isinstance(receipt, dict) and set(receipt) == {"sampleRate", "stages", "clippedInputFrame"}
    rate, stages = receipt["sampleRate"], receipt["stages"]
    assert type(rate) is int and 16000 <= rate <= 96000, "invalid render sample rate"
    assert isinstance(stages, list) and len(stages) == 3, "missing render stage"
    previous_reply, previous_frame = -1, -1
    ingress_frames = []
    total_blocks = 0
    for i, row in enumerate(stages):
        assert isinstance(row, dict) and set(row) == {
            "stage", "wireReplyId", "blocks", "firstFrame", "lastFrame", "ingressFrame",
        }, "unexpected receipt fields"
        assert all(type(value) is int for value in row.values()), "noninteger render field"
        assert row["stage"] == i
        reply, blocks, first, last = (row[k] for k in ("wireReplyId", "blocks", "firstFrame", "lastFrame"))
        assert previous_reply < reply <= 2**53 - 1, "stale or unsafe wire reply identity"
        ingress = row["ingressFrame"]
        assert previous_frame < ingress <= first <= last <= 100 * rate, "render not bounded by input"
        ingress_frames.append(ingress)
        assert 3 <= blocks <= 12000 and last - first >= (blocks - 1) * 128, "insufficient render blocks"
        assert (last - first) % 128 == 0, "misaligned render frames"
        total_blocks += blocks
        previous_reply, previous_frame = reply, last
    clipped = receipt["clippedInputFrame"]
    assert type(clipped) is int and ingress_frames[1] < clipped < ingress_frames[2], "invalid clipped input boundary"
    assert total_blocks <= 12000, "render blocks exceed witness capacity"
    return receipt


def _joined_render_receipt_bytes(receipt, source_sha, clipped_unfinalized):
    """Archive a single JSON value with a real terminal LF, never escaped text."""
    return (json.dumps({
        "schema": "gravitre.joined-pcm-render.v2",
        "sourceSha": source_sha,
        "clippedUnfinalizedTurns": clipped_unfinalized,
        **receipt,
    }, sort_keys=True) + "\n").encode("utf-8")


def exercise_pcm_socket(*, settings, org, actor, conversation, old_state, current_state,
                        approved_revision, invoke_core, write_count, browser=False):
    """Keep one production Pipecat session; never inject an approval ContextVar."""
    from app.services.approval_expectation import expected_approval
    from app.services.speculative_execution import is_speculative

    assert not (settings.deepgram_api_key or settings.elevenlabs_api_key)
    stt = PcmApprovalSTT(actor)
    voice_app = FastAPI()
    responses = []
    pcm_frames = []
    voice_errors = []
    socket_sessions = 0

    async def revision(_settings, *, org_id, conversation_id):
        assert (org_id, conversation_id) == (org, conversation)
        return old_state if stt.turns < 2 else current_state

    class ScriptedIntelligence:
        async def execute_task_streaming(self, **kwargs):
            assert not is_speculative(), "speculative work must not dispatch a write"
            bound = expected_approval()
            assert bound is not None and bound.approval_action_id == approved_revision
            assert str(kwargs.get("conversation_id")) == conversation
            assert stt.turns == 3 and not responses
            responses.append(await asyncio.to_thread(invoke_core))
            reply = "Received for independent verification."
            yield AssistantStreamEvent(sse_type="text-delta", payload={"delta": reply})
            yield AssistantStreamComplete(full_content=reply, tool_results=[], react_result=None, model="test")

    @voice_app.get("/harness/joined-progress")
    async def counters():
        # No credentials, approval identities or write endpoint are given to
        # Chromium. It drives only the microphone on this test socket.
        return {
            "sessions": socket_sessions, "turns": stt.turns,
            "handoffs": len(responses), "writes": write_count(),
            "discardedUnfinalized": stt.discarded_unfinalized,
        }

    @voice_app.websocket("/api/voice/pipecat/ws")
    @voice_app.websocket("/pcm")
    async def pcm(ws: WebSocket):
        nonlocal socket_sessions
        socket_sessions += 1
        if socket_sessions != 1:
            # A retry cannot share the fixture's conversation counters while
            # bypassing the one-connection acceptance requirement.
            await ws.close(code=1008)
            return
        await ws.accept()
        task, _ = build_pipecat_voice_task(
            websocket=ws, settings=settings, org_id=org, user_id=actor,
            conversation_id=conversation, stt_service=stt,
            stt_service_info={"stt_provider_key": STT_FLUX, "stt_provider": "offline_pcm"},
            tts_service=JoinedApprovalToneTTS(stt=stt) if browser else ToneTTS(sample_rate=24000),
            strict_injected_tts_generation=True,
        )
        try:
            await PipelineRunner(handle_sigint=False).run(task)
        except Exception as exc:
            voice_errors.append(type(exc).__name__)
            raise

    async def call(port):
        uri = f"ws://127.0.0.1:{port}/pcm?" + urllib.parse.urlencode({"audio_origin": "user_mic"})
        async with websockets.connect(uri, proxy=None) as ws:
            async def ready():
                while json.loads(await ws.recv()).get("type") != "session.ready":
                    pass
            await asyncio.wait_for(ready(), timeout=12)
            replies = []
            async def collect():
                async for payload in ws:
                    body = json.loads(payload)
                    if body.get("type") == "assistant_text":
                        replies.append(str(body.get("delta", "")))
                    elif body.get("type") == "audio" and body.get("pcm16_b64"):
                        pcm_frames.append(1)
            collect_task = asyncio.create_task(collect())
            tone = b"".join(struct.pack("<h", round(5000*math.sin(2*math.pi*440*i/16000))) for i in range(320))
            try:
                for i, expected in enumerate(("Superseded QA", "Joined QA", "Received for independent verification")):
                    previous_text, previous_pcm = len("".join(replies)), len(pcm_frames)
                    for sample in range(42):
                        await ws.send(json.dumps({
                            "type": "audio", "sample_rate": 16000, "num_channels": 1,
                            "pcm16_b64": base64.b64encode(tone if sample < 30 else bytes(640)).decode(),
                        }))
                        await asyncio.sleep(.02)
                    async def wait_reply():
                        while expected.lower() not in "".join(replies)[previous_text:].lower() or len(pcm_frames) <= previous_pcm:
                            if voice_errors:
                                raise AssertionError(voice_errors)
                            await asyncio.sleep(.025)
                    await asyncio.wait_for(wait_reply(), timeout=12)
                    assert stt.turns == i + 1
                    assert write_count() == int(i == 2) and len(responses) == int(i == 2)
            finally:
                collect_task.cancel()
                await asyncio.gather(collect_task, return_exceptions=True)

    async def noop(*args, **kwargs):
        return None

    with ExitStack() as stack:
        target = "app.services.pipecat_voice.cognitive_llm"
        for guard in (
            patch("app.operators.agent_intelligence.get_agent_intelligence", return_value=ScriptedIntelligence()),
            patch("app.services.shared_turn_preparation.guard_spoken_turn", new=AsyncMock(return_value=None)),
            patch("app.services.shared_turn_preparation.build_turn_system_prompt", return_value="Offline fixture"),
            patch("app.services.shared_turn_preparation.persist_completed_turn", return_value=(conversation, "qa-turn")),
            patch("app.services.pipecat_voice.voice_latency_metrics._write"),
            # Timing persistence is not part of the business-outcome fixture. Keep
            # its independent background writer off the external DB as well.
            patch("app.services.turn_latency_trace.record_voice_turn_critical_path"),
            patch("app.services.voice_interrupt_outcome.record_interrupt_outcome"),
            # This fixture owns the Core action and readback database, not
            # persisted Voice transcript rewrites. Keep the in-memory handling.
            patch(
                "app.services.pipecat_voice.interrupt_reporter."
                "ElevenLabsInterruptReporter._persist_interrupted_assistant_text_sync",
                return_value=None,
            ),
            patch(f"{target}.load_revision_task_state", side_effect=revision),
            patch(f"{target}.confirmation_hold_seconds", return_value=0.0),
            patch.object(GravitreCognitiveLLMService, "_ensure_durable_context", new=noop),
            patch.object(GravitreCognitiveLLMService, "_prepare_conversation", new=noop),
            patch.object(GravitreCognitiveLLMService, "_refresh_durable_tail", new=noop),
        ):
            stack.enter_context(guard)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(voice_app, log_level="warning", timeout_graceful_shutdown=3))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
            try:
                import time

                deadline = time.monotonic() + 10
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(.025)
                assert server.started
                if browser:
                    assert os.environ.get("GRAVITRE_PCM_CORE_CHROMIUM") == "1"
                    assert not any(os.getenv(k) == "1" for k in (
                        "VOICE_MATCHED_LIVE", "VOICE_BROWSER_LIVE_PROVIDER", "VOICE_BROWSER_LIVE_FLUX",
                    ))
                    root = Path(__file__).resolve().parents[3]
                    env = {**os.environ, "PIPECAT_HARNESS_URL": f"http://127.0.0.1:{port}",
                           "PLAYWRIGHT_REUSE_SERVER": "0"}
                    with tempfile.TemporaryDirectory(prefix="gravitre-joined-browser-") as directory:
                        report_path = Path(directory) / "result.json"
                        marker_path = Path(directory) / "render-markers.json"
                        env["PLAYWRIGHT_JSON_OUTPUT_FILE"] = str(report_path)
                        env["GRAVITRE_JOINED_RENDER_MARKERS"] = str(marker_path)
                        completed = subprocess.run(
                            ["npx", "--no-install", "playwright", "test", "--config", "playwright.voice.config.ts",
                             "--grep", "joined Chromium PCM approval", "--reporter", "json", "--retries=0"],
                            cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=180,
                        )
                        assert completed.returncode == 0, completed.stdout[-18000:]
                        assert report_path.is_file(), "missing joined Chromium JSON report"
                        _require_one_joined_chromium_pass(json.loads(report_path.read_text(encoding="utf-8")))
                        assert marker_path.is_file() and marker_path.stat().st_size <= 2048, (
                            "missing or oversized joined render marker receipt"
                        )
                        render_receipt = _validate_joined_render_receipt(json.loads(marker_path.read_text(encoding="utf-8")))
                    assert stt.turns == 3 and stt.discarded_unfinalized == 1 and write_count() == 1
                    front_evidence = os.getenv("GRAVITRE_VOICE_FRONT_EVIDENCE")
                    if front_evidence:
                        source_sha = os.environ["GRAVITRE_VOICE_FRONT_SOURCE_SHA"]
                        assert len(source_sha) == 40 and all(c in "0123456789abcdef" for c in source_sha)
                        path = Path(front_evidence).with_name("joined-render-markers.json")
                        path.write_bytes(_joined_render_receipt_bytes(
                            render_receipt, source_sha, stt.discarded_unfinalized,
                        ))
                else:
                    asyncio.run(call(port))
            finally:
                server.should_exit = True
                thread.join(timeout=8)
                assert not thread.is_alive(), "test Voice transport did not shut down"
    assert socket_sessions == 1, "governed journey must use exactly one Voice socket"
    assert not voice_errors, voice_errors
    assert len(responses) == 1
    return responses
