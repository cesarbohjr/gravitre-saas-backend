"""Edge cases of the Objective ``revisionId`` contract (store-free).

The registered end-to-end path is in ``tests/db/test_objective_revision_handoff_pg.py``.
"""
from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services import objective_capability_composer as composer

GOAL, CURRENT, NEW = (str(UUID(int=i)) for i in (11, 12, 13))
STEP = {"playKey": "sla-rescue", "capabilityVendors": {"status": "freshservice"}, "approvals": []}


def _brief():
    return {"contract": {"statement": "Rescue SLA tickets", "metricKey": "sla_breaches", "target": {"value": 0, "period": "month"}},
            "resources": [], "feasibility": None, "plan": {"steps": [dict(STEP)], "unlocks": []}}


class _Store:
    def __init__(self, returned_rows):
        self.returned_rows, self.inserted = returned_rows, []

    def table(self, name):
        store = self

        class _Q:
            def insert(self, row):
                store.inserted.append((name, row))
                return self

            def execute(self):
                if name == "goals":
                    return SimpleNamespace(data=[{"id": GOAL}])
                return SimpleNamespace(data=store.returned_rows)

        return _Q()


def test_save_objective_returns_the_stored_plan_id():
    store = _Store([{"id": NEW.upper()}])
    result = composer.save_objective(store, "org", _brief(), status="active")
    assert result["revisionId"] == NEW  # canonical lowercase UUID, as inputs/confirm compares
    assert [name for name, _ in store.inserted] == ["goals", "goal_plans"]


@pytest.mark.parametrize("rows", [[], [{}], [{"id": "not-a-uuid"}]])
def test_unknown_stored_revision_is_reported_as_none_not_guessed(rows):
    assert composer.save_objective(_Store(rows), "org", _brief())["revisionId"] is None


def _goal():
    return {"id": GOAL, "objective": "Rescue SLA tickets", "success_metrics": {"contract": _brief()["contract"]},
            "plan": {"id": CURRENT, "proposed_steps": [dict(STEP)], "estimated_impact": {"revision": 3}}}


def test_replan_without_changes_returns_the_current_revision_and_stores_nothing(monkeypatch):
    store = _Store([{"id": NEW}])
    monkeypatch.setattr(composer, "load_objective", lambda *_a: _goal())
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **_k: _brief())
    result = composer.replan_objective(store, "org", GOAL)
    assert (result["changed"], result["revision"], result["revisionId"]) == (False, 3, CURRENT)
    assert store.inserted == []


def test_forced_replan_returns_the_new_revision(monkeypatch):
    store = _Store([{"id": NEW}])
    monkeypatch.setattr(composer, "load_objective", lambda *_a: _goal())
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **_k: _brief())
    result = composer.replan_objective(store, "org", GOAL, force=True, reason="requested")
    assert (result["revision"], result["revisionId"]) == (4, NEW)
    assert [name for name, _ in store.inserted] == ["goal_plans"]


def test_progress_carries_the_current_revision(monkeypatch):
    monkeypatch.setattr(composer, "load_objective", lambda *_a: {**_goal(), "planHistory": []})
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", lambda *_a, **_k: {"metrics": []})
    monkeypatch.setattr("app.plays.outcomes.list_play_business_results", lambda *_a, **_k: [])
    assert composer.objective_progress(object(), "org", GOAL)["revisionId"] == CURRENT


def test_assistant_progress_read_does_not_carry_the_revision(monkeypatch):
    """The chat/Voice read keeps its own fixed field list; the revision is for the signed-in client."""
    from app.services import objective_progress_read as read

    class _Progress(dict):
        """Every progress field the tool reads; its field list may grow without this test changing."""

        def __missing__(self, _key):
            return None

    monkeypatch.setattr(read, "_require_member", lambda *_a: None)
    monkeypatch.setattr(read, "read_objective_progress", lambda *_a: _Progress(objectiveId=GOAL, revisionId=CURRENT))
    result = read.assistant_objective_progress(object(), org_id="org", environment_name="production", actor_id=None,
                                               conversation_id="c", turn_id="t", objective_id=GOAL)
    assert result["objectiveId"] == GOAL and "revisionId" not in result


@pytest.mark.parametrize("current_currency,target_currency,baseline_currency,remaining,change", [
    ("CAD", "CAD", "CAD", 100.0, 50.0),
    ("USD", "CAD", "CAD", None, None),
    ("CAD", None, "CAD", None, 50.0),
    ("CAD", "CAD", None, 100.0, None),
    (None, "CAD", "CAD", None, None),
])
def test_revenue_progress_only_compares_matching_currencies(
    monkeypatch, current_currency, target_currency, baseline_currency, remaining, change,
):
    goal = _goal()
    contract = goal["success_metrics"]["contract"]
    contract.update(metricKey="won_revenue", unit="currency", direction="increase",
                    target={"value": 200, "period": "month", "currency": target_currency},
                    baseline={"value": 50, "basis": "ledger_value", "currency": baseline_currency})
    monkeypatch.setattr(composer, "load_objective", lambda *_a: goal)
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                        lambda *_a, **_k: {"metrics": [{"metricKey": "won_revenue", "unit": "currency",
                                                        "currency": current_currency, "value": 100}]})
    monkeypatch.setattr("app.plays.outcomes.list_play_business_results", lambda *_a, **_k: [])
    result = composer.objective_progress(object(), "org", GOAL)
    assert (result["remaining"], result["changeFromBaseline"]) == (remaining, change)
    assert (result["currentCurrency"], result["targetCurrency"]) == (current_currency, target_currency)
