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
- Supabase → ``FakeSupabase`` (filters honoured), so persistence is observable.
- Auth, org resolution and the production router are not exercised; the
  socket is accepted without a token check.

Run from ``backend/``: ``python -m tests.e2e.pipecat_voice_harness_server --port 8799``.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import struct
import sys
import time
import uuid
import zlib
from typing import Any, AsyncGenerator

# Settings must load, but nothing here may reach a real service: Supabase,
# Redis, the model and embeddings are replaced below, and
# _install_egress_guard() refuses any non-loopback connection. Service
# endpoints and keys are always the test values, never inherited CI secrets,
# so isolation does not depend on what the runner happens to provide.
os.environ.update(
    {
        "SUPABASE_URL": "https://test.supabase.co",
        "SUPABASE_ANON_KEY": "anon-test",
        "SUPABASE_SERVICE_ROLE_KEY": "service-role-test",
        "SUPABASE_JWT_SECRET": "jwt-secret-test",
        "OPENAI_API_KEY": "sk-test-openai",
    }
)
for _key in ("ANTHROPIC_API_KEY", "DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY", "VOYAGE_API_KEY", "REDIS_URL"):
    os.environ.pop(_key, None)
for _key, _value in {
    "APP_ENV": "dev",
    # The guard asserts the exact reply; a slow CI runner would otherwise get
    # the deep-turn "one moment" acknowledgement spoken ahead of it.
    "VOICE_DEEP_ACK_SECONDS": "0",
}.items():
    if not os.environ.get(_key):
        os.environ[_key] = _value

