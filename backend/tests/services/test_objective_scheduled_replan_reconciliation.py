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
                                                      "target": TARGET, "baseline": {"value": 0}}},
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
                             "latestVerifiedAt": NOW.isoformat()}]}
    monkeypatch.setattr(c, "objective_progress", lambda *_: {**progress, "revisionId": db.goal["plan"]["id"]})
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
    progress["metrics"][0]["verifiedResultCount"] = 5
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
