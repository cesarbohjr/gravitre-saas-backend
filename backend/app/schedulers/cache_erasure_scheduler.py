"""Repeat durable cache-erasure obligations independently in each API replica."""
from __future__ import annotations
import asyncio

from app.config import get_settings
from app.core.logging import get_logger
from app.services.cache_erasure_service import sweep_cache_erasure_page, reconcile_cache_erasure_page
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)


async def _loop(settings):
    cursor = 0
    reconcile_after = scan_cursor = 0
    await asyncio.sleep(30)
    while True:
        try:
            def tick():
                return sweep_cache_erasure_page(get_supabase_client(settings), settings, cursor)
            receipt = await asyncio.to_thread(tick)
            cursor = receipt["next_cursor"]
            if receipt["local_removed"] or receipt["redis_removed"]:
                logger.info("tier0_erasure_sweep local=%s redis=%s",
                            receipt["local_removed"], receipt["redis_removed"])
        except Exception as exc:
            # Keep the cursor on the failed page; no durable obligation is removed.
            logger.warning("tier0_erasure_sweep_retry error=%s", type(exc).__name__)
        try:
            result = await asyncio.to_thread(
                lambda: reconcile_cache_erasure_page(get_supabase_client(settings),
                                                     settings, reconcile_after, scan_cursor))
            reconcile_after, scan_cursor = result["next_cursor"], result["scan_cursor"]
        except Exception as exc:
            logger.warning("tier0_erasure_reconciliation_retry error=%s", type(exc).__name__)
        await asyncio.sleep(30 if cursor == 0 and reconcile_after == 0 and scan_cursor == 0 else 1)


def start_cache_erasure_scheduler():
    return asyncio.create_task(_loop(get_settings()))


async def stop_cache_erasure_scheduler(task):
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
