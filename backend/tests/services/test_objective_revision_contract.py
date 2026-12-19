"""Edge cases of the Objective ``revisionId`` contract (store-free).

The registered end-to-end path is in ``tests/db/test_objective_revision_handoff_pg.py``.
"""
from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID, NAMESPACE_URL, uuid5

import pytest

from app.services import objective_capability_composer as composer

GOAL, CURRENT, NEW = (str(UUID(int=i)) for i in (11, 12, 13))
STEP = {"playKey": "sla-rescue", "capabilityVendors": {"status": "freshservice"}, "approvals": []}


def _brief():
    return {"contract": {"statement": "Rescue SLA tickets", "metricKey": "sla_breaches", "target": {"value": 0, "period": "month"}},
            "resources": [], "feasibility": None, "plan": {"steps": [dict(STEP)], "unlocks": []}}


class _Store:
    def __init__(self, returned_rows):
        self.returned_rows, self.inserted = returned_rows, []

    def table(self, name):
        store = self

        class _Q:
            def insert(self, row):
                store.inserted.append((name, row))
                return self

            def execute(self):
                if name == "goals":
                    return SimpleNamespace(data=[{"id": GOAL}])
                return SimpleNamespace(data=store.returned_rows)

        return _Q()


def test_save_objective_returns_the_stored_plan_id():
    store = _Store([{"id": NEW.upper()}])
    result = composer.save_objective(store, "org", _brief(), status="active")
    assert result["revisionId"] == NEW  # canonical lowercase UUID, as inputs/confirm compares
    assert [name for name, _ in store.inserted] == ["goals", "goal_plans"]


@pytest.mark.parametrize("rows", [[], [{}], [{"id": "not-a-uuid"}]])
def test_unknown_stored_revision_is_reported_as_none_not_guessed(rows):
    assert composer.save_objective(_Store(rows), "org", _brief())["revisionId"] is None


def _goal():
    return {"id": GOAL, "objective": "Rescue SLA tickets", "success_metrics": {"contract": _brief()["contract"]},
            "plan": {"id": CURRENT, "proposed_steps": [dict(STEP)], "estimated_impact": {"revision": 3}}}


def test_replan_without_changes_returns_the_current_revision_and_stores_nothing(monkeypatch):
    store = _Store([{"id": NEW}])
    monkeypatch.setattr(composer, "load_objective", lambda *_a: _goal())
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **_k: _brief())
    result = composer.replan_objective(store, "org", GOAL)
    assert (result["changed"], result["revision"], result["revisionId"]) == (False, 3, CURRENT)
    assert store.inserted == []


def test_forced_replan_returns_the_new_revision(monkeypatch):
    expected = str(uuid5(NAMESPACE_URL, f"gravitre:objective-replan:org:{GOAL}:{CURRENT}"))
    store = _Store([{"id": expected}])
    monkeypatch.setattr(composer, "load_objective", lambda *_a: _goal())
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **_k: _brief())
    result = composer.replan_objective(store, "org", GOAL, force=True, reason="requested")
    assert (result["revision"], result["revisionId"]) == (4, expected)
    assert [name for name, _ in store.inserted] == ["goal_plans"]


def test_progress_carries_the_current_revision(monkeypatch):
    monkeypatch.setattr(composer, "load_objective", lambda *_a: {**_goal(), "planHistory": []})
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", lambda *_a, **_k: {"metrics": []})
    monkeypatch.setattr("app.plays.outcomes.list_play_business_results", lambda *_a, **_k: [])
    assert composer.objective_progress(object(), "org", GOAL)["revisionId"] == CURRENT


def test_assistant_progress_read_does_not_carry_the_revision(monkeypatch):
    """The chat/Voice read keeps its own fixed field list; the revision is for the signed-in client."""
    from app.services import objective_progress_read as read

    class _Progress(dict):
        """Every progress field the tool reads; its field list may grow without this test changing."""

        def __missing__(self, _key):
            return None

    monkeypatch.setattr(read, "_require_member", lambda *_a: None)
    monkeypatch.setattr(read, "read_objective_progress", lambda *_a: _Progress(objectiveId=GOAL, revisionId=CURRENT))
    result = read.assistant_objective_progress(object(), org_id="org", environment_name="production", actor_id=None,
                                               conversation_id="c", turn_id="t", objective_id=GOAL)
    assert result["objectiveId"] == GOAL and "revisionId" not in result


