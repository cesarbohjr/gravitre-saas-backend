"""Offline scheduler-to-saved-revision contract, with scoped measurement evidence."""
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services import objective_capability_composer as c
from app.services.business_metrics_service import workspace_play_results

ORG, ENV, GOAL, FIRST, RUN, OTHER_RUN = [str(UUID(int=i)) for i in range(1, 7)]
NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
TARGET = {"value": 10, "requested": 10, "relative": False, "period": "month"}


def step(key):
    return {"playKey": key, "capabilityVendors": {}, "capabilityActions": {}, "approvals": [], "status": "ready"}


class Store:
    def __init__(self):
        self.goal = {"id": GOAL, "org_id": ORG, "status": "active", "objective": "Increase results",
                     "success_metrics": {"contract": {"environmentId": ENV, "metricKey": "tickets_resolved",
                                                      "target": TARGET, "baseline": {"value": 0},
                                                      "definitionConfirmed": True, "unit": "count"}},
                     "plan": {"id": FIRST, "proposed_steps": [step("a"), step("b")],
                              "estimated_impact": {"environmentId": ENV, "revision": 1,
                                                   "planned_at": NOW.isoformat()}}}
        self.inserts = []
        self.active = True

    def table(self, name):
        store = self

        class Query:
            row = None

            def select(self, *_): return self
            def eq(self, *_): return self
            def limit(self, *_): return self
            def order(self, *_): return self
            def insert(self, row):
                self.row = row
                return self

            def execute(self):
                if name == "goals":
                    return SimpleNamespace(data=[{"id": GOAL, "org_id": ORG}])
                if name == "environments":
                    return SimpleNamespace(data=[{"id": ENV, "name": "synthetic"}] if store.active else [])
                if name == "goal_plans":
                    store.inserts.append(deepcopy(self.row))
                    store.goal["plan"] = deepcopy(self.row)
                    return SimpleNamespace(data=[deepcopy(self.row)])
                raise AssertionError(name)
        return Query()


@pytest.fixture
def setup(monkeypatch):
    db = Store()
    monkeypatch.setattr(c, "_now", lambda: NOW)
    monkeypatch.setattr(c, "load_objective", lambda *_: deepcopy(db.goal))
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    progress = {"metricKey": "tickets_resolved", "period": "month", "currentStatus": "verified",
                "current": 4, "remaining": 6, "target": 10,
                "metrics": [{"metricKey": "tickets_resolved", "status": "verified", "verifiedResultCount": 4,
                             "latestVerifiedAt": NOW.isoformat(), "unit": "count", "value": 4}]}
    monkeypatch.setattr(c, "objective_progress", lambda *_, **_kw: {**progress, "revisionId": db.goal["plan"]["id"]})
    calls = []

    def plan(*_a, **kwargs):
        calls.append(kwargs)
        # Ranking boundary: four verified results leave the rival first;
        # five independently verified results reorder equally ready Plays.
        resources = [{"playKey": key, "name": key, "objective": key, "status": "ready",
                      "movesPrimary": True, "capabilities": [], "approvals": [], "measurement": {}}
                     for key in ("a", "b")]
        contract = deepcopy(kwargs["existing_contract"])
        ranked = c.recommend_plan(contract, resources, evidence={
            "b": {"decidedSamples": progress["current"], "winRate": 1.0}})
        return {"contract": contract, "plan": ranked, "resources": resources}

    monkeypatch.setattr(c, "plan_objective", plan)
    return db, progress, calls


def test_scheduled_shortfall_carries_only_same_observation_after_reload(setup):
    _, progress, _ = setup
    scope = dict(objective_id=GOAL, bound_id=ENV, revision_id=FIRST, signal="same")
    settled = dict(outcome="no_alternative", trigger="schedule", objectiveId=GOAL,
                   previousRevisionId=FIRST, environmentId=ENV, shortfallSignal="same", basedOnMeasurementId="m1")
    current = {**progress, "revisionId": FIRST}
    assert c._shortfall_lineage(settled, current, **scope) == {
        "basedOnMeasurementId": "m1", "trigger": "schedule",
        "measured": {"metricKey": "tickets_resolved", "current": 4, "remaining": 6, "target": 10},
    }
    for key in settled:
        assert c._shortfall_lineage({**settled, key: None}, current, **scope) is None, key
    assert c._shortfall_lineage(settled, {**current, "revisionId": "new"}, **scope) is None
    for key in ("shortfallSignal", "environmentId", "previousRevisionId", "objectiveId"):
        assert c._shortfall_lineage({**settled, key: "changed"}, current, **scope) is None, key


