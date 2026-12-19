"""D10 equivalence: a failed progress read never blocks an aged or provider-blocked replan.

The archived D10 suite pinned "progress failure never blocks a replan". On
development the scheduler already treats unavailable progress (``None``) as
unknown: no shortfall, no verdict, and a closed window is never restarted. A
progress read that raises must mean the same thing, not skip the objective.
"""

from unittest.mock import patch

from app.services import capability_availability, objective_execution_scope
from app.services import objective_capability_composer as composer
from tests.workflows.test_dated_objective_completion import clock, example
from tests.workflows.test_dated_objective_scheduler import NEXT, REVISION, Client


def _tick(goal, day, *, stale=True, blocks=()):
    goal["plan"]["id"] = REVISION
    impact = goal["plan"].setdefault("estimated_impact", {})
    impact["planned_at"] = (
        "2025-01-01T00:00:00+00:00" if stale else clock(day).isoformat()
    )
    with (
        patch.object(
            composer,
            "_scan_active_objectives",
            return_value=[{"org_id": goal["org_id"], "id": goal["id"]}],
        ),
        patch.object(composer, "load_objective", return_value=goal),
        patch.object(
            composer,
            "objective_progress",
            side_effect=RuntimeError("metrics read failed"),
        ),
        patch.object(
            objective_execution_scope,
            "objective_environment_id",
            return_value="workspace-a",
        ),
        patch.object(capability_availability, "load_blocks", return_value=list(blocks)),
        patch.object(composer, "_verified_reuse_qualification", return_value=False),
        patch.object(
            composer, "replan_objective", return_value={"revisionId": NEXT}
        ) as save,
    ):
        result = composer.replan_due_objectives(
            Client(), org_id="org-a", now=clock(day)
        )
        return result, save.call_args.kwargs if save.called else None


def test_aged_plan_is_replanned_when_the_progress_read_fails():
    goal, _, _ = example()
    result, call = _tick(goal, "2026-04-10")
    assert result["replanned"] == 1
    assert call["reason"] == "scheduled" and call["verified_progress"] is None
    assert call["shortfall_signal"] is None and "dated_verdict" not in call


def test_progress_read_failure_after_the_window_still_never_restarts_it():
    goal, _, _ = example()
    result, call = _tick(goal, "2026-05-01")
    assert result["replanned"] == 0 and call is None


def test_fresh_plan_with_a_failed_progress_read_is_left_alone():
    goal, _, _ = example()
    result, call = _tick(goal, "2026-04-10", stale=False)
    assert result["replanned"] == 0 and call is None
