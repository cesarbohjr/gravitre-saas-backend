"""An idle worker goes on listening, so the next run doesn't wait out a sleep. It rests only when it couldn't listen."""
import asyncio
from types import SimpleNamespace

import pytest

from app.workers import workflow_worker as worker


@pytest.mark.asyncio
@pytest.mark.parametrize("listened_s,slept", [(5.0, []), (0.0, [5])])
async def test_it_rests_only_when_it_could_not_listen(monkeypatch, listened_s, slept):
    clock, asked, naps = [100.0], [], []

    async def dequeue(*, timeout_seconds):
        asked.append(timeout_seconds)
        if len(asked) == 2:
            raise asyncio.CancelledError
        clock[0] += listened_s

    async def sleep(seconds):
        naps.append(seconds)

    monkeypatch.setattr(worker, "dequeue_workflow_run", dequeue)
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(worker, "asyncio", SimpleNamespace(sleep=sleep, CancelledError=asyncio.CancelledError, to_thread=asyncio.to_thread, create_task=asyncio.create_task))
    with pytest.raises(asyncio.CancelledError):
        await worker._worker_loop(5, SimpleNamespace(workflow_orphan_recovery_enabled=False))
    assert asked == [5, 5] and naps == slept
