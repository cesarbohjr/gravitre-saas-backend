"""HTTP witnesses for DATA-RETENTION-001 on the normal knowledge sync path."""
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.routers import knowledge_sync as http_routes
from app.services import ingestion_interlock, knowledge_sync_service as sync, storage_meter


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["workspace", "admin", "webhook"])
@pytest.mark.parametrize("kind,status", [(ValueError, 400), (RuntimeError, 500)])
async def test_dependency_failure_stays_private_at_the_http_boundary(monkeypatch, caplog, entry, kind, status):
    incident_sample = "fixture-doc-body-and-provider-query-marker"
    connector = {"id": "fixture-connector", "org_id": "fixture-org", "type": "notion",
                 "status": "active", "environment": "synthetic",
                 "config": {"knowledge_webhook_secret": "fixture-webhook-secret"}}
    app = FastAPI(debug=False)
    for route in (http_routes.customer_router, http_routes.admin_router, http_routes.webhook_router):
        app.include_router(route)
    actor = {"user_id": "fixture-actor"}
    from app.core import ingestion_kill_switch
    monkeypatch.setattr(ingestion_kill_switch, "ensure_ingestion_enabled", lambda *_: None)
    app.dependency_overrides[http_routes.get_settings] = lambda: SimpleNamespace()
    app.dependency_overrides[http_routes.require_org_member] = lambda: (actor, connector["org_id"], "member")
    app.dependency_overrides[http_routes.require_admin] = lambda: (actor, connector["org_id"])
    app.dependency_overrides[http_routes.get_org_context] = lambda: connector["org_id"]
    client = MagicMock()
    request = client.table.return_value
    for method in ("select", "eq", "is_", "limit"):
        getattr(request, method).return_value = request
    request.execute.return_value = SimpleNamespace(data=[connector])
    monkeypatch.setattr(http_routes, "shared_service_client", lambda *_: client)
    monkeypatch.setattr(sync, "get_notion_sync_targets", lambda _: ["fixture-target"])
    monkeypatch.setattr(ingestion_interlock, "ensure_existing_ingestion_allowed", lambda *_: None)
    monkeypatch.setattr(storage_meter, "ensure_storage_quota", lambda *_, **__: None)
    create = Mock(return_value={"id": "fixture-job", "org_id": connector["org_id"], "source_type": "notion"})
    updates, audit = Mock(), Mock()
    runner = Mock(side_effect=kind(incident_sample))
    monkeypatch.setitem(sync._RUNNERS, "notion", runner)
    monkeypatch.setattr(sync, "create_knowledge_sync_job", create)
    monkeypatch.setattr(sync, "_update_knowledge_sync_job", updates)
    monkeypatch.setattr(sync, "write_audit_event", audit)

    path = {"workspace": "/api/knowledge/connectors/fixture-connector/sync",
            "admin": "/api/admin/knowledge/connectors/fixture-connector/sync",
            "webhook": "/api/webhooks/knowledge/fixture-connector/sync"}[entry]
    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False),
                           base_url="http://test.invalid") as http:
        response = await http.post(path, json={"fullSync": False},
                                   headers={"X-Webhook-Secret": "fixture-webhook-secret"})
    assert response.status_code == status
    if status == 500:
        assert response.text == "Internal Server Error"
    else:
        assert response.json() == {"detail": "Knowledge sync failed"}
    create.assert_called_once()
    runner.assert_called_once()
    assert updates.call_args.args[-1]["status"] == "failed"
    assert updates.call_args.args[-1]["error_message"] == "Knowledge sync failed"
    assert audit.call_args.kwargs["metadata"]["error"] == "Knowledge sync failed"
    assert incident_sample not in response.text + caplog.text


@pytest.fixture(autouse=True)
def _approved_durable_source_copy(approved_durable_source_copy):
    """These tests cover what an approved legacy sync does.

    The DATA-RETENTION-001 default (no durable copy without a connector approval)
    is covered in tests/services/test_source_copy_policy.py.
    """