def test_fresh_verified_shortfall_replans_in_original_workspace_and_replay_is_noop(setup):
    db, progress, calls = setup
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW) == {"scanned": 1, "replanned": 1}
    assert db.goal["plan"]["estimated_impact"]["reason"] == "below_target"
    assert db.goal["plan"]["estimated_impact"]["environmentId"] == ENV
    assert calls[0]["environment_name"] == "synthetic"
    assert calls[0]["existing_contract"]["target"] == TARGET
    baseline_revision = db.goal["plan"]["id"]
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    progress.update(current=5, remaining=5)
    progress["metrics"][0].update(verifiedResultCount=5, value=5)
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 1
    assert db.goal["plan"]["id"] != baseline_revision
    assert [s["playKey"] for s in db.goal["plan"]["proposed_steps"]] == ["b", "a"]
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert len(db.inserts) == 2


@pytest.mark.parametrize("patch", [
    {"currentStatus": "no_verified_evidence"}, {"remaining": None},
    {"remaining": float("nan")}, {"remaining": True}, {"remaining": 0},
    {"metrics": []},
])
def test_unknown_or_nonshortfall_never_creates_fresh_revision(setup, patch):
    db, progress, calls = setup
    progress.update(patch)
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert not db.inserts and not calls


def test_inactive_or_reassigned_workspace_never_replans(setup):
    db, _, calls = setup
    db.active = False
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert not calls


def test_order_only_change_is_persisted_without_force(setup):
    db, progress, _ = setup
    progress["current"] = 5
    out = c.replan_objective(db, ORG, GOAL, environment_name="synthetic")
    assert out["changed"] and out["changes"] == [{"change": "ranking", "before": ["a", "b"], "after": ["b", "a"]}]
    assert len(db.inserts) == 1


def test_workspace_scope_filters_same_name_other_workspace_and_wrong_goal():
    from unittest.mock import MagicMock
    db = MagicMock()
    query = db.table.return_value.select.return_value.eq.return_value.in_.return_value
    query.execute.return_value.data = [
        {"id": RUN, "org_id": ORG, "environment": "synthetic",
         "parameters": {"_core_objective_environment": ENV, "play": {"objective_id": GOAL}}},
        {"id": OTHER_RUN, "org_id": ORG, "environment": "synthetic",
         "parameters": {"_core_objective_environment": "other", "play": {"objective_id": GOAL}}},
    ]
    own = {"id": "own", "org_id": ORG, "workflow_run_id": RUN,
           "metadata": {"objective_id": GOAL, "measurement_source": {"environment": "synthetic"}}}
    rows = [own, {**own, "workflow_run_id": OTHER_RUN}, {**own, "org_id": "other"},
            {**own, "metadata": {"objective_id": "copied"}},
            {**own, "metadata": {"objective_id": GOAL, "measurement_source": {"environment": "production"}}}]
    assert workspace_play_results(db, ORG, rows, environment_id=ENV, environment_name="synthetic") == [own]


def test_paginated_evidence_read_refuses_truncated_total():
    from app.plays.outcomes import list_play_business_results
    from unittest.mock import MagicMock
    db = MagicMock()
    query = db.table.return_value.select.return_value.eq.return_value.eq.return_value.order.return_value
    query.limit.return_value.execute.return_value.data = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    with pytest.raises(RuntimeError, match="complete evidence bound"):
        list_play_business_results(db, ORG, limit=2, max_limit=2, paginate=True)


