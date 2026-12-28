"""Time spent in the database is counted per request, once for calls that overlap, and written with the request."""
from __future__ import annotations

import asyncio
import logging
import time

import httpx

from app.core import db
from app.core.stage_clock import stage, start_clock


def test_overlapping_calls_are_counted_once_and_threads_are_included():
    def call():
        with stage("db"):
            time.sleep(0.1)

    async def request():
        clock = start_clock()
        await asyncio.gather(*(asyncio.to_thread(call) for _ in range(3)))
        return clock.told()
    told = asyncio.run(request())
    assert told["db_calls"] == 3 and 95 <= told["db_ms"] < 250


def test_requests_do_not_share_a_clock_and_no_clock_is_needed():
    async def one(times):
        clock = start_clock()
        for _ in range(times):
            with stage("db"):
                await asyncio.sleep(0)
        return clock.told()["db_calls"]

    async def both():
        return await asyncio.gather(one(1), one(4))
    with stage("db"):
        pass
    assert asyncio.run(both()) == [1, 4]


def test_the_shared_database_client_is_timed(monkeypatch):
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _self, _request: httpx.Response(200, json=[]))
    clock = start_clock()
    db.shared_http_options().httpx_client.get("http://db.test/rest/v1/x")
    assert clock.told()["db_calls"] == 1


def test_a_stream_is_logged_again_when_it_has_been_sent(monkeypatch):
    from types import SimpleNamespace

    from app import main

    lines = []
    monkeypatch.setattr(main, "logger", SimpleNamespace(info=lambda text, *args, **_kw: lines.append(text % args)))

    async def body():
        yield b"a"
        with stage("db"):
            await asyncio.sleep(0.02)
        yield b"b"

    async def read(whole):
        clock = start_clock()
        sent = main._log_when_sent(body(), SimpleNamespace(method="POST", url=SimpleNamespace(path="/x")), "r", time.perf_counter(), clock)
        async for _ in sent:
            if not whole:
                await sent.aclose()
                break
    asyncio.run(read(True))
    asyncio.run(read(False))
    assert lines[0].startswith("POST /x stream sent ") and " db=" in lines[0] and lines[0].endswith("ms/1")
    assert lines[1].startswith("POST /x stream cut_off ") and "db=" not in lines[1]
