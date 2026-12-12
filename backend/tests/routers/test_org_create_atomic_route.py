"""POST /api/organizations creates the workspace through one database call.

The route used to write ``organizations`` and ``organization_members`` as two
PostgREST requests and never created an environment. It now calls
``create_workspace_with_owner`` once. These cases drive the registered app with
a recording stand-in for the service client; the SQL behaviour itself is proven
in tests/db/test_atomic_workspace_creation_pg.py.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user
from app.config import Settings, get_settings
from app.main import app

client = TestClient(app, raise_server_exceptions=False)
USER = {"user_id": str(uuid4()), "email": "owner@example.test"}


class APIError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class RecordingClient:
    def __init__(self, result=None, error: Exception | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.tables: list[str] = []
        self.result, self.error = result, error

    def rpc(self, name, params):
        self.calls.append((name, params))
        if self.error:
            raise self.error
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.result))

    def table(self, name):  # any direct table write would be the old, non-atomic path
        self.tables.append(name)
        raise AssertionError(f"unexpected direct table access: {name}")


def _settings() -> Settings:
    return Settings(app_env="dev", supabase_url="https://test.supabase.co", supabase_anon_key="anon-test",
                    supabase_service_role_key="service-role-test", supabase_jwt_secret="jwt-secret-test")


@pytest.fixture(autouse=True)
def _context():
    app.dependency_overrides[get_current_user] = lambda: dict(USER)
    app.dependency_overrides[get_settings] = _settings
    yield
    app.dependency_overrides.clear()


def _org(created=True):
    org = {"id": str(uuid4()), "name": "Acme Ops", "slug": "acme-ops", "settings": {}, "created_at": "2026-12-12T00:00:00Z"}
    return {"created": created, "organization": org, "environment_id": str(uuid4())}


def _post(db, headers=None, body=None):
    with patch("app.routers.org.shared_service_client", return_value=db), \
         patch("app.routers.org.invalidate_org_and_users") as invalidate:
        response = client.post("/api/organizations", json=body or {"name": "  Acme Ops  "}, headers=headers or {})
    return response, invalidate


def test_one_atomic_call_with_owner_and_normalized_response():
    result = _org()
    db = RecordingClient(result)
    response, invalidate = _post(db)
    assert response.status_code == 200, response.text
    assert db.calls == [("create_workspace_with_owner",
                         {"p_actor": USER["user_id"], "p_name": "Acme Ops", "p_slug": "acme-ops", "p_request_key": None})]
    assert db.tables == []
    assert response.json() == {"id": result["organization"]["id"], "name": "Acme Ops", "slug": "acme-ops",
                               "logo_url": None, "plan": None, "created_at": "2026-12-12T00:00:00Z"}
    invalidate.assert_called_once_with(result["organization"]["id"], [USER["user_id"]])


def test_idempotency_key_is_passed_through_and_replay_returns_the_same_workspace():
    key = str(uuid4())
    replay = _org(created=False)
    db = RecordingClient(replay)
    response, _ = _post(db, headers={"Idempotency-Key": key.upper()})
    assert response.status_code == 200
    assert db.calls[0][1]["p_request_key"] == key
    assert response.json()["id"] == replay["organization"]["id"]


def test_malformed_idempotency_key_is_refused_before_any_write():
    db = RecordingClient(_org())
    response, _ = _post(db, headers={"Idempotency-Key": "not-a-uuid"})
    assert response.status_code == 422
    assert db.calls == []


@pytest.mark.parametrize(("code", "status_code"), [("GW409", 409), ("GW410", 409), ("GW401", 403), ("23505", 409), ("22023", 422)])
def test_database_refusals_map_to_client_errors(code, status_code):
    db = RecordingClient(error=APIError(code))
    response, invalidate = _post(db, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == status_code
    assert "detail" in response.json()
    invalidate.assert_not_called()


def test_unexpected_database_failure_is_not_reported_as_success():
    db = RecordingClient(error=APIError("XX000"))
    response, invalidate = _post(db)
    assert response.status_code == 500
    invalidate.assert_not_called()


def test_empty_rpc_result_is_a_500_not_a_fabricated_workspace():
    db = RecordingClient({"created": True})
    response, _ = _post(db)
    assert response.status_code == 500


def test_msp_create_client_still_calls_the_route_function_without_a_key():
    """MSP 'Create client' reuses create_organization directly; it must keep working unkeyed."""
    from app.routers.org import OrganizationCreateRequest, create_organization

    result = _org()
    db = RecordingClient(result)
    with patch("app.routers.org.shared_service_client", return_value=db), patch("app.routers.org.invalidate_org_and_users"):
        created = create_organization(OrganizationCreateRequest(name="Client One"), dict(USER), _settings())
    assert created["id"] == result["organization"]["id"]
    assert db.calls[0][1]["p_request_key"] is None
    assert db.calls[0][1]["p_slug"] == "client-one"
