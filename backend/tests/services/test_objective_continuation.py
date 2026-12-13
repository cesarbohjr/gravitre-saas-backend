"""Consent to unattended continuation: who may give it, what is stored, and what a forged record gets."""
import asyncio
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import goals
from app.services import objective_capability_composer as composer
from app.services import objective_continuation as continuation

ORG, ENV, ACTOR, GOAL = (str(UUID(int=i)) for i in (1, 2, 3, 4))


class _Rows:
    def __init__(self, rows): self.rows, self.filters = rows, {}
    def select(self, *_): return self
    def limit(self, *_): return self
    def eq(self, col, val):
        self.filters[col] = val
        return self
    def execute(self):
        return SimpleNamespace(data=[r for r in self.rows if all(r.get(k) == v for k, v in self.filters.items())])


def _app(monkeypatch, role, saved, scheduled, blockers=(), brief=None):
    members = [{"org_id": ORG, "user_id": ACTOR, "role": role}] if role else []
    client = SimpleNamespace(table=lambda t: _Rows(members if t == "organization_members" else []))
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)
    monkeypatch.setattr(goals, "_objective_brief",
                        lambda *_a, **_k: brief if brief is not None else {"plan": {"id": "p"}, "contract": {}})
    monkeypatch.setattr("app.services.objective_execution_scope.active_environment_id", lambda *_: ENV)

    def save(_client, org, brief, *, status, continuation=None):
        saved.append({"org": org, "status": status, "continuation": continuation, "contract": brief["contract"]})
        return {"objectiveId": GOAL}
    monkeypatch.setattr(composer, "save_objective", save)

    async def continue_objective(*args, **kwargs):
        scheduled.append((args, kwargs))
    monkeypatch.setattr(continuation, "continue_objective", continue_objective)
    if brief is None:
        monkeypatch.setattr(continuation, "auto_confirm_blockers", lambda *_a, **_k: list(blockers))
    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides.update({
        goals.get_current_user: lambda: {"user_id": ACTOR}, goals.get_org_context: lambda: ORG,
        goals.get_environment_context: lambda: "synthetic", goals.get_settings: lambda: SimpleNamespace(),
    })
    return TestClient(app)


def test_confirmed_member_consent_is_stored_and_continues_by_event(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "definitionConfirmed": True, "continuation": "unattended"})
    assert response.status_code == 200, response.text
    record, = saved
    assert record["status"] == "active"
    assert {k: record["continuation"][k] for k in ("mode", "actorId", "environmentId")} == {
        "mode": continuation.CONTINUATION_MODE, "actorId": ACTOR, "environmentId": ENV}
    assert response.json()["continuation"]["mode"] == continuation.CONTINUATION_MODE
    (args, kwargs), = scheduled
    assert args[2:] == (ORG, GOAL) and kwargs["trigger"] == "event"


def test_without_consent_nothing_is_stored_or_scheduled(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "definitionConfirmed": True})
    assert response.status_code == 200
    assert saved[0]["continuation"] is None and scheduled == []


def test_unambiguous_intake_is_confirmed_and_continued_without_the_member(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "continuation": "unattended"})
    assert response.status_code == 200
    assert saved[0]["status"] == "active" and saved[0]["contract"]["definitionConfirmed"] is True
    assert saved[0]["continuation"]["actorId"] == ACTOR and len(scheduled) == 1
    assert response.json()["continuation"]["state"] == "continuing"


def test_ambiguous_intake_stays_a_draft_and_asks(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled, blockers=["period_not_resolved"]).post(
        "/api/goals/objectives", json={"statement": "Increase sales", "continuation": "unattended"})
    assert response.status_code == 200
    assert saved[0]["status"] == "draft" and saved[0]["continuation"] is None and scheduled == []
    assert "definitionConfirmed" not in saved[0]["contract"]
    assert response.json()["continuation"] == {"state": "needs_confirmation", "reasons": ["period_not_resolved"]}


