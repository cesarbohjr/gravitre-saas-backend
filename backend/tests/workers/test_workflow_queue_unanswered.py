from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from app.workers import workflow_queue as queue


@pytest.mark.asyncio
async def test_a_redis_that_never_answers_is_an_error_not_an_endless_wait(monkeypatch) -> None:
    async def silent(_reader, writer) -> None:
        await asyncio.sleep(5)
        writer.close()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setattr(queue, "get_settings", lambda: SimpleNamespace(redis_url=f"redis://127.0.0.1:{port}/0"))
    monkeypatch.setattr(queue, "is_queue_available", lambda: True)
    monkeypatch.setattr(queue, "queue_fails_closed", lambda _settings: True)
    assert all(0 < seconds <= 5 for seconds in queue._ANSWERS_WITHIN.values())
    monkeypatch.setattr(queue, "_ANSWERS_WITHIN", {"socket_connect_timeout": 0.2, "socket_timeout": 0.2})
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="fail-closed"):
        await queue.enqueue_workflow_run("{}")
    assert await queue.dequeue_workflow_run(1) is None
    assert time.monotonic() - started < 3
    server.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("answers,asked_at_least,lost", [([TimeoutError("slow"), True, True], 3, False), ([True, False], 2, True)])
async def test_one_slow_answer_does_not_end_the_claim(monkeypatch, answers, asked_at_least, lost) -> None:
    from app.workers import workflow_worker as worker

    left, asked = list(answers), []

    async def renew(_raw) -> bool:
        asked.append(time.monotonic())
        answer = left.pop(0) if left else True
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(worker, "renew_workflow_run_claim", renew)
    monkeypatch.setattr(worker, "workflow_queue_lease_seconds", lambda: 0.15)
    renewing = asyncio.create_task(worker._renew_claim_until_done("raw"))
    await asyncio.sleep(0.4)
    assert renewing.done() is lost and len(asked) >= asked_at_least
    if not lost:
        assert asked[1] - asked[0] < 0.05 + 0.04  # Sooner than usual after a failure.
    renewing.cancel()


@pytest.mark.asyncio
async def test_a_run_the_queue_may_hold_is_not_also_run_here(monkeypatch) -> None:
    from app.workers import workflow_dispatch as dispatch

    async def unknown(_job) -> None:
        raise queue.QueueAnswerUnknown("not confirmed")

    monkeypatch.setattr(dispatch, "_queue_enabled", lambda _s: True)
    monkeypatch.setattr(dispatch, "queue_fails_closed", lambda _s: False)
    monkeypatch.setattr(dispatch, "load_org_settings_and_region", lambda *_a: ({}, "us"))
    monkeypatch.setattr(dispatch, "enqueue_workflow_run", unknown)
    with pytest.raises(queue.QueueAnswerUnknown):
        await dispatch.try_enqueue_workflow_run(SimpleNamespace(), None, org_id="o", workflow_id="w", run_id="r")
