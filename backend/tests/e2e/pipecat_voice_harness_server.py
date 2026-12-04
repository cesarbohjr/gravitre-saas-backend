"""Local Pipecat voice server for the browser voice guard (playwright.voice.config.ts).

Runs the production pipeline builder, ``build_pipecat_voice_task``, on a real
FastAPI WebSocket. Everything between the browser and the providers is the
production code: the JSON/PCM serializer, the websocket transport, the Flux
turn strategies (backchannel-aware start, external stop), the speculative
processor, the Cognitive LLM bridge with durable history load and persistence,
the interrupt reporter and the spoken-text tap.

What is replaced, and why:
- Deepgram Flux STT → ``ScriptedFluxSTT``. It emits the same frames Flux emits
  (ProposedUserStarted/Stopped, interim and finalized transcripts), driven by
  how much PCM the browser has actually sent, so the turn only happens if
  browser capture reaches the server.
- ElevenLabs TTS → ``ToneTTS``, which synthesizes an audible tone per sentence.
- The reasoning model → a scripted ``execute_task_streaming``.
- Canonical prompt and external guardrail/embedding I/O → deterministic fixtures.
  The cognitive bridge still runs its preparation and output gate.
- Supabase → ``FakeSupabase`` (filters honoured), so persistence is observable.
- Auth, org resolution and the production router are not exercised; the
  socket is accepted without a token check.

Run from ``backend/``: ``python -m tests.e2e.pipecat_voice_harness_server --port 8799``.
"""
from __future__ import annotations

import argparse
import asyncio
import math
import os
import re
import struct
import uuid
from typing import Any, AsyncGenerator

# Settings must load, but nothing here may reach a real service: Supabase,
# Redis and the model are replaced below. Empty CI secrets count as unset.
for _key, _value in {
    "APP_ENV": "dev",
    "SUPABASE_URL": "https://test.supabase.co",
    "SUPABASE_ANON_KEY": "anon-test",
    "SUPABASE_SERVICE_ROLE_KEY": "service-role-test",
    "SUPABASE_JWT_SECRET": "jwt-secret-test",
    "OPENAI_API_KEY": "sk-test-openai",
    # The guard asserts the exact reply; a slow CI runner would otherwise get
    # the deep-turn "one moment" acknowledgement spoken ahead of it.
    "VOICE_DEEP_ACK_SECONDS": "0",
}.items():
    if not os.environ.get(_key):
        os.environ[_key] = _value

