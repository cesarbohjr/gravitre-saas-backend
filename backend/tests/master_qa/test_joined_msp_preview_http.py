"""Exercise the owner-reviewed MSP preview through the actual provider-free API."""
import httpx
import pytest
from fastapi import FastAPI

from tests.services.test_objective_capability_binding import (
    ACTOR, CONN, GOAL, ORG, OTHER, REV, SCOPE, scenario,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cut,code,expected_reads",
    [("review", 200, 1), ("no_target", 200, 0), ("stale_revision", 200, 0),
     ("wrong_client", 200, 1), ("connector_reconnected", 200, 1),
     ("wrong_environment", 404, 0), ("viewer", 403, 0)],
)
async def test_msp_preview_http_cannot_grant_dispatch(monkeypatch, scenario, cut, code, expected_reads):
    from app.routers import goals
    from app.services import objective_capability_composer

    # No full application startup, real network, or managed database. Router,
    # request validation, dependency injection, binding and serialization are live.
    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides[goals.require_org_member] = lambda: (
        {"user_id": ACTOR}, ORG, "viewer" if cut == "viewer" else "admin",
    )
    app.dependency_overrides[goals.get_environment_context] = lambda: "stage"
    app.dependency_overrides[goals.get_settings] = lambda: object()
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: scenario.client)
    monkeypatch.setattr(objective_capability_composer, "load_objective", lambda *_: scenario.goal)
    # If the route attempts approval, run claim, or plan persistence, the
    # read-only fixture exposes none of those authorities.
    if cut == "wrong_environment":
        scenario.goal["success_metrics"]["contract"]["environmentId"] = OTHER
    if cut == "wrong_client":
        scenario.ticket["client_id"] += 1
    if cut == "connector_reconnected":
        scenario.after = lambda: scenario.connector.update(updated_at="2026-12-07T00:00:01+00:00")

    request = {
        "revisionId": OTHER if cut == "stale_revision" else REV, "playKey": SCOPE.play_key,
        "action": "freshservice.tickets.update_status", "connectorId": CONN, "ticketId": 22,
    }
    if cut != "no_target":
        request["targetStatus"] = 4
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.invalid") as client:
        response = await client.post(f"/api/goals/objectives/{GOAL}/inputs/preview", json=request)
    assert response.status_code == code, response.text
    assert len(scenario.readers) == expected_reads
    assert "private canary" not in response.text
    if code != 200:
        return
    body = response.json()
    assert body["dispatchable"] is False
    assert not ({"approval", "approvalId", "runId", "digest", "seal"} & body.keys())
    if cut != "review":
        assert body["status"] == "clarification_required"
        assert "review" not in body
    else:
        assert body["status"] == "ready_for_review" and body["revisionId"] == REV
        assert body["review"] == {"action": request["action"], "connectorId": CONN,
                                  "ticketId": 22, "observedStatus": 2, "targetStatus": 4}
