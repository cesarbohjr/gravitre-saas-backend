"""Which in-process learning schedulers the API lifespan starts.

Temporal mode (TEMPORAL_HOST set) replaces the company-intelligence loop with
CompanyIntelligenceWorkflow (started via /api/internal/ops/company-intelligence-run).

The memory-promotion tick is different: it is the only periodic driver of
memory promotion evaluation AND ``outcome_attribution_service.measure_outcomes_due``
(Play measurement / objective replanning). Nothing starts MemoryPromotionWorkflow
in Temporal mode (``app.temporal.starters.start_memory_promotion_workflow`` has
no caller and there is no Temporal schedule), so skipping the in-process tick
there meant outcomes were never measured. It therefore starts in both modes —
exactly once, so there is no double-run in either mode.
"""
from __future__ import annotations

import os
from typing import Any

from app.core.pages_only import pages_only


def jobs_run_here() -> bool:
    """Whether this API process also runs the background jobs and the queue's worker.

    On unless GRAVITRE_BACKGROUND_JOBS says off. A second API process beside the first answers people only, so no job
    runs twice; one process must keep it on. One that only answers pages (pages_only.py) never runs them.
    """
    if pages_only():
        return False
    said = os.environ.get("GRAVITRE_BACKGROUND_JOBS", "").strip().lower() or "on"
    if said in {"off", "0", "false", "no"}:
        return False
    if said in {"on", "1", "true", "yes"}:
        return True
    raise ValueError(f"GRAVITRE_BACKGROUND_JOBS must be on or off, not {said!r}")  # A misspelt "off" would run every job twice.


def refuse_unsafe_second_process(settings: Any) -> None:
    """A process without the jobs is one of several: stop it at the start if they couldn't share what they must."""
    missing = [name for name, there in (
        ("REDIS_URL", str(getattr(settings, "redis_url", "") or "").strip()),  # The queue, limits, sign-ins, access news.
        ("USAGE_ATOMIC_ENABLED", getattr(settings, "usage_atomic_enabled", False) is True),  # Two counting at once would miss some.
    ) if not there]
    if missing:
        raise RuntimeError(f"A process without the background jobs needs {' and '.join(missing)}")


def learning_scheduler_plan(*, use_temporal: bool) -> dict[str, bool]:
    return {
        "company_intelligence": not use_temporal,
        "memory_promotion": True,
    }
