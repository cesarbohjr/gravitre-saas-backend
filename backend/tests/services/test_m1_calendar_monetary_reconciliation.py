"""Offline regression for the M1 qualification/development reconciliation."""
from datetime import datetime, timezone

import pytest

from app.services import objective_capability_composer as composer
from app.services import objective_outcome_receipts as receipts
from app.services.business_metrics_service import _aggregate
from app.services.objective_target_window import explicit_calendar_window

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def test_next_month_is_a_fixed_calendar_window(monkeypatch):
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    contract = composer.build_objective_contract(None, "org", "Increase sales next month")
    assert contract["target"]["window"] == {
        "kind": "dated", "period": "month", "start": "2027-01-01",
        "end": "2027-01-31", "timezone": "UTC", "source": "stated"}
    assert contract["target"]["value"] is None
    assert explicit_calendar_window("next quarter", NOW)["end"] == "2027-03-31"


def test_audience_edit_does_not_move_the_calendar(monkeypatch):
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    contract = composer.build_objective_contract(None, "org", "Increase sales next month")
    monkeypatch.setattr(composer, "_now", lambda: datetime(2027, 1, 2, tzinfo=timezone.utc))
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **kw: {
        "contract": {"target": {"window": kw["target_window"]}}})
    brief = composer.revise_objective(None, "org", contract, "Focus on small businesses")
    assert brief["contract"]["target"]["window"] == contract["target"]["window"]


@pytest.mark.parametrize("day,status", [(NOW, "not_started"),
    (datetime(2027, 1, 10, tzinfo=timezone.utc), "dated_measurement_unavailable")])
def test_rolling_result_is_not_dated_target_progress(monkeypatch, day, status):
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    contract = composer.build_objective_contract(None, "org", "Increase sales next month", target=100)
    monkeypatch.setattr(composer, "_now", lambda: day)
    monkeypatch.setattr(composer, "load_objective", lambda *_: {"success_metrics": {"contract": contract}})
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
        lambda *_a, **_k: {"metrics": [{"metricKey": contract["metricKey"], "status": "verified", "value": 50}]})
    monkeypatch.setattr("app.plays.outcomes.list_play_business_results", lambda *_a, **_k: [])
    progress = composer.objective_progress(None, "org", "goal")
    assert progress["current"] is None and progress["remaining"] is None
    assert progress["currentStatus"] == status


@pytest.mark.parametrize("codes,expected", [(["USD", "usd"], 200), (["USD", "CAD"], None),
    (["USD", None], None), (["USD", "dollar"], None)])
def test_monetary_aggregation_requires_one_valid_currency(codes, expected):
    rows = [{"metadata": {"verification_state": "VERIFIED SUCCESS", "delta_value": 100,
            "currency": code, "unit": "currency"}} for code in codes]
    result = _aggregate({"unit": "currency", "aggregation": "sum"}, rows)
    assert result["value"] == expected


@pytest.mark.parametrize("codes,values,expected", [
    (["USD", "usd"], [100, 100], 200), (["USD", "CAD"], [100, 100], None),
    (["USD", None], [100, 100], None), (["USD", "USD"], [100, float("nan")], None),
    (["USD", "USD"], [100, True], None)])
def test_attribution_never_sums_incompatible_or_invalid_money(monkeypatch, codes, values, expected):
    # Stub receipt validation, not the real aggregation/deduplication.
    monkeypatch.setattr(receipts, "source_verified_action_receipt", lambda row, _: {"receiptId": row["id"], "action": "hubspot.deals.update"})
    rows = []
    for i, (code, value) in enumerate(zip(codes, values)):
        rows.extend([{"id": f"a{i}", "workflow_run_id": f"r{i}", "created_at": "2026-12-01T12:00:00Z",
                     "metadata": {"verification_state": "ACTIONED", "objective_id": "goal"}},
            {"id": f"d{i}", "workflow_run_id": f"r{i}", "before_value": 0, "after_value": 100,
             "measured_at": "2026-12-03T12:00:00Z", "metadata": {
            "verification_state": "VERIFIED SUCCESS", "verified_from_actioned_outcome_id": f"a{i}",
            "metric_key": "won_revenue", "delta_value": value, "currency": code,
            "business_effective_date": "2026-12-02", "counted_in_total": True}}])
    result = receipts.credit_objective_results(rows, "goal")
    assert result["attributedToObjective"].get("won_revenue") == expected
    assert result["creditedReceipts"] == (2 if expected is not None else 0)
    if expected is None:
        assert "won_revenue" in result["attributionUnavailable"]
