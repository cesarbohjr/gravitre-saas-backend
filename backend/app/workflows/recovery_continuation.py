"""Marks a workflow job that continues a run after stale-run recovery settled its interrupted write.

Stale-run recovery continues the run through the ordinary queue job, keyed
``stale_recovery:<run_id>``. While that job executes, ``RECOVERY_CONTINUATION``
is set, and the graph engine then refuses to run unless it can read the run's
completed steps: a continuation that cannot see them is held for review instead
of re-running the graph from its first node (#638 7682761944). New runs,
redelivered ordinary jobs and retries are unaffected.
"""
from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

RECOVERY_JOB_PREFIX = "stale_recovery:"
RECOVERY_CONTINUATION: ContextVar[bool] = ContextVar("workflow_recovery_continuation", default=False)
HOLD_MESSAGE = (
    "Recovery continuation held: the run's completed steps could not be read, so it was not "
    "continued. Its interrupted write was already confirmed and settled. Nothing was re-run."
)


def recovery_job_key(run_id: str) -> str:
    return f"{RECOVERY_JOB_PREFIX}{run_id}"


def is_recovery_job_key(key: Any) -> bool:
    return isinstance(key, str) and key.startswith(RECOVERY_JOB_PREFIX)


def hold_continuation(client: Any, org_id: str, run_id: str) -> tuple[str, list[dict], list[str], bool]:
    """Move the running run to ``flagged_for_review`` (compare-and-set) and report it; never raises."""
    from app.workflows.repository import try_transition_run

    try:
        try_transition_run(client, run_id, org_id, "running", "flagged_for_review", error_message=HOLD_MESSAGE)
    except Exception as exc:  # noqa: BLE001  (the run stays running; the next sweep flags it)
        logger.warning("workflow_recovery_continuation_hold_failed run_id=%s error=%s", run_id, exc)
    return "flagged_for_review", [], [HOLD_MESSAGE], False
