from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.outcome_packs.memory_store import MemoryStore
from app.plays.verification import SourceVerificationEvidence, record_source_verified_play_result
from app.services import objective_performance_intelligence as perf
from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
from app.services.objective_execution_scope import objective_claims
from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.objective_performance_identity import performance_contract_identity
from app.services.play_outcome_measurement import claim_key
from tests.services.test_objective_strategic_portfolio import goal, uid

ORG, ENV, ACTOR, REVIEWER, OBJ, CONN = [uid(n) for n in range(1000, 1006)]
NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)
ACTION = "freshservice.tickets.update_status"
METRIC = "tickets_rescued"


def fixture():
    db = MemoryStore()
    db.table("environments").insert({"id": ENV, "org_id": ORG, "name": "synthetic", "is_active": True}).execute()
    row = goal(1, org=ORG, workspace=ENV)
    row.update(id=OBJ, department="support")
    row.pop("plan")
    contract = row["success_metrics"]["contract"]
    contract.update(metricKey=METRIC, definition="Tickets rescued", sourceSystem="freshservice",
                    verificationRecipe="freshservice-ticket-resolution", definitionSource="platform")
    db.table("goals").insert(row).execute()
    return db, contract


def add_plan(db, contract, n, *, scoped=True):
    plan = {"id": uid(2000+n), "org_id": ORG, "goal_id": OBJ,
            "created_at": (NOW-timedelta(days=50)+timedelta(seconds=n)).isoformat(),
            "estimated_impact": {"environmentId": ENV, "revision": n,
                                 **({"performanceContractId": performance_contract_identity(contract)} if scoped else {})},
            "proposed_steps": [{"playKey": k, "status": "ready", "movesPrimary": True} for k in ("a", "b")]}
    db.table("goal_plans").insert(plan).execute()
    return plan


