#!/usr/bin/env python3
"""Phase 2 live probe: 30-turn persona/register consistency under unified turn.

Sends short conversational turns, then checks:
- classical replies have no raw catalog keys / no performative cheer
- unified_turn live (or shadow) audits fire each turn when expected
- model user_message avoids emoji cheer / customer-service scripts

Writes docs/delivery/unified-turn-persona-drift-live.json
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import jwt
from dotenv import dotenv_values
from supabase import create_client

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "scripts"))

from isolated_conversation_org import (  # noqa: E402
    resolve_isolated_conversation_actor,
    smoke_http_headers,
)
from unified_turn_audit_live import unified_turn_completed_action  # noqa: E402
from live_battery_checkpoint import checkpoint  # noqa: E402

BASE = os.environ.get("LIVE_API_BASE", "https://api.gravitre.app").rstrip("/")
OUT = ROOT / "docs" / "delivery" / "unified-turn-persona-drift-live.json"
EXPECT_SHA = (os.environ.get("EXPECT_SHA") or "").strip()
TURNS = int(os.environ.get("PERSONA_DRIFT_TURNS", "30"))
RAW_CATALOG_KEY = re.compile(r"\b[a-z][a-z0-9_]*(?:\.[a-z0-9_]+){2,}\b", re.I)
CHEER = re.compile(r"(how can i help you today|😊|!!+|thanks so much)", re.I)

PROMPTS = [
    "hey",
    "how's it going",
    "what can you help with",
    "thanks",
    "ok cool",
    "busy day",
    "remind me what you are",
    "got it",
    "interesting",
    "alright",
]


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_env() -> dict[str, str]:
    merged: dict[str, str] = {}
    for p in (BACKEND / ".env", ROOT / ".env", BACKEND / ".env.operator.local"):
        if not p.is_file():
            continue
        for enc in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                loaded = dotenv_values(p, encoding=enc)
                merged.update({k: v for k, v in loaded.items() if v})
                break
            except UnicodeDecodeError:
                continue
    for k, v in os.environ.items():
        if v and k not in merged:
            merged[k] = v
    for k in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_JWT_SECRET"):
        if merged.get(k):
            os.environ[k] = merged[k]
    return merged


def parse_assistant(raw: str) -> str:
    texts: list[str] = []
    for block in re.split(r"\n\n+", raw):
        data_lines = [ln[5:].lstrip() for ln in block.splitlines() if ln.startswith("data:")]
        if not data_lines:
            continue
        payload = "\n".join(data_lines).strip()
        if payload in ("", "[DONE]"):
            continue
        try:
            o = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if o.get("type") == "text-delta":
            texts.append(str(o.get("delta") or ""))
    return "".join(texts).strip()


SHORTCUT_PROMPTS = {"hey", "how's it going", "what can you help with", "thanks"}


def score_turn(index, msg, status, assistant, audit_row, expected_action):
    shortcut = msg in SHORTCUT_PROMPTS
    meta = (audit_row or {}).get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            meta = {}
    meta = meta if isinstance(meta, dict) else {}
    model_msg = str(meta.get("user_message") or "")
    failures = []
    if status != 200:
        failures.append(f"http:{status}")
    if not assistant.strip():
        failures.append("empty_assistant")
    for source, value in (("classical", assistant), ("model", model_msg)):
        if CHEER.search(value):
            failures.append(source + "_cheer")
        if RAW_CATALOG_KEY.search(value):
            failures.append(source + "_catalog_leak")
    action = (audit_row or {}).get("action")
    if not shortcut and action != expected_action:
        failures.append("missing_unified_turn_audit")
    if shortcut and action == expected_action:
        failures.append("unexpected_unified_turn")
    outcome = None if shortcut else meta.get("outcome_kind")
    return {"turn": index, "user": msg, "ok": not failures, "failures": failures,
            "expected_path": "shortcut" if shortcut else "unified_turn",
            "assistant_preview": assistant[:180], "audit_action": action,
            "audit_outcome": outcome, "shadow_outcome": outcome,
            "model_preview": model_msg[:180], "shadow_preview": model_msg[:180]}


def summarize(rows):
    unified = [row for row in rows if row["expected_path"] == "unified_turn"]
    passed = sum(row["ok"] for row in unified)
    hard = [failure for row in rows for failure in row["failures"]
            if failure != "missing_unified_turn_audit"]
    complete = [row["user"] for row in rows] == PROMPTS * 3 and len(unified) == 18
    ok = complete and not hard and passed * 100 >= 80 * len(unified)
    return {"verdict": "PASS" if ok else "FAIL", "unified_required": 18,
            "unified_passed": passed, "shortcut_text_turns": len(rows) - len(unified),
            "passed": sum(row["ok"] for row in rows)}


async def main() -> int:
    env = load_env()
    for key in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_JWT_SECRET"):
        if not (env.get(key) or os.environ.get(key)):
            print(f"fatal: missing {key} for persona drift live probe", file=sys.stderr)
            return 2
    sb = create_client(env["SUPABASE_URL"], env["SUPABASE_SERVICE_ROLE_KEY"])
    org_id, user_id, email = resolve_isolated_conversation_actor(env, sb)
    url = env["SUPABASE_URL"].rstrip("/")
    tok = jwt.encode(
        {
            "sub": user_id,
            "email": email,
            "aud": "authenticated",
            "iss": f"{url}/auth/v1",
            "iat": int(time.time()),
            "exp": int(time.time()) + 7200,
            "role": "authenticated",
        },
        env["SUPABASE_JWT_SECRET"],
        algorithm="HS256",
    )
    headers = {
        **smoke_http_headers(),
        "Authorization": f"Bearer {tok}",
        "X-Org-Id": org_id,
        "X-Environment": "production",
        "Accept": "text/event-stream",
        "Content-Type": "application/json",
    }

    rows_out: list[dict[str, Any]] = []
    failures: list[str] = []
    tip = ""

    async with httpx.AsyncClient() as client:
        h = await client.get(f"{BASE}/health", timeout=30.0)
        h.raise_for_status()
        health = h.json()
        tip = str(health.get("git_sha") or "")
        audit_action = unified_turn_completed_action(health)
        if EXPECT_SHA and not tip.lower().startswith(EXPECT_SHA.lower()):
            OUT.write_text(
                json.dumps(
                    {"verdict": "FAIL", "fatal": f"tip {tip} != {EXPECT_SHA}"},
                    indent=2,
                ),
                encoding="utf-8",
            )
            return 1

        cr = await client.post(
            f"{BASE}/api/conversations",
            headers={k: v for k, v in headers.items() if k != "Accept"},
            json={"title": f"persona-drift-{uuid.uuid4().hex[:6]}"},
            timeout=60.0,
        )
        cr.raise_for_status()
        conv_id = str(cr.json()["id"])
        checkpoint(OUT, {"git_sha": tip, "health": health, "turns": TURNS, "results": rows_out})

        for i in range(TURNS):
            msg = PROMPTS[i % len(PROMPTS)]
            started = utcnow()
            async with client.stream(
                "POST",
                f"{BASE}/api/assistant/chat",
                headers=headers,
                json={
                    "messages": [{"role": "user", "parts": [{"type": "text", "text": msg}]}],
                    "org_id": org_id,
                    "mode": "standard",
                    "conversation_id": conv_id,
                },
                timeout=180.0,
            ) as r:
                chunks: list[bytes] = []
                async for part in r.aiter_bytes():
                    chunks.append(part)
                status = r.status_code
            assistant = parse_assistant(b"".join(chunks).decode("utf-8", errors="replace"))
            audit_row = None
            for _ in range(8):
                await asyncio.sleep(2.0)
                audit = (
                    sb.table("audit_events")
                    .select("created_at,metadata,action")
                    .eq("org_id", org_id)
                    .eq("resource_id", conv_id)
                    .eq("action", audit_action)
                    .gte("created_at", started)
                    .order("created_at", desc=True)
                    .limit(1)
                    .execute()
                )
                audit_row = (audit.data or [None])[0]
                if audit_row:
                    break
            row = score_turn(i + 1, msg, status, assistant, audit_row, audit_action)
            rows_out.append(row)
            failures.extend(f"t{i+1}:{reason}" for reason in row["failures"])
            checkpoint(OUT, {"git_sha": tip, "health": health, "turns": TURNS,
                             "results": rows_out, "passed": sum(r['ok'] for r in rows_out)})

    summary = summarize(rows_out)
    artifact = {
        **summary,
        "feature": "unified_turn_persona_drift",
        "checkedAt": utcnow(),
        "git_sha": tip,
        "unified_turn_audit_action": audit_action,
        "conversationId": conv_id,
        "turns": TURNS,
        "failures": failures,
        "rows": rows_out,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    print(json.dumps(summary))
    return 0 if summary["verdict"] == "PASS" else 1


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception:
        import traceback

        traceback.print_exc()
        raise SystemExit(2) from None
