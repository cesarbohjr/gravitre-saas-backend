from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from app.outcome_packs.memory_store import MemoryStore
from app.services import objective_strategic_intelligence as intelligence
from app.services import strategic_opportunity_lifecycle as lifecycle
from tests.services.test_objective_strategic_portfolio import goal, uid

ORG, ENV, ACTOR, OTHER = [uid(n) for n in (1000, 1001, 1002, 1003)]
NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


@pytest.fixture
def state(monkeypatch):
    db = MemoryStore()
    db.table("environments").insert({"id": ENV, "org_id": ORG, "name": "synthetic", "is_active": True}).execute()
    row = goal(1, org=ORG, workspace=ENV)
    plan = row.pop("plan")
    db.table("goals").insert(row).execute()
    db.table("goal_plans").insert({**plan, "org_id": ORG, "goal_id": row["id"], "created_at": NOW.isoformat()}).execute()
    state = {"now": NOW, "stamp": NOW, "current": 4, "definition": "measurement-v1", "status": "verified"}
    def metrics(*_a, **_k):
        return {"metrics": [{"metricKey": "sales", "status": state["status"], "value": state["current"],
                             "unit": "count", "verifiedResultCount": 4, "latestVerifiedAt": state["stamp"].isoformat(),
                             "measurementDefinitionId": state["definition"]}]}
    monkeypatch.setattr(intelligence, "compute_business_metrics", metrics)
    monkeypatch.setattr(lifecycle, "strategic_intelligence", lambda *a, **kw:
                        intelligence.strategic_intelligence(*a, **kw, now=state["now"]))
    return db, state


def assess(db):
    return lifecycle.strategic_intelligence(db, ORG, "synthetic")


def review(db, decision="prioritize_for_review"):
    candidate = assess(db)["opportunities"][0]
    return lifecycle.record_review(db, ORG, "synthetic", ACTOR, candidate["opportunityId"], decision)


def advance(state, current):
    state.update(now=NOW + timedelta(days=1), stamp=NOW + timedelta(hours=12), current=current)


def test_save_replay_and_changed_evidence_require_review(state):
    db, signals = state
    first = review(db)
    assert first["executionAuthorized"] is False and not first["replayed"]
    assert review(db)["reviewId"] == first["reviewId"]
    assert review(db)["replayed"]
    with pytest.raises(lifecycle.ReviewConflict):
        review(db, decision="dismiss")
    assert len(db.rows(lifecycle.TABLE)) == 1
    checked = lifecycle.reconcile_review(db, ORG, "synthetic", first["reviewId"])
    assert checked["lifecycleState"] == "review_current"
    assert checked["valueObservation"]["status"] == "awaiting_new_verified_measurement"
    advance(signals, 7)
    checked = lifecycle.reconcile_review(db, ORG, "synthetic", first["reviewId"])
    assert checked["lifecycleState"] == "new_evidence_requires_review"
    assert checked["valueObservation"]["workspaceChangeTowardTarget"] == 3
    assert checked["valueObservation"]["windowsOverlap"] is True
    assert checked["valueObservation"]["attributedValue"] is None
    assert checked["valueObservation"]["causalImpactEstablished"] is False
    second = review(db)
    assert second["reviewId"] != first["reviewId"]
    assert second["snapshot"]["opportunityFamilyId"] == first["snapshot"]["opportunityFamilyId"]
    assert len(db.rows(lifecycle.TABLE)) == 2
    assert len(db.rows("goal_plans")) == 1  # review never replans or dispatches


def test_verified_target_met_is_not_causal_credit(state):
    db, signals = state
    first = review(db)
    advance(signals, 10)
    current = lifecycle.reconcile_review(db, ORG, "synthetic", first["reviewId"])
    assert current["lifecycleState"] == "target_met_observed"
    assert current["valueObservation"]["workspaceChangeTowardTarget"] == 6
    assert current["valueObservation"]["targetMetObserved"]
    assert current["valueObservation"]["attributedValue"] is None


@pytest.mark.parametrize("alter", ["definition", "contract", "missing", "same_timestamp"])
def test_incomparable_or_missing_evidence_never_closes_with_value(state, alter):
    db, signals = state
    first = review(db)
    advance(signals, 10)
    if alter == "definition":
        signals["definition"] = "changed"
    elif alter == "missing":
        signals.update(status="no_verified_evidence", current=None)
    elif alter == "same_timestamp":
        signals["stamp"] = NOW
    else:
        row = db.rows("goals")[0]
        row["success_metrics"]["contract"]["target"]["value"] = 9
        db.table("goals").update({"success_metrics": row["success_metrics"]}).eq("id", row["id"]).execute()
    result = lifecycle.reconcile_review(db, ORG, "synthetic", first["reviewId"])
    assert result["lifecycleState"] != "target_met_observed"
    assert result["valueObservation"]["workspaceChangeTowardTarget"] is None


