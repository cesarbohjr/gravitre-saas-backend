from fastapi import HTTPException
import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize(("active_environment", "expected"), [("foreign", 404), ("bound", 409)])
async def test_promoted_goal_cannot_reach_unported_dispatch_or_measurement(monkeypatch, active_environment, expected):
    from app.routers import goals, plays
    from app.services import objective_capability_composer as composer, objective_execution_scope as scope

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: object())
    monkeypatch.setattr(scope, "active_environment_id", lambda *args: active_environment)
    monkeypatch.setattr(composer, "load_objective", lambda *args: {
        "success_metrics": {"contract": {"environmentId": "bound"}, "promotion": {"revisionId": "root"}},
        "plan": {"estimated_impact": {"environmentId": "bound"}},
    })

    def unexpected(*args, **kwargs):
        pytest.fail("Unported dispatch or measurement must never be called")

    monkeypatch.setattr(plays, "_run_play", unexpected)
    monkeypatch.setattr(composer, "objective_progress", unexpected)
    with pytest.raises(HTTPException) as refusal:
        await goals.execute_objective("goal", ({"user_id": "u"}, "org", "admin"), "stage", object())
    assert refusal.value.status_code == expected
    with pytest.raises(HTTPException) as refusal:
        goals.get_objective_progress("goal", {"user_id": "u"}, "org", "stage", object())
    assert refusal.value.status_code == expected