def add_result(db, contract, n, play_key="a", won=True, *, legacy=False, old_parent=False, dated=False):
    plan = add_plan(db, contract, n, scoped=not legacy)
    action = "hubspot.deals.update" if dated else ACTION
    system, record_type, recipe = ("hubspot", "deal", "crm-deal-progress") if dated else ("freshservice", "ticket", "freshservice-ticket-resolution")
    metric, unit = ("won_revenue", "currency") if dated else (METRIC, "count")
    run_id, receipt_id, action_id, installation = (uid(n*10+i+10000) for i in range(4))
    claim = objective_claims(org_id=ORG, environment_id=ENV, actor_id=ACTOR, objective_id=OBJ,
                             plan=plan, requests=[{"playKey": play_key}], key=None)[0]
    acted = NOW-timedelta(days=35 if old_parent else 2)
    db.table("play_runs").insert({"started_at": (acted-timedelta(minutes=5)).isoformat(), "id": claim.run_id, "org_id": ORG, "play_key": play_key,
        "created_by": ACTOR, "installation_id": installation, "workflow_run_ids": [run_id],
        "metadata": {"objective_id": OBJ, "objective_execution": claim.marker(),
                     "execution_authority": "canonical_workflow_runtime"}}).execute()
    db.table("workflow_runs").insert({"id": run_id, "org_id": ORG, "environment": "synthetic", "environment_id": ENV,
        "created_at": (acted-timedelta(minutes=4)).isoformat(), "completed_at": acted.isoformat(),
        "status": "completed", "triggered_by": ACTOR, "approval_status": "approved", "required_approvals": 1,
        "parameters": {"_core_objective_environment": ENV, "play": {"run_id": claim.run_id, "key": play_key,
                      "installation_id": installation, "objective_id": OBJ, "execution_authority": "canonical_workflow_runtime"}}}).execute()
    db.table("run_approvals").insert({"org_id": ORG, "run_id": run_id, "approver_id": REVIEWER, "status": "approved",
                                     "created_at": (acted-timedelta(minutes=2)).isoformat()}).execute()
    record = str(5000+n)
    source = {"connector_id": CONN, "environment": "synthetic", "account": "test-account", "record_id": record}
    db.table("write_invoke_idempotency").insert({"id": receipt_id, "org_id": ORG, "authority_run_id": run_id,
        "invoke_action": action, "status": "completed", "claim_generation": 1, "dispatch_claim_generation": 1,
        "dispatch_committed_at": (acted-timedelta(minutes=1)).isoformat(), "connector_id": CONN,
        "original_args": {"connector_id": CONN, ("deal_id" if dated else "ticket_id"): record, RECEIPT_SOURCE_ARG: source}}).execute()
    receipt = committed_run_receipt(db, ORG, run_id, action)
    assert receipt["source"] == source
    db.table("intelligence_outcome_events").insert({"id": action_id, "org_id": ORG, "outcome_event": "play_business_result",
        "workflow_run_id": run_id, "created_at": acted.isoformat(), "metadata": {"verification_state": "ACTIONED",
        "objective_id": OBJ, "objective_environment_id": ENV, "play_key": play_key, "play_version": "1",
        "governed_receipt": receipt, "source_record_candidates": [{"recipe_key": recipe,
        "system": system, "record_type": record_type, "record_id": record}]}}).execute()
    ck = claim_key(metric, system, record_type, record)
    result = record_source_verified_play_result(db, org_id=ORG, actioned_outcome_id=action_id,
        evidence=SourceVerificationEvidence(system=system, record_type=record_type, record_id=record,
            method="service_desk_ticket_reread", observed_at=(NOW-timedelta(hours=1)).isoformat(),
            baseline_value=0, result_value=(10 if dated else 1) if won else 0, outcome_type="business_metric", metric_key=metric, unit=unit,
            currency="USD" if dated else None, business_effective_date="2026-12-15" if dated else None),
        success=won, extra_metadata={"objective_id": OBJ, "governed_receipt": receipt, "measurement_source": source,
                                    "claim_key": ck, "decision_key": f"{action_id}|{ck}", "counted_in_total": won,
                                    **({"recipe_key": recipe} if dated else {})})
    # The writer's storage creation time is host-dependent; pin fixture clock only.
    db.table("intelligence_outcome_events").update({"created_at": (NOW-timedelta(hours=1)).isoformat()}).eq("id", result["id"]).execute()
    return result, run_id, receipt_id


def assess(db):
    return perf.performance_intelligence(db, ORG, "synthetic", now=NOW)


def test_canonical_receipt_join_and_calibrated_intervention():
    db, contract = fixture()
    for n in range(1, 11):
        add_result(db, contract, n, "a" if n <= 5 else "b", won=n <= 5, old_parent=n == 1)
    current = add_plan(db, contract, 99)
    result = assess(db)
    assert len(result["performance"]) == 10
    assert result["portfolioPerformance"] == [{"metricKey": METRIC, "unit": "count", "currency": None,
        "decidedReceipts": 10, "verifiedSuccesses": 5, "verifiedFailures": 5, "receiptBackedValue": 5.0,
        "valueBasis": "sum_verified_success_deltas"}]
    assert result["departmentPerformance"][0]["department"] == "support"
    recommendation, = result["interventionRecommendations"]
    assert recommendation["preferredPlay"] == "a" and recommendation["reviewPlay"] == "b"
    assert recommendation["revisionId"] == current["id"]
    assert recommendation["executionAuthorized"] is False
    assert result["causalImpactEstablished"] is False
    assert assess(db) == result  # read-only replay


