"""POST /api/workflows (Workflows > New) creates a draft through the registered route.

The route called ``resolve_entitlements`` without importing it, so every create
raised NameError and returned 500. These cases go through the real app, the
real entitlement resolver and the real plan-limit check; only storage is faked.
"""
from __future__ import annotations

from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user, get_environment_context, get_org_context, require_capability
from app.config import Settings, get_settings
from app.main import app
from tests.services.fake_supabase_db import FakeSupabaseDB

client = TestClient(app, raise_server_exceptions=False)
USER = {"user_id": "user-1", "email": "u@example.com"}


class _WorkflowDB(FakeSupabaseDB):
    """workflow_defs.id has a database default; the fake has to supply it."""

    def table(self, name):
        query = super().table(name)
        if name == "workflow_defs":
            insert = query.insert
            query.insert = lambda payload, *a, **k: insert({"id": str(uuid4()), **payload}, *a, **k)
        return query


def _settings() -> Settings:
    return Settings(
        app_env="dev",
        supabase_url="https://test.supabase.co",
        supabase_anon_key="anon-test",
        supabase_service_role_key="service-role-test",
        supabase_jwt_secret="jwt-secret-test",
    )


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _context() -> None:
    app.dependency_overrides[get_current_user] = lambda: dict(USER)
    app.dependency_overrides[get_org_context] = lambda: "org-1"
    app.dependency_overrides[get_environment_context] = lambda: "production"
    app.dependency_overrides[get_settings] = lambda: _settings()


def _post(db: FakeSupabaseDB, *, entitlements: dict, plan: dict, audits: list):
    with (
        patch("app.routers.workflows.get_supabase_client", return_value=db),
        patch("app.middleware.entitlements.get_supabase_client", return_value=db),
        patch("app.middleware.entitlements._compute_entitlements", return_value=entitlements) as resolved,
        patch("app.routers.workflows.get_plan_for_org", return_value=plan),
        patch("app.routers.workflows.mirror_legacy_workflow_row_to_contract"),
        patch("app.routers.workflows.write_audit_event", side_effect=lambda *_a, **k: audits.append(k)),
        patch("app.auth.dependencies._get_cached_service_client", return_value=db),
    ):
        response = client.post("/api/workflows", json={"name": "  SLA rescue approval  "})
    return response, resolved


def test_permitted_caller_creates_a_draft_with_durable_readback():
    _context()
    app.dependency_overrides[require_capability("create_agents_workflows")] = lambda: (dict(USER), "org-1")
    db, audits = _WorkflowDB(), []
    response, resolved = _post(db, entitlements={"tier": "node", "limits": {"workflows": 5}},
                               plan={"workflows_limit": None}, audits=audits)
    assert response.status_code == 201, response.text
    workflow_id = response.json()["id"]
    resolved.assert_called_once()
    row, = db.tables["workflow_defs"]
    assert str(row["id"]) == workflow_id
    assert (row["org_id"], row["name"], row["status"], row["created_by"]) == ("org-1", "SLA rescue approval", "draft", "user-1")
    assert row["definition"]["steps"] == []
    assert [(a["action"], a["resource_id"]) for a in audits] == [("workflow.created", workflow_id)]


def test_entitlement_workflow_limit_still_refuses_without_writing():
    _context()
    app.dependency_overrides[require_capability("create_agents_workflows")] = lambda: (dict(USER), "org-1")
    db, audits = _WorkflowDB(), []
    db.tables["workflow_defs"] = [{"id": "wf-0", "org_id": "org-1"}]
    response, _ = _post(db, entitlements={"tier": "node", "limits": {"workflows": 1}},
                        plan={"workflows_limit": None}, audits=audits)
    assert response.status_code == 400
    assert "Workflow limit reached for node tier" in response.text
    assert db.tables["workflow_defs"] == [{"id": "wf-0", "org_id": "org-1"}] and not audits


def test_plan_workflow_limit_still_refuses_without_writing():
    _context()
    app.dependency_overrides[require_capability("create_agents_workflows")] = lambda: (dict(USER), "org-1")
    db, audits = _WorkflowDB(), []
    db.tables["workflow_defs"] = [{"id": "wf-0", "org_id": "org-1"}]
    response, _ = _post(db, entitlements={"tier": "node", "limits": {}}, plan={"workflows_limit": 1}, audits=audits)
    assert response.status_code == 402
    assert db.tables["workflow_defs"] == [{"id": "wf-0", "org_id": "org-1"}] and not audits


def test_member_without_the_capability_is_refused_before_any_write():
    _context()
    db, audits = _WorkflowDB(), []
    db.tables["organization_members"] = [{"org_id": "org-1", "user_id": "user-1", "role": "viewer"}]
    db.tables["organizations"] = [{"id": "org-1", "settings": {}}]
    response, resolved = _post(db, entitlements={"tier": "node", "limits": {}}, plan={"workflows_limit": None}, audits=audits)
    assert response.status_code == 403
    resolved.assert_not_called()
    assert not db.tables.get("workflow_defs") and not audits