from fastapi import FastAPI, HTTPException, WebSocket  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from pipecat.frames.frames import (  # noqa: E402
    EagerEndOfTurnCancelFrame,
    EagerTranscriptionFrame,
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
# 16 kHz mono int16: 32000 bytes per second of captured audio.
START_AFTER_BYTES = 8_000
FINAL_AFTER_BYTES = 24_000

DB = FakeSupabase()
# Matched comparison only: the cancelled reply and its replacement are
# synthesized at different tones so the render witness can be attributed.
REPLY_TONES_HZ = (330, 523)
# Turns sent by the matched comparison spec. The first reply is long enough
# (about 2.4 s of tone) to still be playing when the browser interrupts it.
MATCHED_FIRST_TURN = "give me the isolated render fixture."
MATCHED_REPLACEMENT_TURN = "actually, just the next account."
MATCHED_FIRST_REPLY = " ".join(["Acme is the priority account this quarter and Northwind comes next."] * 5)
MATCHED_REPLACEMENT_REPLY = "Northwind is the next account after Acme this quarter."
# Bounded server-side copy of reply-tagged outbound PCM per capture.
REFERENCE_MAX_FRAMES = 24000 * 40
REFERENCE_MAX_CHUNKS = 5000

STATE: dict[str, Any] = {"pcm_bytes_in": 0, "llm_queries": [], "durable_history_seen": []}

# --- Turn-control scripts (V2 browser tier) ---------------------------------
# Armed over HTTP (POST /harness/turn-script) before the browser connects, so
# the e2e page needs no change. Each script replays Deepgram Flux's frame
# vocabulary on the clock of the mic PCM the server actually received from the
# browser (16 kHz int16: 32 bytes per ms). STT stays scripted; these controls
# test turn arbitration and playback, not recognition. Timing follows the
# scenario suite defaults: EagerEndOfTurn 200 ms into a pause, EndOfTurn
# 450 ms after speech ends, about 300 ms of audio per spoken segment.
PAUSE_FRAGMENT = "which account is our"
PAUSE_REST = "priority this quarter"
CLARIFY_REPLY = "Sure, what would you like me to check?"
CORRECTION_FIRST = "show me last week"
CORRECTION_FULL = "show me last week no last month"
CORRECTION_REPLY = "Here is last month."
OVERLAP_REPLY = (
    "Acme is the priority account this quarter because its renewal is due and its usage doubled, "
    "and the team has three open expansion threads with them that need attention before the board review."
)
OVERLAP_UTTERANCE = "wait which one is second"
OVERLAP_SECOND_REPLY = "Northwind is second."
# Said over the reply; must neither cut it nor become a user turn.
BACKCHANNEL_UTTERANCE = "mm-hmm"
# Reconnect control: a reply long enough (about 2.4 s of tone) that the socket
# drops while it is still playing. Short sentences: this TTS emits no word
# timings, so heard text resolves to whole sentences; the follow-up turn arrives on a new socket
# that resumes the same conversation.
DROP_REPLY = (
    "Acme is the priority account now. "
    "Its renewal is due in six weeks. "
    "Its usage doubled since the spring. "
    "The team has three expansion threads. "
    "Northwind comes next on the list. "
    "Its pilot ends in two weeks. "
    "Globex is third this quarter. "
    "Its contract is stable for now. "
    "Its champion just changed roles recently. "
    "It needs a new executive sponsor."
)
RESUME_UTTERANCE = "what did you just say"
RESUME_REPLY = "I said Acme is the priority account."
EAGER_DELAY_MS = 200
EOT_DELAY_MS = 450
SEGMENT_MS = 300
TURN_SCRIPT_PAUSES_MS = (400, 800, 1200)


def _now_ms() -> float:
    return round(time.monotonic() * 1000.0, 1)


def _note_stt(event: str, text: str = "", audio_ms: float | None = None) -> None:
    STATE.setdefault("stt_events", []).append(
        {"event": event, "t_ms": _now_ms(), "audio_ms": audio_ms, "text": text}
    )


def validate_turn_script(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise TypeError("script must be an object")
    mode = body.get("mode")
    if mode == "pause":
        pause = body.get("pause_ms")
        if pause not in TURN_SCRIPT_PAUSES_MS:
            raise ValueError(f"pause_ms must be one of {TURN_SCRIPT_PAUSES_MS}")
        return {"mode": "pause", "pause_ms": int(pause)}
    if mode in {"correction", "overlap", "backchannel", "duplicate_final"}:
        return {"mode": mode}
    if mode in {"drop", "resume", "stt_unusable", "tts_unusable"}:
        # Reconnect control. The heard-history flag is set per socket so the
        # negative control (flag off) runs on the same harness process.
        grounded = body.get("playback_grounded", True)
        if not isinstance(grounded, bool):
            raise TypeError("playback_grounded must be a boolean")
        script: dict[str, Any] = {"mode": mode, "playback_grounded": grounded}
        if mode == "tts_unusable":
            # Which user turn's reply the TTS fails on: the first, or the
            # second after the first reply was spoken in full.
            fail_on_turn = body.get("fail_on_turn", 1)
            if fail_on_turn not in (1, 2):
                raise ValueError("fail_on_turn must be 1 or 2")
            script["fail_on_turn"] = fail_on_turn
        if mode == "resume":
            conversation_id = body.get("conversation_id")
            known = {row.get("id") for row in DB.tables.get("conversations", [])}
            if not isinstance(conversation_id, str) or conversation_id not in known:
                raise ValueError("resume needs the conversation_id of a conversation this harness seeded")
            script["conversation_id"] = conversation_id
        return script
    raise ValueError("mode must be pause, correction, overlap, backchannel, duplicate_final, drop, resume, stt_unusable or tts_unusable")


class ScriptedFluxSTT(FrameProcessor):
    """Emits Deepgram Flux's turn frames once enough real browser PCM has arrived."""

    def __init__(self, *, explicit_transcript: bool = False, script: dict[str, Any] | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        # Render smoke: the turn comes from submitFinal() text, never from PCM.
        self.explicit_transcript = explicit_transcript
        self._bytes = 0
        self._phase = "idle"
        self._script = script
        self._steps: list[tuple[float, str, str]] = []
        self._eager_pending = False
        self._overlap_fired = False
        self._last_final_ts = ""
        if script is not None:
            self._steps = self._plan(script)

    @staticmethod
    def _plan(script: dict[str, Any]) -> list[tuple[float, str, str]]:
        """(audio ms after the turn opens, event, text) for one scripted turn."""
        if script["mode"] == "pause":
            first, full, pause = PAUSE_FRAGMENT, f"{PAUSE_FRAGMENT} {PAUSE_REST}", script["pause_ms"]
        elif script["mode"] == "correction":
            first, full, pause = CORRECTION_FIRST, CORRECTION_FULL, 350
        elif script["mode"] == "duplicate_final":
            # An exact provider retransmission: same text and same timestamp.
            end = float(SEGMENT_MS + EOT_DELAY_MS)
            return [(0.0, "start", ""), (0.0, "interim", USER_UTTERANCE), (end, "final", USER_UTTERANCE),
                    (end, "final_replay", USER_UTTERANCE)]
        else:
            spoken = RESUME_UTTERANCE if script["mode"] == "resume" else USER_UTTERANCE
            return [(0.0, "start", ""), (0.0, "interim", spoken), (SEGMENT_MS + EOT_DELAY_MS, "final", spoken)]
        pause_start = float(SEGMENT_MS)
        steps = [(0.0, "start", ""), (0.0, "interim", first)]
        if pause > EAGER_DELAY_MS:
            steps.append((pause_start + EAGER_DELAY_MS, "eager", first))
        resume = pause_start + pause
        steps += [
            (resume, "resumed", ""),
            (resume + SEGMENT_MS, "interim", full),
            (resume + SEGMENT_MS + EOT_DELAY_MS, "final", full),
        ]
        return steps

    async def _emit(self, event: str, text: str, audio_ms: float) -> None:
        _note_stt(event, text, audio_ms)
        if event == "start":
            await self.broadcast_frame(ProposedUserStartedSpeakingFrame)
        elif event == "interim":
            await self.push_frame(InterimTranscriptionFrame(text=text, user_id=USER_ID, timestamp=time_now_iso8601()))
        elif event == "eager":
            self._eager_pending = True
            await self.push_frame(EagerTranscriptionFrame(text, USER_ID, time_now_iso8601()))
        elif event == "resumed":
            if self._eager_pending:
                self._eager_pending = False
                await self.push_frame(EagerEndOfTurnCancelFrame())
        elif event == "final":
            self._eager_pending = False
            self._last_final_ts = time_now_iso8601()
            await self.push_frame(TranscriptionFrame(text, USER_ID, self._last_final_ts, finalized=True))
            await self.broadcast_frame(ProposedUserStoppedSpeakingFrame)
        elif event == "final_replay":
            await self.push_frame(TranscriptionFrame(text, USER_ID, self._last_final_ts, finalized=True))
            await self.broadcast_frame(ProposedUserStoppedSpeakingFrame)

    async def _run_script(self) -> None:
        if self._bytes < START_AFTER_BYTES:
            return
        audio_ms = (self._bytes - START_AFTER_BYTES) / 32.0
        while self._steps and self._steps[0][0] <= audio_ms:
            at, event, text = self._steps.pop(0)
            await self._emit(event, text, at)
        if (self._script and self._script["mode"] == "tts_unusable" and self._script.get("fail_on_turn") == 2
                and not self._steps and not self._overlap_fired):
            # The second user turn, 1.5 s after the first reply's last audio.
            tts = STATE.get("tts_events") or []
            if tts and _now_ms() - tts[-1]["t_ms"] >= 1500:
                self._overlap_fired = True
                self._steps = [(audio_ms, "start", ""), (audio_ms, "interim", RESUME_UTTERANCE),
                               (audio_ms + SEGMENT_MS + EOT_DELAY_MS, "final", RESUME_UTTERANCE)]
                at, event, text = self._steps.pop(0)
                await self._emit(event, text, at)
        if self._script and self._script["mode"] in {"overlap", "backchannel"} and not self._steps and not self._overlap_fired:
            # The user speaks over the reply 400 ms after its first audio was generated.
            spoken = OVERLAP_UTTERANCE if self._script["mode"] == "overlap" else BACKCHANNEL_UTTERANCE
            tts = STATE.get("tts_events") or []
            if tts and _now_ms() - tts[0]["t_ms"] >= 400:
                self._overlap_fired = True
                base = audio_ms
                self._steps = [
                    (base, "start", ""),
                    (base, "interim", spoken),
                    (base + SEGMENT_MS + EOT_DELAY_MS, "final", spoken),
                ]
                at, event, text = self._steps.pop(0)
                await self._emit(event, text, at)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if not isinstance(frame, InputAudioRawFrame) or (self._phase == "done" and self._script is None):
            return
        self._bytes += len(frame.audio)
        STATE["pcm_bytes_in"] = self._bytes
        if self.explicit_transcript:
            return
        if self._script is not None and self._script["mode"] == "stt_unusable":
            if not self._overlap_fired:
                # As a provider STT does when its socket drops for good.
                self._overlap_fired = True
                STATE["stt_unusable_at_ms"] = _now_ms()
                await self.push_error("harness: STT connection lost", force_treat_as_permanent=True)
            return
        if self._script is not None:
            await self._run_script()
            return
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


class ToneTTS(TTSService):
    """Synthesizes an audible 330 Hz tone, 40 ms per word.

    With ``distinct_reply_tones`` each new reply context gets the next tone in
    REPLY_TONES_HZ, so rendered audio can be attributed to one reply by
    correlation alone. The default path keeps one tone.
    """

    def __init__(self, *, distinct_reply_tones: bool = False, recovery_fault: bool = False, **kwargs: Any) -> None:
        # recovery_fault (test-only): drop the original reply's PCM, then on the
        # recovery synthesis inject provider-late frames under the original and
        # (after cancellation) the recovery context. None may reach the socket.
        self.recovery_fault = recovery_fault
        # Test-only: report a permanent provider failure at the first synthesis
        # of the reply to user turn ``fail_on_turn``.
        self.unusable = False
        self.fail_on_turn = 1
        self.spoken_contexts: set[str] = set()
        self.unusable_contexts: set[str] = set()
        self.recovery_context: str | None = None
        self.original_contexts: set[str] = set()
        self.session: Any = None
        from pipecat.services.settings import TTSSettings

        self.distinct_reply_tones = distinct_reply_tones
        self.context_tones: dict[str, int] = {}

        super().__init__(
            push_start_frame=True,
            push_stop_frames=True,
            settings=TTSSettings(model=None, voice=None, language=None),
            **kwargs,
        )

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        if self.unusable and context_id not in self.spoken_contexts | self.unusable_contexts:
            # Replies before the scripted turn are spoken normally; from that
            # turn's reply on, synthesis fails.
            if len(self.spoken_contexts) + 1 < self.fail_on_turn:
                self.spoken_contexts.add(context_id)
            else:
                self.unusable_contexts.add(context_id)
        if self.unusable and context_id in self.unusable_contexts:
            STATE.setdefault("tts_unusable_texts", []).append(text)
            if "tts_unusable_at_ms" not in STATE:
                STATE["tts_unusable_at_ms"] = _now_ms()
                await self.push_error("harness: TTS connection lost", force_treat_as_permanent=True)
            return
        if self.recovery_fault:
            if not self.session.recovery_attempted:
                self.original_contexts.add(context_id)
                STATE["recovery_original_calls"] += 1
                return
            STATE["recovery_synthesis_calls"] += 1
            self.recovery_context = context_id
            # Real 0x7f bytes, so the browser's late-frame probe can detect a leak.
            for old in self.original_contexts:
                await self.push_frame(TTSAudioRawFrame(b"\x7f\x7f" * 240, 24000, 1, context_id=old))
                STATE["recovery_late_frames"] += 1
            self.original_contexts.clear()
        rate = self.sample_rate or 24000
        STATE.setdefault("tts_events", []).append({"t_ms": _now_ms(), "text": text})
        samples = max(1, len(text.split())) * rate // 25
        if self.recovery_fault:
            samples = max(samples, rate * 3)
        if self.distinct_reply_tones:
            # Same source shape as the #610 attribution fixtures: a chirp with
            # 10 ms fades, so every window has a unique, unclipped waveform.
            index = self.context_tones.setdefault(context_id, len(self.context_tones))
            hz = REPLY_TONES_HZ[index % len(REPLY_TONES_HZ)]
            fade = rate // 100
            pcm = b"".join(
                struct.pack("<h", round(6000 * min(1, i / fade, (samples - 1 - i) / fade)
                                        * math.sin(2 * math.pi * (hz * i / rate + 20 * (i / rate) ** 2))))
                for i in range(samples)
            )
        else:
            pcm = b"".join(
                struct.pack("<h", int(6000 * math.sin(2 * math.pi * 330 * i / rate))) for i in range(samples)
            )
        await self.stop_ttfb_metrics()
        chunk = rate // 10 * 2
        for offset in range(0, len(pcm), chunk):
            if self.recovery_fault:
                await asyncio.sleep(0.08)
            yield TTSAudioRawFrame(pcm[offset : offset + chunk], rate, 1, context_id=context_id)


class ScriptedIntelligence:
    """Stands in for the reasoning model; records what the voice path sent it."""

    async def execute_task_streaming(self, **kwargs: Any):
        from app.services.speculative_execution import current_scope, is_speculative

        STATE.setdefault("cognitive_invocations", []).append({
            "invocation_id": str(uuid.uuid4()),
            "speculative": is_speculative(),
            "scope_present": current_scope() is not None,
            "conversation_id": str(kwargs.get("conversation_id") or ""),
        })
        query = kwargs.get("query")
        STATE["llm_queries"].append(query)
        STATE.setdefault("llm_query_events", []).append(
            {"t_ms": _now_ms(), "query": query,
             "history": [m.get("content") for m in (kwargs.get("conversation_history") or [])]}
        )
        STATE["durable_history_seen"].append(
            [m.get("content") for m in (kwargs.get("conversation_history") or [])]
        )
        reply = ASSISTANT_REPLY
        q = str(query or "").strip().lower()
        if q == MATCHED_FIRST_TURN:
            reply = MATCHED_FIRST_REPLY
        elif q == MATCHED_REPLACEMENT_TURN:
            reply = MATCHED_REPLACEMENT_REPLY
        script = STATE.get("active_turn_script")
        if script is not None:
            q = str(query or "").strip().lower()
            if script["mode"] == "pause" and q == PAUSE_FRAGMENT:
                reply = CLARIFY_REPLY
            elif script["mode"] == "correction":
                reply = CORRECTION_REPLY if q == CORRECTION_FULL else CLARIFY_REPLY
            elif script["mode"] == "overlap":
                reply = OVERLAP_SECOND_REPLY if q == OVERLAP_UTTERANCE else OVERLAP_REPLY
            elif script["mode"] == "backchannel":
                reply = OVERLAP_REPLY
            elif script["mode"] == "drop":
                reply = DROP_REPLY
            elif script["mode"] in {"resume", "tts_unusable"}:
                reply = RESUME_REPLY if q == RESUME_UTTERANCE else ASSISTANT_REPLY
        for word in reply.split(" "):
            yield AssistantStreamEvent(sse_type="text-delta", payload={"delta": word + " "})
        yield AssistantStreamComplete(
            full_content=reply,
            tool_results=[],
            react_result=None,
            model="harness",
            message_id=str(uuid.uuid4()),
        )


class _HashEncoder:
    """Deterministic stand-in for the tool-retrieval sentence encoder."""

    dim = 384

    def encode(self, texts: list[str], **_kwargs: Any) -> list[list[float]]:
        rows = []
        for text in texts:
            row = [0.0] * self.dim
            for token in str(text).lower().split():
                row[zlib.crc32(token.encode()) % self.dim] += 1.0
            norm = math.sqrt(sum(v * v for v in row)) or 1.0
            rows.append([v / norm for v in row])
        return rows


def _install_fakes() -> None:
    import supabase

    import app.billing.service as billing_service
    import app.core.db as core_db
    import app.operators.agent_intelligence as agent_intelligence
    import app.routers.assistant as assistant_router
    import app.workflows.repository as repository
    from app.rag import embedding, tool_retrieval_embedding
    from app.services import chat_turn_cancel_service, shared_turn_preparation

    def fake_client(*_args: Any, **_kwargs: Any) -> FakeSupabase:
        return DB

    # Every way the app builds a Supabase client: the three factories, the
    # shared-client helper and the library's create_client, including copies
    # modules imported by name. A real client would reach the network (the
    # conversation-state, model-policy and budget reads did) and stall the turn.
    real = {
        id(obj): obj
        for obj in (
            repository.get_supabase_client,
            core_db.get_supabase_client,
            billing_service.get_supabase_client,
            core_db.shared_service_client,
            supabase.create_client,
        )
    }
    for module in list(sys.modules.values()):
        name = getattr(module, "__name__", "")
        if not (name.startswith("app.") or name == "supabase"):
            continue
        for attr in ("get_supabase_client", "shared_service_client", "create_client"):
            if id(getattr(module, attr, None)) in real:
                setattr(module, attr, fake_client)
    # Tool retrieval would download a sentence-transformers model (or fall
    # back to OpenAI embeddings); a deterministic local encoder stands in.
    tool_retrieval_embedding._use_local_tool_embed = lambda _settings=None: True  # type: ignore[assignment]
    tool_retrieval_embedding._get_sentence_encoder = lambda _settings=None: _HashEncoder()  # type: ignore[assignment]
    # Knowledge prefetch embeds through OpenAI: refuse at once, as when no
    # provider is configured, instead of calling the network.
    def no_openai(_settings: Any = None) -> Any:
        raise RuntimeError("provider-free harness: no OpenAI client")

    embedding._get_sync_openai_client = no_openai  # type: ignore[assignment]

    # The prompt and guard are dependency boundaries too; count each pass so
    # the guard can prove the real turn path called them.
    def synthetic_prompt(*_args: Any, **_kwargs: Any) -> str:
        STATE["prompt_calls"] = STATE.get("prompt_calls", 0) + 1
        return "Answer the caller using the seeded conversation context."

    async def synthetic_guard(*_args: Any, **_kwargs: Any) -> None:
        STATE["guard_calls"] = STATE.get("guard_calls", 0) + 1
        await asyncio.sleep(0)
        STATE["guard_passes"] = STATE.get("guard_passes", 0) + 1

    shared_turn_preparation.build_turn_system_prompt = synthetic_prompt  # type: ignore[assignment]
    shared_turn_preparation.enforce_turn_guardrails = synthetic_guard  # type: ignore[assignment]

    # Count acoustic scheduling at the real pipeline boundary instead of
    # running background analysis and audit writes in the isolated harness.
    from app.services import voice_acoustic_signal

    def counted_acoustic_analysis(**_kwargs: Any) -> None:
        STATE["live_acoustic_analysis_calls"] = STATE.get("live_acoustic_analysis_calls", 0) + 1

    STATE["live_acoustic_analysis_calls"] = 0
    voice_acoustic_signal.schedule_acoustic_analysis = counted_acoustic_analysis  # type: ignore[assignment]
    assistant_router.get_supabase_client = fake_client  # type: ignore[assignment]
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


_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def _install_egress_guard() -> None:
    """Refuse any non-loopback lookup or connection, and record it.

    The fakes above are meant to leave nothing reaching a real service; this
    makes a missed one fail fast (and show in /harness/state) instead of
    quietly calling a provider or stalling on an unreachable host.
    """
    STATE["external_egress"] = []
    # A proxy on loopback would hide the real destination from the guard.
    for key in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        os.environ.pop(key, None)

    def guard(event: str, args: tuple[Any, ...]) -> None:
        if event == "socket.getaddrinfo":
            host = args[0]
        elif event == "socket.connect":
            address = args[1]
            host = address[0] if isinstance(address, tuple) else None
        else:
            return
        if isinstance(host, bytes):
            host = host.decode(errors="replace")
        if host is None or host in _LOOPBACK:
            return
        STATE["external_egress"].append(str(host))
        sys.stderr.write(f"provider-free harness: external host refused: {host}\n")
        raise OSError(f"provider-free harness: external host refused: {host}")

    sys.addaudithook(guard)


class NativePlaybackSocket:
    """Test-only egress wrapper: same Pipecat input/control socket.

    With a track, audio goes out on a WebRTC track (native arm). Without one,
    the PCM JSON is forwarded unchanged (PCM arm). Either way, an open reply
    reference records exactly the reply-tagged PCM that left the server.
    """

    def __init__(self, socket: Any, track: Any = None, reference: dict[str, Any] | None = None) -> None:
        self.socket = socket
        self.track = track
        self.reference = reference

    def __getattr__(self, key: str) -> Any:
        return getattr(self.socket, key)

    async def send_text(self, data: str) -> None:
        import base64

        message = json.loads(data)
        if message.get("type") != "audio":
            # Mirror the WebRTC candidate sender (livekit_candidate.py): flush
            # queued playout on the canonical interruption, so the native arm
            # is cut at the same server event as production would cut it.
            if self.track is not None and (message.get("event") or message.get("type")) == "speech.interrupted":
                self.track.clear_queue()
            await self.socket.send_text(data)
            return
        reply = message.get("reply_id")
        if message.get("sample_rate") != 24000 or type(reply) is not int or reply < 0 or message.get("num_channels", 1) != 1:
            raise RuntimeError("unexpected native playback PCM format or reply identity")
        pcm = base64.b64decode(message["pcm16_b64"], validate=True)
        if not pcm or len(pcm) % 2:
            raise RuntimeError("invalid native playback PCM")
        ref = self.reference
        if ref is not None and not ref["complete"]:
            frames = len(pcm) // 2
            if ref["frames"] + frames > REFERENCE_MAX_FRAMES or len(ref["chunks"]) >= REFERENCE_MAX_CHUNKS:
                raise RuntimeError("reply reference capture exceeded its limit")
            ref["chunks"].append({"sourceStartFrame": ref["frames"], "replyId": reply, "pcm16": message["pcm16_b64"]})
            ref["frames"] += frames
        if self.track is None:
            await self.socket.send_text(data)
        else:
            self.track.enqueue(pcm)


async def open_native_playback(socket: Any, reference: dict[str, Any] | None = None) -> tuple[Any, NativePlaybackSocket]:
    """Negotiate a loopback-only native audio track over the harness socket (needs aiortc)."""
    import time
    from fractions import Fraction

    from aiortc import MediaStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription
    from av import AudioFrame

    class PlaybackTrack(MediaStreamTrack):
        kind = "audio"

        def __init__(self) -> None:
            super().__init__()
            self.pending = bytearray()
            self.start: float | None = None
            self.pts = 0

        def clear_queue(self) -> None:
            self.pending.clear()

        def enqueue(self, pcm: bytes) -> None:
            if len(self.pending) + len(pcm) > 24000 * 2 * 2:
                raise RuntimeError("native playback queue exceeded two seconds")
            self.pending.extend(pcm)

        async def recv(self) -> Any:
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

    # No ICE servers: never attempt public STUN discovery.
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    track = PlaybackTrack()
    pc.addTrack(track)
    try:
        msg = await asyncio.wait_for(socket.receive_json(), timeout=15)
        if msg.get("type") != "native.offer" or not isinstance(msg.get("sdp"), str):
            raise ValueError("native playback offer required")
        await pc.setRemoteDescription(RTCSessionDescription(sdp=msg["sdp"], type="offer"))
        await pc.setLocalDescription(await pc.createAnswer())
        await socket.send_json({"type": "native.answer", "sdp": pc.localDescription.sdp})
        return pc, NativePlaybackSocket(socket, track, reference)
    except BaseException:
        await pc.close()
        raise


def build_app(*, scripted_render_smoke: bool = False) -> FastAPI:
    _install_fakes()
    _install_egress_guard()
    app = FastAPI()
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"ok": "true", "mode": "synthetic", "stt": "scripted_flux",
                **({"scripted_render_smoke": "true"} if scripted_render_smoke else {})}

    @app.get("/harness/state")
    async def state() -> dict[str, Any]:
        return {
            **STATE,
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

    references: dict[str, dict[str, Any]] = {}

    @app.post("/harness/reply-reference/{capture_id}/seal")
    async def seal_reply_reference(capture_id: str, cancelled_reply_id: int) -> dict[str, Any]:
        """Close one capture: it must hold exactly the cancelled reply, then a later one."""
        reference = references.get(capture_id) if scripted_render_smoke else None
        if reference is None:
            raise HTTPException(status_code=404, detail="No active reply reference")
        ids = tuple(dict.fromkeys(chunk["replyId"] for chunk in reference["chunks"]))
        if (reference["complete"] or reference["frames"] <= 0 or len(ids) != 2
                or ids[0] != cancelled_reply_id or ids[1] <= ids[0]):
            raise HTTPException(status_code=409, detail="Reply reference does not contain the exact two replies")
        reference["complete"] = True
        return references.pop(capture_id)

    @app.post("/harness/turn-script")
    async def arm_turn_script(body: dict[str, Any]) -> dict[str, Any]:
        if scripted_render_smoke:
            raise HTTPException(status_code=409, detail="render smoke harness takes text turns only")
        try:
            script = validate_turn_script(body)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        STATE["armed_turn_script"] = script
        return {"armed": script}

    @app.websocket("/api/voice/pipecat/ws")
    async def pipecat_ws(websocket: WebSocket) -> None:
        from pipecat.pipeline.runner import PipelineRunner

        from app.config import get_settings
        from app.services.pipecat_voice.pipeline import build_pipecat_voice_task
        from app.services.pipecat_voice.stt_factory import STT_FLUX

        await websocket.accept()
        playback = websocket.query_params.get("playback", "pcm")
        if playback not in {"pcm", "native"} or (playback == "native" and not scripted_render_smoke):
            await websocket.close(code=1008, reason="unsupported playback arm")
            return
        capture_id = websocket.query_params.get("reply_reference")
        if capture_id is not None and (not scripted_render_smoke or not re.fullmatch(r"[a-f0-9]{32}", capture_id)
                                       or capture_id in references or len(references) >= 4):
            await websocket.close(code=1008, reason="invalid reply reference request")
            return
        reference = None
        if capture_id is not None:
            reference = {"captureId": capture_id, "path": playback, "sampleRate": 24000,
                         "frames": 0, "chunks": [], "complete": False}
            references[capture_id] = reference
        # Each socket resumes its own freshly seeded conversation, so durable
        # history and persistence can be asserted per session.
        # A script armed for this socket applies to it only; the next socket
        # gets the default turn unless armed again.
        script = None if scripted_render_smoke else STATE.pop("armed_turn_script", None)
        STATE["active_turn_script"] = script
        if script is not None:
            STATE["stt_events"] = []
            STATE["tts_events"] = []
            STATE["llm_query_events"] = []
            STATE["disconnect_reconcile"] = []
        resumed = script.get("conversation_id") if script is not None else None
        conversation_id = websocket.query_params.get("conversation_id") or resumed or _seed()
        STATE["seeded_conversation_id"] = conversation_id
        STATE["dispatch_events"] = []
        recovery_fault = websocket.query_params.get("recovery_fault") == "1"
        if recovery_fault:
            STATE.update(recovery_original_calls=0, recovery_synthesis_calls=0, recovery_late_frames=0,
                         recovery_cancelled_reply=None, recovery_post_cancel_injected=0)
        tts = ToneTTS(sample_rate=24000, recovery_fault=recovery_fault, distinct_reply_tones=scripted_render_smoke)
        if script is not None and script["mode"] == "tts_unusable":
            STATE.pop("tts_unusable_at_ms", None)
            STATE["tts_unusable_texts"] = []
            tts.unusable = True
            tts.fail_on_turn = script["fail_on_turn"]

        def record_dispatch(stage: str, meta: dict[str, Any]) -> None:
            STATE["dispatch_events"].append({"stage": stage, **meta})

        native_peer = None
        pipeline_socket: Any = websocket
        if playback == "native":
            native_peer, pipeline_socket = await open_native_playback(websocket, reference)
        elif reference is not None:
            pipeline_socket = NativePlaybackSocket(websocket, reference=reference)
        settings = get_settings()
        if script is not None and "playback_grounded" in script:
            settings = settings.model_copy(update={"voice_playback_grounded_history_v1": script["playback_grounded"]})
        task, _meta = build_pipecat_voice_task(
            websocket=pipeline_socket,
            settings=settings,
            org_id=ORG_ID,
            user_id=USER_ID,
            conversation_id=conversation_id,
            stt_service=ScriptedFluxSTT(explicit_transcript=scripted_render_smoke, script=script),
            stt_service_info={"stt_provider_key": STT_FLUX, "stt_provider": "harness_scripted_flux"},
            tts_service=tts,
            # Production stamps every reply frame (strict generation); the
            # TTS-failure mode runs the same way so reply attribution matches.
            strict_injected_tts_generation=recovery_fault or (script is not None and script["mode"] == "tts_unusable"),
            dispatch_diagnostic_sink=record_dispatch,
        )
        if recovery_fault:
            tts.session = task.gravitre_voice_session
        STATE["live_acoustic_observation"] = _meta["acoustic_observation"]

        async def probe_cancelled_recovery() -> None:
            # Push a deliberately late provider frame (real 0x55 bytes) AFTER the
            # authoritative cancellation fence, independent of generator cancellation.
            while True:
                rid = tts.session.reply_id
                if tts.recovery_context and tts.session.cancelled_through_reply_id >= rid:
                    STATE["recovery_cancelled_reply"] = rid
                    await tts.push_frame(TTSAudioRawFrame(
                        b"\x55\x55" * 240, 24000, 1, context_id=tts.recovery_context))
                    STATE["recovery_post_cancel_injected"] += 1
                    return
                await asyncio.sleep(0.01)

        probe = asyncio.create_task(probe_cancelled_recovery()) if recovery_fault else None
        if script is not None:
            reporter = task.gravitre_interrupt_reporter
            reconcile = reporter.reconcile_on_disconnect

            async def recorded_reconcile() -> dict[str, Any] | None:
                # What the server decided about the dropped reply, for the spec.
                decision = await reconcile()
                STATE.setdefault("disconnect_reconcile", []).append(decision)
                return decision

            reporter.reconcile_on_disconnect = recorded_reconcile
        STATE["runner_outcome"] = "running"
        try:
            await PipelineRunner(handle_sigint=False).run(task)
            STATE["runner_outcome"] = "returned"
        finally:
            if probe is not None:
                probe.cancel()
                await asyncio.gather(probe, return_exceptions=True)
            if native_peer is not None:
                await native_peer.close()
            # A closed session cannot supply a reference afterwards.
            if reference is not None and references.get(capture_id) is reference:
                references.pop(capture_id)

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8799)
    parser.add_argument("--scripted-render-smoke", action="store_true")
    args = parser.parse_args()
    # The spec reads /harness/state before and after a turn on one pooled
    # connection. Uvicorn closes idle keep-alive sockets after 5 s, so a turn
    # that takes about 5 s races the close and the second read gets ECONNRESET.
    uvicorn.run(build_app(scripted_render_smoke=args.scripted_render_smoke), host="127.0.0.1", port=args.port, log_level="info", timeout_keep_alive=120)


if __name__ == "__main__":
    main()