@pytest.mark.parametrize("defect", ["receipt", "approval", "late_approval", "source", "revision", "workspace", "numeric", "future", "duplicate"])
def test_unproven_or_conflicting_outcomes_do_not_earn_value(defect):
    db, contract = fixture()
    result, run, receipt = add_result(db, contract, 1)
    eid = result["id"]
    if defect == "receipt":
        db.table("write_invoke_idempotency").update({"claim_generation": 2}).eq("id", receipt).execute()
    elif defect == "approval":
        db.table("run_approvals").update({"approver_id": ACTOR}).eq("run_id", run).execute()
    elif defect == "late_approval":
        db.table("run_approvals").update({"created_at": NOW.isoformat()}).eq("run_id", run).execute()
    elif defect == "source":
        db.table("intelligence_outcome_events").update({"metadata": {**result["metadata"], "measurement_source": {"record_id": "x"}}}).eq("id", eid).execute()
    elif defect == "revision":
        db.table("goal_plans").update({"estimated_impact": {"environmentId": uid(999)}}).eq("id", uid(2001)).execute()
        add_plan(db, contract, 99)
    elif defect == "workspace":
        db.table("workflow_runs").update({"environment_id": uid(999)}).eq("id", run).execute()
    elif defect == "numeric":
        db.table("intelligence_outcome_events").update({"metadata": {**result["metadata"], "delta_value": True}}).eq("id", eid).execute()
    elif defect == "future":
        db.table("intelligence_outcome_events").update({"measured_at": (NOW+timedelta(days=1)).isoformat()}).eq("id", eid).execute()
    else:
        duplicate = deepcopy(db.rows("intelligence_outcome_events")[-1])
        duplicate.update(id=uid(9999), after_value=2)
        duplicate["metadata"]["delta_value"] = 2
        # Simulate corrupted historical rows not insertable under canonical claim uniqueness.
        db.tables["intelligence_outcome_events"].append(duplicate)
    report = assess(db)
    assert report["portfolioPerformance"] == []
    assert not report["interventionRecommendations"]


def test_legacy_receipts_report_value_but_cannot_calibrate_new_intervention():
    db, contract = fixture()
    for n in range(1, 11):
        add_result(db, contract, n, "a" if n <= 5 else "b", won=n <= 5, legacy=True)
    add_plan(db, contract, 99)
    result = assess(db)
    assert result["portfolioPerformance"][0]["receiptBackedValue"] == 5
    assert result["interventionRecommendations"] == []


def test_fewer_than_five_and_review_holds_block_recommendation():
    db, contract = fixture()
    for n in range(1, 9):
        add_result(db, contract, n, "a" if n <= 4 else "b", won=n <= 4)
    assert not assess(db)["interventionRecommendations"]
    # A held current revision remains reportable, never an intervention candidate.
    for n in (9, 10):
        add_result(db, contract, n, "a" if n == 9 else "b", won=n == 9)
    plan = add_plan(db, contract, 99)
    db.table("goal_plans").update({"estimated_impact": {**plan["estimated_impact"], "bindingDispatchable": False}}).eq("id", plan["id"]).execute()
    assert not assess(db)["interventionRecommendations"]


def test_route_auth_scope_and_cursor(monkeypatch):
    from app.routers import goals
    db, contract = fixture()
    add_result(db, contract, 1)
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: db)
    real = perf.performance_intelligence
    monkeypatch.setattr(perf, "performance_intelligence", lambda *a, **kw: real(*a, **{"now": NOW, **kw}))
    assert goals.get_strategic_performance(({}, ORG, "member"), "synthetic", None)["executionAuthorized"] is False
    with pytest.raises(HTTPException) as exc:
        goals.get_strategic_performance(({}, ORG, "member"), "synthetic", None, after="not-id")
    assert exc.value.status_code == 422


