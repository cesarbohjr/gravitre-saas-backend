"""Bounded scheduler hint regression: hint wakes; lost hint falls back."""
import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
from app.schedulers import cache_erasure_scheduler as scheduler


@pytest.mark.asyncio
async def test_notification_wakes_scheduler_without_waiting_for_replay(monkeypatch):
    callback = None
    calls = []
    class Listener:
        async def add_listener(self, channel, cb):
            nonlocal callback
            assert channel == scheduler.CHANNEL
            callback = cb
        def add_termination_listener(self, cb): pass
        def is_closed(self): return False
        async def close(self, **kwargs): pass
    class AsyncPG:
        async def connect(self, **kwargs): return Listener()
    import sys
    monkeypatch.setitem(sys.modules, "asyncpg", AsyncPG())
    monkeypatch.setattr(scheduler, "get_supabase_client", lambda settings: object())
    def sweep(*args):
        calls.append("sweep")
        return {"next_cursor": 0, "local_removed": 0, "redis_removed": 0}
    def reconcile(*args):
        calls.append("reconcile")
        return {"next_cursor": 0, "scan_cursor": 0}
    monkeypatch.setattr(scheduler, "sweep_cache_erasure_page", sweep)
    monkeypatch.setattr(scheduler, "reconcile_cache_erasure_page", reconcile)
    task = asyncio.create_task(scheduler._loop(SimpleNamespace(database_url="postgresql://test")))
    try:
        for _ in range(200):
            if len(calls) >= 2 and callback is not None: break
            await asyncio.sleep(.005)
        assert calls[:2] == ["sweep", "reconcile"]
        callback(None, None, None, "")
        for _ in range(200):
            if len(calls) >= 4: break
            await asyncio.sleep(.005)
        assert calls[:4] == ["sweep", "reconcile", "sweep", "reconcile"]
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task


@pytest.mark.asyncio
async def test_unavailable_listener_still_replays(monkeypatch):
    import sys
    class AsyncPG:
        async def connect(self, **kwargs): raise ConnectionError("offline")
    monkeypatch.setitem(sys.modules, "asyncpg", AsyncPG())
    seen = asyncio.Event()
    monkeypatch.setattr(scheduler, "get_supabase_client", lambda settings: object())
    def sweep(*args):
        seen.set()
        return {"next_cursor": 0, "local_removed": 0, "redis_removed": 0}
    monkeypatch.setattr(scheduler, "sweep_cache_erasure_page", sweep)
    monkeypatch.setattr(scheduler, "reconcile_cache_erasure_page",
                        lambda *args: {"next_cursor": 0, "scan_cursor": 0})
    task = asyncio.create_task(scheduler._loop(SimpleNamespace(database_url="postgresql://test")))
    try:
        await asyncio.wait_for(seen.wait(), 2)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task


def test_erasure_scheduler_is_rollout_gated(monkeypatch):
    monkeypatch.setattr(scheduler, "get_settings", lambda: SimpleNamespace(cache_erasure_scheduler_enabled=False))
    assert scheduler.start_cache_erasure_scheduler() is None
