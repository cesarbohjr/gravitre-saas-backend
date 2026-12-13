"""The scripted-render startup mode is explicit opt-in and gates the native arm.

The harness rewrites provider env vars and installs a process-wide egress hook
on import, so it is exercised in a subprocess, never imported into pytest.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start(*flags: str) -> tuple[subprocess.Popen, int]:
    port = _free_port()
    env = {**os.environ, "PYTHONPATH": "."}
    for key in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        env.pop(key, None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "tests.e2e.pipecat_voice_harness_server", "--port", str(port), *flags],
        cwd=BACKEND, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"harness exited with {proc.returncode}")
        try:
            _health(port)
            return proc, port
        except OSError:
            time.sleep(0.25)
    proc.kill()
    raise RuntimeError("harness did not start")


def _health(port: int) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
        return json.loads(resp.read())


async def _close_code(port: int, query: str) -> int | None:
    import websockets

    async with websockets.connect(f"ws://127.0.0.1:{port}/api/voice/pipecat/ws?{query}", proxy=None) as ws:
        try:
            await ws.recv()
        except websockets.ConnectionClosed as closed:
            return closed.rcvd.code if closed.rcvd else None
    return None


@pytest.mark.parametrize("smoke", [False, True])
def test_health_and_native_gate(smoke: bool) -> None:
    import asyncio

    pytest.importorskip("websockets")
    proc, port = _start(*(["--scripted-render-smoke"] if smoke else []))
    try:
        expected = {"ok": "true", "mode": "synthetic", "stt": "scripted_flux"}
        if smoke:
            expected["scripted_render_smoke"] = "true"
        assert _health(port) == expected
        # An unknown arm is always refused; the native arm only in smoke mode.
        assert asyncio.run(_close_code(port, "playback=bogus")) == 1008
        if not smoke:
            assert asyncio.run(_close_code(port, "playback=native")) == 1008
            assert asyncio.run(_close_code(port, "reply_reference=" + "a" * 32)) == 1008
        else:
            assert asyncio.run(_close_code(port, "reply_reference=not-hex")) == 1008
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def _post_status(port: int, path: str) -> int:
    import urllib.error

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b"", method="POST")
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status
    except urllib.error.HTTPError as err:
        return err.code


@pytest.mark.parametrize("smoke", [False, True])
def test_reply_reference_seal_needs_an_open_smoke_capture(smoke: bool) -> None:
    proc, port = _start(*(["--scripted-render-smoke"] if smoke else []))
    try:
        # No capture is open, and outside smoke mode none can ever be: the
        # seal endpoint never returns reference audio it did not record.
        assert _post_status(port, "/harness/reply-reference/" + "a" * 32 + "/seal?cancelled_reply_id=1") == 404
    finally:
        proc.terminate()
        proc.wait(timeout=10)

