"""Replay durable cache-erasure obligations; PostgreSQL hints only reduce latency."""
from __future__ import annotations
import asyncio

from app.config import get_settings
from app.core.logging import get_logger
from app.services.cache_erasure_service import sweep_cache_erasure_page, reconcile_cache_erasure_page
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)
CHANNEL = "memory_cache_erasure_committed"


async def _loop(settings):
    cursor = 0
    reconcile_after = scan_cursor = 0
    wake = asyncio.Event()
    listener = None
    dsn = (getattr(settings, "database_url", "") or "").strip()
    retry_at = 0.0
    retry_delay = 1.0
    clock = asyncio.get_running_loop().time

    def disconnected(connection):
        if connection is listener:
            wake.set()

    try:
        # Startup and reconnect replay recover notifications lost offline.
        while True:
            if listener is not None and listener.is_closed():
                listener = None
                retry_at = 0.0
            if dsn and listener is None and clock() >= retry_at:
                candidate = None
                try:
                    import asyncpg
                    candidate = await asyncpg.connect(dsn=dsn, timeout=2)
                    candidate.add_termination_listener(disconnected)
                    await asyncio.wait_for(candidate.add_listener(CHANNEL, lambda *_: wake.set()), timeout=2)
                    if candidate.is_closed():
                        raise ConnectionError("listener closed during subscription")
                    listener = candidate
                    retry_delay = 1.0
                    # Revisit all durable obligations after a missed-hint window.
                    cursor = reconcile_after = scan_cursor = 0
                except asyncio.CancelledError:
                    if candidate is not None:
                        candidate.terminate()
                    raise
                except Exception as exc:
                    logger.warning("tier0_erasure_hint_unavailable error=%s", type(exc).__name__)
                    if candidate is not None:
                        candidate.terminate()
                    retry_at = clock() + retry_delay
                    retry_delay = min(30.0, retry_delay * 2)
            # Consume only hints observed before this sweep. Hints arriving
            # during I/O remain set and trigger another immediate replay.
            wake.clear()
            try:
                receipt = await asyncio.to_thread(
                    lambda: sweep_cache_erasure_page(get_supabase_client(settings), settings, cursor))
                cursor = receipt["next_cursor"]
                if receipt["local_removed"] or receipt["redis_removed"]:
                    logger.info("tier0_erasure_sweep local=%s redis=%s",
                                receipt["local_removed"], receipt["redis_removed"])
            except Exception as exc:
                logger.warning("tier0_erasure_sweep_retry error=%s", type(exc).__name__)
            try:
                result = await asyncio.to_thread(
                    lambda: reconcile_cache_erasure_page(get_supabase_client(settings),
                                                         settings, reconcile_after, scan_cursor))
                reconcile_after, scan_cursor = result["next_cursor"], result["scan_cursor"]
            except Exception as exc:
                logger.warning("tier0_erasure_reconciliation_retry error=%s", type(exc).__name__)
            delay = 30 if cursor == 0 and reconcile_after == 0 and scan_cursor == 0 else 1
            if dsn and listener is None:
                delay = min(delay, max(0.01, retry_at - clock()))
            if listener is not None and listener.is_closed():
                continue
            if wake.is_set():
                continue
            try:
                await asyncio.wait_for(wake.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
    finally:
        if listener is not None:
            try:
                await listener.close(timeout=2)
            except Exception:
                listener.terminate()


def start_cache_erasure_scheduler():
    settings = get_settings()
    if getattr(settings, "cache_erasure_scheduler_enabled", False) is not True:
        return None
    return asyncio.create_task(_loop(settings))


async def stop_cache_erasure_scheduler(task):
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