@pytest.mark.parametrize("role", ["viewer", None, "billing"])
def test_only_an_executing_member_may_consent(monkeypatch, role):
    saved, scheduled = [], []
    response = _app(monkeypatch, role, saved, scheduled).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "definitionConfirmed": True, "continuation": "unattended"})
    assert response.status_code == 403
    assert saved == [] and scheduled == []


def test_unknown_continuation_mode_is_rejected(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "admin", saved, scheduled).post("/api/goals/objectives", json={
        "statement": "x" * 10, "definitionConfirmed": True, "continuation": "autonomous_writes"})
    assert response.status_code == 422 and saved == []


# --- the stored record ----------------------------------------------------------

def _goal(**consent):
    record = {**continuation.consent_record(ACTOR, ENV), **consent}
    return {"success_metrics": {"contract": {"environmentId": ENV}, "continuation": record}}


def test_valid_record_is_consent():
    assert continuation._consent(_goal())["actorId"] == ACTOR


@pytest.mark.parametrize("forged", [{"mode": "unattended_writes"}, {"actorId": ""}, {"environmentId": str(UUID(int=9))}])
def test_altered_record_is_not_consent(forged):
    assert continuation._consent(_goal(**forged)) is None


def test_member_role_ignores_duplicates_and_absence():
    rows = [{"org_id": ORG, "user_id": ACTOR, "role": "Admin "}]
    client = SimpleNamespace(table=lambda _t: _Rows(rows))
    assert continuation.member_role(client, ORG, ACTOR) == "admin"
    assert continuation.member_role(SimpleNamespace(table=lambda _t: _Rows(rows * 2)), ORG, ACTOR) is None
    assert continuation.member_role(SimpleNamespace(table=lambda _t: _Rows([])), ORG, ACTOR) is None


def test_continuation_never_raises_and_records_failure(monkeypatch):
    recorded = []
    goal = {"status": "active", "plan": {"id": "p"}, **_goal()}
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr(continuation, "member_role", lambda *_: "member")
    monkeypatch.setattr(continuation, "_environment_name", lambda *_: "synthetic")
    monkeypatch.setattr("app.services.objective_execution_scope.active_environment_id", lambda *_: ENV)

    async def boom(*_a, **_k):
        raise RuntimeError("down")
    monkeypatch.setattr(goals, "execute_objective", boom)
    monkeypatch.setattr(continuation, "_record", lambda *a: recorded.append(a[-1]))
    result = asyncio.run(continuation.continue_objective(None, None, ORG, GOAL, trigger="schedule"))
    assert result["outcome"] == "failed" and recorded == [result]


def test_continuation_acts_only_as_the_consenting_member_with_their_current_role(monkeypatch):
    calls = []
    goal = {"status": "active", "plan": {"id": "p"}, **_goal()}
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr(continuation, "member_role", lambda *_: "member")
    monkeypatch.setattr(continuation, "_environment_name", lambda *_: "synthetic")
    monkeypatch.setattr("app.services.objective_execution_scope.active_environment_id", lambda *_: ENV)

    async def execute(objective_id, **kwargs):
        calls.append((objective_id, kwargs))
        return {"started": ["p1"], "steps": [{"playKey": "p1", "state": "started", "runStatus": "awaiting_approval"}]}
    monkeypatch.setattr(goals, "execute_objective", execute)
    monkeypatch.setattr(continuation, "_record", lambda *_a: None)
    result = asyncio.run(continuation.continue_objective(None, "s", ORG, GOAL, trigger="event"))
    (objective_id, kwargs), = calls
    assert objective_id == GOAL and kwargs["member"] == ({"user_id": ACTOR}, ORG, "member")
    assert kwargs["environment_name"] == "synthetic" and kwargs["idempotency_key"] is None and kwargs["body"] is None
    assert result["outcome"] == "started"
    assert result["steps"] == [{"playKey": "p1", "state": "started", "runStatus": "awaiting_approval"}]


# --- auto-confirm conditions ----------------------------------------------------

class _Blocks:
    def __init__(self, vendor, action="*"): self.vendor, self.action = vendor, action


