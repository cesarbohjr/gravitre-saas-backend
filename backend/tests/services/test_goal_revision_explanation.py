"""Exercise saved plan history through the shared Web and Voice progress readers."""
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.services import objective_capability_composer as composer
from app.services import objective_progress_read as read
from app.services.objective_performance_identity import performance_contract_identity

ORG, ENV, MEMBER, GOAL = (str(UUID(int=i)) for i in range(1, 5))
CONTRACT = {
    "environmentId": ENV, "metricKey": "tickets_rescued", "target": {"value": 3},
    "definitionConfirmed": True, "unit": "count", "direction": "increase",
    "definition": "Tickets rescued before SLA breach", "sourceSystem": "freshservice",
    "verificationRecipe": "freshservice-ticket-resolution",
}
FEW = "The order changed. Too few eligible outcomes remained to rank the Plays by past results. The reason for the drop is unknown."
ENOUGH = "The order changed. Enough eligible outcomes were available to use past results for ranking."
UNKNOWN = "The saved plan does not establish why it was revised."


def _brief(count):
    resources = [
        {"playKey": key, "name": key, "objective": "Rescue tickets", "status": "ready",
         "movesPrimary": True, "capabilities": [], "measurement": [], "approvals": [{"approval": "always"}]}
        for key in ("rescue", "rival")
    ]
    evidence = {
        "rescue": {"decidedSamples": count, "winRate": 0.0 if count else None,
                   "learningCandidateIds": ["private-candidate"]},
        "rival": {"decidedSamples": 0, "winRate": None},
    }
    return {"contract": CONTRACT, "_strategy_evidence_complete": True,
            "plan": composer.recommend_plan(CONTRACT, resources, evidence=evidence)}


def _replan(monkeypatch, before, after):
    store = MemoryStore()
    store.table("organization_members").insert({"org_id": ORG, "user_id": MEMBER, "role": "member"}).execute()
    store.table("environments").insert({"id": ENV, "org_id": ORG, "is_active": True, "name": "synthetic"}).execute()
    store.table("goals").insert({"id": GOAL, "org_id": ORG, "category": composer.GOAL_CATEGORY,
                                 "status": "active", "success_metrics": {"contract": CONTRACT}}).execute()
    first = composer._save_plan(store, ORG, GOAL, _brief(before), revision=1, reason="initial")
    assert first
    monkeypatch.setattr(composer, "plan_objective", lambda *a, **k: _brief(after))
    settings = SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=True)
    result = composer.replan_objective(store, ORG, GOAL, environment_name="synthetic", settings=settings,
                                       expected_revision=first, reason="requested", force=True)
    assert result["revisionId"] != first

    # Keep the real progress projection. Isolate metrics and run links from plan provenance.
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                        lambda *a, **k: {"metrics": []})
    monkeypatch.setattr("app.plays.outcomes.list_play_business_results", lambda *a, **k: [])
    monkeypatch.setattr("app.services.business_metrics_service.workspace_play_results", lambda *a, **k: [])
    monkeypatch.setattr("app.services.objective_outcome_receipts.credit_objective_results",
                        lambda *a: {"attributedToObjective": {}, "actionsAwaitingVerification": 0,
                                    "measurementsAwaitingVerification": 0, "measurementsClosedWithoutCredit": 0,
                                    "verifiedWithoutReceipt": 0})
    monkeypatch.setattr(composer, "measurement_steps", lambda steps, contract: steps)
    monkeypatch.setattr("app.services.objective_run_readback.linked_progress",
                        lambda *a: {"attributionStatus": "available"})
    return store, result["revisionId"]


def _spoken(store, environment="synthetic"):
    return read.assistant_objective_progress(store, org_id=ORG, environment_name=environment,
                                             actor_id=MEMBER, conversation_id="c", turn_id="t", objective_id=GOAL)


