"""Privacy-safe opt-in ECO-003 timing for isolated context/retrieval stages.

No caching, concurrency, request payloads or tenant-derived metric labels.
"""
from __future__ import annotations

import os
from functools import wraps
from time import perf_counter
from typing import Any, Awaitable, Callable, TypeVar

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
    start = perf_counter()
    outcome = "error"
    try:
        result = await awaitable
        outcome = "ok"
        return result
    except BaseException:
        # CancelledError remains distinct and is always propagated.
        raise
    finally:
        # Observability is advisory: a failed metrics collector or logger must
        # never turn an authorized result into an error, nor mask cancellation
        # or a tenant-scope exception from the retrieval path.
        try:
            elapsed = max(0.0, perf_counter() - start)
            if CONTEXT_STAGE_SECONDS is not None:
                CONTEXT_STAGE_SECONDS.labels(stage=stage, outcome=outcome).observe(elapsed)
            logger.info("eco003_context_stage stage=%s outcome=%s duration_ms=%.3f", stage, outcome, elapsed * 1000)
        except Exception:  # noqa: BLE001
            pass


def timed_context_assembly(fn: Callable[..., Awaitable[T]]) -> Callable[..., Awaitable[T]]:
    """Measure complete assembly using the canonical, opt-in ECO-003 observer.

    This is per-*assembly* wall time, not a correlated end-to-end user request.
    The wrapper never alters retrieval ordering, tenant context or errors.
    """
    @wraps(fn)
    async def wrapped(*args: Any, **kwargs: Any) -> T:
        return await measure("context_assembly_total", fn(*args, **kwargs))

    return wrapped
