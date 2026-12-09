"""Read-only Goal resolver controls from the retained joined lineage."""
import pytest
from fastapi import HTTPException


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