def test_replan_refuses_mismatched_insert_acknowledgement(monkeypatch):
    store = _Store([{"id": NEW}])
    monkeypatch.setattr(composer, "load_objective", lambda *_a: _goal())
    monkeypatch.setattr(composer, "plan_objective", lambda *_a, **_k: _brief())
    assert composer.replan_objective(store, "org", GOAL, force=True) is None


def test_concurrent_replan_collision_cannot_claim_another_writers_revision():
    from unittest.mock import MagicMock
    from postgrest.exceptions import APIError
    store = MagicMock()
    store.table.return_value.insert.return_value.execute.side_effect = APIError({"code": "23505", "message": "duplicate"})
    assert composer._save_plan(store, "org", GOAL, _brief(), revision=4, reason="scheduled",
                               predecessor=CURRENT) is None


@pytest.mark.asyncio
async def test_execution_pins_normal_revision_and_stops_siblings_on_replan(monkeypatch):
    from app.routers import goals, plays
    from app.services import objective_execution_scope as scope

    goal = {**_goal(), "status": "active"}
    requests = [{"playKey": key, "installationId": key, "state": "runnable", "capabilityVendors": {}}
                for key in ("first", "second")]
    calls = []
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: object())
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr(scope, "objective_environment_id", lambda *_: "workspace")
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: {"playInstallations": {}})
    monkeypatch.setattr(composer, "execution_requests", lambda *_: requests)
    monkeypatch.setattr(scope, "objective_claims", lambda **_: [object(), object()])

    async def run_play(key, *_a, **_k):
        calls.append(key)
        goal["plan"] = {**goal["plan"], "id": NEW}
        return {"playRunId": "accepted", "status": "awaiting_approval",
                "executionAuthority": "canonical_workflow_runtime", "workflowRuns": [{"runId": "canonical"}]}

    monkeypatch.setattr(plays, "_run_play", run_play)
    result = await goals._execute_objective(GOAL, ({"user_id": "member"}, "org", "member"), "synthetic",
                                            None, None, None, goals.ObjectiveExecuteRequest(revisionId=CURRENT))
    assert calls == ["first"]
    assert result["started"] == ["first"]
    assert [s["state"] for s in result["steps"]] == ["started", "not_started"]
    assert result["steps"][0]["runStatus"] == "awaiting_approval"
    assert "revision or workspace changed" in result["steps"][1]["reason"]


@pytest.mark.asyncio
async def test_stale_normal_revision_refused_before_dispatch(monkeypatch):
    from app.routers import goals
    from app.services import objective_execution_scope as scope
    from fastapi import HTTPException

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: object())
    monkeypatch.setattr(composer, "load_objective", lambda *_: {**_goal(), "status": "active"})
    monkeypatch.setattr(scope, "objective_environment_id", lambda *_: "workspace")
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: pytest.fail("Stale revision reached Play bindings"))
    with pytest.raises(HTTPException) as denied:
        await goals._execute_objective(GOAL, ({"user_id": "member"}, "org", "member"), "synthetic",
                                       None, None, None, goals.ObjectiveExecuteRequest(revisionId=NEW))
    assert denied.value.status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["paused", "completed", "cancelled"])
async def test_inactive_objective_cannot_dispatch(state, monkeypatch):
    from app.routers import goals
    from app.services import objective_execution_scope as scope
    from fastapi import HTTPException

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: object())
    monkeypatch.setattr(composer, "load_objective", lambda *_: {**_goal(), "status": state})
    monkeypatch.setattr(scope, "objective_environment_id", lambda *_: "workspace")
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: pytest.fail("Inactive goal reached Play bindings"))
    with pytest.raises(HTTPException) as denied:
        await goals._execute_objective(GOAL, ({"user_id": "member"}, "org", "member"), "synthetic", None, None, None, None)
    assert denied.value.status_code == 409

