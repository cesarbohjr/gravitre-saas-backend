"""D05 equivalence: archived dated-window cases that development resolves identically.

The archived D05 suite (``60842c132``) expected these statements to become the
same calendar dates. Development's ``explicit_calendar_window`` agrees for
every "next/this <period>" form below; only "next month" was pinned before.
The archive's other forms ("by March 31", "in Q1", "per week" as a recurring
window, and a rolling default) are not resolved on development and are left
for an owner ruling rather than pinned here.
"""

from datetime import UTC, datetime

import pytest

from app.services.objective_target_window import explicit_calendar_window

NOW = datetime(2026, 12, 13, 15, tzinfo=UTC)  # a Sunday


@pytest.mark.parametrize(
    ("text", "period", "start", "end"),
    [
        ("Increase sales next month", "month", "2027-01-01", "2027-01-31"),
        ("Grow revenue next quarter", "quarter", "2027-01-01", "2027-03-31"),
        ("Close 10 deals this quarter", "quarter", "2026-12-13", "2026-12-31"),
        ("Book meetings next week", "week", "2026-12-14", "2026-12-20"),
        ("Grow revenue next year", "year", "2027-01-01", "2027-12-31"),
    ],
)
def test_archived_d05_calendar_cases_resolve_to_the_same_dates(
    text, period, start, end
):
    window = explicit_calendar_window(text, NOW)
    assert window == {
        "kind": "dated",
        "period": period,
        "start": start,
        "end": end,
        "timezone": "UTC",
        "source": "stated",
    }


def test_contract_carries_window_and_measurement_source_and_summary_states_when(
    monkeypatch,
):
    """Archived D05: the agreed window and how it is measured travel with the contract."""
    from app.services import objective_capability_composer as oc

    monkeypatch.setattr(oc, "_now", lambda: NOW)
    contract = oc.build_objective_contract(
        None, "org", "Increase won revenue to 50000 next month"
    )
    window = contract["target"]["window"]
    assert (window["start"], window["end"], window["source"]) == (
        "2027-01-01",
        "2027-01-31",
        "stated",
    )
    assert contract["verificationRecipe"] and contract["sourceSystem"]
    summary = oc.summarize(
        contract, {"constraints": [], "explanation": ""}, {"steps": [], "unlocks": []}
    )
    assert "from 2027-01-01 through 2027-01-31 (UTC)" in summary
    assert "How it counts:" in summary
