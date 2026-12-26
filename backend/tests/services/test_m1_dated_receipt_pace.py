"""Exercise the real receipt/approval/plan join, dated evidence and scheduler."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from app.marketplace.schemas import RecipeContributionConfig
from app.plays.verification import SourceVerificationEvidence
from app.services import objective_capability_composer as composer
from app.services.objective_verified_pace import scoped_target_pace
from app.services.play_outcome_measurement import evaluate_contribution
from tests.services.test_objective_performance_intelligence import (
    fixture, add_result, add_plan, NOW, ORG, OBJ, ENV, ACTOR,
)


def dated_fixture():
    db, contract = fixture()
    contract.update(metricKey="won_revenue", unit="currency", sourceSystem="hubspot",
                    verificationRecipe="crm-deal-progress", definition="Won revenue",
                    target={"value": 100, "currency": "USD", "period": "month", "window": {
                        "kind": "dated", "timezone": "UTC", "start": "2026-12-01", "end": "2026-12-31"}})
    db.table("goals").update({"success_metrics": {"contract": contract}}).eq("id", OBJ).execute()
    result, run, receipt = add_result(db, contract, 1, dated=True)
    add_plan(db, contract, 99)
    return db, contract, result, run, receipt


def pace(db, now=NOW):
    goal = composer.load_objective(db, ORG, OBJ)
    return scoped_target_pace(db, ORG, goal, "synthetic", ENV, db.rows("intelligence_outcome_events"), now)


def test_dated_contribution_uses_actual_receipt_join_and_business_date():
    db, _, _, _, _ = dated_fixture()
    result = pace(db)
    assert result["status"] == "behind"
    assert result["measured"] == 10 and result["expected"] > 50
    assert result["currency"] == "USD" and result["evidenceCount"] == 1
    assert pace(db) == result
    terminal = pace(db, datetime(2027, 1, 2, tzinfo=timezone.utc))
    assert terminal["status"] == "missed" and terminal["measured"] == 10


@pytest.mark.parametrize("defect", ["receipt", "approval", "source", "recipe", "date_missing",
                                    "outside", "future", "currency", "foreign", "no_target",
                                    "duplicate", "changed_scope"])
def test_dated_progress_rejects_unqualified_evidence(defect):
    db, contract, result, run, receipt = dated_fixture()
    meta = deepcopy(result["metadata"])
    if defect == "receipt":
        db.table("write_invoke_idempotency").update({"claim_generation": 2}).eq("id", receipt).execute()
    elif defect == "approval":
        db.table("run_approvals").update({"approver_id": ACTOR}).eq("run_id", run).execute()
    elif defect == "source":
        meta["measurement_source"] = {**meta["measurement_source"], "account": "another-account"}
    elif defect == "recipe":
        meta["recipe_key"] = "salesforce-opportunity-progress"
    elif defect == "date_missing":
        meta.pop("business_effective_date")
    elif defect == "outside":
        meta["business_effective_date"] = "2026-11-30"
    elif defect == "future":
        meta["business_effective_date"] = "2026-12-17"
    elif defect == "currency":
        meta["currency"] = "CAD"
    elif defect == "foreign":
        db.table("workflow_runs").update({"environment_id": "other"}).eq("id", run).execute()
    elif defect == "no_target":
        contract["target"]["value"] = None
        db.table("goals").update({"success_metrics": {"contract": contract}}).eq("id", OBJ).execute()
    elif defect == "duplicate":
        duplicate = deepcopy(result)
        duplicate["id"] = "00000000-0000-0000-0000-000000009999"
        duplicate["metadata"]["business_effective_date"] = "2026-12-13"
        db.tables["intelligence_outcome_events"].append(duplicate)
    elif defect == "changed_scope":
        db.table("environments").update({"is_active": False}).eq("id", ENV).execute()
    db.table("intelligence_outcome_events").update({"metadata": meta}).eq("id", result["id"]).execute()
    assert pace(db) is None


@pytest.mark.parametrize("value,currency,day,expected", [
    (50, "USD", "2026-12-14", "success"), (float("nan"), "USD", "2026-12-14", "undecided"),
    (50, "USD", None, "undecided"), (50, "USD", "2026-12-14T08:00:00", "undecided"),
    (50, "dollars", "2026-12-14", "undecided")])
def test_recipe_reads_only_finite_dated_source_money(value, currency, day, expected):
    recipe = RecipeContributionConfig(metric_key="won_revenue", value={"field": "current.amount"},
        currency_field="current.currency", effective_date_field="current.close")
    decision = evaluate_contribution(recipe, {"current": {"amount": value, "currency": currency, "close": day}})
    assert decision.decision == expected
    if expected == "success":
        assert decision.effective_date == day and decision.currency == currency


def test_verification_bridge_does_not_accept_future_business_date():
    evidence = SourceVerificationEvidence("hubspot", "deal", "123", "readback", NOW.isoformat(),
        0, 10, "business_metric", "won_revenue", "currency", "USD", business_effective_date="2026-12-17")
    with pytest.raises(ValueError, match="business date"):
        evidence.validate()


def test_real_dated_scheduler_saves_one_workspace_revision_and_replay_is_noop(monkeypatch):
    db, contract, _, _, _ = dated_fixture()
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    calls = []

    def planner(*_a, **kw):
        calls.append(kw)
        return {"contract": deepcopy(kw["existing_contract"]), "resources": [], "plan": {
            "steps": [{"playKey": key, "status": "ready", "movesPrimary": True,
                       "capabilityVendors": {}, "capabilityActions": {}, "approvals": []} for key in ("b", "a")]}}

    monkeypatch.setattr(composer, "plan_objective", planner)
    # Fixture's current revision must be fresh to prove that pace, not age,
    # caused the scheduler to create a successor.
    current = composer.load_objective(db, ORG, OBJ)["plan"]
    db.table("goal_plans").update({"estimated_impact": {**current["estimated_impact"], "planned_at": NOW.isoformat()}}).eq("id", current["id"]).execute()
    progress = composer.objective_progress(db, ORG, OBJ)
    assert progress["current"] == 10 and progress["currentStatus"] == "verified"
    assert progress["measurementScope"] == "receipted_objective_contribution"
    assert composer.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 1
    successor = composer.load_objective(db, ORG, OBJ)["plan"]
    assert successor["estimated_impact"]["environmentId"] == ENV
    assert successor["estimated_impact"]["reason"] == "below_target"
    assert successor["estimated_impact"]["verifiedProgress"]["datedOutcome"]["measured"] == 10
    assert successor["estimated_impact"]["predecessorId"] == current["id"]
    assert calls[0]["existing_contract"] == contract and calls[0]["environment_name"] == "synthetic"
    assert composer.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert len(calls) == 1


def test_registered_measurement_path_persists_dated_source_evidence_once():
    from app.services.play_outcome_measurement import measure_actioned_row
    db, _, result, _, _ = dated_fixture()
    # Remove the preconstructed decision; exercise the actual registered recipe,
    # immutable receipt and source reader instead of directly writing evidence.
    db.tables["intelligence_outcome_events"] = [r for r in db.rows("intelligence_outcome_events")
                                               if r["id"] != result["id"]]
    action = db.rows("intelligence_outcome_events")[0]
    source = action["metadata"]["governed_receipt"]["source"]
    def reader(*_):
        return {"current": {"evidence": {"stage_outcome": "won", "amount": 10, "currency": "USD",
                                       "closedate": "2026-12-15T12:00:00Z"}},
                "measurement_source": source}
    summary = measure_actioned_row(db, ORG, action, reader=reader, now=NOW)
    assert not summary.errors
    revenue = [r for r in db.rows("intelligence_outcome_events") if r["outcome_event"] == "play_business_result"
               and r["metadata"].get("metric_key") == "won_revenue"]
    assert len(revenue) == 1 and revenue[0]["metadata"]["business_effective_date"] == "2026-12-15"
    measure_actioned_row(db, ORG, action, reader=reader, now=NOW)
    assert len([r for r in db.rows("intelligence_outcome_events")
                if r["outcome_event"] == "play_business_result" and r["metadata"].get("metric_key") == "won_revenue"]) == 1
    learning = [r for r in db.rows("intelligence_outcome_events") if r["outcome_event"] == "business_metric_improved"
                and r["metadata"].get("metric_key") == "won_revenue"]
    assert len(learning) == 1


def test_terminal_verdict_preserves_unknown_business_wide_totals_and_is_replay_safe(monkeypatch):
    db, _, _, _, _ = dated_fixture()
    terminal = datetime(2027, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(composer, "_now", lambda: terminal)
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **kw: {"contract": deepcopy(kw["existing_contract"]),
        "resources": [], "plan": {"steps": [{"playKey": key, "status": "ready", "movesPrimary": True,
                        "capabilityVendors": {}, "capabilityActions": {}, "approvals": []} for key in ("a", "b")]}})
    assert composer.replan_due_objectives(db, org_id=ORG, now=terminal)["replanned"] == 1
    plan = composer.load_objective(db, ORG, OBJ)["plan"]
    verdict = plan["estimated_impact"]["datedVerdict"]
    assert verdict["verdict"] == "inconclusive" and verdict["contributionStatus"] == "missed"
    assert verdict["evidence"]["measured"] == 10
    assert composer.replan_due_objectives(db, org_id=ORG, now=terminal)["replanned"] == 0


def test_shared_assistant_read_includes_dated_evidence_without_execution_authority(monkeypatch):
    from app.services import objective_progress_read as read
    db, _, _, _, _ = dated_fixture()
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr(read, "_require_member", lambda *_: None)
    signed = read.read_objective_progress(db, ORG, "synthetic", OBJ)
    assistant = read.assistant_objective_progress(db, org_id=ORG, environment_name="synthetic",
        actor_id=ACTOR, conversation_id="c", turn_id="t", objective_id=OBJ)
    assert assistant["datedOutcome"] == signed["datedOutcome"]
    assert assistant["targetWindow"] == signed["targetWindow"]
    assert assistant["currentCurrency"] == signed["currentCurrency"]
    assert assistant["primaryMeasurement"] == signed["primaryMeasurement"]
    assert signed["primaryMeasurement"]["value"] == 10
    assert signed["primaryMeasurement"]["supportingMetricsAreTargetEvidence"] is False
    assert signed["primaryMeasurement"]["executionAuthorized"] is False
    assert "Supporting rolling workspace metrics are context only" in assistant["truthRule"]
    assert "revisionId" not in assistant
    assert assistant["completionLifecycle"]["status"] == signed["completionLifecycle"]["status"] == "verified_behind_pace"
    assert assistant["completionLifecycle"]["executionAuthorized"] is False
    assert "revisionId" not in assistant["completionLifecycle"]


def test_explicit_target_currency_does_not_infer_from_dollar_sign_or_baseline(monkeypatch):
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    def baseline(*_a, **_k):
        return {"value": 50, "currency": "CAD", "status": "verified"}
    monkeypatch.setattr(composer, "_baseline", baseline)
    target = composer.build_objective_contract(None, ORG, "Increase won revenue to USD 100 next month")
    assert target["target"]["currency"] == "USD" and target["target"]["value"] == 100
    assert target["gap"] is None  # CAD baseline cannot be subtracted from USD
    unspecified = composer.build_objective_contract(None, ORG, "Increase won revenue to $100 next month")
    assert "currency" not in unspecified["target"] and unspecified["gap"] is None
    explicit = composer.build_objective_contract(None, ORG, "Increase won revenue next month",
                                                 target=100, target_currency="CAD")
    assert explicit["target"]["currency"] == "CAD" and explicit["gap"] == 50



@pytest.mark.parametrize("amount,day,credit", [(10, "2026-12-15", True),
    (10, "2026-12-13", False), (10, "2026-12-14", False), (0, "2026-12-15", False), (-10, "2026-12-15", False)])
def test_governed_revenue_measurement_rejects_historical_or_nonpositive_money(amount, day, credit):
    from app.services.play_outcome_measurement import measure_actioned_row
    db, _, result, _, _ = dated_fixture()
    db.tables["intelligence_outcome_events"] = [r for r in db.rows("intelligence_outcome_events")
                                               if r["id"] != result["id"]]
    action = db.rows("intelligence_outcome_events")[0]
    def reader(*_):
        return {"current": {"evidence": {"stage_outcome": "won", "amount": amount, "currency": "USD",
                                          "closedate": day}},
                "measurement_source": action["metadata"]["governed_receipt"]["source"]}
    for _ in range(2):
        assert not measure_actioned_row(db, ORG, action, reader=reader, now=NOW).errors
    revenues = [r for r in db.rows("intelligence_outcome_events") if r["outcome_event"] == "play_business_result"
                and r["metadata"].get("metric_key") == "won_revenue"]
    assert len([r for r in revenues if r["metadata"].get("verification_state") == "VERIFIED SUCCESS"]) == int(credit)
    learning = [r for r in db.rows("intelligence_outcome_events") if r["outcome_event"] == "business_metric_improved"
                and r["metadata"].get("metric_key") == "won_revenue"]
    assert len(learning) == int(credit)
    assert bool(pace(db)) == credit


@pytest.mark.parametrize("day,amount", [("2026-12-13", 10), ("2026-12-14", 10), ("2026-12-15", 0), ("2026-12-15", -10)])
def test_historical_invalid_financial_credit_cannot_be_reused_or_relearned(day, amount):
    from app.services.verified_play_learning import deliver_verified_play_learning
    from tests.services.test_objective_performance_intelligence import assess
    db, _, result, _, _ = dated_fixture()
    meta = {**result["metadata"], "business_effective_date": day, "delta_value": amount}
    db.table("intelligence_outcome_events").update({"metadata": meta, "after_value": amount}).eq("id", result["id"]).execute()
    assert pace(db) is None
    assert not assess(db)["performance"]
    assert deliver_verified_play_learning(db, ORG, result["id"]) == "ineligible"
    from app.services.objective_outcome_receipts import credit_objective_results
    credit = credit_objective_results(db.rows("intelligence_outcome_events"), OBJ)
    assert "won_revenue" not in credit["attributedToObjective"]


@pytest.mark.parametrize("action,expected", [("hubspot.deals.create", True), ("salesforce.opportunities.create", True),
    ("hubspot.deals.update", False), ("hubspot.deals.update_stage", False), ("salesforce.opportunities.update", False)])
def test_same_day_new_record_identity_distinct_from_existing_record_update(action, expected):
    from app.outcome_packs.monetary import governed_won_revenue_valid
    assert governed_won_revenue_valid(amount=10, baseline=0, currency="USD", business_date="2026-12-14",
        actioned_at="2026-12-14T12:00:00Z", measured_at="2026-12-15T12:00:00Z", authority_action=action) == expected


def test_objective_progress_reconciles_revenue_against_actual_verified_delta():
    from app.services.objective_outcome_receipts import credit_objective_results
    db, _, result, _, _ = dated_fixture()
    assert credit_objective_results(db.rows("intelligence_outcome_events"), OBJ)["attributedToObjective"] == {"won_revenue": 10.0}
    meta = {**result["metadata"], "delta_value": 999999}
    db.table("intelligence_outcome_events").update({"metadata": meta}).eq("id", result["id"]).execute()
    assert not credit_objective_results(db.rows("intelligence_outcome_events"), OBJ)["attributedToObjective"]


@pytest.mark.parametrize("mode,expected", [
    ("verified_failure", ["b", "a"]),
    ("positive_only", ["a", "b"]),
    ("mixed", ["a", "b"]),
    ("degraded_alternative", ["a", "b"]),
    ("qualified_rank", ["a", "b"]),
])
def test_shortfall_adjusts_real_recommendation_only_on_qualified_failure(monkeypatch, mode, expected):
    from types import SimpleNamespace

    db, contract = fixture()
    contract.update(metricKey="won_revenue", unit="currency", sourceSystem="hubspot",
                    verificationRecipe="crm-deal-progress", definition="Won revenue",
                    target={"value": 100, "currency": "USD", "period": "month", "window": {
                        "kind": "dated", "timezone": "UTC", "start": "2026-12-01", "end": "2026-12-31"}})
    db.table("goals").update({"success_metrics": {"contract": contract}}).eq("id", OBJ).execute()
    add_result(db, contract, 1, "a", won=mode == "positive_only", dated=True)
    if mode == "mixed":
        add_result(db, contract, 2, "a", won=True, dated=True)
    current = add_plan(db, contract, 99)
    db.table("goal_plans").update({"estimated_impact": {
        **current["estimated_impact"], "planned_at": NOW.isoformat()}}).eq("id", current["id"]).execute()
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    settings = SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=True)
    resources = [{"playKey": key, "name": key, "objective": key, "movesPrimary": True,
                  "status": "degraded" if mode == "degraded_alternative" and key == "b" else "ready",
                  "capabilities": [], "approvals": [], "measurement": []} for key in ("a", "b")]
    # Substitute capability discovery only. The actual recommend_plan starts
    # in stable a,b order; the real scheduler and receipt join must change it.
    def discover(*_args, **kw):
        evidence = {"a": {"decidedSamples": 5, "winRate": 1.0}} if mode == "qualified_rank" else None
        plan = composer.recommend_plan(kw["existing_contract"], resources, evidence=evidence)
        assert [s["playKey"] for s in plan["steps"]] == ["a", "b"]
        return {"contract": deepcopy(kw["existing_contract"]), "resources": resources,
                "plan": plan, "_strategy_evidence_complete": True}
    monkeypatch.setattr(composer, "plan_objective", discover)
    outcome = pace(db)
    assert outcome["status"] == "behind"
    assert outcome["failedPlayKeys"] == ([] if mode == "positive_only" else ["a"])
    assert composer.replan_due_objectives(db, org_id=ORG, now=NOW, settings=settings)["replanned"] == 1
    successor = composer.load_objective(db, ORG, OBJ)["plan"]
    assert [s["playKey"] for s in successor["proposed_steps"]] == expected
    impact = successor["estimated_impact"]
    assert impact["environmentId"] == ENV and impact["predecessorId"] == current["id"]
    adjustment = impact["strategyComparison"].get("shortfallAdaptation")
    if mode == "verified_failure":
        assert adjustment["deferredPlayKeys"] == ["a"] and adjustment["alternativePlayKeys"] == ["b"]
        assert adjustment["evidenceFingerprint"] == outcome["evidenceFingerprint"]
        assert adjustment["executionAuthorized"] is False and adjustment["causalSuperiorityEstablished"] is False
    else:
        assert adjustment is None
    assert composer.replan_due_objectives(db, org_id=ORG, now=NOW, settings=settings)["replanned"] == 0
    assert composer.load_objective(db, ORG, OBJ)["plan"]["id"] == successor["id"]


@pytest.mark.parametrize("case", ["same_source", "different_source", "wrong_recipe", "inconsistent_receipt"])
def test_confirmed_target_progress_requires_frozen_source_and_receipt(case):
    db, contract, _, _, _ = dated_fixture()
    current = composer.load_objective(db, ORG, OBJ)["plan"]
    from tests.services.test_objective_performance_intelligence import REVIEWER
    receipt = {"target": deepcopy(contract["target"]), "environmentId": ENV,
               "actorId": REVIEWER, "revisionId": current["id"],
               "executionAuthorized": False, "evidenceFingerprint": "a"*64}
    contract.update(targetConfirmation=receipt, confirmedBy=REVIEWER)
    if case == "different_source":
        # The original HubSpot receipt is genuinely qualified under the
        # historical plan, but the confirmed target now names Salesforce.
        contract.update(sourceSystem="salesforce", verificationRecipe="salesforce-opportunity-progress")
    elif case == "wrong_recipe":
        contract.update(verificationRecipe="salesforce-opportunity-progress")
    db.table("goals").update({"success_metrics": {"contract": contract}}).eq("id", OBJ).execute()
    impact = {**current["estimated_impact"], "targetConfirmation": receipt}
    if case == "inconsistent_receipt":
        impact["targetConfirmation"] = {**receipt, "evidenceFingerprint": "b"*64}
    db.table("goal_plans").update({"estimated_impact": impact}).eq("id", current["id"]).execute()
    outcome = pace(db)
    if case == "same_source":
        assert outcome["measured"] == 10 and outcome["status"] == "behind"
    else:
        assert outcome is None


@pytest.mark.parametrize("mode", ["in_window_loss", "historical_loss", "mixed", "qualified", "no_ready_alternative"])
def test_supporting_update_failure_adapts_review_and_records_evidence_backed_verdict(monkeypatch, mode):
    """Use the actual receipt join, scoped pace, replan and durable terminal revision.

    The selected support Play must not be promoted to a primary Play; an
    early/historical loss is not a dated shortfall. The terminal review is a
    statement about receipted contribution, not the business's entire revenue.
    """
    from types import SimpleNamespace
    db, contract = fixture()
    contract.update(metricKey="won_revenue", unit="currency", sourceSystem="hubspot",
                    verificationRecipe="crm-deal-progress", definition="Won revenue",
                    target={"value": 100, "currency": "USD", "period": "month", "window": {
                        "kind": "dated", "timezone": "UTC", "start": "2026-12-01", "end": "2026-12-31"}})
    db.table("goals").update({"success_metrics": {"contract": contract}}).eq("id", OBJ).execute()
    result, _, receipt = add_result(db, contract, 1, "a", won=False, dated=True)
    if mode == "historical_loss":
        meta = {**result["metadata"], "business_effective_date": "2026-11-30"}
        db.table("intelligence_outcome_events").update({"metadata":meta}).eq("id",result["id"]).execute()
    if mode == "mixed":
        add_result(db, contract, 2, "a", won=True, dated=True)
    current = add_plan(db, contract, 99)
    db.table("goal_plans").update({"estimated_impact": {
        **current["estimated_impact"], "planned_at": NOW.isoformat()}}).eq("id", current["id"]).execute()
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    settings = SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=True)
    resources = [{"playKey": key, "name":key, "objective":key, "movesPrimary":key == "b",
                  "status":"degraded" if mode == "no_ready_alternative" and key != "a" else "ready",
                  "capabilities":[], "approvals":[], "measurement":[]} for key in ("a","b","c")]
    def discover(*_args, **kw):
        evidence = {"a":{"decidedSamples":5,"winRate":0.2}} if mode == "qualified" else None
        plan = composer.recommend_plan(kw["existing_contract"], resources, evidence=evidence)
        return {"contract":deepcopy(kw["existing_contract"]), "resources":resources,
                "plan":plan, "_strategy_evidence_complete":True}
    monkeypatch.setattr(composer, "plan_objective", discover)
    outcome = pace(db)
    ticks = composer.replan_due_objectives(db, org_id=ORG, now=NOW, settings=settings)
    if mode == "historical_loss":
        assert outcome is None and ticks["replanned"] == 0
        assert composer.load_objective(db, ORG, OBJ)["plan"]["id"] == current["id"]
        return
    assert outcome["status"] == "behind" and outcome["failedPlayKeys"] == ["a"]
    assert ticks["replanned"] == 1
    successor = composer.load_objective(db, ORG, OBJ)["plan"]
    impact = successor["estimated_impact"]
    assert impact["reason"] == "below_target" and impact["predecessorId"] == current["id"]
    decision = impact["strategyComparison"].get("shortfallAdaptation")
    if mode != "in_window_loss":
        assert decision is None
        return
    assert [s["playKey"] for s in successor["proposed_steps"]] == ["b","c","a"]
    step = {s["playKey"]:s for s in successor["proposed_steps"]}
    assert step["a"]["movesPrimary"] is False and step["a"]["status"] == "ready"
    assert step["a"]["shortfallReview"]["disposition"] == "defer_failed_supporting_approach"
    assert step["b"]["shortfallReview"]["disposition"] == "review_unfailed_alternative"
    installs = {key: {"id": key, "operating_mode": "ACT WITH APPROVAL"} for key in "abc"}
    states = lambda plan: {r["playKey"]: r["state"] for r in composer.execution_requests(
        [{"name": s["playKey"], **s} for s in plan["proposed_steps"]], installs, OBJ)}
    assert states(current)["a"] == "runnable"
    assert states(successor) == {"a": "not_started", "b": "runnable", "c": "runnable"}
    assert decision["supportingReview"]["deferredPlayKeys"] == ["a"]
    assert decision["supportingReview"]["alternativePlayKeys"] == ["b"]
    assert decision["evidenceFingerprint"] == outcome["evidenceFingerprint"]
    assert decision["executionAuthorized"] is False and decision["causalSuperiorityEstablished"] is False
    assert composer.replan_due_objectives(db, org_id=ORG, now=NOW, settings=settings)["replanned"] == 0
    assert composer.load_objective(db, ORG, OBJ)["plan"]["id"] == successor["id"]
    close = datetime(2027,1,2,tzinfo=timezone.utc)
    assert composer.replan_due_objectives(db, org_id=ORG, now=close, settings=settings)["replanned"] == 1
    terminal = composer.load_objective(db, ORG, OBJ)["plan"]
    verdict = terminal["estimated_impact"]["datedVerdict"]
    assert verdict["verdict"] == "inconclusive" and verdict["contributionStatus"] == "missed"
    assert verdict["target"] == 100 and verdict["currency"] == "USD"
    assert verdict["evidenceFingerprint"] == outcome["evidenceFingerprint"]
    assert verdict["evidence"]["evidenceRefs"] == [{"receiptId":receipt,"resultId":result["id"]}]
    assert states(terminal)["a"] == "not_started"  # the next revision does not bring the failed Play back
    assert composer.replan_due_objectives(db, org_id=ORG, now=close, settings=settings)["replanned"] == 0
    assert composer.load_objective(db, ORG, OBJ)["plan"]["id"] == terminal["id"]


def _set_aside_objective(monkeypatch):
    """Play a failed in the window; b and c are ready. ``status`` controls availability."""
    from types import SimpleNamespace
    db, contract = fixture()
    contract.update(metricKey="won_revenue", unit="currency", sourceSystem="hubspot",
                    verificationRecipe="crm-deal-progress", definition="Won revenue",
                    target={"value": 100, "currency": "USD", "period": "month", "window": {
                        "kind": "dated", "timezone": "UTC", "start": "2026-12-01", "end": "2026-12-31"}})
    db.table("goals").update({"success_metrics": {"contract": contract}}).eq("id", OBJ).execute()
    add_result(db, contract, 1, "a", won=False, dated=True)
    current = add_plan(db, contract, 99)
    db.table("goal_plans").update({"estimated_impact": {
        **current["estimated_impact"], "planned_at": NOW.isoformat()}}).eq("id", current["id"]).execute()
    monkeypatch.setattr(composer, "_now", lambda: NOW)
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    settings = SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=True)
    status = dict.fromkeys("abc", "ready")

    def discover(*_args, **kw):
        resources = [{"playKey": k, "name": k, "objective": k, "movesPrimary": k == "b", "status": status[k],
                      "capabilities": [], "approvals": [], "measurement": []} for k in "abc"]
        return {"contract": deepcopy(kw["existing_contract"]), "resources": resources,
                "plan": composer.recommend_plan(kw["existing_contract"], resources), "_strategy_evidence_complete": True}
    monkeypatch.setattr(composer, "plan_objective", discover)

    def states():
        plan = composer.load_objective(db, ORG, OBJ)["plan"]
        installs = {k: {"id": k, "operating_mode": "ACT WITH APPROVAL"} for k in "abc"}
        return {r["playKey"]: r["state"] for r in composer.execution_requests(
            [{"name": s["playKey"], **s} for s in plan["proposed_steps"]], installs, OBJ)}

    def tick(days):
        return composer.replan_due_objectives(db, org_id=ORG, now=NOW + timedelta(days=days), settings=settings)["replanned"]
    assert tick(0) == 1 and states()["a"] == "not_started"
    return db, contract, settings, status, states, tick


@pytest.mark.parametrize("progress_readable", [True, False])
def test_an_outage_does_not_release_a_set_aside_play(monkeypatch, progress_readable):
    db, _, settings, status, states, tick = _set_aside_objective(monkeypatch)
    status["a"] = "blocked"
    composer.replan_objective(db, ORG, OBJ, environment_name="synthetic", settings=settings,
                              reason="provider_unavailable", require_workspace_binding=True)
    assert "a" not in states()
    status["a"] = "ready"
    if not progress_readable:
        monkeypatch.setattr(composer, "objective_progress", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("unreadable")))
    assert tick(8) == 1
    assert states()["a"] == "not_started"


def test_a_members_new_plan_holds_until_the_play_fails_again(monkeypatch):
    db, contract, settings, _, states, tick = _set_aside_objective(monkeypatch)
    result = composer.replan_objective(db, ORG, OBJ, environment_name="synthetic", settings=settings,
                                       reason="requested", force=True, review_actor=ACTOR)
    assert {"playKey": "a", "change": "no_longer_set_aside"} in result["changes"]
    assert states()["a"] == "runnable"
    assert tick(8) == 1 and states()["a"] == "runnable"  # the same failure does not override the member
    impact = composer.load_objective(db, ORG, OBJ)["plan"]["estimated_impact"]
    plan = {"steps": [{"playKey": k, "status": "ready", "movesPrimary": k == "b"} for k in "abc"]}
    outcome = {**pace(db), "failedResultIds": {"a": ["later failure"]}}
    assert composer._apply_dated_shortfall_review(plan, outcome, impact["releasedFailures"])
    assert composer._set_aside(next(s for s in plan["steps"] if s["playKey"] == "a"))


def test_a_set_aside_play_returns_after_a_verified_success_and_is_not_recommended():
    aside = {"playKey": "a", "name": "Play A", "movesPrimary": False, "status": "ready", "shortfallReview": {
        "disposition": "defer_failed_supporting_approach", "evidenceFingerprint": "a" * 64, "executionAuthorized": False}}
    record = {"a": {"review": aside["shortfallReview"], "failedResultIds": ["r1"]}}
    for worked, kept in (([], True), (["a"], False)):
        plan = {"steps": [{"playKey": "a"}]}
        composer._carry_set_aside(plan, {"setAside": record}, {"datedOutcome": {"successfulPlayKeys": worked}}, requested=False)
        composer._mark_set_aside(plan, plan["setAside"])
        assert composer._set_aside(plan["steps"][0]) is kept
        retained = {"steps": [deepcopy(aside)]}  # a plan that needs member review keeps its steps
        composer._carry_set_aside(retained, {"setAside": record}, {"datedOutcome": {
            "successfulPlayKeys": worked, "failedResultIds": {"a": ["r1"]}}}, requested=False)
        assert composer._set_aside(retained["steps"][0]) is kept and bool(retained["setAside"]) is kept
    for broken in ({"a": None}, {"a": {}}, {"a": {"review": aside["shortfallReview"]}}, "text"):
        plan = {"steps": [{"playKey": "a"}]}
        assert composer._carry_set_aside(plan, {"setAside": broken}, None, requested=True) == []
        assert not composer._mark_set_aside(plan, broken)
    from app.services.objective_recommendation_evidence import _plays_for_finding
    step = {"playKey": "meeting-to-opportunity", "status": "ready"}
    key = "verified_qualified_lead_increase"
    assert _plays_for_finding(key, "won_revenue", {"steps": [step]})
    assert not _plays_for_finding(key, "won_revenue", {"steps": [{**step, "shortfallReview": aside["shortfallReview"]}]})
    text = composer.summarize({"metricLabel": "Won revenue", "unit": "currency", "definition": "Won."},
                              {"constraints": [], "explanation": "Reviewed."},
                              {"steps": [aside, {"playKey": "b", "name": "Play B", "movesPrimary": False, "status": "ready"}]})
    assert "Plan: Play B." in text and "Set aside: Play A, after" in text


def test_only_an_empty_read_is_described_as_missing_data():
    assert "not enough data" in composer._research_gap({"reason": "source_has_no_records"})
    for reason in ("source_census_incomplete", "source_record_read_failed", None):
        assert "not enough data" not in composer._research_gap({"reason": reason})
