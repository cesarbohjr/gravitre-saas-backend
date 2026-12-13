"""A provider STT that can no longer transcribe must end the session, not leave it deaf.

Pipecat's default policy keeps a pipeline running around a processor that has
reported itself unusable. For the voice socket that meant: open socket, audio
arriving, nothing heard, no fallback and no browser reconnect. The production
pipeline builder runs here behind the provider-free harness (subprocess: the
harness rewrites provider env vars and installs an egress hook on import).
"""
from __future__ import annotations

import asyncio
import base64
import json
import time
import urllib.request

import pytest
from tests.e2e.test_scripted_render_harness import _start

PCM_100MS = base64.b64encode(b"\x10\x00" * 1600).decode()


def _post(port: int, path: str, body: dict) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(),
        headers={"content-type": "application/json"},
    )
    with opener.open(req, timeout=5) as resp:
        return json.loads(resp.read())


def _state(port: int) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"http://127.0.0.1:{port}/harness/state", timeout=5) as resp:
        return json.loads(resp.read())


async def _session(port: int, seconds: float) -> tuple[list[dict], int | None]:
    """Stream mic PCM for up to ``seconds``; return server JSON messages and the close code."""
    import websockets

    messages: list[dict] = []
    code: int | None = None
    async with websockets.connect(f"ws://127.0.0.1:{port}/api/voice/pipecat/ws", proxy=None) as ws:
        async def read() -> None:
            nonlocal code
            try:
                async for raw in ws:
                    if isinstance(raw, str):
                        messages.append(json.loads(raw))
            except websockets.ConnectionClosed as closed:
                code = closed.rcvd.code if closed.rcvd else None
            else:
                code = ws.close_code

        reader = asyncio.create_task(read())
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and not reader.done():
            try:
                await ws.send(json.dumps({"type": "audio", "pcm16_b64": PCM_100MS, "sample_rate": 16000, "num_channels": 1}))
            except websockets.ConnectionClosed:
                break
            await asyncio.sleep(0.1)
        if not reader.done():
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
    return messages, code


@pytest.fixture
def harness():
    proc, port = _start()
    try:
        yield port
    finally:
        proc.kill()
        proc.wait(timeout=10)


def test_unusable_stt_ends_the_session_with_a_retryable_error(harness: int) -> None:
    port = harness
    _post(port, "/harness/turn-script", {"mode": "stt_unusable"})
    messages, code = asyncio.run(_session(port, seconds=8.0))

    errors = [m for m in messages if m.get("type") == "error" and m.get("error_class")]
    # Shaped as the browser reads it: a top-level message and a class that is
    # not terminal, so the reconnect ladder runs instead of giving up.
    assert [e["error_class"] for e in errors] == ["stt_unavailable"]
    assert errors[0]["error"]
    # The server closed the socket rather than holding it open and deaf.
    assert code is not None
    state = _state(port)
    assert state["runner_outcome"] == "returned"
    assert state["llm_query_events"] == []
    assert state.get("external_egress", []) == []


def test_healthy_stt_keeps_the_session_open(harness: int) -> None:
    # Negative control: a normal scripted turn neither errors nor closes.
    port = harness
    _post(port, "/harness/turn-script", {"mode": "duplicate_final"})
    messages, code = asyncio.run(_session(port, seconds=5.0))

    assert not [m for m in messages if m.get("type") == "error"]
    assert code is None
    state = _state(port)
    assert [e["query"] for e in state["llm_query_events"]] == ["which account is our priority this quarter"]


FULL_REPLY = "Acme is the priority account this quarter. Northwind comes next."
SEEDED = {"Noted, Acme is the priority."}


def _assistant_rows(state: dict) -> list[str]:
    return [
        r["content"] for r in state["conversation_messages"]
        if r["conversation_id"] == state["seeded_conversation_id"] and r["role"] == "assistant"
        and r["content"] not in SEEDED
    ]


def test_unusable_tts_ends_the_session_with_a_retryable_error(harness: int) -> None:
    # The user's turn is heard and answered, then voice output fails for good.
    port = harness
    _post(port, "/harness/turn-script", {"mode": "tts_unusable", "playback_grounded": False})
    messages, code = asyncio.run(_session(port, seconds=8.0))

    errors = [m for m in messages if m.get("type") == "error" and m.get("error_class")]
    assert [e["error_class"] for e in errors] == ["tts_unavailable"]
    assert errors[0]["error"]
    assert code is not None
    state = _state(port)
    assert state["runner_outcome"] == "returned"
    assert [e["query"] for e in state["llm_query_events"]] == ["which account is our priority this quarter"]
    assert state.get("external_egress", []) == []


def test_unusable_tts_with_heard_history_never_stores_the_unspoken_reply(harness: int) -> None:
    # With heard history on, a reply no audio was produced for must not be
    # stored as if the user heard it, even though the server ended the session.
    port = harness
    _post(port, "/harness/turn-script", {"mode": "tts_unusable", "playback_grounded": True})
    messages, code = asyncio.run(_session(port, seconds=8.0))

    assert [m["error_class"] for m in messages if m.get("type") == "error" and m.get("error_class")] == ["tts_unavailable"]
    assert code is not None
    deadline = time.monotonic() + 10
    while True:
        state = _state(port)
        rows = _assistant_rows(state)
        if rows and FULL_REPLY not in rows or time.monotonic() > deadline:
            break
        time.sleep(0.25)
    assert len(state["disconnect_reconcile"]) == 1
    assert FULL_REPLY not in rows
    # Stored, if at all, only as a marked stub: nothing of the answer was heard.
    assert all(row.startswith("[interrupted:") for row in rows)