def test_new_strategy_loss_reorders_fresh_plan_without_new_shortfall_or_replayed_revision(setup, monkeypatch):
    """The actual scheduler persists order changes even with an unchanged metric."""
    db, progress, _ = setup
    settings = SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=True)
    evidence = {"a": {"decidedSamples": 5, "winRate": 1.0},
                "b": {"decidedSamples": 5, "winRate": 0.8}}
    ready = [{"playKey": key, "name": key, "objective": key, "status": "ready",
              "movesPrimary": True, "capabilities": [], "approvals": [], "measurement": {}}
             for key in ("a", "b")]

    def planner(*_a, **kw):
        contract = deepcopy(kw["existing_contract"])
        return {"contract": contract, "resources": ready,
                "plan": c.recommend_plan(contract, ready, evidence=evidence),
                "_strategy_evidence_complete": bool(evidence)}
    monkeypatch.setattr(c, "plan_objective", planner)

    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 1
    baseline = deepcopy(db.goal["plan"])
    assert [s["playKey"] for s in baseline["proposed_steps"]] == ["a", "b"]
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 0
    # Independent negative outcome changes effectiveness, not aggregate current.
    evidence["a"] = {"decidedSamples": 7, "winRate": 5/7}
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 1
    later = deepcopy(db.goal["plan"])
    assert later["estimated_impact"]["reason"] == "verified_strategy_change"
    assert later["estimated_impact"]["shortfallSignal"] == baseline["estimated_impact"]["shortfallSignal"]
    assert later["estimated_impact"]["environmentId"] == ENV
    assert [s["playKey"] for s in later["proposed_steps"]] == ["b", "a"]
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 0
    # Outage must not revert ranking or generate a new revision.
    evidence.clear()
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 0
    assert db.goal["plan"]["id"] == later["id"]
    assert len(db.inserts) == 2
    assert progress["current"] == 4


@pytest.mark.parametrize("settings", [
    SimpleNamespace(app_env="production", objective_verified_reuse_qualification_enabled=True),
    SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=False),
])
def test_adaptive_reuse_does_not_cross_existing_qualification_boundary(setup, settings):
    db, _, calls = setup
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 1
    calls.clear()
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 0
    assert calls == []


def test_actual_planner_ledger_scheduler_and_saved_successor_share_workspace(setup, monkeypatch):
    """No mocked ranking or planner: four outcomes stay neutral, fifth changes saved order."""
    from app.services import strategy_performance_ledger as ledger
    db, progress, _ = setup
    # Restore the real planner; only connector discovery and backing data stores are fixtures.
    monkeypatch.undo()
    monkeypatch.setattr(c, "_now", lambda: NOW)
    monkeypatch.setattr(c, "load_objective", lambda *_: deepcopy(db.goal))
    monkeypatch.setattr(c, "objective_progress", lambda *_, **_kw: {**progress, "revisionId": db.goal["plan"]["id"]})
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    monkeypatch.setattr(c, "org_context", lambda *_a, **_k: {"connected": [], "blocks": [], "webResearch": {}, "plan": {}})
    resources = [{"playKey": key, "name": key, "objective": key, "status": "ready", "movesPrimary": True,
                  "capabilities": [], "approvals": [], "measurement": []} for key in ("a", "b")]
    monkeypatch.setattr(c, "discover_resources", lambda *_a, **_k: resources)
    monkeypatch.setattr(c, "compose", lambda *_a, **_k: {})
    monkeypatch.setattr(c, "assess_feasibility", lambda *_a: {})
    monkeypatch.setattr(c, "summarize", lambda *_a: "")
    settings = SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=True)
    rows = []

    def outcome(i, workspace=ENV):
        return {"id": f"row-{i:04d}", "org_id": ORG, "segment_key": "objective:tickets_resolved", "strategy_key": "play:b",
                "outcome_polarity": "win", "metadata": {"learning_source": c.VERIFIED_PLAY_RESULT_SOURCE,
                "measurement_environment": "synthetic", "measurement_environment_id": workspace,
                "governed_receipt_id": f"receipt-{i}", "verified_result_id": f"verified-{i}"}}

    class Query:
        def __init__(self): self.filters = {}
        def select(self, *_, count): assert count == "exact"; return self
        def eq(self, k, v): self.filters[k] = v; return self
        def gte(self, *_): return self
        def lte(self, *_): return self
        def order(self, *_): return self
        def limit(self, *_): return self
        def execute(self):
            def value(row, key):
                return row["metadata"].get(key.split("->>")[1]) if "->>" in key else row.get(key)
            data = sorted([r for r in rows if all(value(r, k) == v for k, v in self.filters.items())], key=lambda r: r["id"])
            return SimpleNamespace(data=data, count=len(data))

    service = ledger.StrategyPerformanceLedger.__new__(ledger.StrategyPerformanceLedger)
    service._client = lambda: SimpleNamespace(table=lambda _: Query())
    monkeypatch.setattr(ledger, "get_strategy_performance_ledger", lambda *_a: service)
    rows.extend(outcome(i) for i in range(4))
    rows.extend(outcome(i + 10, workspace="other-workspace") for i in range(5))
    rows.extend({**deepcopy(rows[0]), "id": f"replay-{i}"} for i in range(6))
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 1
    previous = deepcopy(db.goal["plan"])
    assert [s["playKey"] for s in previous["proposed_steps"]] == ["a", "b"]
    assert previous["proposed_steps"][1]["strategyEvidence"]["decidedSamples"] == 4
    rows.append(outcome(4))
    progress.update(current=5, remaining=5)
    progress["metrics"][0].update(verifiedResultCount=5, value=5)
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 1
    current = db.goal["plan"]
    assert current["id"] != previous["id"]
    assert current["estimated_impact"]["environmentId"] == ENV
    assert [s["playKey"] for s in current["proposed_steps"]] == ["b", "a"]
    assert current["proposed_steps"][0]["strategyEvidence"]["decidedSamples"] == 5
    assert db.goal["success_metrics"]["contract"]["target"] == TARGET
    rows.append({**deepcopy(rows[-1]), "id": "replay-final"})
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 0
    assert len(db.inserts) == 2


