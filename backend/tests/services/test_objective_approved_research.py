from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services import objective_approved_research as research
from app.services import objective_capability_composer as composer
from app.services import objective_public_research as market
from app.workflows import audit


ORG, WORKSPACE, RUN, REQUESTER, REVIEWER, GOAL, REVISION, PLAY_RUN = (str(UUID(int=i)) for i in range(1, 9))
PLAY = "fixture-play"


def _subset(actual, wanted):
    return (isinstance(actual, dict) and all(_subset(actual.get(key), value) for key, value in wanted.items())
            if isinstance(wanted, dict) else actual == wanted)


class Query:
    def __init__(self, rows):
        self.rows = list(rows)

    def select(self, fields):
        return self

    def eq(self, field, value):
        self.rows = [row for row in self.rows if row.get(field) == value]
        return self

    def contains(self, field, value):
        self.rows = [row for row in self.rows if _subset(row.get(field), value)]
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


@pytest.fixture()
def approval_world(monkeypatch):
    contract = {"statement": "Raise throughput next month", "metricKey": "tickets_resolved",
                "environmentId": WORKSPACE, "target": {"period": "month"}}
    goal = {"status": "active", "plan": {"id": REVISION, "estimated_impact": {"environmentId": WORKSPACE}},
            "success_metrics": {"contract": contract, "continuation": {
                "mode": "unattended_with_approval", "actorId": REQUESTER, "environmentId": WORKSPACE,
                "definitionConfirmedBy": "auto", "consentedAt": "2026-12-10T00:00:00+00:00",
            }}}
    rows = {
        "environments": [{"id": WORKSPACE, "org_id": ORG, "name": "staging", "is_active": True}],
        "workflow_runs": [{"id": RUN, "org_id": ORG, "environment": "staging", "environment_id": WORKSPACE,
                           "status": "running", "approval_status": "approved", "run_type": "execute",
                           "triggered_by": REQUESTER, "parameters": {"_core_objective_environment": WORKSPACE,
                               "play": {"objective_id": GOAL, "run_id": PLAY_RUN, "key": PLAY}}}],
        "run_approvals": [{"org_id": ORG, "run_id": RUN, "approver_id": REVIEWER, "status": "approved"}],
        "play_runs": [{"id": PLAY_RUN, "org_id": ORG, "play_key": PLAY, "created_by": REQUESTER,
                       "workflow_run_ids": [RUN], "metadata": {"objective_id": GOAL,
                           "execution_authority": "canonical_workflow_runtime", "objective_execution": {
                               "version": 1, "environment_id": WORKSPACE, "revision": REVISION,
                           }}}],
    }
    client = SimpleNamespace(table=lambda name: Query(rows[name]))
    calls, events = [], []
    monkeypatch.setattr(research, "planning_read_context", lambda *_: SimpleNamespace(planning_environment_id=WORKSPACE))
    monkeypatch.setattr(composer, "load_objective", lambda _client, org, goal_id: goal if (org, goal_id) == (ORG, GOAL) else None)
    monkeypatch.setattr(composer, "plan_objective", lambda *args, **kwargs: calls.append((args, kwargs)) or {
        "plan": {"sourceGrounding": {"status": "ok"}}, "findingRecommendations": [{"findingKey": "supported-source"}],
    })
    monkeypatch.setattr(market, "observe_market_context", lambda *_: {"sourceOfRecord": False})
    monkeypatch.setattr(audit, "write_audit_event", lambda *args: events.append(args))
    return client, rows, goal, calls, events


def test_approved_goal_research_uses_shared_planner_and_keeps_revision(approval_world):
    client, _, goal, calls, events = approval_world
    before = deepcopy(goal)
    evidence = research.observe_approved_goal_research(client, object(), ORG, "staging", RUN, REVIEWER, object())
    assert evidence["objectiveId"] == GOAL and evidence["revisionId"] == REVISION
    assert evidence["findingRecommendations"] == [{"findingKey": "supported-source"}]
    assert len(calls) == 1 and calls[0][1]["planning_context"].planning_environment_id == WORKSPACE
    assert events[0][2:] == (REVIEWER, "objective.approved_research", "workflow_run", RUN, evidence)
    assert goal == before


@pytest.mark.parametrize("table, field, value", [
    ("workflow_runs", "status", "pending_approval"),
    ("workflow_runs", "environment_id", ORG),
    ("run_approvals", "approver_id", REQUESTER),
    ("play_runs", "workflow_run_ids", []),
])
def test_unproved_approval_or_scope_never_reads(approval_world, table, field, value):
    client, rows, _, calls, events = approval_world
    rows[table][0][field] = value
    assert research.observe_approved_goal_research(client, object(), ORG, "staging", RUN, REVIEWER, object()) is None
    assert calls == events == []
