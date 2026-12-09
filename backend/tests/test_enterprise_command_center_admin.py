"""Enterprise > Command center write routes are admin only.

Scan, dismiss and snapshot write org-wide state through the service-role
client, so they must go through ``require_admin`` like ``confirm`` does.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.auth.dependencies import require_admin
from app.main import app

ORG_ID = "org-cc-1111"

ROUTES = [
    pytest.param(
        "/api/enterprise/integration-suggestions/scan",
        "app.routers.enterprise.scan_integration_suggestions",
        {"lookback_days": 30, "usage": {}, "suggestion_count": 0, "suggestions": [], "scanned_at": "2026-12-06T00:00:00+00:00"},
        id="scan",
    ),
    pytest.param(
        "/api/enterprise/integration-suggestions/sug-1/dismiss",
        "app.routers.enterprise.dismiss_integration_suggestion",
        {"id": "sug-1", "status": "dismissed"},
        id="dismiss",
    ),
    pytest.param(
        "/api/enterprise/integration-health/snapshot",
        "app.routers.enterprise.record_integration_health_snapshot",
        {"id": "snap-1", "score": 80},
        id="snapshot",
    ),
]


def _deny_non_admin():
    raise HTTPException(status_code=403, detail="Admin role required")


@pytest.fixture
async def http_client():
    transport = ASGITransport(app=app)
    with patch("app.routers.enterprise.shared_service_client", return_value=MagicMock()):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
    app.dependency_overrides.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("path,service,_result", ROUTES)
async def test_non_admin_is_refused_before_any_write(http_client, path, service, _result):
    app.dependency_overrides[require_admin] = _deny_non_admin
    with patch(service) as write:
        response = await http_client.post(path)
    assert response.status_code == 403
    write.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("path,service,result", ROUTES)
async def test_admin_write_is_scoped_to_admin_org(http_client, path, service, result):
    app.dependency_overrides[require_admin] = lambda: ({"user_id": "admin-1"}, ORG_ID)
    with patch(service, return_value=result) as write:
        response = await http_client.post(path)
    assert response.status_code == 200
    write.assert_called_once()
    assert write.call_args.args[1] == ORG_ID
