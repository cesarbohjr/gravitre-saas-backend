from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.services import objective_capital_allocation as capital
from tests.services import test_objective_performance_intelligence as evidence
from tests.services.test_objective_economic_intelligence import charge, cohorts
from tests.services.test_objective_performance_intelligence import ACTOR, ENV, NOW, OBJ, ORG, uid


def scenario(**kwargs):
    return capital.CapitalScenario.model_validate({
        "modelCostEnvelopeCents": 20, "reserveBasisPoints": 0,
        "options": [{"objectiveId": OBJ, "playKey": "a", "priority": 10},
                    {"objectiveId": OBJ, "playKey": "b", "priority": 10, "inBaseline": True}],
        **kwargs})


def assess(db, params=None):
    return capital.capital_allocation(db, ORG, "synthetic", scenario=params or scenario(), now=NOW)


def test_rebalance_same_evidence_lower_stress_cost_no_writes(monkeypatch):
    db = cohorts()
    before = repr({k: v for k, v in db.tables.items() if v})
    report = assess(db)
    assert repr({k: v for k, v in db.tables.items() if v}) == before
    assert report["baseline"]["modelCostCents"] == 20
    assert report["stress"]["modelCostCents"] == 10
    assert report["changes"] == {"add": [{"objectiveId": OBJ, "playKey": "a"}],
                                 "defer": [{"objectiveId": OBJ, "playKey": "b"}]}
    assert report["executionAuthorized"] is report["budgetChangesAuthorized"] is False
    assert report["financialReturnForecast"] is None
    assert report["resourcePoolContext"]["status"] == "unavailable"
    candidate, = report["opportunities"]
    assert assess(db) == report
    from app.services import strategic_opportunity_lifecycle as lifecycle
    real = capital.capital_allocation
    monkeypatch.setattr(capital, "capital_allocation", lambda *a, **kw: real(*a, **kw, now=NOW))
    review = lifecycle.record_review(db, ORG, "synthetic", ACTOR, candidate["opportunityId"],
                                     "prioritize_for_review", capital_scenario=scenario().model_dump())
    assert lifecycle.reconcile_review(db, ORG, "synthetic", review["reviewId"])["lifecycleState"] == "review_current"
    db.table("model_calls").update({"cost_usd": "0.30"}).eq("id", uid(50001)).execute()
    assert lifecycle.reconcile_review(db, ORG, "synthetic", review["reviewId"])["lifecycleState"] == "not_currently_observed"


def test_real_multi_objective_priority_and_cost_stress(monkeypatch):
    db = cohorts()
    new_id = uid(9000)
    other = evidence.goal(1, org=ORG, workspace=ENV)
    other.update(id=new_id, department="support")
    other.pop("plan")
    contract = other["success_metrics"]["contract"]
    contract.update(metricKey=evidence.METRIC, definition="Tickets rescued", sourceSystem="freshservice",
                    verificationRecipe="freshservice-ticket-resolution", definitionSource="platform")
    db.table("goals").insert(other).execute()
    with monkeypatch.context() as m:
        m.setattr(evidence, "OBJ", new_id)
        for n in range(20, 25):
            _, run, _ = evidence.add_result(db, contract, n, "a", won=n != 24)
            charge(db, n, run, "0.15" if n == 20 else "0.05")
        evidence.add_plan(db, contract, 100)
    params = scenario(modelCostEnvelopeCents=25, reserveBasisPoints=2000, options=[
        {"objectiveId": OBJ, "playKey": "a", "priority": 10, "inBaseline": True},
        {"objectiveId": new_id, "playKey": "a", "priority": 30}])
    report = assess(db, params)
    assert report["scenarioCapacityCents"] == 20 and report["reservedBufferCents"] == 5
    assert len(report["eligibleTrials"]) == 2
    assert report["typical"]["trialCount"] == 2
    assert report["stress"]["trials"] == [{"objectiveId": new_id, "playKey": "a"}]
    assert report["stress"]["modelCostCents"] == 15
    assert report["opportunityCostScoreWithinScenario"] > 0
    assert report["opportunities"]