@pytest.mark.parametrize("before, after, message", [
    (5, 4, FEW), (5, 0, FEW), (4, 5, ENOUGH), (4, 4, "The review kept the same Play order."),
])
def test_saved_revision_reason(monkeypatch, before, after, message):
    store, current = _replan(monkeypatch, before, after)
    expected = performance_contract_identity(CONTRACT)
    rows = store.table("goal_plans").select("*").execute().data
    assert expected and len(rows) == 2
    assert all(r["estimated_impact"]["performanceContractId"] == expected for r in rows)
    for _ in range(2):
        web = read.read_objective_progress(store, ORG, "synthetic", GOAL)
        voice = _spoken(store)
        assert web["revisionId"] == current
        latest, previous = web["planHistory"]
        assert latest["explanation"] == voice["planRevisionExplanation"] == message
        assert latest["reason"] == "requested" and "explanation" not in previous
        assert not {"revisionId", "planHistory", "plan"} & voice.keys()
        assert "private-candidate" not in str(voice) and current not in str(voice)
    assert "planRevisionExplanation" not in _spoken(store, "other")
    assert len(store.table("goal_plans").select("*").execute().data) == 2


@pytest.mark.parametrize("fault", ["foreign", "broken_link", "stale", "incomplete", "blocked", "malformed", "policy", "invalid_rate", "bad_rank", "contract"])
def test_does_not_guess_a_cause(monkeypatch, fault):
    store, current = _replan(monkeypatch, 5, 4)
    rows = store.table("goal_plans").select("*").execute().data
    row = next(r for r in rows if (r["id"] != current) == (fault == "foreign"))
    impact = row["estimated_impact"]
    if fault == "foreign":
        impact["environmentId"] = str(UUID(int=88))
    elif fault == "broken_link":
        impact["predecessorId"] = str(UUID(int=99))
    elif fault == "stale":
        impact["strategyComparison"]["candidates"][0]["evidenceState"] = "stale"
    elif fault == "incomplete":
        impact["strategyComparison"].pop("candidates")
    elif fault == "blocked":
        impact["strategyComparison"]["candidates"][0]["readiness"] = "blocked"
    elif fault == "malformed":
        impact["strategyComparison"]["candidates"][0]["decidedSamples"] = True
    elif fault == "invalid_rate":
        # An invalid rate can produce "insufficient" even above the sample floor.
        impact["strategyComparison"]["candidates"][0]["decidedSamples"] = 4
        impact["strategyComparison"]["candidates"][1]["decidedSamples"] = 5
    elif fault == "bad_rank":
        impact["strategyComparison"]["candidates"][0]["rank"] = 2
    elif fault == "contract":
        other = performance_contract_identity({**CONTRACT, "target": {"value": 7}})
        assert other and other != impact["performanceContractId"]
        impact["performanceContractId"] = other
    else:
        impact["strategyComparison"]["policy"] = "different"
    store.table("goal_plans").update({"estimated_impact": impact}).eq("id", row["id"]).execute()
    web = read.read_objective_progress(store, ORG, "synthetic", GOAL)
    assert web["planHistory"][0]["explanation"] == _spoken(store).get("planRevisionExplanation") == UNKNOWN


def test_unconfirmed_revisions_have_no_comparable_contract(monkeypatch):
    monkeypatch.setitem(CONTRACT, "definitionConfirmed", False)
    store, current = _replan(monkeypatch, 5, 4)
    rows = store.table("goal_plans").select("*").execute().data
    assert len(rows) == 2 and all("performanceContractId" not in r["estimated_impact"] for r in rows)
    web = read.read_objective_progress(store, ORG, "synthetic", GOAL)
    assert web["revisionId"] == current
    assert web["planHistory"][0]["explanation"] == _spoken(store)["planRevisionExplanation"] == UNKNOWN


@pytest.mark.parametrize("fault", ["missing_current", "missing_previous", "blank", "non_string", "invalid_digest"])
def test_incomplete_contract_identity_is_uncertain(monkeypatch, fault):
    store, current = _replan(monkeypatch, 5, 4)
    for row in store.table("goal_plans").select("*").execute().data:
        impact = row["estimated_impact"]
        if fault in {"missing_current", "missing_previous"}:
            if (row["id"] == current) != (fault == "missing_current"):
                continue
            impact.pop("performanceContractId")
        else:
            impact["performanceContractId"] = {"blank": " ", "non_string": 7, "invalid_digest": "unknown"}[fault]
        store.table("goal_plans").update({"estimated_impact": impact}).eq("id", row["id"]).execute()
    web = read.read_objective_progress(store, ORG, "synthetic", GOAL)
    assert web["planHistory"][0]["explanation"] == _spoken(store)["planRevisionExplanation"] == UNKNOWN
