"""D10: the plan adapts to the measured result against the dated target.

A replan reads verified progress, records measured against expected against
target on the plan revision, and creates a new revision when the objective
falls behind or misses. It does not create another one on every sweep while
the state is unchanged. On pace, met, not started and unknown keep the plan.
Ranking still comes from the verified-outcome ledger, not from a new planner.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services import objective_capability_composer as oc

GOAL, CURRENT, NEW = (str(UUID(int=i)) for i in (21, 22, 23))
STEP = {"playKey": "deal-desk", "capabilityVendors": {"crm": "x"}, "approvals": []}
WINDOW = {"kind": "dated", "start": "2026-12-01", "end": "2026-12-31", "days": 31}


def _brief():
    return {"contract": {"statement": "Increase won revenue to 50000 this month", "metricKey": "won_revenue",
                         "target": {"value": 50000, "period": "month", "window": WINDOW}},
            "resources": [], "feasibility": None, "plan": {"steps": [dict(STEP)], "unlocks": []}}


def _goal(prior_trigger=None):
    impact = {"revision": 2}
    if prior_trigger:
        impact["measuredVsTarget"] = {"trigger": prior_trigger}
    return {"id": GOAL, "objective": "Increase won revenue", "success_metrics": {"contract": _brief()["contract"]},
            "plan": {"id": CURRENT, "proposed_steps": [dict(STEP)], "estimated_impact": impact}}


class _Store:
    def __init__(self):
        self.inserted = []

    def table(self, name):
        store = self

        class _Q:
            def insert(self, row):
                store.inserted.append((name, row))
                return self

            def execute(self):
                return SimpleNamespace(data=[{"id": NEW}])

        return _Q()


def _pace(status, current=10000, expected=21000):
    return {"status": status, "current": current, "expected": expected, "target": 50000,
            "windowStart": WINDOW["start"], "windowEnd": WINDOW["end"]}


def _wire(monkeypatch, *, prior=None, pace=None):
    monkeypatch.setattr(oc, "load_objective", lambda *_a: _goal(prior))
    monkeypatch.setattr(oc, "plan_objective", lambda *_a, **_k: _brief())
    monkeypatch.setattr(oc, "objective_progress", lambda *_a, **_k: {"pace": pace} if pace else None)


@pytest.mark.parametrize(("status", "reason"), [("behind", "behind_target"), ("missed", "target_missed")])
def test_falling_behind_creates_a_revision_that_records_the_measured_gap(monkeypatch, status, reason):
    store = _Store()
    _wire(monkeypatch, pace=_pace(status))
    result = oc.replan_objective(store, "org", GOAL)
    assert result["revision"] == 3 and result["revisionId"] == NEW and result["reason"] == reason
    assert [name for name, _ in store.inserted] == ["goal_plans"]
    impact = store.inserted[0][1]["estimated_impact"]
    assert impact["reason"] == reason
    recorded = impact["measuredVsTarget"]
    assert (recorded["trigger"], recorded["measured"], recorded["expected"], recorded["target"]) == (status, 10000, 21000, 50000)
    assert recorded["replan"] is True


def test_the_same_off_pace_state_does_not_add_a_revision_every_sweep(monkeypatch):
    store = _Store()
    _wire(monkeypatch, prior="behind", pace=_pace("behind"))
    result = oc.replan_objective(store, "org", GOAL)
    assert store.inserted == [] and result["revision"] == 2
    assert result["measuredVsTarget"]["trigger"] == "behind"


@pytest.mark.parametrize("status", ["on_pace", "met", "not_started", "unknown"])
def test_on_pace_or_unknown_keeps_the_plan(monkeypatch, status):
    store = _Store()
    _wire(monkeypatch, pace=_pace(status))
    result = oc.replan_objective(store, "org", GOAL)
    assert store.inserted == []
    assert result["measuredVsTarget"]["replan"] is False


def test_progress_failure_never_blocks_a_replan(monkeypatch):
    store = _Store()
    monkeypatch.setattr(oc, "load_objective", lambda *_a: _goal())
    monkeypatch.setattr(oc, "plan_objective", lambda *_a, **_k: _brief())

    def boom(*_a, **_k):
        raise RuntimeError("metrics down")

    monkeypatch.setattr(oc, "objective_progress", boom)
    result = oc.replan_objective(store, "org", GOAL)
    assert result["measuredVsTarget"] is None and store.inserted == []


def test_recurring_window_advances_to_the_current_occurrence():
    weekly = {"kind": "recurring", "start": "2026-12-01", "end": "2026-12-07", "days": 7, "recurs": "week"}
    now = datetime(2026, 12, 16, tzinfo=timezone.utc)
    current = oc.current_window(weekly, now=now)
    assert (current["start"], current["end"], current["occurrence"], current["firstStart"]) == (
        "2026-12-15", "2026-12-21", 3, "2026-12-01")
    assert oc.current_window(weekly, now=datetime(2026, 12, 3, tzinfo=timezone.utc)) == weekly
    assert oc.current_window(WINDOW, now=now) == WINDOW


def test_progress_measures_the_current_recurring_occurrence(monkeypatch):
    today = oc._now().date()
    start = today - timedelta(days=10)
    weekly = {"kind": "recurring", "start": start.isoformat(), "end": (start + timedelta(days=6)).isoformat(),
              "days": 7, "recurs": "week"}
    goal = {"id": GOAL, "objective": "Book meetings per week", "created_at": start.isoformat(),
            "success_metrics": {"contract": {"metricKey": "meetings_booked", "unit": "count",
                                             "target": {"value": 10, "period": "week", "window": weekly}}},
            "plan": None, "planHistory": []}
    seen = {}

    def fake_metrics(*_a, **kwargs):
        seen.update(kwargs)
        return {"metrics": [{"metricKey": "meetings_booked", "value": 2, "status": "ok"}]}

    monkeypatch.setattr(oc, "load_objective", lambda *_a: goal)
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", fake_metrics)
    monkeypatch.setattr("app.plays.outcomes.list_play_business_results", lambda *_a, **_k: [])
    progress = oc.objective_progress(object(), "org", GOAL)
    assert seen["window"]["start"] == (start + timedelta(days=7)).isoformat()
    assert progress["pace"]["windowStart"] == seen["window"]["start"]
    assert progress["measuredOver"] == "window"


class _SweepStore:
    def __init__(self, goals):
        self.goals = goals

    def table(self, _name):
        store = self

        class _Q:
            def select(self, *_a):
                return self

            def eq(self, *_a):
                return self

            def limit(self, *_a):
                return self

            def execute(self):
                return SimpleNamespace(data=store.goals)

        return _Q()


def _sweep(monkeypatch, *, prior, status):
    fresh = (oc._now() - timedelta(hours=1)).isoformat()
    plan = {"proposed_steps": [], "estimated_impact": {"planned_at": fresh,
                                                       **({"measuredVsTarget": {"trigger": prior}} if prior else {})}}
    monkeypatch.setattr(oc, "load_objective", lambda *_a: {"plan": plan})
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(oc, "objective_progress", lambda *_a, **_k: {"pace": {"status": status}})
    calls = []

    def fake_replan(_client, _org, goal_id, **kwargs):
        calls.append(kwargs["reason"])
        return {"changed": False, "reason": kwargs["reason"]}

    monkeypatch.setattr(oc, "replan_objective", fake_replan)
    result = oc.replan_due_objectives(_SweepStore([{"id": GOAL, "org_id": "org"}]))
    return calls, result


def test_sweep_replans_a_fresh_plan_that_fell_behind(monkeypatch):
    calls, result = _sweep(monkeypatch, prior=None, status="behind")
    assert calls == ["behind_target"] and result["replanned"] == 1


def test_sweep_leaves_an_already_recorded_or_on_pace_state(monkeypatch):
    assert _sweep(monkeypatch, prior="behind", status="behind")[0] == []
    assert _sweep(monkeypatch, prior=None, status="on_pace")[0] == []