@pytest.mark.parametrize("patch", [
    {"metricKey": "different_metric"}, {"target": 100}, {"period": "year"},
    {"revisionId": "other-revision"},
])
def test_scheduler_rejects_a_shortfall_from_another_contract_or_revision(setup, monkeypatch, patch):
    db, progress, calls = setup
    monkeypatch.setattr(c, "objective_progress", lambda *_, **_kw: {
        **progress, "revisionId": db.goal["plan"]["id"], **patch})
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert not calls and not db.inserts


def test_scheduler_never_persists_a_replan_after_goal_was_paused_during_planning(setup, monkeypatch):
    db, _, _ = setup
    planner = c.plan_objective

    def pause(*args, **kwargs):
        result = planner(*args, **kwargs)
        db.goal["status"] = "paused"
        return result
    monkeypatch.setattr(c, "plan_objective", pause)
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert not db.inserts


def test_loss_only_evidence_can_adjust_order_without_claiming_unknown_progress_as_shortfall(setup, monkeypatch):
    db, progress, _ = setup
    progress.update(currentStatus="no_verified_evidence", current=None, remaining=None, metrics=[])
    settings = SimpleNamespace(app_env="test", objective_verified_reuse_qualification_enabled=True)
    resources = [{"playKey": key, "name": key, "objective": key, "status": "ready", "movesPrimary": True,
                  "capabilities": [], "approvals": [], "measurement": []} for key in ("a", "b")]
    def planner(*_a, **kw):
        contract = deepcopy(kw["existing_contract"])
        return {"contract": contract, "resources": resources,
                "plan": c.recommend_plan(contract, resources, evidence={
                    "a": {"decidedSamples": 5, "winRate": 0.0},
                    "b": {"decidedSamples": 0, "winRate": None}}),
                "_strategy_evidence_complete": True}
    monkeypatch.setattr(c, "plan_objective", planner)
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 1
    plan = db.goal["plan"]
    assert plan["estimated_impact"]["reason"] == "verified_strategy_change"
    assert "shortfallSignal" not in plan["estimated_impact"]
    assert plan["estimated_impact"]["verifiedProgress"]["current"] is None
    assert [s["playKey"] for s in plan["proposed_steps"]] == ["b", "a"]
    assert c.replan_due_objectives(db, settings=settings, org_id=ORG, now=NOW)["replanned"] == 0