from fastapi import FastAPI, WebSocket  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from pipecat.frames.frames import (  # noqa: E402
    EndFrame,
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor  # noqa: E402
from pipecat.services.tts_service import TTSService  # noqa: E402
from pipecat.utils.time import time_now_iso8601  # noqa: E402

from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent  # noqa: E402
from tests.support.fake_supabase import FakeSupabase  # noqa: E402

ORG_ID = "00000000-0000-4000-8000-0000000000a1"
USER_ID = "00000000-0000-4000-8000-0000000000c3"
USER_UTTERANCE = "which account is our priority this quarter"
ASSISTANT_REPLY = "Acme is the priority account this quarter. Northwind comes next."
RECOVERY_QUERY = "please give me the recovery status"
RECOVERY_REPLY = "The recovery response is ready. Thank you for waiting."
LIVE_REPLY = ASSISTANT_REPLY + " We can review the current account priorities and discuss the next steps." * 5
LIVE_MODE = os.getenv("VOICE_BROWSER_LIVE_PROVIDER") == "1"
LIVE_FLUX = os.getenv("VOICE_BROWSER_LIVE_FLUX") == "1"
MATCHED_OFFLINE = os.getenv("VOICE_MATCHED_OFFLINE") == "1"
PCM_APPROVAL_FIXTURE = os.getenv("VOICE_PCM_APPROVAL_FIXTURE") == "1"
OFFLINE_OLD = "matched offline old reply"
OFFLINE_NEXT = "matched offline next reply"
# 16 kHz mono int16: 32000 bytes per second of captured audio.
START_AFTER_BYTES = 8_000
FINAL_AFTER_BYTES = 24_000

DB = FakeSupabase()
STATE: dict[str, Any] = {"pcm_bytes_in": 0, "llm_queries": [], "durable_history_seen": []}


class ScriptedFluxSTT(FrameProcessor):
    """Emits Deepgram Flux's turn frames once enough real browser PCM has arrived."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._bytes = 0
        self._phase = "idle"

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if not isinstance(frame, InputAudioRawFrame) or self._phase == "done" or MATCHED_OFFLINE:
            return
        self._bytes += len(frame.audio)
        STATE["pcm_bytes_in"] = self._bytes
        if self._phase == "idle" and self._bytes >= START_AFTER_BYTES:
            self._phase = "speaking"
            await self.broadcast_frame(ProposedUserStartedSpeakingFrame)
            await self.push_frame(
                InterimTranscriptionFrame(
                    text=USER_UTTERANCE.rsplit(" ", 2)[0], user_id=USER_ID, timestamp=time_now_iso8601()
                )
            )
        elif self._phase == "speaking" and self._bytes >= FINAL_AFTER_BYTES:
            self._phase = "done"
            await self.push_frame(
                TranscriptionFrame(USER_UTTERANCE, USER_ID, time_now_iso8601(), finalized=True)
            )
            await self.broadcast_frame(ProposedUserStoppedSpeakingFrame)


class ScriptedApprovalSTT(FrameProcessor):
    """Turn real browser PCM bursts into deterministic finalized yes transcripts."""

    def __init__(self):
        super().__init__()
        self.active_samples = 0
        self.quiet_samples = 0
        self.turns = 0

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if not isinstance(frame, InputAudioRawFrame):
            return
        pcm = frame.audio[:len(frame.audio) & ~1]
        samples = tuple(s for (s,) in struct.iter_unpack("<h", pcm))
        if not samples:
            return
        STATE["approval_pcm_samples"] += len(samples)
        if sum(s*s for s in samples) > 200**2 * len(samples):
            if self.active_samples == 0:
                await self.broadcast_frame(ProposedUserStartedSpeakingFrame)
            self.active_samples += len(samples)
            self.quiet_samples = 0
        elif self.active_samples:
            self.quiet_samples += len(samples)
            if self.quiet_samples < frame.sample_rate // 8:
                return
            enough = self.active_samples >= frame.sample_rate // 5
            self.active_samples = self.quiet_samples = 0
            if enough:
                self.turns += 1
                STATE["approval_pcm_turns"] = self.turns
                await self.push_frame(
                    TranscriptionFrame("yes", USER_ID, time_now_iso8601(), finalized=True)
                )
            await self.broadcast_frame(ProposedUserStoppedSpeakingFrame)


def _approval_state(recipient):
    from app.services.approval_action_binding import bind_plan_dict

    return {"pending_task": {"type": "connector_action", "status": "awaiting_confirm",
        "params": bind_plan_dict({
            "invoke_action": "gmail.messages.send", "tool_name": "gmail_send",
            "integration": "gmail", "kind": "write", "requires_approval": True, "label": "Send email",
            "args": {"to": recipient, "subject": "Synthetic fixture", "body": "Provider-free test."},
        })}}


class ToneTTS(TTSService):
    """Synthesizes an audible 330 Hz tone, 40 ms per word."""

    def __init__(self, *, recovery_fault: bool = False, **kwargs: Any) -> None:
        self.recovery_fault = recovery_fault
        self.recovery_context: str | None = None
        self.original_contexts: set[str] = set()
        self.session = None
        from pipecat.services.settings import TTSSettings

        super().__init__(
            push_start_frame=True,
            push_stop_frames=True,
            settings=TTSSettings(model=None, voice=None, language=None),
            **kwargs,
        )

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        if self.recovery_fault:
            if not self.session.recovery_attempted:
                self.original_contexts.add(context_id)
                STATE["recovery_original_calls"] += 1
                return
            STATE["recovery_synthesis_calls"] += 1
            self.recovery_context = context_id
            # Inject provider-late PCM under its original immutable context,
            # after recovery is reserved. It must never reach the socket.
            for old in self.original_contexts:
                await self.push_frame(TTSAudioRawFrame(b"\\x7f\\x7f" * 240, 24000, 1, context_id=old))
                STATE["recovery_late_frames"] += 1
            self.original_contexts.clear()
        rate = self.sample_rate or 24000
        samples = max(1, len(text.split())) * rate // 25
        if self.recovery_fault:
            samples = max(samples, rate * 3)
        frequency = 770 if MATCHED_OFFLINE and OFFLINE_NEXT in text.lower() else 330
        if MATCHED_OFFLINE:
            samples = rate  # Enough rendered overlap to interrupt while each reply is audible.
        fade = rate // 12
        pcm = b"".join(
            struct.pack("<h", int(6000 * math.sin(2 * math.pi * frequency * i / rate)
                * (min(1, i / fade, (samples - 1 - i) / fade) if MATCHED_OFFLINE else 1)))
            for i in range(samples)
        )
        await self.stop_ttfb_metrics()
        chunk = rate // 10 * 2
        for offset in range(0, len(pcm), chunk):
            if self.recovery_fault or (MATCHED_OFFLINE and offset):
                await asyncio.sleep(0.08)
            yield TTSAudioRawFrame(pcm[offset : offset + chunk], rate, 1, context_id=context_id)


class ScriptedIntelligence:
    """Stands in for the reasoning model; records what the voice path sent it."""

    async def execute_task_streaming(self, **kwargs: Any):
        from app.services.speculative_execution import current_scope, is_speculative

        scope = current_scope()
        STATE.setdefault("cognitive_invocations", []).append({
            "invocation_id": str(uuid.uuid4()),
            "speculative": is_speculative(),
            "scope_present": scope is not None,
            "conversation_id": str(kwargs.get("conversation_id") or ""),
        })
        STATE["llm_queries"].append(kwargs.get("query"))
        STATE["durable_history_seen"].append(
            [m.get("content") for m in (kwargs.get("conversation_history") or [])]
        )
        query = str(kwargs.get("query") or "").lower()
        reply = RECOVERY_REPLY if LIVE_MODE and RECOVERY_QUERY in query else (LIVE_REPLY if LIVE_MODE else ASSISTANT_REPLY)
        if MATCHED_OFFLINE:
            reply = (OFFLINE_NEXT if OFFLINE_NEXT in query else OFFLINE_OLD) + "."
        if PCM_APPROVAL_FIXTURE and not is_speculative():
            from app.services.approval_expectation import expected_approval

            bound = expected_approval()
            STATE["approval_handoffs"].append(
                {"query": query, "approvalId": bound.approval_action_id if bound else None}
            )
            reply = "Approval handoff recorded in this test. No write was made."
        for word in reply.split(" "):
            yield AssistantStreamEvent(sse_type="text-delta", payload={"delta": word + " "})
        yield AssistantStreamComplete(
            full_content=reply,
            tool_results=[],
            react_result=None,
            model="harness",
            message_id=str(uuid.uuid4()),
        )


def _install_fakes() -> None:
    import app.operators.agent_intelligence as agent_intelligence
    import app.routers.assistant as assistant_router
    import app.workflows.repository as repository
    from app.services import chat_turn_cancel_service, shared_turn_preparation, conversation_state_service
    from app.services import unified_turn_tool_retrieval
    from app.rag import tool_retrieval_embedding
    from app.services.pipecat_voice import speculative_prefetch
    from app.services import voice_acoustic_signal

    # Only the harness replaces dependency boundaries. Keep the real bridge,
    # speculative coordinator, guard sequencing, history and persistence.
    def synthetic_prompt(*args: Any, **kwargs: Any) -> str:
        STATE["prompt_calls"] = STATE.get("prompt_calls", 0) + 1
        return "Answer the caller using the seeded conversation context."

    async def synthetic_guard(*args: Any, **kwargs: Any) -> None:
        STATE["guard_calls"] = STATE.get("guard_calls", 0) + 1
        await asyncio.sleep(0)
        STATE["guard_passes"] = STATE.get("guard_passes", 0) + 1

    def synthetic_query_embedding(*args: Any, **kwargs: Any):
        STATE["embedding_calls"] = STATE.get("embedding_calls", 0) + 1
        return [1.0, 0.0], {}

    def synthetic_document_warm(*args: Any, **kwargs: Any) -> int:
        STATE["document_warm_calls"] = STATE.get("document_warm_calls", 0) + 1
        return 0

    def synthetic_knowledge_warm(*args: Any, **kwargs: Any) -> None:
        STATE["knowledge_warm_calls"] = STATE.get("knowledge_warm_calls", 0) + 1

    # Count any unexpected acoustic scheduling at the real pipeline boundary.
    # Keep the isolated harness free of background analysis and audit writes.
    def unexpected_acoustic_analysis(**kwargs: Any) -> None:
        STATE["live_acoustic_analysis_calls"] = STATE.get("live_acoustic_analysis_calls", 0) + 1

    STATE["live_acoustic_analysis_calls"] = 0
    voice_acoustic_signal.schedule_acoustic_analysis = unexpected_acoustic_analysis
    shared_turn_preparation.build_turn_system_prompt = synthetic_prompt
    shared_turn_preparation.enforce_turn_guardrails = synthetic_guard
    tool_retrieval_embedding.embed_tool_retrieval_query_timed = synthetic_query_embedding
    unified_turn_tool_retrieval.warm_tool_document_embeddings = synthetic_document_warm
    speculative_prefetch._warm_knowledge_blocking = synthetic_knowledge_warm

    if PCM_APPROVAL_FIXTURE:
        from app.services.pipecat_voice import cognitive_llm

        async def fixture_revision(_settings, *, org_id, conversation_id):
            if org_id != ORG_ID or conversation_id != STATE.get("seeded_conversation_id"):
                raise RuntimeError("Approval fixture must stay in its seeded conversation")
            # The fixture stages a new revision after the first PCM turn.
            return STATE["_approval_revisions"][int(STATE["approval_pcm_turns"] >= 2)]

        cognitive_llm.load_revision_task_state = fixture_revision
        cognitive_llm.confirmation_hold_seconds = lambda *_a, **_k: 0.0

    repository.get_supabase_client = lambda _settings=None: DB  # type: ignore[assignment]
    # This module captures the factory at import time, before repository is patched.
    conversation_state_service.get_supabase_client = lambda _settings=None: DB  # type: ignore[assignment]
    assistant_router.get_supabase_client = lambda _settings=None: DB  # type: ignore[assignment]
    assistant_router._remember_completed_turn = lambda **_kwargs: None  # type: ignore[assignment]
    chat_turn_cancel_service.get_redis_client = lambda _settings=None: None  # type: ignore[assignment]
    agent_intelligence.get_agent_intelligence = lambda: ScriptedIntelligence()  # type: ignore[assignment]


def _seed() -> str:
    conv = DB.seed_conversation(org_id=ORG_ID, user_id=USER_ID)
    DB.tables.setdefault("conversation_messages", []).extend(
        [
            {"id": "seed-u", "conversation_id": conv, "role": "user", "content": "Remember that Acme is the priority account.", "created_at": "2026-10-05T10:00:00Z"},
            {"id": "seed-a", "conversation_id": conv, "role": "assistant", "content": "Noted, Acme is the priority.", "created_at": "2026-10-05T10:00:01Z"},
        ]
    )
    return conv



class NativePlaybackSocket:
    """Acceptance-only RTP egress. Keep the same Pipecat input and control socket."""

    def __init__(self, socket, track=None, reference=None):
        self.socket = socket
        self.track = track
        self.reference = reference
        self.finish_on_disconnect = None

    def __getattr__(self, key):
        return getattr(self.socket, key)

    async def receive(self):
        message = await self.socket.receive()
        if message["type"] == "websocket.disconnect":
            # Pipecat's transport disconnect is not a runner exit. Seal the
            # source at the actual socket boundary, then end the harness task.
            if self.reference is not None:
                self.reference["complete"] = True
            if self.finish_on_disconnect is not None:
                await self.finish_on_disconnect()
        return message

    async def send_text(self, data):
        import base64
        import json

        message = json.loads(data)
        if message.get("type") != "audio":
            await self.socket.send_text(data)
            return
        if self.reference is not None and self.reference["complete"]:
            return  # The closed socket cannot deliver any later samples.
        rate = message.get("sample_rate")
        reply = message.get("reply_id")
        if rate != 24000 or type(reply) is not int or reply < 0 or message.get("num_channels", 1) != 1:
            raise RuntimeError("unexpected native playback PCM format or reply identity")
        pcm = base64.b64decode(message["pcm16_b64"], validate=True)
        if not pcm or len(pcm) % 2:
            raise RuntimeError("invalid native playback PCM")
        if self.reference is not None:
            frames = len(pcm) // 2
            if self.reference["frames"] + frames > 24000 * 40 or len(self.reference["chunks"]) >= 5000:
                raise RuntimeError("reply reference capture exceeded its limit")
            self.reference["chunks"].append({
                "sourceStartFrame": self.reference["frames"],
                "replyId": reply,
                "pcm16": message["pcm16_b64"],
            })
            self.reference["frames"] += frames
        if self.track is None:
            await self.socket.send_text(data)
        else:
            self.track.enqueue(pcm)


async def open_native_playback(socket, reference=None):
    """Negotiate a native audio track over the isolated harness socket."""
    import time
    from fractions import Fraction
    from av import AudioFrame
    from aiortc import MediaStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription

    class PlaybackTrack(MediaStreamTrack):
        kind = "audio"

        def __init__(self):
            super().__init__()
            self.pending = bytearray()
            self.start = None
            self.pts = 0

        def enqueue(self, pcm):
            if len(self.pending) + len(pcm) > 24000 * 2 * 2:
                raise RuntimeError("native playback queue exceeded two seconds")
            self.pending.extend(pcm)

        async def recv(self):
            if self.start is None:
                self.start = time.monotonic()
            await asyncio.sleep(max(0, self.start + self.pts / 24000 - time.monotonic()))
            size = 960  # 20 ms of mono 24 kHz PCM16
            pcm = bytes(self.pending[:size])
            del self.pending[:size]
            frame = AudioFrame(format="s16", layout="mono", samples=480)
            frame.planes[0].update(pcm.ljust(size, b"\0"))
            frame.sample_rate = 24000
            frame.pts = self.pts
            frame.time_base = Fraction(1, 24000)
            self.pts += 480
            return frame

    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    track = PlaybackTrack()
    pc.addTrack(track)
    try:
        msg = await asyncio.wait_for(socket.receive_json(), timeout=15)
        if msg.get("type") != "native.offer" or not isinstance(msg.get("sdp"), str):
            raise ValueError("native playback offer required")
        await pc.setRemoteDescription(RTCSessionDescription(sdp=msg["sdp"], type="offer"))
        answer = await pc.createAnswer()
        # Chromium initiates DTLS on this loopback, as verified by the
        # provider-free reply-trace role comparison. Never changes product SDP.
        active = "a=setup:active\r\n"
        if answer.sdp.count(active) != 1:
            raise RuntimeError("expected one active DTLS answer media section")
        await pc.setLocalDescription(RTCSessionDescription(
            sdp=answer.sdp.replace(active, "a=setup:passive\r\n"), type=answer.type
        ))
        await socket.send_json({"type": "native.answer", "sdp": pc.localDescription.sdp})
        return pc, NativePlaybackSocket(socket, track, reference)
    except BaseException:
        await pc.close()
        raise


def build_app() -> FastAPI:
    if PCM_APPROVAL_FIXTURE and (MATCHED_OFFLINE or LIVE_MODE or LIVE_FLUX or os.getenv("VOICE_MATCHED_LIVE") == "1"):
        raise RuntimeError("PCM approval fixture cannot use live or other matched modes")
    if MATCHED_OFFLINE and (LIVE_MODE or LIVE_FLUX or os.getenv("VOICE_MATCHED_LIVE") == "1"):
        raise RuntimeError("Matched offline cannot enable live providers")
    if LIVE_MODE and (not os.getenv("VOICE_BROWSER_ACCEPTANCE_KEY") or not re.fullmatch(r"[A-Za-z0-9]{16,64}", os.getenv("VOICE_BROWSER_CANDIDATE_ID","")) or os.getenv("VOICE_BROWSER_MODEL") not in {"eleven_v3","eleven_flash_v2_5"}):
        raise RuntimeError("Invalid isolated browser provider configuration")
    if LIVE_FLUX and (not LIVE_MODE or not os.getenv("DEEPGRAM_API_KEY", "").strip()):
        raise RuntimeError("Live Flux requires the isolated live TTS mode and a Deepgram key")
    _install_fakes()
    app = FastAPI()
    references: dict[str, dict[str, Any]] = {}
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"ok": "true", "mode": "live" if LIVE_MODE else "matched_offline" if MATCHED_OFFLINE else "synthetic",
                "stt": "live_flux" if LIVE_FLUX else "scripted_flux",
                "approvalFixture": "1" if PCM_APPROVAL_FIXTURE else "0"}

    @app.get("/harness/reply-reference/{capture_id}")
    async def reply_reference(capture_id: str):
        from fastapi import HTTPException
        reference = references.get(capture_id)
        if reference is None or not reference["complete"]:
            raise HTTPException(404, "No completed reply reference")
        return references.pop(capture_id)

    @app.get("/harness/state")
    async def state() -> dict[str, Any]:
        return {
            **{key: value for key, value in STATE.items() if not key.startswith("_")},
            "seeded_conversation_id": STATE.get("seeded_conversation_id"),
            "conversation_task_states": [
                {"id": row.get("id"), "task_state": row.get("task_state")}
                for row in DB.tables.get("conversations", [])
            ],
            "conversation_messages": [
                {k: row.get(k) for k in ("id", "conversation_id", "role", "content")}
                for row in DB.tables.get("conversation_messages", [])
            ],
        }

    @app.websocket("/api/voice/pipecat/ws")
    async def pipecat_ws(websocket: WebSocket) -> None:
        from pipecat.pipeline.runner import PipelineRunner

        from app.config import get_settings
        from app.services.pipecat_voice.pipeline import build_pipecat_voice_task
        from app.services.pipecat_voice.stt_factory import STT_FLUX

        await websocket.accept()
        playback = websocket.query_params.get("playback", "pcm")
        matched = LIVE_FLUX or MATCHED_OFFLINE
        if playback not in {"pcm", "native"} or (playback == "native" and not matched):
            await websocket.close(code=1008, reason="unsupported playback arm")
            return
        recovery_fault = not LIVE_MODE and websocket.query_params.get("recovery_fault") == "1"
        if recovery_fault:
            STATE.update(recovery_original_calls=0, recovery_synthesis_calls=0, recovery_late_frames=0,
                         recovery_cancelled_reply=None, recovery_post_cancel_injected=0)
        tts = ToneTTS(sample_rate=24000, recovery_fault=recovery_fault)
        if LIVE_MODE:
            from app.services.pipecat_voice.tts_factory import build_live_tts_service
            tts = build_live_tts_service(api_key=os.environ["VOICE_BROWSER_ACCEPTANCE_KEY"],
                voice_id=os.environ["VOICE_BROWSER_CANDIDATE_ID"], model=os.environ["VOICE_BROWSER_MODEL"], sample_rate=24000)
            STATE["provider_mode"] = "live"
            STATE["candidate_id"] = os.environ["VOICE_BROWSER_CANDIDATE_ID"]
            STATE["candidate_model"] = os.environ["VOICE_BROWSER_MODEL"]
        # Each socket resumes its own freshly seeded conversation, so durable
        # history and persistence can be asserted per session.
        conversation_id = websocket.query_params.get("conversation_id") or _seed()
        STATE["seeded_conversation_id"] = conversation_id
        if PCM_APPROVAL_FIXTURE:
            revisions = [_approval_state("old@example.test"), _approval_state("current@example.test")]
            STATE.update(_approval_revisions=revisions, approval_pcm_samples=0, approval_pcm_turns=0,
                         approval_handoffs=[], approval_revisions=[
                             s["pending_task"]["params"]["approval_action_id"] for s in revisions
                         ])
        STATE["dispatch_events"] = []
        def record_dispatch(stage: str, meta: dict[str, Any]) -> None:
            row = {"stage": stage, **meta}
            STATE["dispatch_events"].append(row)
            print(f"voice_dispatch {row}", flush=True)

        capture_id = websocket.query_params.get("reply_reference")
        reference = None
        if capture_id is not None:
            if (not matched or not re.fullmatch(r"[a-f0-9]{32}", capture_id)
                    or capture_id in references or len(references) >= 4):
                await websocket.close(code=1008, reason="invalid reply reference request")
                return
            reference = {"captureId": capture_id, "path": playback, "sampleRate": 24000,
                         "frames": 0, "chunks": [], "complete": False}
            references[capture_id] = reference
        native_peer = None
        pipeline_socket = websocket
        try:
            if playback == "native":
                native_peer, pipeline_socket = await open_native_playback(websocket, reference)
            elif reference is not None:
                pipeline_socket = NativePlaybackSocket(websocket, reference=reference)
            task, _meta = build_pipecat_voice_task(
                websocket=pipeline_socket,
                settings=get_settings(),
                org_id=ORG_ID,
                user_id=USER_ID,
                conversation_id=conversation_id,
                stt_provider=STT_FLUX if LIVE_FLUX else None,
                stt_service=None if LIVE_FLUX else ScriptedApprovalSTT() if PCM_APPROVAL_FIXTURE else ScriptedFluxSTT(),
                stt_service_info=None if LIVE_FLUX else {"stt_provider_key": STT_FLUX, "stt_provider": "harness_scripted_flux"},
                tts_service=tts,
                strict_injected_tts_generation=recovery_fault or matched,
                dispatch_diagnostic_sink=record_dispatch,
            )
            if isinstance(pipeline_socket, NativePlaybackSocket):
                async def finish_on_disconnect():
                    await task.queue_frame(EndFrame())
                pipeline_socket.finish_on_disconnect = finish_on_disconnect
            if LIVE_FLUX and (_meta.get("stt_provider_key") != STT_FLUX or
                              _meta.get("strict_audio_generation") is not True):
                await websocket.close(code=1011, reason="Live Flux or strict audio not selected")
                return
            if recovery_fault:
                tts.session = task.gravitre_voice_session
            STATE["live_acoustic_observation"] = _meta["acoustic_observation"]
            async def probe_cancelled_recovery() -> None:
                # Inject a deliberately late provider frame AFTER the authoritative
                # cancellation fence, independent of SDK generator cancellation.
                while True:
                    rid = tts.session.reply_id
                    if tts.recovery_context and tts.session.cancelled_through_reply_id >= rid:
                        STATE["recovery_cancelled_reply"] = rid
                        await tts.push_frame(TTSAudioRawFrame(
                            b"\\x55\\x55" * 240, 24000, 1, context_id=tts.recovery_context))
                        STATE["recovery_post_cancel_injected"] += 1
                        return
                    await asyncio.sleep(0.01)

            probe = asyncio.create_task(probe_cancelled_recovery()) if recovery_fault else None
            try:
                await PipelineRunner(handle_sigint=False).run(task)
            finally:
                if probe is not None:
                    probe.cancel()
                    await asyncio.gather(probe, return_exceptions=True)
        finally:
            if native_peer is not None:
                await native_peer.close()
            if reference is not None and not reference["complete"]:
                references.pop(capture_id, None)

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8799)
    args = parser.parse_args()
    # The spec reads /harness/state before and after a turn on one pooled
    # connection. Uvicorn closes idle keep-alive sockets after 5 s, so a turn
    # that takes about 5 s races the close and the second read gets ECONNRESET.
    uvicorn.run(build_app(), host="127.0.0.1", port=args.port, log_level="info", timeout_keep_alive=120)


if __name__ == "__main__":
    main()
