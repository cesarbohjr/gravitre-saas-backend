"""D05: an objective carries a dated target, a measurement method and a pace check.

"Next month" becomes calendar dates when the objective is agreed. A replan keeps
those dates instead of re-reading "next month" later. Progress is measured
inside the window and compared with the target. Unknown stays unknown.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services import business_metrics_service as bms
from app.services import objective_capability_composer as oc

NOW = datetime(2026, 12, 13, 15, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("text", "kind", "start", "end", "source"),
    [
        ("Increase sales next month", "dated", "2027-01-01", "2027-01-31", "stated"),
        ("Grow revenue next quarter", "dated", "2027-01-01", "2027-03-31", "stated"),
        ("Close 10 deals this quarter", "dated", "2026-12-13", "2026-12-31", "stated"),
        ("Hit 50k revenue by March 31", "dated", "2026-12-13", "2027-03-31", "stated"),
        ("Increase pipeline in Q1", "dated", "2027-01-01", "2027-03-31", "stated"),
        ("Book 20 meetings per week", "recurring", "2026-12-13", "2026-12-19", "stated"),
        ("Increase won revenue", "rolling", "2026-12-13", "2027-01-11", "default"),
    ],
)
def test_statement_time_becomes_a_dated_window(text, kind, start, end, source):
    window = oc.target_window(text, oc.parse_objective(text)["period"], now=NOW)
    assert (window["kind"], window["start"], window["end"], window["source"]) == (kind, start, end, source)
    assert window["days"] >= 1


def test_week_and_year_boundaries_are_calendar_periods():
    sunday = datetime(2026, 12, 13, tzinfo=timezone.utc)  # a Sunday
    week = oc.target_window("Book meetings next week", "week", now=sunday)
    assert (week["start"], week["end"]) == ("2026-12-14", "2026-12-20")
    year = oc.target_window("Grow revenue next year", "year", now=NOW)
    assert (year["start"], year["end"]) == ("2027-01-01", "2027-12-31")


def test_contract_carries_window_and_measurement_method():
    contract = oc.build_objective_contract(None, "org", "Increase won revenue to 50000 next month")
    target = contract["target"]
    assert target["window"]["kind"] == "dated" and target["window"]["source"] == "stated"
    measurement = target["measurement"]
    assert measurement["recipe"] == contract["verificationRecipe"]
    assert measurement["verificationMethod"]
    assert measurement["sourceSystem"] == contract["sourceSystem"]
    assert "governed receipt" in measurement["counts"]


def test_an_agreed_window_is_kept_instead_of_re_read():
    agreed = {"kind": "dated", "start": "2027-01-01", "end": "2027-01-31", "days": 31, "source": "stated"}
    contract = oc.build_objective_contract(None, "org", "Increase won revenue to 50000 next month", window=agreed)
    assert contract["target"]["window"] == agreed


def test_replan_passes_the_stored_window_back(monkeypatch):
    agreed = {"kind": "dated", "start": "2027-01-01", "end": "2027-01-31", "days": 31, "source": "stated"}
    goal = {"id": "g", "objective": "Increase won revenue next month", "success_metrics": {"contract": {
        "statement": "Increase won revenue next month", "metricKey": "won_revenue",
        "target": {"value": 50000, "period": "month", "window": agreed}}},
        "plan": {"id": "p", "proposed_steps": [], "estimated_impact": {"revision": 1}}}
    seen = {}

    def fake_plan(*_a, **kwargs):
        seen.update(kwargs)
        raise RuntimeError("stop after capture")

    monkeypatch.setattr(oc, "load_objective", lambda *_a: goal)
    monkeypatch.setattr(oc, "plan_objective", fake_plan)
    with pytest.raises(RuntimeError):
        oc.replan_objective(object(), "org", "g")
    assert seen["window"] == agreed


WINDOW = {"kind": "dated", "start": "2026-12-01", "end": "2026-12-31", "days": 31}


@pytest.mark.parametrize(
    ("current", "status"),
    [(None, "unknown"), (10000, "behind"), (25000, "on_pace"), (60000, "met")],
)
def test_pace_for_a_total(current, status):
    pace = oc.target_pace({"value": 50000, "window": WINDOW}, current, unit="currency", direction="increase", now=NOW)
    assert pace["status"] == status
    assert pace["elapsedDays"] == 13 and pace["remainingDays"] == 18
    if status != "unknown":
        assert pace["expected"] == pytest.approx(50000 * 13 / 31, rel=1e-3)


def test_pace_after_the_window_is_met_or_missed():
    later = datetime(2027, 1, 5, tzinfo=timezone.utc)
    assert oc.target_pace({"value": 50000, "window": WINDOW}, 40000, unit="currency", direction="increase", now=later)["status"] == "missed"
    assert oc.target_pace({"value": 50000, "window": WINDOW}, 51000, unit="currency", direction="increase", now=later)["status"] == "met"


def test_pace_before_the_window_and_for_an_average():
    future = {"kind": "dated", "start": "2027-01-01", "end": "2027-01-31", "days": 31}
    assert oc.target_pace({"value": 10, "window": future}, 3, unit="count", direction="increase", now=NOW)["status"] == "not_started"
    # A resolution time is an average: it is compared with the target, not prorated.
    behind = oc.target_pace({"value": 240, "window": WINDOW}, 300, unit="minutes", direction="decrease", now=NOW)
    on_pace = oc.target_pace({"value": 240, "window": WINDOW}, 200, unit="minutes", direction="decrease", now=NOW)
    assert (behind["status"], behind["expected"]) == ("behind", 240)
    assert on_pace["status"] == "on_pace"


def test_pace_without_a_number_or_window_is_unknown():
    assert oc.target_pace({"value": None, "window": WINDOW}, 5, unit="count", direction="increase", now=NOW)["status"] == "unknown"
    assert oc.target_pace({"value": 5}, 5, unit="count", direction="increase", now=NOW)["status"] == "unknown"


def test_business_metrics_count_only_inside_the_window(monkeypatch):
    def row(day, value):
        return {"created_at": f"{day}T12:00:00+00:00", "measured_at": f"{day}T12:00:00+00:00",
                "metadata": {"metric_key": "won_revenue", "verification_state": "VERIFIED SUCCESS",
                             "value": value, "currency": "USD", "counts_in_total": True}}

    captured = {}

    def fake_list(_client, _org, **kwargs):
        captured.update(kwargs)
        return [row("2026-12-05", 100), row("2026-12-20", 200), row("2027-01-02", 400)]

    monkeypatch.setattr(bms, "list_play_business_results", fake_list)
    rows = bms._verified_rows(None, "org", "30d", {"start": "2026-12-01", "end": "2026-12-31"})
    assert captured["since"] == "2026-12-01T00:00:00+00:00"
    assert [r["metadata"]["value"] for r in rows] == [100, 200]
    trailing = bms._verified_rows(None, "org", "30d", None)
    assert len(trailing) == 3


def test_summary_states_when():
    brief_contract = oc.build_objective_contract(None, "org", "Increase won revenue to 50000 next month")
    plan = {"steps": [], "unlocks": []}
    feasibility = {"constraints": [], "explanation": ""}
    text = oc.summarize(brief_contract, feasibility, plan)
    window = brief_contract["target"]["window"]
    assert f"When: {window['start']} to {window['end']}." in text