@pytest.mark.parametrize("current_currency,target_currency,baseline_currency,remaining,change", [
    ("CAD", "CAD", "CAD", 100.0, 50.0),
    ("USD", "CAD", "CAD", None, None),
    ("CAD", None, "CAD", None, 50.0),
    ("CAD", "CAD", None, 100.0, None),
    (None, "CAD", "CAD", None, None),
])
def test_revenue_progress_only_compares_matching_currencies(
    monkeypatch, current_currency, target_currency, baseline_currency, remaining, change,
):
    goal = _goal()
    contract = goal["success_metrics"]["contract"]
    contract.update(metricKey="won_revenue", unit="currency", direction="increase",
                    target={"value": 200, "period": "month", "currency": target_currency},
                    baseline={"value": 50, "basis": "ledger_value", "currency": baseline_currency})
    monkeypatch.setattr(composer, "load_objective", lambda *_a: goal)
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                        lambda *_a, **_k: {"metrics": [{"metricKey": "won_revenue", "unit": "currency",
                                                        "currency": current_currency, "value": 100}]})
    monkeypatch.setattr("app.plays.outcomes.list_play_business_results", lambda *_a, **_k: [])
    result = composer.objective_progress(object(), "org", GOAL)
    assert (result["remaining"], result["changeFromBaseline"]) == (remaining, change)
    assert (result["currentCurrency"], result["targetCurrency"]) == (current_currency, target_currency)


# --- Recovered from historical PR #611 (e2e6c84f), CH-70 ---
# tests/master_qa/test_objective_execution_truth.py, adapted to development's
# execute signature: a Play response is a start only with a canonical run receipt.


class _GoalWrites:
    def __init__(self):
        self.updates, self.filters = [], []

    def table(self, name):
        assert name == "goals"
        return self

    def update(self, payload):
        self.updates.append(payload)
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def execute(self):
        return SimpleNamespace(data=[{"id": GOAL}])


_RECEIPT = {"playRunId": "play-1", "status": "awaiting_approval",
            "executionAuthority": "canonical_workflow_runtime",
            "workflowRuns": [{"workflowId": "workflow-1", "runId": "run-1"}]}


@pytest.mark.asyncio
@pytest.mark.parametrize("behavior,play_result", [
    ("started", _RECEIPT),
    ("no_run_receipt", {**_RECEIPT, "workflowRuns": []}),
    ("blank_run_id", {**_RECEIPT, "workflowRuns": [{"workflowId": "workflow-1", "runId": " "}]}),
    ("other_authority", {**_RECEIPT, "executionAuthority": "legacy_runner"}),
    ("unaccepted_status", {**_RECEIPT, "status": "completed"}),
    ("no_play_run", {**_RECEIPT, "playRunId": ""}),
    ("denied_dispatch", None),
    ("blocked_request", _RECEIPT),
])
async def test_draft_objective_becomes_active_only_on_a_canonical_run_receipt(monkeypatch, behavior, play_result):
    from fastapi import HTTPException

    from app.routers import goals, plays
    from app.services import objective_execution_scope as scope

    writes = _GoalWrites()
    requests = [{"playKey": "first", "installationId": "first", "capabilityVendors": {},
                 "state": "blocked" if behavior == "blocked_request" else "runnable"}]
    calls = []
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: writes)
    monkeypatch.setattr(composer, "load_objective", lambda *_: {**_goal(), "status": "draft"})
    monkeypatch.setattr(scope, "objective_environment_id", lambda *_: "workspace")
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: {"playInstallations": {}})
    monkeypatch.setattr(composer, "execution_requests", lambda *_: requests)
    monkeypatch.setattr(scope, "objective_claims", lambda **_: [object()])

    async def run_play(key, *_a, **_k):
        calls.append(key)
        if play_result is None:
            raise HTTPException(status_code=409, detail="Approval or connector readiness missing")
        return dict(play_result)

    monkeypatch.setattr(plays, "_run_play", run_play)
    result = await goals._execute_objective(GOAL, ({"user_id": "member"}, "org", "member"), "synthetic",
                                            None, None, None, goals.ObjectiveExecuteRequest(revisionId=CURRENT))
    assert calls == ([] if behavior == "blocked_request" else ["first"])
    if behavior == "started":
        assert result["started"] == ["first"]
        assert result["steps"][0]["state"] == "started"
        assert writes.updates == [{"status": "active"}]
        assert writes.filters == [("id", GOAL), ("org_id", "org"), ("status", "draft")]
        return
    assert result["started"] == []
    assert all(step["state"] != "started" for step in result["steps"])
    assert writes.updates == [] and writes.filters == []
    if behavior == "denied_dispatch":
        assert result["steps"][0]["reason"] == "Approval or connector readiness missing"
    elif behavior != "blocked_request":
        assert result["steps"][0]["reason"] == "No verified canonical workflow run was started"
