"""P27/DEC: existing objective API must report actual governed Play dispatch truth.

No parallel executor. Uses the real goals.execute_objective route and the
existing Plays delegation boundary; substitutes only org records and vendor
dispatch for deterministic, no-side-effect control tests.
"""
from __future__ import annotations

from types import SimpleNamespace
import pytest
from fastapi import HTTPException


class GoalTable:
    def __init__(self):
        self.updates = []
        self.filters = []
    def update(self, payload):
        self.updates.append(payload)
        return self
    def eq(self, k, v):
        self.filters.append((k, v))
        return self
    def execute(self):
        return SimpleNamespace(data=[{"id": "goal-1"}])


@pytest.mark.asyncio
@pytest.mark.parametrize("behavior", ["blocked_request", "denied_dispatch", "no_run_receipt", "started", "partial"])
async def test_existing_objective_execute_uses_actual_play_result_before_active(monkeypatch, behavior):
    from app.routers import goals, plays
    from app.services import objective_capability_composer as composer, objective_execution_scope as scope

    goal_table = GoalTable()
    client = SimpleNamespace(table=lambda name: goal_table)
    monkeypatch.setattr(goals, "shared_service_client", lambda *a: client)
    monkeypatch.setattr(composer, "load_objective", lambda *a: {
        "id": "goal-1", "plan": {"proposed_steps": [{"playKey": "qualified-prospecting"}], "estimated_impact": {"environmentId": "environment-1"}},
        "success_metrics": {"contract": {"environmentId": "environment-1"}},
    })
    monkeypatch.setattr(composer, "org_context", lambda *a, **kw: {"playInstallations": []})
    requests = [
        {"state": "blocked" if behavior == "blocked_request" else "runnable",
         "playKey": "qualified-prospecting",
         "installationId": "installation-1", "capabilityVendors": {}},
    ]
    if behavior == "partial":
        requests.append({"state": "runnable", "playKey": "revenue-recovery",
                         "installationId": "installation-2", "capabilityVendors": {}})
    monkeypatch.setattr(composer, "execution_requests", lambda *a: requests)
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: "environment-1")
    monkeypatch.setattr(scope, "objective_claims", lambda **kwargs: [object() for _ in kwargs["requests"]])
    calls = []

    async def controlled_play(key, body, *, member, environment_name, settings, objective_claim):
        calls.append(key)
        assert member[1] == "tenant-one"
        assert body.objective_id == "goal-1"
        if behavior == "denied_dispatch" or (behavior == "partial" and key == "revenue-recovery"):
            raise HTTPException(status_code=409, detail="Approval or connector readiness missing")
        if behavior == "no_run_receipt":
            return {"playRunId": "play-1", "status": "awaiting_approval",
                    "workflowRuns": [], "executionAuthority": "canonical_workflow_runtime"}
        return {"playRunId": "play-1", "status": "awaiting_approval",
                "executionAuthority": "canonical_workflow_runtime",
                "workflowRuns": [{"workflowId": "workflow-1", "runId": "run-1",
                                  "status": "pending_approval", "approvalRequired": True}]}

    monkeypatch.setattr(plays, "_run_play", controlled_play)
    result = await goals.execute_objective(
        "goal-1", ({"user_id": "qa-user"}, "tenant-one", "member"), "synthetic", object(),
    )
    expected = 1 if behavior in ("started", "partial") else 0
    assert len(result["started"]) == expected
    assert len(goal_table.updates) == expected
    if expected:
        assert goal_table.updates == [{"status": "active"}]
        assert result["steps"][0]["runStatus"] == "awaiting_approval"
    else:
        assert goal_table.updates == []
        assert all(item["state"] != "started" for item in result["steps"])
    if behavior in ("denied_dispatch", "partial"):
        assert any(item.get("reason") == "Approval or connector readiness missing"
                   for item in result["steps"])
    assert goal_table.filters == (
        [("id", "goal-1"), ("org_id", "tenant-one")] if expected else []
    )
    assert calls == (
        [] if behavior == "blocked_request"
        else ["qualified-prospecting", "revenue-recovery"] if behavior == "partial"
        else ["qualified-prospecting"]
    )


@pytest.mark.asyncio
async def test_missing_objective_does_not_dispatch_play_or_mutate_goals(monkeypatch):
    from app.routers import goals, plays
    from app.services import objective_capability_composer as composer

    table = GoalTable()
    monkeypatch.setattr(goals, "shared_service_client",
                        lambda *a: SimpleNamespace(table=lambda _: table))
    monkeypatch.setattr(composer, "load_objective", lambda *a: None)

    async def unauthorized(*a, **kw):
        raise AssertionError("provider execution must not be reached")
    monkeypatch.setattr(plays, "_run_play", unauthorized)
    with pytest.raises(HTTPException) as exc:
        await goals.execute_objective(
            "not-found", ({"user_id": "qa-user"}, "tenant-one", "member"), "synthetic", object(),
        )
    assert exc.value.status_code == 404
    assert table.updates == []


