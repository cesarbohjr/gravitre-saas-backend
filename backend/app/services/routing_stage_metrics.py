"""ECO-002 opt-in timing of the existing intelligence router only.

Fixed stage/outcome labels, no customer data, identities, correlation keys,
model calls, SQL I/O, or scheduling changes. No latency improvement is inferred.
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from functools import wraps
from time import perf_counter
from typing import Any, Awaitable, Callable, Iterator, TypeVar

from app.services.context_stage_metrics import Histogram, observe_duration

T = TypeVar("T")
# Do not use the request-scoped logging adapter: only these coarse timing
# values are intended to appear in the opt-in, identity-free report.
logger = logging.getLogger(__name__)

# Static immediate predecessor candidates from IntelligenceRouter.route.
# Optional branches may be absent, so these are dependency/order evidence,
# not a claim that every node ran or may be parallelized.
ROUTE_STAGE_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "dialogue_settings": (),
    "sentiment": ("dialogue_settings",),
    "understanding": ("sentiment",),
    "classification": ("understanding",),
    "query_cluster": ("classification",),
    "clarification": ("query_cluster",),
    "context_assembly": ("clarification",),
    "risk_evaluation": ("context_assembly",),
    "dialogue_policy": ("context_assembly", "risk_evaluation"),
    "overview_policy": ("dialogue_policy",),
    "model_selection": ("overview_policy",),
    "enrichments": ("model_selection",),
    "strategy_binding": ("enrichments",),
    "execution_route": ("strategy_binding",),
    "knowledge_route": ("strategy_binding",),
    "consensus_debate": ("execution_route", "knowledge_route"),
    "consensus_refine": ("execution_route", "knowledge_route"),
    "proactive_guidance": ("execution_route", "knowledge_route", "consensus_debate", "consensus_refine"),
    "presentation": ("proactive_guidance",),
    "decision_visibility": ("presentation",),
    "route_total": (),
}
STAGES = frozenset(ROUTE_STAGE_DEPENDENCIES)
OUTCOMES = frozenset({"ok", "error", "cancelled"})
OPTIONAL_STAGES = frozenset({
    "context_assembly", "risk_evaluation", "dialogue_policy", "overview_policy", "model_selection",
    "enrichments", "strategy_binding", "execution_route", "knowledge_route",
    "consensus_debate", "consensus_refine", "proactive_guidance", "presentation", "decision_visibility",
})
ROUTE_STAGE_SECONDS = Histogram(
    "gravitre_intelligence_route_stage_duration_seconds",
    "Duration of an intelligence routing stage in seconds",
    ("stage", "outcome"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30),
) if Histogram is not None else None


def enabled() -> bool:
    return os.environ.get("ECO002_ROUTING_LATENCY_TRACE", "").strip().lower() in {"1", "true", "yes"}


def _record(stage: str, outcome: str, elapsed: float) -> None:
    # Separate failures: an unavailable metrics sink should not suppress the
    # bounded diagnostic, nor should either sink ever affect execution.
    try:
        if ROUTE_STAGE_SECONDS is not None:
            ROUTE_STAGE_SECONDS.labels(stage=stage, outcome=outcome).observe(elapsed)
    except Exception:  # noqa: BLE001
        pass
    logger.info("eco002_route_stage stage=%s outcome=%s duration_ms=%.3f", stage, outcome, elapsed * 1000)


@contextmanager
def route_stage(stage: str) -> Iterator[None]:
    if not enabled():
        yield
        return
    if stage not in STAGES:
        raise ValueError("Unrecognized static ECO-002 route stage")
    with observe_duration(stage, _record, clock=perf_counter, cancelled_outcome="cancelled"):
        yield


async def measure_route_stage(stage: str, awaitable: Awaitable[T]) -> T:
    if not enabled():
        return await awaitable
    if stage not in STAGES:
        close = getattr(awaitable, "close", None)
        if callable(close):
            close()
        raise ValueError("Unrecognized static ECO-002 route stage")
    with route_stage(stage):
        return await awaitable


def timed_route(fn: Callable[..., Awaitable[T]]) -> Callable[..., Awaitable[T]]:
    @wraps(fn)
    async def wrapped(*args: Any, **kwargs: Any) -> T:
        return await measure_route_stage("route_total", fn(*args, **kwargs))
    return wrapped