@pytest.mark.parametrize("metadata", [
    {"bindingDispatchable": False}, {"capabilityInputBinding": {"version": 1}}, {"bindingParentId": FIRST},
])
def test_scheduler_preserves_confirmed_execution_inputs(setup, monkeypatch, metadata):
    db, _, calls = setup
    db.goal["plan"]["estimated_impact"].update(metadata, planned_at="2020-01-01T00:00:00+00:00")
    monkeypatch.setattr(c, "objective_progress", lambda *_, **_kw: pytest.fail("do not measure a held revision on this scheduler path"))
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW) == {"scanned": 1, "replanned": 0}
    assert not calls and not db.inserts
    assert c.replan_objective(db, ORG, GOAL, environment_name="synthetic",
                              require_workspace_binding=True, force=True) is None


def test_scenario_change_is_recorded_on_ordinary_replan(setup, monkeypatch):
    db, _, _ = setup
    db.goal["plan"]["estimated_impact"]["scenarioIntelligence"] = {"providerOutages": []}
    planner = c.plan_objective
    def changed(*args, **kwargs):
        brief = planner(*args, **kwargs)
        brief["plan"]["scenarioIntelligence"] = {"providerOutages": [{"provider": "crm", "allPrimaryPathsLost": True}]}
        return brief
    monkeypatch.setattr(c, "plan_objective", changed)
    result = c.replan_objective(db, ORG, GOAL, environment_name="synthetic")
    assert {"change": "scenario_exposure"} in result["changes"]
    assert db.goal["plan"]["estimated_impact"]["scenarioIntelligence"] == result["plan"]["scenarioIntelligence"]


def test_audience_specific_goal_never_replans_from_unfiltered_workspace_shortfall(setup):
    db, _, calls = setup
    db.goal["success_metrics"]["contract"]["constraints"] = {"geography": ["Canada"]}
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW) == {"scanned": 1, "replanned": 0}
    assert not calls and not db.inserts


def test_contradictory_shortfall_does_not_trigger_replan(setup):
    db, progress, calls = setup
    progress.update(remaining=90)
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW) == {"scanned": 1, "replanned": 0}
    assert not calls and not db.inserts


@pytest.mark.parametrize("patch", [
    {"latestVerifiedAt": "2020-01-01T00:00:00Z"}, {"latestVerifiedAt": "2099-01-01T00:00:00Z"},
    {"latestVerifiedAt": "2026-12-15"}, {"unit": "currency"}, {"value": 7},
])
def test_scheduler_refuses_incompatible_or_stale_primary_measurement(setup, patch):
    db, progress, calls = setup
    progress["metrics"][0].update(patch)
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert not calls and not db.inserts


@pytest.mark.parametrize("contract", [{"definitionConfirmed": False}, {"unit": "currency"}])
def test_scheduler_withholds_unconfirmed_or_currency_target(setup, contract):
    db, _, calls = setup
    db.goal["success_metrics"]["contract"].update(contract)
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert not calls and not db.inserts


def test_existing_shortfall_receipt_is_not_replayed_after_validation_upgrade(setup):
    import hashlib
    import json
    db, progress, calls = setup
    legacy = ["tickets_resolved", "month", 10.0, 4.0, 6.0, 4, NOW.isoformat()]
    db.goal["plan"]["estimated_impact"]["shortfallSignal"] = hashlib.sha256(
        json.dumps(legacy, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert calls == [] and db.inserts == []


def test_scheduler_preserves_existing_agent_dependencies_across_successors(setup):
    db, progress, _ = setup
    agents = [str(UUID(int=91)), str(UUID(int=92))]
    db.goal["plan"]["required_agents"] = agents
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 1
    assert db.goal["plan"]["required_agents"] == agents
    progress.update(current=5, remaining=5)
    progress["metrics"][0].update(verifiedResultCount=5, value=5)
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 1
    assert db.goal["plan"]["required_agents"] == agents
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0


def test_changed_agent_dependencies_during_replan_refuse_stale_successor(setup, monkeypatch):
    db, _, _ = setup
    db.goal["plan"]["required_agents"] = [str(UUID(int=91))]
    plan = c.plan_objective
    def changed(*a, **kw):
        brief = plan(*a, **kw)
        db.goal["plan"]["required_agents"] = [str(UUID(int=92))]
        return brief
    monkeypatch.setattr(c, "plan_objective", changed)
    assert c.replan_due_objectives(db, org_id=ORG, now=NOW)["replanned"] == 0
    assert not db.inserts