def test_review_lifecycle_recomputes_receipt_backed_candidate(monkeypatch):
    from app.services import strategic_opportunity_lifecycle as lifecycle
    db, contract = fixture()
    for n in range(1, 11):
        add_result(db, contract, n, "a" if n <= 5 else "b", won=n <= 5)
    add_plan(db, contract, 90)
    real = perf.performance_intelligence
    monkeypatch.setattr(perf, "performance_intelligence", lambda *a, **kw: real(*a, **{"now": NOW, **kw}))
    candidate, = assess(db)["interventionRecommendations"]
    review = lifecycle.record_review(db, ORG, "synthetic", ACTOR, candidate["opportunityId"],
                                     "prioritize_for_review", performance_range="30d")
    assert review["snapshot"]["evidence"]["performanceRange"] == "30d"
    assert lifecycle.reconcile_review(db, ORG, "synthetic", review["reviewId"])["lifecycleState"] == "review_current"
    add_plan(db, contract, 91)
    checked = lifecycle.reconcile_review(db, ORG, "synthetic", review["reviewId"])
    assert checked["lifecycleState"] == "new_evidence_requires_review"
    assert checked["executionAuthorized"] is False
    assert checked["valueObservation"]["attributedValue"] is None


def test_org_override_inhibits_advice_without_hiding_receipt_value():
    db, contract = fixture()
    for n in range(1, 11):
        add_result(db, contract, n, "a" if n <= 5 else "b", won=n <= 5)
    db.table("org_metric_definitions").insert({"org_id": ORG, "metric_key": METRIC}).execute()
    result = assess(db)
    assert result["interventionsWithheldForMetricOverrides"] == [METRIC]
    assert result["interventionRecommendations"] == []
    assert result["portfolioPerformance"][0]["receiptBackedValue"] == 5


def test_nonadditive_values_and_repeated_sources_are_not_fabricated_totals_or_samples():
    items = [{"won": True, "claimKey": "same", "aggregation": "avg", "result": value, "delta": value}
             for value in (10, 20, 30, 40, 50)]
    summary = perf._summarize(items)
    assert summary["receiptBackedValue"] == 30
    assert summary["valueBasis"] == "mean_verified_success_result"
    assert summary["historicalInterval95"] is None
    assert perf._summarize([{**r, "aggregation": "ratio"} for r in items])["receiptBackedValue"] is None
    assert perf._summarize([{**r, "won": False} for r in items])["receiptBackedValue"] is None


def test_receipt_limit_fails_entire_read(monkeypatch):
    db, contract = fixture()
    add_result(db, contract, 1)
    add_result(db, contract, 2)
    monkeypatch.setattr(perf, "MAX_RECEIPT_READS", 1)
    with pytest.raises(perf.PerformanceUnavailable, match="bounded cohort"):
        assess(db)


def test_revision_changed_during_read_withholds_value_and_advice(monkeypatch):
    db, contract = fixture()
    add_result(db, contract, 1)
    original = perf.committed_run_receipt

    def concurrent_plan(*a, **kw):
        receipt = original(*a, **kw)
        add_plan(db, contract, 99)
        return receipt

    monkeypatch.setattr(perf, "committed_run_receipt", concurrent_plan)
    result = assess(db)
    assert result["withheldChangedObjectives"] == 1
    assert result["performance"] == result["portfolioPerformance"] == result["interventionRecommendations"] == []


def test_same_metric_receipts_are_not_counted_twice_across_duplicate_claims():
    item = {"receiptId": "r1", "metricKey": METRIC, "claimKey": "one", "resultId": "a", "won": True,
            "delta": 1, "objectiveId": "goal1", "revisionId": "v1"}
    replay = {**item, "resultId": "b"}
    accepted, rejected = perf._deduplicate([item, replay])
    assert accepted == [item] and rejected == 0
    accepted, rejected = perf._deduplicate([item, {**replay, "receiptId": "r2", "objectiveId": "goal2"}])
    assert accepted == [] and rejected == 2



@pytest.mark.parametrize("defect", [None, "wrong_claim", "wrong_workspace", "wrong_approver",
                                     "late_approval", "changed_receipt", "legacy_unclaimed"])