def test_stale_request_wrong_workspace_and_scope(state):
    db, signals = state
    old = assess(db)["opportunities"][0]
    advance(signals, 5)
    with pytest.raises(lifecycle.ReviewConflict):
        lifecycle.record_review(db, ORG, "synthetic", ACTOR, old["opportunityId"], "defer")
    first = review(db)
    db.table("environments").insert({"id": OTHER, "org_id": ORG, "name": "other", "is_active": True}).execute()
    with pytest.raises(lifecycle.ReviewMissing):
        lifecycle.reconcile_review(db, ORG, "other", first["reviewId"])
    assert lifecycle.list_reviews(db, ORG, "other")["reviews"] == []
    assert len(lifecycle.list_reviews(db, ORG, "synthetic")["reviews"]) == 1
    db.table("environments").update({"is_active": False}).eq("id", ENV).execute()
    with pytest.raises(lifecycle.PortfolioUnavailable):
        lifecycle.reconcile_review(db, ORG, "synthetic", first["reviewId"])


def test_revision_change_is_new_review_not_new_authority(state):
    db, _ = state
    first = review(db)
    plan = db.rows("goal_plans")[0]
    db.table("goal_plans").insert({**plan, "id": uid(321), "created_at": (NOW + timedelta(seconds=1)).isoformat(),
                                  "estimated_impact": {**plan["estimated_impact"], "revision": 2}}).execute()
    result = lifecycle.reconcile_review(db, ORG, "synthetic", first["reviewId"])
    assert result["lifecycleState"] == "new_evidence_requires_review"
    assert result["executionAuthorized"] is False
    assert result["valueObservation"]["workspaceChangeTowardTarget"] is None


def test_route_requires_admin_and_never_accepts_client_evidence(state, monkeypatch):
    from app.routers import goals
    from pydantic import ValidationError
    db, _ = state
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: db)
    opportunity = assess(db)["opportunities"][0]["opportunityId"]
    body = goals.StrategicOpportunityReviewRequest(opportunityId=opportunity, decision="defer")
    with pytest.raises(ValidationError):
        goals.StrategicOpportunityReviewRequest(opportunityId=opportunity, decision="defer", executionAuthorized=True)
    for role in ("viewer", "member"):
        with pytest.raises(HTTPException) as exc:
            goals.create_strategic_opportunity_review(body, ({"user_id": ACTOR}, ORG, role), "synthetic", None)
        assert exc.value.status_code == 403
    result = goals.create_strategic_opportunity_review(body, ({"user_id": ACTOR}, ORG, "owner"), "synthetic", None)
    assert result["decision"] == "defer" and result["executionAuthorized"] is False
    with pytest.raises(HTTPException) as exc:
        goals.get_strategic_opportunity_review(uid(999), ({}, ORG, "member"), "synthetic", None)
    assert exc.value.status_code == 404


def test_real_workspace_ledger_to_review_to_verified_value_change():
    """No mocked synthesis or aggregation: only durable fixture rows, no provider."""
    db = MemoryStore()
    for workspace, name in ((ENV, "synthetic"), (OTHER, "foreign")):
        db.table("environments").insert({"id": workspace, "org_id": ORG, "name": name, "is_active": True}).execute()
    row = goal(1, org=ORG, workspace=ENV)
    row["success_metrics"]["contract"]["metricKey"] = "qualified_leads"
    plan = row.pop("plan")
    db.table("goals").insert(row).execute()
    db.table("goal_plans").insert({**plan, "org_id": ORG, "goal_id": row["id"]}).execute()

    def result(n, workspace, amount, *, verified=True):
        run = uid(5000+n)
        stamp = datetime.now(timezone.utc).isoformat()
        db.table("workflow_runs").insert({"id": run, "org_id": ORG,
            "environment": "synthetic" if workspace == ENV else "foreign",
            "parameters": {"_core_objective_environment": workspace, "play": {"key": "crm", "objective_id": row["id"]}}}).execute()
        db.table("intelligence_outcome_events").insert({"org_id": ORG, "outcome_event": "play_business_result",
            "workflow_run_id": run, "created_at": stamp, "measured_at": stamp,
            "metadata": {"objective_id": row["id"], "play_key": "crm", "metric_key": "qualified_leads",
                         "verification_state": "VERIFIED SUCCESS", "unit": "count", "delta_value": amount,
                         "source_of_record_verified": verified, "counted_in_total": True, "claim_key": str(n)}}).execute()

    result(1, ENV, 4)
    result(2, OTHER, 100)
    first = review(db)
    assert first["snapshot"]["evidence"]["current"] == 4
    assert first["snapshot"]["evidence"]["measurementDefinitionId"]
    result(3, ENV, 6)
    evaluated = lifecycle.reconcile_review(db, ORG, "synthetic", first["reviewId"])
    assert evaluated["lifecycleState"] == "target_met_observed"
    assert evaluated["valueObservation"]["workspaceChangeTowardTarget"] == 6
    assert evaluated["valueObservation"]["attributedValue"] is None
    result(4, ENV, 1, verified=False)
    unproven = lifecycle.reconcile_review(db, ORG, "synthetic", first["reviewId"])
    assert unproven["lifecycleState"] != "target_met_observed"
    assert unproven["valueObservation"]["workspaceChangeTowardTarget"] is None
