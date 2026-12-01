#!/usr/bin/env python3
"""Real PCM -> Pipecat -> shared objective engine -> returned PCM.

Opt-in only, runner-local backend connected to the dedicated acceptance database.
Does not certify physical speaker playback, external writes or production readiness.
Reuse the existing authenticated socket probe's synthesis and framing helpers.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import runpy
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx

ROOT = Path(__file__).resolve().parent.parent
UTTERANCE = (
    "I want to increase sales by 15% this month. Analyze my business, "
    "identify the best opportunities and determine what actions we should take."
)
DEDICATED_DB = "https://aadnwmjzrmbvadszroqt.supabase.co"


async def run():
    import websockets

    if os.environ.get("VOICE_OBJECTIVE_ISOLATED") != "1":
        raise RuntimeError("explicit isolated acceptance opt-in required")
    if os.environ.get("SUPABASE_URL", "").rstrip("/") != DEDICATED_DB:
        raise RuntimeError("dedicated acceptance database required")
    base = os.environ["BACKEND_URL"].rstrip("/")
    parsed = urlsplit(base)
    if parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1"} or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
        raise RuntimeError("runner-local backend required")
    expected = os.environ["EXPECT_SHA"]
    if not re.fullmatch(r"[0-9a-f]{40}", expected):
        raise RuntimeError("full expected SHA required")
    org = str(uuid.UUID(os.environ["ISOLATED_CONVERSATION_TEST_ORG_ID"]))
    actor = str(uuid.UUID(os.environ["ISOLATED_CONVERSATION_TEST_USER_ID"]))
    helpers = runpy.run_path(str(ROOT / "scripts/verify-voice-composer-and-socket-live.py"))
    from isolated_conversation_org import resolve_isolated_conversation_actor
    assert resolve_isolated_conversation_actor(dict(os.environ), provision=False)[:2] == (org, actor)
    token = helpers["service_token"](actor)
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    headers = {"apikey": key, "Authorization": "Bearer " + key}
    cid = str(uuid.uuid4())
    async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
        health = await client.get(base + "/health")
        health.raise_for_status()
        if health.json().get("git_sha") != expected:
            raise RuntimeError("backend exact SHA mismatch")
        speech = await asyncio.to_thread(helpers["synthesize"], UTTERANCE)
        if len(speech) < 32000 or len(speech) % 2:
            raise RuntimeError("invalid input PCM")
        url = "ws://" + parsed.netloc + "/api/voice/pipecat/ws?" + urlencode({
            "access_token": token, "org_id": org, "conversation_id": cid, "audio_origin": "user_mic",
        })
        transcripts, completions, audio = [], [], {}
        errors = []
        send_task = None
        speech_end = None
        first_audio = None
        async with websockets.connect(url, open_timeout=30, max_size=8_000_000) as ws:
            async def send_audio():
                nonlocal speech_end
                for offset in range(0, len(speech) + 48000, 640):
                    chunk = (speech[offset:offset+640] + bytes(640))[:640]
                    await ws.send(json.dumps({"type": "audio", "pcm16_b64": base64.b64encode(chunk).decode("ascii"), "sample_rate": 16000, "num_channels": 1}))
                    if offset < len(speech) <= offset + 640:
                        speech_end = time.monotonic()
                    await asyncio.sleep(.02)
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=8 if completions else 30)
                except asyncio.TimeoutError:
                    break
                if isinstance(raw, bytes):
                    errors.append("unexpected binary frame; reply provenance unavailable")
                    continue
                msg = json.loads(raw)
                kind = msg.get("type")
                if kind == "session.ready" and send_task is None:
                    send_task = asyncio.create_task(send_audio())
                elif kind == "transcript" and msg.get("final") and not msg.get("backchannel"):
                    transcripts.append(str(msg.get("text", "")))
                elif kind == "assistant_turn.complete" and not msg.get("aside"):
                    completions.append(msg)
                elif kind == "audio":
                    pcm = base64.b64decode(msg["pcm16_b64"], validate=True)
                    rid = msg.get("reply_id")
                    if type(rid) is not int or len(pcm) % 2 or msg.get("num_channels") != 1 or msg.get("sample_rate") not in (16000,24000):
                        errors.append("invalid audio frame")
                        continue
                    if any(pcm):
                        first_audio = first_audio or time.monotonic()
                        audio[rid] = audio.get(rid, 0) + len(pcm)
                elif kind == "error":
                    errors.append("server error")
            if send_task is None:
                raise RuntimeError("session not ready")
            if not send_task.done():
                send_task.cancel()
                await asyncio.gather(send_task, return_exceptions=True)
                errors.append("input incomplete")
            else:
                send_task.result()
        complete = completions[0] if len(completions) == 1 else {}
        state = {}
        # Read the canonical persisted record, never infer a plan from reply prose.
        for _ in range(10):
            resp = await client.get(DEDICATED_DB + "/rest/v1/conversations", headers=headers, params={
                "id": "eq." + cid, "org_id": "eq." + org, "select": "task_state",
            })
            resp.raise_for_status()
            rows = resp.json()
            if len(rows) == 1:
                state = (rows[0].get("task_state") or {}).get("active_objective") or {}
                if state:
                    break
            await asyncio.sleep(1)
        from app.services.objective_capability_composer import parse_objective
        parsed_input = parse_objective(" ".join(transcripts))
        target = state.get("target") or {}
        checks = {
            "final_transcript": parsed_input.get("target") == 15 and parsed_input.get("relative") is True and parsed_input.get("period") == "month",
            "single_completed_turn": len(completions) == 1 and complete.get("conversation_id") == cid and bool(complete.get("turn_id")),
            "reply_bound_pcm": audio.get(complete.get("reply_id"), 0) >= 3200,
            "durable_objective": bool(state.get("metricKey")) and target.get("requested") == 15 and target.get("relative") is True and target.get("period") == "month",
            "discovered_plan": bool(state.get("planSteps")) and bool(state.get("capabilityLedger")),
            "honest_unknown_baseline": isinstance((state.get("baseline") or {}).get("value"), (int,float)) or target.get("value") is None,
            "no_transport_errors": not errors,
        }
        return {
            "source_sha": expected, "status": "PASS" if all(checks.values()) else "FAIL",
            "scope": "real provider PCM ingress and socket output; planning only",
            "checks": checks, "input_sha256": hashlib.sha256(speech).hexdigest(),
            "first_nonzero_pcm_after_input_ms": round((first_audio-speech_end)*1000) if first_audio and speech_end else None,
            "reply_pcm_bytes": audio.get(complete.get("reply_id"), 0),
            "physical_playback": "NOT RUN", "external_execution": "NOT RUN",
            "production_promotion": False,
        }


if __name__ == "__main__":
    out = Path(os.environ.get("VOICE_OBJECTIVE_REPORT", "acceptance-results/voice-objective.json"))
    try:
        report = asyncio.run(run())
    except Exception as exc:
        # Never put websocket URLs, tokens or provider payloads in evidence.
        report = {"status": "NOT RUN OR FAILED", "error_type": type(exc).__name__, "production_promotion": False}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(report["status"])
    raise SystemExit(0 if report["status"] == "PASS" else 1)
