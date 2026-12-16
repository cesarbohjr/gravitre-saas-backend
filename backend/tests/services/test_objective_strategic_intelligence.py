from copy import deepcopy
from datetime import datetime, timezone

import pytest

from app.services import objective_strategic_intelligence as intel
from app.services import objective_strategic_portfolio as portfolio
from tests.services.test_objective_strategic_portfolio import Store, goal, uid

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


@pytest.fixture
def scoped(monkeypatch):
    monkeypatch.setattr(portfolio, "active_environment_id", lambda *_: "env")
    monkeypatch.setattr(portfolio, "objective_environment_id",
                        lambda _c, _o, _n, g: g["plan"]["estimated_impact"]["environmentId"])
    monkeypatch.setattr(portfolio, "load_objective",
                        lambda client, org, key: next((deepcopy(r) for r in client.rows if r["id"] == key and r["org_id"] == org), None))


def measured(key="sales", *, current=4, unit="count", timestamp=NOW.isoformat()):
    return {"metricKey": key, "status": "verified", "value": current, "unit": unit,
            "verifiedResultCount": 4, "latestVerifiedAt": timestamp}


def test_synthesis_reuses_measurement_and_does_not_sum_or_grant_execution(scoped, monkeypatch):
    db = Store([goal(1), goal(2, target=3), goal(3, period="week"), goal(4, workspace="foreign")])
    calls = []
    def metrics(_client, org, **kwargs):
        calls.append((org, kwargs))
        return {"metrics": [measured()]}
    monkeypatch.setattr(intel, "compute_business_metrics", metrics)
    first = intel.strategic_intelligence(db, "org", "synthetic", now=NOW)
    assert len(calls) == 2
    assert all(k["environment_id"] == "env" and k["environment_name"] == "synthetic" for _, k in calls)
    assert [x["objectiveId"] for x in first["observations"]] == [uid(1), uid(2), uid(3)]
    assert first["sharedMetricObservations"] == [{"metricKey": "sales", "period": "month", "unit": "count",
                                                  "objectiveIds": [uid(1), uid(2)]}]
    assert [x["remaining"] for x in first["observations"]] == [6, 0, 6]
    assert len(first["opportunities"]) == 2
    assert all(r["kind"] == "review_verified_shortfall" and not r["executionAuthorized"] and r["impactEstimate"] is None
               for r in first["opportunities"])
    second = intel.strategic_intelligence(db, "org", "synthetic", now=NOW)
    assert second["opportunities"] == first["opportunities"]


def test_audience_held_revision_and_conflict_have_no_strategy_dispatch_candidate(scoped, monkeypatch):
    one, two, three, four = goal(1), goal(2, direction="decrease", target=8), goal(3), goal(4)
    three["success_metrics"]["contract"]["constraints"] = {"geography": ["Canada"]}
    four["plan"]["estimated_impact"]["bindingDispatchable"] = False
    monkeypatch.setattr(intel, "compute_business_metrics", lambda *_a, **_k: {"metrics": [measured()]})
    result = intel.strategic_intelligence(Store([one, two, three, four]), "org", "synthetic", now=NOW)
    assert {r["kind"] for r in result["opportunities"]} == {
        "resolve_incompatible_targets", "verify_audience_measurement", "review_confirmed_execution_inputs"}
    assert result["observations"][2]["current"] is None and result["observations"][2]["status"] == "scope_not_verified"


@pytest.mark.parametrize("reading", [
    measured(current=float("inf")), measured(timestamp="2026-12-17T00:00:00Z"),
    measured(timestamp="2026-10-01T00:00:00Z"), measured(unit="currency"),
])
def test_invalid_cohort_evidence_is_unknown(scoped, monkeypatch, reading):
    monkeypatch.setattr(intel, "compute_business_metrics", lambda *_a, **_k: {"metrics": [reading]})
    result = intel.strategic_intelligence(Store([goal(1)]), "org", "synthetic", now=NOW)
    assert result["observations"][0]["current"] is None
    assert result["opportunities"][0]["kind"] == "collect_verified_measurement"


def test_read_failure_and_changed_revision_do_not_reuse_previous_observation(scoped, monkeypatch):
    db = Store([goal(1), goal(2)])
    def failed(*_a, **_k):
        db.rows[0]["plan"]["id"] = uid(200)
        raise RuntimeError("unavailable")
    monkeypatch.setattr(intel, "compute_business_metrics", failed)
    result = intel.strategic_intelligence(db, "org", "synthetic", now=NOW)
    assert result["unavailableMeasurementPeriods"] == ["month"]
    assert result["withheldChangedObjectives"] == 1
    assert [x["objectiveId"] for x in result["observations"]] == [uid(2)]
    assert result["observations"][0]["current"] is None


def test_currency_target_is_not_comparable_without_currency_consent(scoped, monkeypatch):
    g, rival = goal(1), goal(2, direction="decrease", target=3)
    for entry in (g, rival):
        entry["success_metrics"]["contract"]["unit"] = "currency"
    monkeypatch.setattr(intel, "compute_business_metrics", lambda *_a, **_k: {
        "metrics": [{**measured(unit="currency"), "currency": "USD"}]})
    result = intel.strategic_intelligence(Store([g, rival]), "org", "synthetic", now=NOW)
    assert {o["kind"] for o in result["opportunities"]} == {"confirm_target_currency"}
    assert "remaining" not in result["observations"][0]


def test_route_uses_authenticated_workspace_and_validates_cursor(scoped, monkeypatch):
    from fastapi import HTTPException
    from app.routers import goals
    db = Store([goal(1), goal(2, org="foreign")])
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: db)
    monkeypatch.setattr(intel, "compute_business_metrics", lambda *_a, **_k: {"metrics": [measured()]})
    result = goals.get_strategic_intelligence(({}, "org", "member"), "synthetic", None)
    assert [o["objectiveId"] for o in result["observations"]] == [uid(1)]
    with pytest.raises(HTTPException) as denied:
        goals.get_strategic_intelligence(({}, "org", "member"), "synthetic", None, after="invalid")
    assert denied.value.status_code == 422
