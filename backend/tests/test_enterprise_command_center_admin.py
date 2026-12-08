"""STA-123/124 route policy: use the real admin dependency, not an admin stub."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

from app.auth import dependencies as auth
from app.routers import enterprise

ORG = "org-one"
FOREIGN = "org-two"
ACTOR = "actor-one"
ROUTES = [
    ("/integration-suggestions/scan", "scan_integration_suggestions",
     {"lookbackDays": 30, "usage": {}, "suggestionCount": 0, "suggestions": [],
      "scannedAt": "2026-12-06T00:00:00+00:00"}),
    ("/integration-suggestions/target/dismiss", "dismiss_integration_suggestion",
     {"id": "target", "status": "dismissed"}),
    ("/integration-health/snapshot", "record_integration_health_snapshot",
     {"snapshot": None, "health": {"score": 80}}),
]


@pytest.fixture
def role_client(monkeypatch):
    selected = {"role": None, "platform": False}
    seen = []

    def table(name):
        filters = {}

        class Query:
            def select(self, columns):
                return self

            def eq(self, key, value):
                filters[key] = value
                return self

            def limit(self, n):
                return self

            def execute(self):
                seen.append((name, filters.copy()))
                assert filters["user_id"] == ACTOR
                if name == "platform_admins":
                    return SimpleNamespace(data=[{"user_id": ACTOR}] if selected["platform"] else [])
                assert name == "organization_members"
                role = selected["role"] if filters["org_id"] == ORG else None
                return SimpleNamespace(data=[{"role": role}] if role else [])

        return Query()

    monkeypatch.setattr(auth, "_get_cached_service_client", lambda *_: SimpleNamespace(table=table))
    return selected, seen


@pytest.fixture
def web():
    app = FastAPI()
    app.include_router(enterprise.router)

    def selected_org(request: Request):
        value = request.headers.get("x-org-id", ORG)
        return None if value == "none" else value

    app.dependency_overrides[auth.get_org_context] = selected_org
    app.dependency_overrides[auth.get_current_user] = lambda: {"user_id": ACTOR}
    app.dependency_overrides[enterprise.get_settings] = lambda: SimpleNamespace()
    return app


@pytest.mark.asyncio
@pytest.mark.parametrize("path,operation,response", ROUTES)
@pytest.mark.parametrize(
    "role,org,platform,allowed",
    [
        ("admin", ORG, False, True), ("owner", ORG, False, True),
        (None, ORG, True, True), ("member", ORG, False, False),
        ("viewer", ORG, False, False), ("support_lead", ORG, False, False),
        ("admin", FOREIGN, False, False), ("admin", "none", False, False),
    ],
)
async def test_suggestion_writes_use_real_admin_policy(
    web, role_client, monkeypatch, path, operation, response, role, org, platform, allowed,
):
    selected, seen = role_client
    selected.update(role=role, platform=platform)
    write = MagicMock(return_value=response)
    client = MagicMock()
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(enterprise, operation, write)
    monkeypatch.setattr(enterprise, "shared_service_client", factory)
    async with AsyncClient(transport=ASGITransport(app=web), base_url="http://test") as http:
        reply = await http.post("/api/enterprise" + path, headers={"x-org-id": org})
    assert reply.status_code == (200 if allowed else 403), reply.text
    if allowed:
        write.assert_called_once()
        assert write.call_args.args[:2] == (client, ORG)
        expected = {"suggestion": response} if operation == "dismiss_integration_suggestion" else response
        assert reply.json() == expected
    else:
        factory.assert_not_called()
        write.assert_not_called()
    if org == FOREIGN:
        assert ("organization_members", {"org_id": FOREIGN, "user_id": ACTOR}) in seen


@pytest.mark.asyncio
async def test_dismiss_cannot_mutate_foreign_suggestion(web, role_client, monkeypatch):
    selected, _ = role_client
    selected["role"] = "admin"
    query = MagicMock()
    query.select.return_value = query
    query.eq.return_value = query
    query.limit.return_value = query
    query.execute.return_value = SimpleNamespace(data=[])
    monkeypatch.setattr(enterprise, "shared_service_client", lambda *_: SimpleNamespace(table=lambda _: query))
    async with AsyncClient(transport=ASGITransport(app=web), base_url="http://test") as http:
        reply = await http.post("/api/enterprise/integration-suggestions/foreign-id/dismiss")
    assert reply.status_code == 404, reply.text
    assert [call.args for call in query.eq.call_args_list] == [("org_id", ORG), ("id", "foreign-id")]
    query.update.assert_not_called()
