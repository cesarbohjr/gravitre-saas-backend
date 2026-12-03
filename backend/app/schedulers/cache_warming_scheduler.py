"""Background cache warming for frequent org queries (embedding + retrieval caches).

Intentionally NOT migrated to Temporal: best-effort performance optimization;
a missed warm tick has no correctness impact.
"""
from __future__ import annotations

import asyncio

from app.core.logging import get_logger

logger = get_logger(__name__)

def start_cache_warming_scheduler() -> asyncio.Task | None:
    """Do not warm providers or caches from unscoped historical query text."""
    # The current producer records organization only. There is no evidence
    # that a representative query may be replayed in the default environment
    # or sent for embeddings now. Keep the lifecycle hook and on-demand RAG.
    logger.info("cache_warming_scheduler_paused reason=unverified_query_cluster_provenance")
    return None


async def stop_cache_warming_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("cache warming scheduler stop error: %s", exc)