def _brief(**over):
    brief = {
        "contract": {"status": "proposed", "metricKey": "won_revenue", "alternatives": [], "sourceSystem": "hubspot",
                     "target": {"period": "month"}},
        "_context": {"connected": ["hubspot"], "blocks": [],
                     "playInstallations": {"pipeline-progression": {"id": "i1", "operating_mode": "ACT WITH APPROVAL"}}},
        "plan": {"steps": [{"playKey": "pipeline-progression", "name": "Pipeline", "status": "ready"}]},
    }
    for path, value in over.items():
        node = brief
        *parents, leaf = path.split(".")
        for part in parents:
            node = node[part]
        node[leaf] = value
    return brief


def _blockers(brief, statement="Increase sales next month", period=None, metric_key=None, active=()):
    client = SimpleNamespace(table=lambda _t: _Rows(list(active)))
    return continuation.auto_confirm_blockers(client, ORG, ENV, brief, statement=statement,
                                              period=period, metric_key=metric_key)


def test_all_conditions_met_confirms():
    assert _blockers(_brief()) == []


@pytest.mark.parametrize(("over", "kwargs", "reason"), [
    ({"contract.status": "needs_metric"}, {}, "metric_not_uniquely_resolved"),
    ({"contract.alternatives": [{"metricKey": "qualified_pipeline_value"}]}, {}, "metric_not_uniquely_resolved"),
    ({}, {"statement": "Increase sales"}, "period_not_resolved"),
    ({"_context.connected": []}, {}, "metric_source_not_readable"),
    ({"_context.blocks": [_Blocks("hubspot")]}, {}, "metric_source_not_readable"),
    ({"contract.sourceSystem": None}, {}, "metric_source_not_readable"),
    ({"_context.playInstallations": {"pipeline-progression": {"id": "i1", "operating_mode": "OBSERVE"}}}, {},
     "no_play_in_act_mode"),
    ({"_context.playInstallations": {}}, {}, "no_play_in_act_mode"),
])
def test_each_unmet_condition_keeps_the_draft(over, kwargs, reason):
    assert reason in _blockers(_brief(**over), **kwargs)


def test_explicit_period_or_metric_counts_as_resolved():
    assert _blockers(_brief(), statement="Increase sales", period="month") == []
    assert _blockers(_brief(**{"contract.alternatives": [{"metricKey": "x"}]}), metric_key="won_revenue") == []


def test_conflicting_active_objective_on_same_metric_period_and_workspace():
    same = {"org_id": ORG, "category": composer.GOAL_CATEGORY, "status": "active", "success_metrics": {
        "contract": {"environmentId": ENV, "metricKey": "won_revenue", "target": {"period": "month"}}}}
    assert "conflicting_active_objective" in _blockers(_brief(), active=[same])
    other_period = {**same, "success_metrics": {"contract": {**same["success_metrics"]["contract"],
                                                             "target": {"period": "quarter"}}}}
    other_env = {**same, "success_metrics": {"contract": {**same["success_metrics"]["contract"],
                                                          "environmentId": str(UUID(int=99))}}}
    assert _blockers(_brief(), active=[other_period, other_env]) == []


def test_observe_mode_stays_exactly_as_today_through_the_route(monkeypatch):
    # Real auto-confirm: an otherwise unambiguous objective whose Play is still in
    # OBSERVE stays a draft, stores no consent and schedules nothing.
    observe = _brief(**{"_context.playInstallations": {
        "pipeline-progression": {"id": "i1", "operating_mode": "OBSERVE"}}})
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled, brief=observe).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "continuation": "unattended"})
    assert response.status_code == 200, response.text
    assert saved[0]["status"] == "draft" and saved[0]["continuation"] is None and scheduled == []
    assert "definitionConfirmed" not in saved[0]["contract"]
    assert response.json()["continuation"] == {"state": "needs_confirmation", "reasons": ["no_play_in_act_mode"]}


def test_act_mode_confirms_through_the_route(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled, brief=_brief()).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "continuation": "unattended"})
    assert response.status_code == 200, response.text
    assert saved[0]["status"] == "active" and saved[0]["contract"]["definitionConfirmed"] is True
    assert len(scheduled) == 1
