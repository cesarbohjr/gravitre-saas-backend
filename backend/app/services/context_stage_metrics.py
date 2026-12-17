"""Privacy-safe opt-in ECO-003 timing for isolated context/retrieval stages.

No caching, concurrency, request payloads or tenant-derived metric labels.
"""
from __future__ import annotations

import asyncio
import math
import os
from contextlib import contextmanager
from functools import wraps
from time import perf_counter
from typing import Any, Awaitable, Callable, Iterator, TypeVar

try:
    from prometheus_client import Histogram
except ImportError:  # optional collector, as in the existing APM setup
    Histogram = None

from app.core.logging import get_logger

logger = get_logger(__name__)
T = TypeVar("T")

STAGES = frozenset({
    "unified_retrieval",
    "org_context",
    "agent_memory",
    "rag_retrieval",
    "company_intelligence",
    "external_research",
    "context_assembly_total",
})

CONTEXT_STAGE_SECONDS = Histogram(
    "gravitre_context_stage_duration_seconds",
    "Duration of a context retrieval stage in seconds",
    ("stage", "outcome"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30),
) if Histogram is not None else None


def enabled() -> bool:
    return os.environ.get("ECO003_CONTEXT_LATENCY_TRACE", "").strip().lower() in {"1", "true", "yes"}


@contextmanager
def observe_duration(
    stage: str,
    record: Callable[[str, str, float], None],
    *,
    clock: Callable[[], float],
    cancelled_outcome: str = "error",
) -> Iterator[None]:
    """Shared fail-open timer for existing stage metrics; never owns the work."""
    try:
        start = clock()
    except Exception:  # noqa: BLE001
        start = None
    outcome = "error"
    try:
        yield
        outcome = "ok"
    except asyncio.CancelledError:
        outcome = cancelled_outcome
        raise
    finally:
        try:
            if start is not None:
                elapsed = clock() - start
                if math.isfinite(elapsed):
                    record(stage, outcome, max(0.0, elapsed))
        except Exception:  # noqa: BLE001
            # Observability must not mask the caller's result, permission
            # error, or cancellation, including when its clock/sink fails.
            pass


def _record_context(stage: str, outcome: str, elapsed: float) -> None:
    if CONTEXT_STAGE_SECONDS is not None:
        CONTEXT_STAGE_SECONDS.labels(stage=stage, outcome=outcome).observe(elapsed)
    logger.info("eco003_context_stage stage=%s outcome=%s duration_ms=%.3f", stage, outcome, elapsed * 1000)


async def measure(stage: str, awaitable: Awaitable[T]) -> T:
    """Observe one await without changing ordering, exceptions or cancellation."""
    if not enabled():
        return await awaitable
    if stage not in STAGES:
        # Ensure supplied coroutine does not leak even for rejected instrumentation.
        close = getattr(awaitable, "close", None)
        if callable(close):
            close()
        raise ValueError("Unrecognized static ECO-003 context stage")
    with observe_duration(stage, _record_context, clock=perf_counter):
        return await awaitable


def timed_context_assembly(fn: Callable[..., Awaitable[T]]) -> Callable[..., Awaitable[T]]:
    """Measure complete assembly using the canonical, opt-in ECO-003 observer.

    This is per-*assembly* wall time, not a correlated end-to-end user request.
    The wrapper never alters retrieval ordering, tenant context or errors.
    """
    @wraps(fn)
    async def wrapped(*args: Any, **kwargs: Any) -> T:
        return await measure("context_assembly_total", fn(*args, **kwargs))

    return wrapped
