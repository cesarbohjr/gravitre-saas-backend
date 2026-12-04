"""Offline, one-session test transport for PCM approval and a real Core callback."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable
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
import time
import urllib.parse
from contextlib import ExitStack
from dataclasses import dataclass
from uuid import uuid4
from unittest.mock import AsyncMock, patch

import jwt
import uvicorn
import websockets
from fastapi import FastAPI
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.utils.time import time_now_iso8601

from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService
from app.services.pipecat_voice.pipeline import build_pipecat_voice_task
from app.services.pipecat_voice.stt_factory import STT_FLUX
from tests.e2e.pipecat_voice_harness_server import ToneTTS


@dataclass(frozen=True)
class PlayPcmIntake:
    build_offer: Callable
    membership: Callable
    pending_count: Callable
    approval_votes: Callable


PLAY_READBACK = "Should I submit the sales review Play for separate approval?"
PLAY_REPLAY = "The Play still needs separate approval."


class PcmApprovalSTT(FrameProcessor):
    """Finalize yes only after enough real PCM energy and a silence boundary."""

    def __init__(self, user_id, *, play_mode=False):
        super().__init__()
        self.user_id = user_id
        self.play_mode = play_mode
        self.native_connection = uuid4().hex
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
                text = "Review the sales Play" if self.play_mode and self.turns == 1 else "yes"
                final = TranscriptionFrame(text, self.user_id, time_now_iso8601(), finalized=True)
                if self.play_mode:
                    stop = ProposedUserStoppedSpeakingFrame()
                    final.gravitre_provider_turn = stop.gravitre_provider_turn = (self.native_connection, self.turns)
                    await self.push_frame(final)
                    await self.push_frame(stop)
                    return
                await self.push_frame(final)
            await self.broadcast_frame(ProposedUserStoppedSpeakingFrame)
            if not enough:
                self.discarded_unfinalized += 1


# Fixture-only fingerprints; neither spoken words nor live TTS quality are inferred.
_APPROVAL_TONES = (("Superseded QA", 700), ("Joined QA", 1400), ("Received for independent verification", 2400))


class JoinedApprovalToneTTS(ToneTTS):
    def __init__(self, *, stt: PcmApprovalSTT, labels):
        super().__init__(sample_rate=24000)
        self._approval_stt = stt
        self._labels = labels

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        turn = self._approval_stt.turns
        assert 1 <= turn <= len(self._labels), "unexpected approval synthesis turn"
        match = [(index, hz) for index, (label, hz) in enumerate(self._labels, 1) if label in text]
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


def _validate_joined_render_receipt(receipt, *, recorder_warmup=False):
    """Check the bounded stage summary without exposing raw browser PCM."""
    expected_fields = {"sampleRate", "stages", "clippedInputFrame"}
    if recorder_warmup:
        expected_fields.add("recorderWarmup")
    assert isinstance(receipt, dict) and set(receipt) == expected_fields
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
    if recorder_warmup:
        startup = receipt["recorderWarmup"]
        assert isinstance(startup, dict) and set(startup) == {"observedBlocks", "lastWarmupFrame"}
        assert type(startup["observedBlocks"]) is int and 64 <= startup["observedBlocks"] <= 12000
        assert type(startup["lastWarmupFrame"]) is int and 0 <= startup["lastWarmupFrame"] < ingress_frames[0]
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
                        approved_revision, invoke_core, write_count, access_token, membership_client, browser=False,
                        play: PlayPcmIntake | None = None):
    """Use the real signed Voice router with isolated STT/TTS and a real Core callback."""
    from app.routers import pipecat_voice as voice_router
    from app.services.approval_expectation import expected_approval
    from app.services.pipecat_voice.offline_play_offer import PENDING
    from app.services.speculative_execution import is_speculative

    assert not (settings.deepgram_api_key or settings.elevenlabs_api_key)
    stt = PcmApprovalSTT(actor, play_mode=play is not None)
    labels = ((PLAY_READBACK.rstrip("?"), 700), (PENDING.split(".")[0], 1400),
              (PLAY_REPLAY.rstrip("."), 2400)) if play else _APPROVAL_TONES
    voice_app = FastAPI()
    voice_app.include_router(voice_router.router)
    voice_settings = settings.model_copy(update={"voice_pipecat_enabled": True,
                                                  "voice_pipecat_stt_fallback_enabled": False,
                                                  "voice_final_stability_v2": play is not None})
    responses = []
    pcm_frames = []
    socket_sessions = 0
    bound_session = None
    rejected = []
    attested_replies = []

    async def revision(_settings, *, org_id, conversation_id):
        assert (org_id, conversation_id) == (org, conversation)
        return {} if play else (old_state if stt.turns < 2 else current_state)

    class ScriptedIntelligence:
        async def execute_task_streaming(self, **kwargs):
            assert not is_speculative(), "speculative work must not dispatch a write"
            if play:
                assert stt.turns in (1, 3), "confirmation must not enter the ordinary brain"
                reply = PLAY_READBACK if stt.turns == 1 else PLAY_REPLAY
                yield AssistantStreamEvent(sse_type="text-delta", payload={"delta": reply})
                yield AssistantStreamComplete(full_content=reply, tool_results=[], react_result=None, model="test")
                return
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
            "handoffs": play.pending_count() if play else len(responses), "writes": write_count(),
            "discardedUnfinalized": stt.discarded_unfinalized,
            **({"approvalVotes": play.approval_votes()} if play else {}),
        }

    def build_fixture_task(**kwargs):
        nonlocal socket_sessions, bound_session
        # The router must authenticate and resolve scope before selecting a provider.
        assert (kwargs["org_id"], kwargs["user_id"], kwargs["conversation_id"]) == (org, actor, conversation)
        socket_sessions += 1
        assert socket_sessions == 1
        task, metadata = build_pipecat_voice_task(
            **kwargs, stt_service=stt,
            stt_service_info={"stt_provider_key": STT_FLUX, "stt_provider": "offline_pcm"},
            tts_service=JoinedApprovalToneTTS(stt=stt, labels=labels),
            strict_injected_tts_generation=True,
        )
        bound_session = task.gravitre_voice_session
        if play:
            assert play.membership() is not None
            offer = play.build_offer(bound_session)
            bound_session.offline_play_offer = offer
            original = bound_session.remember_completed_reply

            def record_completed(reply_id, text):
                original(reply_id, text)
                if reply_id == 1:
                    assert offer.attest_readback()
                    attested_replies.append(reply_id)

            bound_session.remember_completed_reply = record_completed
        return task, metadata

    async def verify_socket_refusals(port):
        endpoint = f"ws://127.0.0.1:{port}/api/voice/pipecat/ws"
        query = {"org_id": org, "conversation_id": conversation}
        expired_token = jwt.encode(
            {"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
             "exp": int(time.time()) - settings.supabase_jwt_leeway_seconds - 60},
            settings.supabase_jwt_secret, algorithm="HS256",
        )
        for label, fields, expected in (
            ("missing_token", {}, "auth"),
            ("invalid_token", {"access_token": "invalid-test-token"}, "auth"),
            ("expired_token", {"access_token": expired_token}, "auth"),
            ("wrong_org", {"access_token": access_token, "org_id": "99999999-9999-4999-8999-999999999999"}, "forbidden"),
        ):
            async with websockets.connect(endpoint + "?" + urllib.parse.urlencode(query | fields), proxy=None) as ws:
                error = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                assert error["type"] == "error" and error["error_class"] == expected
                rejected.append(label)
        assert socket_sessions == stt.turns == len(responses) == write_count() == 0

    async def call(port):
        uri = f"ws://127.0.0.1:{port}/api/voice/pipecat/ws?" + urllib.parse.urlencode({
            "audio_origin": "user_mic", "org_id": org, "conversation_id": conversation,
        })
        async with websockets.connect(uri, proxy=None, additional_headers={"Authorization": f"Bearer {access_token}"}) as ws:
            async def ready():
                while True:
                    event = json.loads(await ws.recv())
                    if event.get("type") == "session.ready":
                        return
                    assert event.get("type") != "error", event.get("error_class")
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
                for i, (expected, _hz) in enumerate(labels):
                    previous_text, previous_pcm = len("".join(replies)), len(pcm_frames)
                    for sample in range(42):
                        await ws.send(json.dumps({
                            "type": "audio", "sample_rate": 16000, "num_channels": 1,
                            "pcm16_b64": base64.b64encode(tone if sample < 30 else bytes(640)).decode(),
                        }))
                        await asyncio.sleep(.02)
                    async def wait_reply():
                        while (expected.lower() not in "".join(replies)[previous_text:].lower()
                               or len(pcm_frames) <= previous_pcm
                               or bound_session is None or getattr(bound_session, "bot_speaking", False)):
                            await asyncio.sleep(.025)
                    await asyncio.wait_for(wait_reply(), timeout=12)
                    assert stt.turns == i + 1
                    if play:
                        assert write_count() == play.approval_votes() == 0 and play.pending_count() == int(i >= 1) and not responses
                    else:
                        assert write_count() == int(i == 2) and len(responses) == int(i == 2)
            finally:
                collect_task.cancel()
                await asyncio.gather(collect_task, return_exceptions=True)

    async def noop(*args, **kwargs):
        return None

    with ExitStack() as stack:
        target = "app.services.pipecat_voice.cognitive_llm"
        for guard in (
            patch.object(voice_router, "get_settings", return_value=voice_settings),
            patch.object(voice_router, "get_supabase_client", return_value=membership_client),
            patch.object(voice_router, "is_platform_admin", return_value=False),
            patch.object(voice_router, "assert_voice_org_enabled", return_value={}),
            patch.object(voice_router, "resolve_seat_context", return_value={"is_full_seat": True}),
            patch("app.services.chat_turn_cancel_service.clear_stop"),
            patch("app.services.pipecat_voice.pipeline.build_pipecat_voice_task", new=build_fixture_task),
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
            patch(f"{target}.confirmation_hold_seconds", return_value=0.03 if play else 0.0),
            patch.object(GravitreCognitiveLLMService, "_ensure_durable_context", new=noop),
            patch.object(GravitreCognitiveLLMService, "_prepare_conversation", new=noop),
            patch.object(GravitreCognitiveLLMService, "_refresh_durable_tail", new=noop),
        ):
            stack.enter_context(guard)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(voice_app, log_level="warning", access_log=False, timeout_graceful_shutdown=3))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 10
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(.025)
                assert server.started
                asyncio.run(verify_socket_refusals(port))
                if browser:
                    assert os.environ.get("GRAVITRE_PCM_CORE_CHROMIUM") == "1"
                    assert not any(os.getenv(k) == "1" for k in (
                        "VOICE_MATCHED_LIVE", "VOICE_BROWSER_LIVE_PROVIDER", "VOICE_BROWSER_LIVE_FLUX",
                    ))
                    root = Path(__file__).resolve().parents[3]
                    env = {**os.environ, "PIPECAT_HARNESS_URL": f"http://127.0.0.1:{port}",
                           "PLAYWRIGHT_REUSE_SERVER": "0", "GRAVITRE_JOINED_WS_TOKEN": access_token,
                           "GRAVITRE_JOINED_WS_ORG": org, "GRAVITRE_JOINED_WS_CONVERSATION": conversation,
                           "GRAVITRE_JOINED_PCM_PLAY": "1" if play else "0"}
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
                        render_receipt = _validate_joined_render_receipt(
                            json.loads(marker_path.read_text(encoding="utf-8")),
                            recorder_warmup=os.getenv("GRAVITRE_JOINED_RECORDER_WARMUP") == "1",
                        )
                    assert stt.turns == 3 and stt.discarded_unfinalized == 1
                    if play:
                        assert play.pending_count() == 1 and write_count() == 0
                    else:
                        assert write_count() == 1
                    front_evidence = os.getenv("GRAVITRE_PLAY_PCM_EVIDENCE" if play else "GRAVITRE_VOICE_FRONT_EVIDENCE")
                    if front_evidence:
                        source_sha = os.environ[
                            "GRAVITRE_JOINED_SOURCE_SHA" if play else "GRAVITRE_VOICE_FRONT_SOURCE_SHA"
                        ]
                        assert len(source_sha) == 40 and all(c in "0123456789abcdef" for c in source_sha)
                        path = Path(front_evidence).with_name(
                            "joined-play-render-markers.json" if play else "joined-render-markers.json",
                        )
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
    if play:
        assert attested_replies == [1] and not responses and play.pending_count() == 1 and write_count() == 0
    else:
        assert len(responses) == 1
    auth_evidence = {"route": "pipecat_voice_ws", "acceptedSessions": socket_sessions,
                     "deniedBeforePipeline": rejected, "membership": "disposable_postgresql"}
    return responses, auth_evidence