@pytest.mark.parametrize("defect", ["missing", "foreign", "pending", "outside_page", "zero"])
def test_held_trial_blocks_rebalance_and_preserves_unknown_baseline(defect):
    db = cohorts()
    if defect in ("missing", "foreign", "zero"):
        db.table("model_calls").update({"cost_usd": 0 if defect == "zero" else None,
            "org_id": uid(999) if defect == "foreign" else ORG}).eq("id", uid(50006)).execute()
    elif defect == "pending":
        db.table("workflow_runs").update({"status": "running"}).eq("id", db.rows("workflow_runs")[5]["id"]).execute()
    params = scenario()
    if defect == "outside_page":
        params = scenario(options=[{"objectiveId": uid(8888), "playKey": "a", "priority": 1, "inBaseline": True}])
    report = assess(db, params)
    assert report["heldTrials"] and report["baseline"] is None
    assert not report["opportunities"] and report["changes"] is None


def test_resource_pool_reservations_are_not_scenario_envelope():
    db = cohorts()
    db.table("organizations").insert({"id": ORG, "settings": {"enterprise": {"autonomousResourcePool": {
        "maxActionsPerDay": 5, "maxTokensPerDay": 200, "maxSpendUsdPerDay": 1}}}}).execute()
    for n in range(8):
        db.table("organization_autonomous_usage_daily").insert({"org_id": ORG,
            "usage_date": (NOW-timedelta(days=n)).date().isoformat(), "action_count": 5,
            "token_count": 200, "spend_usd": 1}).execute()
    report = assess(db)
    assert report["resourcePoolContext"]["dimensions"]["spend_usd"]["remaining_today"] == 0
    assert report["scenarioCapacityCents"] == 20  # explicitly hypothetical, never actual headroom
    assert report["executionAuthorized"] is False


def test_exact_subset_optimization_beats_greedy_and_is_deterministic():
    rows = [{"objectiveId": uid(i), "playKey": "a", "score": score, "cost": cost}
            for i, (score, cost) in enumerate([(9, 6), (7, 5), (7, 5)], 1)]
    result = capital._optimize(rows, "cost", 10, 3)
    assert result["priorityWeightedEvidenceScore"] == 14 and result["trialCount"] == 2


@pytest.mark.parametrize("kwargs", [
    {"modelCostEnvelopeCents": True}, {"reserveBasisPoints": 10001}, {"maxTrials": 13},
    {"options": [{"objectiveId": OBJ, "playKey": "a", "priority": 1}]*2},
    {"options": [{"objectiveId": OBJ, "playKey": "a", "priority": 1},
                 {"objectiveId": OBJ, "playKey": "b", "priority": 2}]},
    {"options": [{"objectiveId": "x"*36, "playKey": "a", "priority": 1}]},
])
def test_invalid_scenario_inputs(kwargs):
    with pytest.raises(ValidationError):
        scenario(**kwargs)


def test_route_and_review_scope(monkeypatch):
    from app.routers import goals
    from fastapi import HTTPException
    db = cohorts()
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: db)
    real = capital.capital_allocation
    monkeypatch.setattr(capital, "capital_allocation", lambda *a, **kw: real(*a, **kw, now=NOW))
    result = goals.get_capital_allocation_scenario(scenario(), ({}, ORG, "member"), "synthetic", None)
    candidate, = result["opportunities"]
    request = goals.StrategicOpportunityReviewRequest.model_validate({"opportunityId": candidate["opportunityId"],
        "decision": "prioritize_for_review", "capitalScenario": scenario().model_dump()})
    with pytest.raises(HTTPException) as exc:
        goals.create_strategic_opportunity_review(request, ({"user_id": ACTOR}, ORG, "member"), "synthetic", None)
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException) as exc:
        goals.get_capital_allocation_scenario(scenario(), ({}, ORG, "member"), "synthetic", None, after="bad")
    assert exc.value.status_code == 422


def test_concurrent_revision_change_invalidates_read(monkeypatch):
    from app.services.objective_performance_intelligence import PerformanceUnavailable
    db = cohorts()
    def change(*_):
        db.table("goal_plans").update({"proposed_steps": []}).eq("id", uid(2099)).execute()
        return {"status": "unavailable"}
    monkeypatch.setattr(capital, "_pool_context", change)
    with pytest.raises(PerformanceUnavailable):
        assess(db)


def test_zero_capacity_defers_baseline_without_spending():
    report = assess(cohorts(), scenario(reserveBasisPoints=10000))
    assert report["stress"]["trials"] == []
    assert report["stress"]["modelCostCents"] == 0
    assert report["baseline"]["withinScenarioEnvelope"] is False
    assert report["changes"]["defer"] == [{"objectiveId": OBJ, "playKey": "b"}]
    assert report["opportunities"][0]["executionAuthorized"] is False
