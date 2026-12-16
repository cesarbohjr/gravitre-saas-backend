from datetime import timedelta

import pytest

from app.services import objective_economic_intelligence as econ
from app.services.run_cost_summary import recorded_cost
from tests.services.test_objective_performance_intelligence import (
    ACTOR, ENV, NOW, ORG, add_plan, add_result, fixture, uid,
)


def charge(db, n, run, amount):
    db.table("model_calls").insert({"id": uid(50000+n), "org_id": ORG, "run_id": run,
        "created_at": (NOW-timedelta(days=2, minutes=2)).isoformat(), "cost_usd": amount}).execute()


def assess(db):
    return econ.economic_intelligence(db, ORG, "synthetic", now=NOW)


def cohorts():
    db, contract = fixture()
    for n in range(1, 11):
        _, run, _ = add_result(db, contract, n, "a" if n <= 5 else "b")
        charge(db, n, run, "0.1" if n <= 5 else "0.2")
    add_plan(db, contract, 99)
    return db


def test_cost_cohort_review_and_reconciliation(monkeypatch):
    from app.services import strategic_opportunity_lifecycle as lifecycle
    db = cohorts()
    report = assess(db)
    a, b = report["executionEconomics"]
    assert a["recordedModelCostUsd"] == "0.5" and b["recordedModelCostUsd"] == "1.0"
    assert a["recordedModelCostPerVerifiedSuccessUsd"] == "0.1"
    assert report["financialRoi"] is None and report["budgetChangesAuthorized"] is False
    candidate, = report["investmentRecommendations"]
    assert candidate["preferredPlay"] == "a"
    assert assess(db) == report
    real = econ.economic_intelligence
    monkeypatch.setattr(econ, "economic_intelligence", lambda *a, **kw: real(*a, **kw, now=NOW))
    review = lifecycle.record_review(db, ORG, "synthetic", ACTOR, candidate["opportunityId"],
                                     "prioritize_for_review", economic_range="30d")
    assert lifecycle.reconcile_review(db, ORG, "synthetic", review["reviewId"])["lifecycleState"] == "review_current"
    db.table("model_calls").update({"cost_usd": "1.0"}).eq("id", uid(50001)).execute()
    assert lifecycle.reconcile_review(db, ORG, "synthetic", review["reviewId"])["lifecycleState"] == "not_currently_observed"


@pytest.mark.parametrize("defect", ["missing", "invalid", "pending", "unverified", "unlinked", "foreign", "future", "zero"])
def test_incomplete_evidence_never_calibrates_investment(defect):
    db = cohorts()
    run = db.rows("workflow_runs")[0]["id"]
    if defect in ("missing", "foreign"):
        db.table("model_calls").update({"org_id": uid(999) if defect == "foreign" else ORG, "run_id": uid(999)}).eq("run_id", run).execute()
    elif defect in ("invalid", "zero"):
        db.table("model_calls").update({"cost_usd": "NaN" if defect == "invalid" else 0}).eq("run_id", run).execute()
    elif defect == "pending":
        db.table("workflow_runs").update({"status": "running"}).eq("id", run).execute()
    elif defect == "unverified":
        db.table("workflow_runs").update({"approval_status": "pending"}).eq("id", run).execute()
    elif defect == "unlinked":
        db.table("play_runs").update({"workflow_run_ids": []}).eq("id", db.rows("play_runs")[0]["id"]).execute()
    else:
        db.table("model_calls").update({"created_at": (NOW+timedelta(days=1)).isoformat()}).eq("run_id", run).execute()
    result = assess(db)
    a = result["executionEconomics"][0]
    assert not result["investmentRecommendations"]
    if defect in ("missing", "invalid", "unlinked", "foreign", "future"):
        assert a["recordedModelCostUsd"] is None
    if defect in ("pending", "unverified"):
        assert a["recordedModelCostUsd"] == "0.5"
        assert a["recordedModelCostPerVerifiedSuccessUsd"] is None


def test_failed_and_late_outcomes_accounted_without_claiming_roi():
    db, contract = fixture()
    _, run, _ = add_result(db, contract, 1, won=False)
    charge(db, 1, run, "0.3")
    add_result(db, contract, 2, old_parent=True)
    report = assess(db)
    a, = report["executionEconomics"]
    assert a["recordedModelCostUsd"] == "0.3"
    assert a["observedValues"][0]["verifiedFailures"] == 1
    assert a["recordedModelCostPerVerifiedSuccessUsd"] is None
    assert report["excludedOutsideLinkedCostCohort"] == 1


@pytest.mark.parametrize("value", [None, True, "NaN", "Infinity", "-1", "bad", "10000"])
def test_reject_invalid_recorded_cost(value):
    assert recorded_cost(value) is None


def test_authenticated_route_and_invalid_cursor(monkeypatch):
    from app.routers import goals
    from fastapi import HTTPException
    db = cohorts()
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: db)
    real = econ.economic_intelligence
    monkeypatch.setattr(econ, "economic_intelligence", lambda *a, **kw: real(*a, **kw, now=NOW))
    assert goals.get_strategic_economics(({}, ORG, "member"), "synthetic", None)["executionAuthorized"] is False
    with pytest.raises(HTTPException) as exc:
        goals.get_strategic_economics(({}, ORG, "member"), "synthetic", None, after="invalid")
    assert exc.value.status_code == 422


def test_cost_recommendation_requires_comparable_quantity():
    db = cohorts()
    result = next(r for r in db.rows("intelligence_outcome_events") if r["metadata"].get("verification_state") == "VERIFIED SUCCESS")
    db.table("intelligence_outcome_events").update({"after_value": 2, "metadata": {**result["metadata"], "delta_value": 2}}).eq("id", result["id"]).execute()
    assert assess(db)["investmentRecommendations"] == []
