"""Saved resolver stress scenarios never promote actual execution or bindings."""
from copy import deepcopy

import pytest

from app.services import objective_portfolio_resilience as resilience
from app.services import objective_capital_allocation as capital
from app.services import objective_scenario_intelligence as producer
from tests.services.test_objective_capital_allocation import assess, scenario
from tests.services.test_objective_economic_intelligence import cohorts
from tests.services.test_objective_performance_intelligence import ACTOR, NOW, OBJ, ORG, uid


def saved(provider_by_play, monkeypatch):
    from app.services import objective_capability_composer as composer
    resources = [{"playKey": k, "movesPrimary": True, "status": "ready",
                  "capabilities": [{"vendor": v, "capability": "read"}]} for k, v in provider_by_play.items()]
    monkeypatch.setattr(composer, "discover_resources", lambda *_a, context, **_kw:
                        [r for r in resources if r["capabilities"][0]["vendor"] in context["connected"]])
    return producer.evaluate_scenarios(None, ORG, {}, context={"connected": list(provider_by_play.values()),
                                       "webResearch": True}, resources=resources)


def write_scenario(db, payload):
    plan = next(p for p in db.rows("goal_plans") if p["id"] == uid(2099))
    db.table("goal_plans").update({"estimated_impact": {**plan["estimated_impact"], "scenarioIntelligence": payload}}).eq("id", plan["id"]).execute()


def test_real_saved_producer_exposure_and_robust_optimizer(monkeypatch):
    p1 = saved({"a": "crm", "b": "desk"}, monkeypatch)
    p2 = saved({"a": "crm"}, monkeypatch)
    p3 = saved({"a": "desk"}, monkeypatch)
    exposures = {uid(1): resilience.saved_exposure({"estimated_impact": {"scenarioIntelligence": p1}}, ["a", "b"]),
                 uid(2): resilience.saved_exposure({"estimated_impact": {"scenarioIntelligence": p2}}, ["a"]),
                 uid(3): resilience.saved_exposure({"estimated_impact": {"scenarioIntelligence": p3}}, ["a"])}
    rows = [{"objectiveId": uid(i), "playKey": k, "score": score, "stressCostCents": cost, "inBaseline": base}
            for i,k,score,cost,base in [(1,"a",100,10,True),(1,"b",95,10,False),(2,"a",90,10,True),(3,"a",50,10,False)]]
    plan = resilience.resilience_plan(rows, exposures, capacity=30, max_trials=2, shock_bps=15000)
    assert plan["costOnly"]["nominalEvidenceScore"] == 190
    assert plan["costOnly"]["worstCaseRetainedScore"] == 0
    assert plan["optimized"]["trials"] == [{"objectiveId": uid(1), "playKey": "b"}, {"objectiveId": uid(2), "playKey": "a"}]
    assert plan["optimized"]["worstCaseRetainedScore"] == 90
    assert plan["optimized"]["shockModelCostCents"] == 30
    assert plan["approvalDeferral"]["dispatchableTrialsAssumed"] == 0
    assert plan["executionAuthorized"] is False
    assert resilience.resilience_plan(list(reversed(rows)), exposures, capacity=30, max_trials=2, shock_bps=15000) == plan


def test_scenario_and_durable_review_reconcile_changed_provider_evidence(monkeypatch):
    from app.services import strategic_opportunity_lifecycle as lifecycle
    db = cohorts()
    write_scenario(db, saved({"a": "crm", "b": "desk"}, monkeypatch))
    params = scenario(resilienceCostShockBasisPoints=15000, modelCostEnvelopeCents=30)
    result = assess(db, params)
    assert result["portfolioResilience"]["status"] == "saved_scenario_only"
    assert result["portfolioResilience"]["optimized"]["shockModelCostCents"] == 15
    candidate, = result["opportunities"]
    assert candidate["evidence"]["basis"] == "saved_single_provider_maximin_with_cost_shock"
    real = capital.capital_allocation
    monkeypatch.setattr(capital, "capital_allocation", lambda *a, **kw: real(*a, **kw, now=NOW))
    review = lifecycle.record_review(db, ORG, "synthetic", ACTOR, candidate["opportunityId"],
                                     "prioritize_for_review", capital_scenario=params.model_dump())
    assert lifecycle.reconcile_review(db, ORG, "synthetic", review["reviewId"])["lifecycleState"] == "review_current"
    write_scenario(db, saved({"a": "desk", "b": "desk"}, monkeypatch))
    assert lifecycle.reconcile_review(db, ORG, "synthetic", review["reviewId"])["lifecycleState"] == "new_evidence_requires_review"