@pytest.mark.parametrize("kind", ["legacy", "clarification", "canonical", "wrong_workspace", "missing", "malformed"])
def test_goal_resolution_never_saves_or_dispatches(monkeypatch, kind):
    from app.routers import goals
    from app.services import goal_records, objective_capability_composer as composer, objective_execution_scope as scope

    goal_id = "00000000-0000-4000-8000-000000000010"
    member = ({"user_id": "caller"}, "caller-org", "member")
    client = object()
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)

    def lookup(actual, org, requested):
        assert (actual, org, requested) == (client, "caller-org", goal_id)
        return None if kind == "missing" else {
            "id": goal_id, "objective": "Reduce invoice cycle time",
            "category": "objective" if kind in {"canonical", "wrong_workspace"} else "finance",
        }

    monkeypatch.setattr(goal_records, "get_goal", lookup)
    monkeypatch.setattr(composer, "load_objective", lambda *_: {
        "success_metrics": {"contract": {"metricKey": "invoice_cycle_time", "environmentId": "original"}},
        "plan": {"id": goal_id, "estimated_impact": {"environmentId": "original"}},
    })

    monkeypatch.setattr(scope, "active_environment_id", lambda *_: "new" if kind == "wrong_workspace" else "original")

    def forbidden(*_args, **_kwargs):
        pytest.fail("Resolution is read-only")

    monkeypatch.setattr(composer, "save_objective", forbidden)

    def brief(body, actual, org, environment, _settings):
        assert actual is client and (org, environment) == ("caller-org", "stage")
        assert body.statement == "Reduce invoice cycle time" and body.definition_confirmed is False
        return {"plan": None if kind == "clarification" else {"steps": []}, "summary": "Needs evidence"}

    monkeypatch.setattr(goals, "_objective_brief", brief)
    args = (goals.LegacyObjectiveResolutionRequest(), member, "stage", object())
    if kind in {"missing", "malformed", "wrong_workspace"}:
        with pytest.raises(HTTPException) as refused:
            goals.resolve_goal_objective("invalid" if kind == "malformed" else goal_id, *args)
        assert refused.value.status_code == 404
    else:
        result = goals.resolve_goal_objective(goal_id, *args)
        assert result["objectiveId"] == (goal_id if kind == "canonical" else None)
        assert result["status"] == {
            "legacy": "preview", "clarification": "clarification_required", "canonical": "resolved",
        }[kind]


@pytest.mark.asyncio
async def test_objective_replay_never_starts_a_later_step(monkeypatch):
    from app.routers import goals, plays
    from app.services import objective_capability_composer as composer, objective_execution_scope as scope

    monkeypatch.setattr(goals, "shared_service_client", lambda *a: object())
    monkeypatch.setattr(composer, "load_objective", lambda *a: {"plan": {"estimated_impact": {"environmentId": "selected"}},
                          "success_metrics": {"contract": {"environmentId": "selected"}}})
    monkeypatch.setattr(composer, "org_context", lambda *a, **kw: {"playInstallations": {}})
    monkeypatch.setattr(composer, "execution_requests", lambda *a: [
        {"playKey": key, "state": "runnable", "installationId": key, "capabilityVendors": {}}
        for key in ("first", "second")
    ])
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: "selected")
    monkeypatch.setattr(scope, "objective_claims", lambda **_: [object(), object()])

    async def replay(key, *_args, **_kwargs):
        assert key == "first"
        return {"objectiveReplay": True, "playRunId": "reserved", "status": "running"}

    monkeypatch.setattr(plays, "_run_play", replay)
    result = await goals.execute_objective(
        "goal-1", ({"user_id": "caller"}, "org", "member"), "stage", object(), "request-key",
    )
    assert result["started"] == []
    assert [s["state"] for s in result["steps"]] == ["existing_execution", "not_replayed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("goal_scope,plan_scope", [(None, "active"), ("old", "old"), ("active", "old")])
async def test_objective_start_never_rebinds_legacy_or_replaced_scope(monkeypatch, goal_scope, plan_scope):
    from app.routers import goals, plays
    from app.services import objective_capability_composer as composer, objective_execution_scope as scope

    monkeypatch.setattr(goals, "shared_service_client", lambda *a: object())
    monkeypatch.setattr(composer, "load_objective", lambda *a: {
        "plan": {"estimated_impact": {"environmentId": plan_scope}},
        "success_metrics": {"contract": {"environmentId": goal_scope}},
    })
    monkeypatch.setattr(composer, "org_context", lambda *a, **kw: {"playInstallations": {}})
    monkeypatch.setattr(composer, "execution_requests", lambda *a: [{"state": "runnable"}])
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: "active")
    monkeypatch.setattr(plays, "_run_play", lambda *_a, **_kw: pytest.fail("Must not dispatch"))
    with pytest.raises(HTTPException) as blocked:
        await goals.execute_objective("goal-1", ({"user_id": "actor"}, "org", "member"), "stage", object())
    assert blocked.value.status_code == 409

@pytest.mark.parametrize("mode", ["wrong_environment", "unbound", "mixed_plan", "replaced_during_read", "same"])
def test_goal_progress_never_projects_records_outside_original_workspace(monkeypatch, mode):
    from app.routers import goals
    from app.services import objective_capability_composer as composer, objective_execution_scope as scope

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: object())
    monkeypatch.setattr(composer, "load_objective", lambda *_: {
        "success_metrics": {"contract": {"environmentId": None if mode == "unbound" else "original"}},
        "plan": {"estimated_impact": {"environmentId": "different" if mode == "mixed_plan" else "original"}},
    })
    states = iter(["other" if mode == "wrong_environment" else "original",
                   "other" if mode == "replaced_during_read" else "original"])
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: next(states))
    calls = []
    monkeypatch.setattr(composer, "objective_progress",
                        lambda *_a, **_kw: calls.append("progress") or {"objectiveId": "goal"})
    monkeypatch.setattr(scope, "objective_linked_records",
                        lambda *_a, **_kw: calls.append("links") or {"runs": []})
    if mode == "same":
        assert goals.get_objective_progress("goal", {}, "org", object(), "stage")["linkedRecords"] == {"runs": []}
    else:
        with pytest.raises(HTTPException) as refused:
            goals.get_objective_progress("goal", {}, "org", object(), "stage")
        assert refused.value.status_code == 404
    assert calls == (["progress", "links"] if mode in {"same", "replaced_during_read"} else [])