def test_verified_learning_exact_historical_claim_without_model_attestation(defect):
    """Actual delivery can recover the original execution revision, not recommendation credit."""
    from app.services.verified_play_learning import deliver_verified_play_learning, SOURCE
    db, contract = fixture()
    result, run, receipt = add_result(db, contract, 1, won=False, dated=True)
    db.table("workflow_runs").update({"run_type": "execute"}).eq("id", run).execute()
    old_plan = uid(2001)
    # A successor is already visible; the evidence must never use its revision.
    add_plan(db, contract, 99)
    workflow = db.table("workflow_runs").select("*").eq("id", run).execute().data[0]
    params = deepcopy(workflow["parameters"])
    claim_id = params["play"]["run_id"]
    if defect == "wrong_claim":
        db.table("play_runs").update({"workflow_run_ids": [uid(900)]}).eq("id", claim_id).execute()
    elif defect == "wrong_workspace":
        db.table("goal_plans").update({"estimated_impact": {"environmentId": uid(900)}}).eq("id", old_plan).execute()
    elif defect == "wrong_approver":
        db.table("run_approvals").update({"approver_id": ACTOR}).eq("run_id", run).execute()
    elif defect == "late_approval":
        db.table("run_approvals").update({"created_at": NOW.isoformat()}).eq("run_id", run).execute()
    elif defect == "changed_receipt":
        db.table("write_invoke_idempotency").update({"claim_generation": 2}).eq("id", receipt).execute()
    elif defect == "legacy_unclaimed":
        params["play"].pop("run_id")
        db.table("workflow_runs").update({"parameters": params}).eq("id", run).execute()
    assert deliver_verified_play_learning(db, ORG, result["id"]) == "complete"
    records = db.table("strategy_performance_records").select("*").eq(
        "metadata->>verified_result_id", result["id"]).execute().data
    record, = records
    meta = record["metadata"]
    assert meta["learning_source"] == SOURCE and record["outcome_polarity"] == "loss"
    assert meta["plan_revision_id"] == (old_plan if defect is None else None)
    assert meta["governed_receipt_id"] == receipt and meta["measurement_environment_id"] == ENV
    assert not meta.get("verified_recommendation_id") and meta["decision_id"] is None
    assert result["metadata"]["governed_receipt"].get("lineage") is None
    assert deliver_verified_play_learning(db, ORG, result["id"]) == "complete"
    assert db.table("strategy_performance_records").select("*").eq(
        "metadata->>verified_result_id", result["id"]).execute().data == records


def test_verified_learning_keeps_legacy_partial_delivery_immutable():
    from app.services.verified_play_learning import deliver_verified_play_learning, SOURCE
    db, contract = fixture()
    result, run, _receipt = add_result(db, contract, 1, won=False, dated=True)
    assert deliver_verified_play_learning(db, ORG, result["id"]) == "complete"
    def rows(table):
        return db.table(table).select("*").eq("metadata->>learning_source", SOURCE).eq(
            "metadata->>verified_result_id", result["id"]).execute().data
    original = {table: rows(table) for table in ("intelligence_outcome_events",
                                                  "intelligence_learning_signals", "strategy_performance_records")}
    assert all(len(records)==1 and records[0]["metadata"]["plan_revision_id"] is None
               for records in original.values())
    # Simulate only the first two channels having been acknowledged before an upgrade.
    db.tables["strategy_performance_records"].clear()
    db.table("workflow_runs").update({"run_type": "execute"}).eq("id", run).execute()
    assert deliver_verified_play_learning(db, ORG, result["id"]) == "complete"
    # The repaired vote is the same vote; only its own (later) delivery instant differs.
    repaired = {table: rows(table) for table in original}
    assert repaired["strategy_performance_records"][0]["metadata"]["delivered_at"] > \
        original["strategy_performance_records"][0]["metadata"]["delivered_at"]
    for records in (repaired, original):
        records["strategy_performance_records"][0]["metadata"].pop("delivered_at")
    assert repaired == original
