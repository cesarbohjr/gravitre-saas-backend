"""Functional developer fixtures only. No held-out benefit scoring."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.services import objective_capability_composer as composer
from tests.services.test_objective_scheduled_replan_reconciliation import ENV, FIRST, GOAL, NOW, ORG, Store


def observation(key, wins, n):
    return {"strategyKey": "play:" + key, "segment": "objective:tickets_resolved",
            "decidedSamples": n, "winRate": round(wins / n, 4) if n else None}


@pytest.fixture
def desk(monkeypatch):
    db = Store()
    settings = SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=True)
    gates = [{"approval": "always"}]
    for step in db.goal["plan"]["proposed_steps"]:
        step.update(movesPrimary=True, approvals=deepcopy(gates))
    resources = [dict(playKey=k, name=k, objective=k, status="ready", movesPrimary=True,
                      capabilities=[], approvals=deepcopy(gates), measurement=[]) for k in ("b", "a")]
    stats = {}
    monkeypatch.setattr(composer, "load_objective", lambda *_: deepcopy(db.goal))
    monkeypatch.setattr(composer, "org_context", lambda *_, **kw: {"connected": [], "blocks": [], "webResearch": {}, "plan": {}})
    monkeypatch.setattr(composer, "discover_resources", lambda *_, **kw: resources)
    monkeypatch.setattr(composer, "compose", lambda *_: {})
    monkeypatch.setattr(composer, "assess_feasibility", lambda *_: {})
    monkeypatch.setattr(composer, "summarize", lambda *_: "")
    monkeypatch.setattr(composer, "_now", lambda: NOW)

    def read(org, metric, keys, **kw):
        assert (org, metric, set(keys)) == (ORG, db.goal["success_metrics"]["contract"]["metricKey"], {r["playKey"] for r in resources})
        assert (kw["environment_id"], kw["decision_at"]) == (ENV, NOW)
        return deepcopy(stats)

    monkeypatch.setattr(composer, "strategy_evidence", read)

    def plan():
        return composer.plan_objective(db, ORG, "", settings=settings, environment_name="synthetic",
                                       existing_contract=db.goal["success_metrics"]["contract"])["plan"]

    def replan(reason="verified_strategy_change"):
        return composer.replan_objective(db, ORG, GOAL, environment_name="synthetic", settings=settings,
                                         decision_at=NOW, reason=reason)

    return SimpleNamespace(db=db, plan=plan, replan=replan, stats=stats, settings=settings,
                           resources=resources)


@pytest.mark.parametrize("wins,other,n", [(2, 3, 6), (4, 4, 6), (1, 5, 6), (0, 4, 4), (4, 5, 5)])
@pytest.mark.parametrize("current,other_key", [("a", "b"), ("b", "a")])
def test_uncertainty_retains_saved_order_without_revision(desk, wins, other, n, current, other_key):
    if current == "b":
        desk.db.goal["plan"]["proposed_steps"].reverse()
    original = deepcopy(desk.db.goal)
    desk.stats.update({current: observation(current, wins, n), other_key: observation(other_key, other, n)})
    for _ in range(2):
        assert desk.replan() is None
        assert desk.db.goal == original and desk.db.inserts == []
        desk.resources.reverse()
    # Initial plan has no incumbent. Retain the non-learning order.
    result = desk.plan()
    assert [s["playKey"] for s in result["steps"]] == ["a", "b"]
    assert result["strategySelection"]["evidenceUsed"] is False
    assert result["strategyComparison"]["forecast"] is None


@pytest.mark.parametrize("patch", [
    {"segment": "objective:other"}, {"strategyKey": "play:other"}, {"stale": True},
    {"winRate": .99}, {"winRate": float("nan")}, {"decidedSamples": True},
])
def test_invalid_or_unrelated_history_cannot_displace_current(desk, patch):
    desk.stats.update(a=observation("a", 0, 5), b={**observation("b", 5, 5), **patch})
    assert desk.replan() is None and not desk.db.inserts
    result = desk.plan()
    assert result["steps"][0]["playKey"] == "a"
    assert not result.get("strategySelection", {}).get("evidenceUsed")


@pytest.mark.parametrize("losing,winning,n", [(0, 5, 5), (2, 18, 20)])
@pytest.mark.parametrize("current,other", [("a", "b"), ("b", "a")])
def test_supported_change_saved_once_with_approval_and_exact_evidence(desk, losing, winning, n, current, other):
    if current == "b":
        desk.db.goal["plan"]["proposed_steps"].reverse()
    desk.stats.update({current: observation(current, losing, n), other: observation(other, winning, n)})
    result = desk.replan()
    assert result["changed"] is True and result["revision"] == 2
    saved, = desk.db.inserts
    assert saved["approval_gates"] == [{"approval": "always"}] * 2
    impact = saved["estimated_impact"]
    assert impact["predecessorId"] == FIRST and impact["environmentId"] == ENV
    assert impact["strategySelection"]["decisionAt"] == NOW.isoformat()
    assert impact["strategySelection"]["evidenceUsed"] is True
    assert impact["strategyComparison"]["decisionAuthority"] == "recommendation_only"
    assert [s["playKey"] for s in saved["proposed_steps"]] == [other, current]
    assert [s["playKey"] for s in impact["strategyComparison"]["candidates"]] == [other, current]
    assert saved["proposed_steps"][0]["strategyEvidence"] == desk.stats[other]
    assert desk.replan() is None and len(desk.db.inserts) == 1
    desk.settings.objective_verified_reuse_qualification_enabled = False
    plan = desk.plan()
    assert plan["steps"][0]["playKey"] == "a" and "strategySelection" not in plan


def test_review_and_readiness_have_priority(desk):
    desk.stats.update(a=observation("a", 0, 5), b=observation("b", 5, 5))
    desk.db.goal["plan"]["estimated_impact"]["strategyReviewRequired"] = True
    assert desk.replan("scheduled")["changed"] is False
    assert desk.replan("requested") is None and not desk.db.inserts
    desk.resources[0]["status"] = "degraded"
    assert desk.plan()["steps"][0]["playKey"] == "a"


def test_measurement_delivery_remains_once_only(monkeypatch):
    from tests.services.test_nexus_dg_learning_adversarial_matrix import M, World

    world = World(monkeypatch)
    for i in range(1, 13):
        key = "a" if i <= 6 else "b"
        action, source = world.outcome(i, M + timedelta(minutes=i), won=i in (1, 2, 7, 8, 9), play=key)
    assert len(world.votes("a")) == len(world.votes("b")) == 6
    original = world.learning_rows()
    for _ in range(2):
        order, used, evidence = world.view(M + timedelta(hours=1))
        assert (order, used) == (["a", "b"], False)
        assert [evidence[k]["decidedSamples"] for k in order] == [6, 6]
        assert len(set(evidence["a"]["learningCandidateIds"] + evidence["b"]["learningCandidateIds"])) == 12
    world.measure(action, source, M + timedelta(hours=2), won=False)
    assert world.learning_rows() == original



@pytest.mark.parametrize("role", ["supporting", "advisory"])
def test_no_measured_switch_to_unmeasurable_candidate(desk, role):
    desk.stats.update(a=observation("a", 0, 5), b=observation("b", 5, 5))
    desk.resources[0]["measurementEligibility"] = role
    assert desk.plan()["steps"][0]["playKey"] == "a"
    assert desk.replan() is None


def test_lost_eligibility_does_not_perpetuate_a_prior_learning_preference(desk):
    desk.stats.update(a=observation("a", 0, 0), b=observation("b", 5, 5))
    assert desk.replan()["changed"]
    desk.stats["b"] = observation("b", 0, 0)
    # A successful empty read cannot borrow the old five votes.
    desk.replan("requested")
    assert [s["playKey"] for s in desk.db.goal["plan"]["proposed_steps"]] == ["a", "b"]
    assert not desk.db.goal["plan"]["estimated_impact"]["strategySelection"]["evidenceUsed"]



def test_cohort_loss_does_not_use_malformed_or_old_policy(desk):
    desk.stats.update(a=observation("a", 0, 0), b=observation("b", 5, 5))
    first = desk.replan()
    assert first["changed"]
    impact = desk.db.goal["plan"]["estimated_impact"]
    assert impact["strategyComparison"]["policy"] == "verified_play_wilson_retention_v1"
    desk.stats["b"] = observation("b", 4, 4)
    result = desk.replan("requested")
    assert result["changed"]
    saved = desk.db.goal["plan"]
    assert saved["estimated_impact"]["predecessorId"] == first["revisionId"]
    assert [s["playKey"] for s in saved["proposed_steps"]] == ["a", "b"]
    assert saved["estimated_impact"]["strategySelection"]["evidenceUsed"] is False
    assert saved["estimated_impact"]["strategyComparison"]["candidates"][1]["evidenceState"] == "insufficient"
    assert desk.replan("requested")["changed"] is False and len(desk.db.inserts) == 2


@pytest.mark.parametrize("remaining", [4, 0, None])
def test_third_play_losing_support_cannot_displace_qualified_incumbent(desk, remaining):
    desk.resources.append({**desk.resources[0], "playKey": "c", "name": "c", "objective": "c"})
    desk.db.goal["plan"]["proposed_steps"].append(
        {**desk.db.goal["plan"]["proposed_steps"][0], "playKey": "c"})
    desk.stats.update(a=observation("a", 0, 5), b=observation("b", 5, 5), c=observation("c", 0, 5))
    first = desk.replan()
    assert first["changed"]
    assert [s["playKey"] for s in desk.db.goal["plan"]["proposed_steps"]] == ["b", "a", "c"]
    desk.stats.update(a=observation("a", 5, 6), b=observation("b", 5, 7))
    if remaining is None:
        desk.resources.pop()
        desk.stats.pop("c")
    else:
        desk.stats["c"] = observation("c", 0, remaining)
    # A removed resource may need a revision. It cannot justify a ranking change.
    result = desk.replan("requested")
    assert result["changed"] is (remaining is None)
    assert not result["plan"]["strategySelection"]["evidenceUsed"]
    assert result["plan"]["steps"][0]["playKey"] == "b"
    assert desk.db.goal["plan"]["proposed_steps"][0]["playKey"] == "b"
    assert desk.replan() is None
    assert len(desk.db.inserts) == (2 if remaining is None else 1)


def test_unobserved_incumbent_loses_its_basis_when_only_rival_loses_support(desk):
    desk.stats.update(a=observation("a", 0, 5), b=observation("b", 0, 0))
    assert desk.replan()["changed"]
    assert desk.db.goal["plan"]["proposed_steps"][0]["playKey"] == "b"
    desk.stats.update(a=observation("a", 0, 4))
    assert desk.replan("requested")["changed"]
    assert desk.db.goal["plan"]["proposed_steps"][0]["playKey"] == "a"


@pytest.mark.parametrize("saved_status,first", [(None, "a"), ("degraded", "a"), ("ready", "b")])
def test_retention_needs_a_previously_ready_incumbent(desk, saved_status, first):
    previous = desk.db.goal["plan"]["proposed_steps"]
    previous.reverse()
    if saved_status is None:
        previous[0].pop("status")
    else:
        previous[0]["status"] = saved_status
    desk.stats.update(a=observation("a", 0, 0), b=observation("b", 1, 2))
    result = desk.replan("requested")
    assert result["plan"]["steps"][0]["playKey"] == first
    assert result["plan"]["strategySelection"]["evidenceUsed"] is False
    assert result["plan"]["strategyComparison"]["candidates"][0]["playKey"] == first