@pytest.mark.parametrize("defect", ["missing", "truncated", "duplicate", "bad_lost", "unapproved"])
def test_bad_or_unknown_scenario_does_not_grant_resilience_review(defect, monkeypatch):
    db = cohorts()
    data = saved({"a": "crm", "b": "desk"}, monkeypatch)
    if defect == "truncated":
        data["untestedProviders"] = ["other"]
    elif defect == "duplicate":
        data["providerOutages"].append(deepcopy(data["providerOutages"][0]))
    elif defect == "bad_lost":
        data["providerOutages"][0]["lostReadyPrimaryPlays"] = []
    elif defect == "unapproved":
        data["decisionAuthority"] = "execute"
    if defect != "missing":
        write_scenario(db, data)
    result = assess(db, scenario(resilienceCostShockBasisPoints=12000))
    assert result["portfolioResilience"]["status"] == "incomplete_saved_scenario_coverage"
    assert result["changes"] is None and not result["opportunities"]


def test_alternate_binding_does_not_inherit_historical_score(monkeypatch):
    data = saved({"a": "crm", "b": "desk"}, monkeypatch)
    case = next(c for c in data["providerOutages"] if c["provider"] == "crm")
    case.update(lostReadyPrimaryPlays=[], remainingReadyPrimaryPlays=["a", "b"],
                alternativeBindings=[{"playKey": "a", "capabilityVendors": {"read": "desk"}}])
    exposure = resilience.saved_exposure({"estimated_impact": {"scenarioIntelligence": data}}, ["a", "b"])
    assert exposure["providerCases"]["crm"]["unexposedRetained"] == ["b"]
    assert exposure["providerCases"]["crm"]["replacementRequiresQualification"] == ["a"]


def test_baseline_legacy_ids_do_not_change_with_default_field():
    db = cohorts()
    assert "resilienceCostShockBasisPoints" not in assess(db)["scenario"]
    assert "portfolioResilience" not in assess(db)


def test_incomplete_trial_does_not_report_partial_portfolio_as_total(monkeypatch):
    db = cohorts()
    write_scenario(db, saved({"a": "crm", "b": "desk"}, monkeypatch))
    db.table("model_calls").update({"cost_usd": None}).eq("id", uid(50006)).execute()
    result = assess(db, scenario(resilienceCostShockBasisPoints=15000))
    assert result["portfolioResilience"]["status"] == "incomplete_requested_trial_coverage"
    assert result["portfolioResilience"]["baseline"] is None
    assert result["portfolioResilience"]["optimized"] is None
    assert result["changes"] is None and not result["opportunities"]


def test_portfolio_case_cap_fails_closed():
    rows = [{"objectiveId": uid(i), "playKey": "a", "score": 1, "stressCostCents": 1, "inBaseline": False}
            for i in range(3)]
    exposures = {r["objectiveId"]: {"providerCases": {f"provider-{i}-{j}": {"unexposedRetained": ["a"]}
                                                    for j in range(12)}, "evidenceId": str(i)}
                 for i, r in enumerate(rows)}
    result = resilience.resilience_plan(rows, exposures, capacity=100, max_trials=3, shock_bps=10000)
    assert result["status"] == "incomplete_saved_scenario_coverage"
    assert result["providerCaseCount"] == 36 and result["optimized"] is None
