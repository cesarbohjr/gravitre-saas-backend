"""The shared fixture removes only postgrest's retry sleeps.

A failing idempotent read still makes the same attempts and raises the same
network error; only the delay between attempts is zero. No socket is opened:
the HTTP transport fails every request itself.
"""
from __future__ import annotations

import asyncio

import httpx
import postgrest._async.request_builder as async_rb
import postgrest._sync.request_builder as sync_rb
import pytest
from postgrest import AsyncPostgrestClient, SyncPostgrestClient
from postgrest.base_request_builder import MAX_RETRIES

URL = "http://unresolvable.invalid/rest/v1"


def _refusing(calls: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers.get("X-Retry-Count", "0"))
        raise httpx.ConnectError("refused by test transport", request=request)

    return handler


def _sync_failing_read(calls: list[str]) -> BaseException:
    http = httpx.Client(base_url=URL, transport=httpx.MockTransport(_refusing(calls)))
    client = SyncPostgrestClient(URL, http_client=http)
    with pytest.raises(httpx.NetworkError) as raised:
        client.from_("things").select("*").execute()
    return raised.value


async def _async_failing_read(calls: list[str]) -> BaseException:
    http = httpx.AsyncClient(base_url=URL, transport=httpx.MockTransport(_refusing(calls)))
    client = AsyncPostgrestClient(URL, http_client=http)
    with pytest.raises(httpx.NetworkError) as raised:
        await client.from_("things").select("*").execute()
    return raised.value


def test_the_fixture_zeroes_both_retry_delays():
    assert [sync_rb.get_retry_delay(n) for n in range(4)] == [0, 0, 0, 0]
    assert [async_rb.get_retry_delay(n) for n in range(4)] == [0, 0, 0, 0]


def test_a_failing_read_still_retries_and_raises_the_same_error(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(sync_rb.time, "sleep", slept.append)
    calls: list[str] = []
    error = _sync_failing_read(calls)
    assert isinstance(error, httpx.ConnectError)
    assert calls == [str(n) for n in range(MAX_RETRIES + 1)]
    assert slept == [0] * MAX_RETRIES


def test_an_async_failing_read_still_retries_and_raises_the_same_error(monkeypatch):
    slept: list[float] = []

    async def _sleep(delay: float) -> None:
        slept.append(delay)

    monkeypatch.setattr(async_rb.asyncio, "sleep", _sleep)
    calls: list[str] = []
    error = asyncio.run(_async_failing_read(calls))
    assert isinstance(error, httpx.ConnectError)
    assert calls == [str(n) for n in range(MAX_RETRIES + 1)]
    assert slept == [0] * MAX_RETRIES


def test_knockout_without_the_fixture_makes_the_same_attempts_only_slower(monkeypatch):
    """Library delays restored: same attempts and error, sleeps of 1, 2 and 4 s (recorded, not slept)."""

    def library_delay(attempt_count: int) -> int:  # postgrest 2.x: min(2**n, 30)
        return min(2**attempt_count, 30)

    monkeypatch.setattr(sync_rb, "get_retry_delay", library_delay)
    slept: list[float] = []
    monkeypatch.setattr(sync_rb.time, "sleep", slept.append)
    calls: list[str] = []
    error = _sync_failing_read(calls)
    assert isinstance(error, httpx.ConnectError)
    assert calls == [str(n) for n in range(MAX_RETRIES + 1)]
    assert slept == [1, 2, 4]
