"""Self-test of the M1 acceptance fixture: real Gravitre code against the loopback Nango stand-in.

Everything crosses real HTTP on 127.0.0.1: the managed-auth router served by
uvicorn, the fixture server, ``nango_client`` and the managed Freshservice
executor. Only the connectors table is an in-memory stand-in.

It pins one blocker for the integrated journey (see
``docs/delivery/m1-acceptance-fixture.md``): the supported managed-auth session
route refuses Freshservice, a BASIC-auth Nango provider. The connector row that
route would have created is therefore placed directly here, and labeled as such;
the integrated journey must not do that.
"""
from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import urllib.request
from copy import deepcopy
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from app.auth.dependencies import get_environment_context, require_admin, require_org_member
from app.config import get_settings
from app.connectors import managed_setup
from app.connectors.connector_availability_service import evaluate_connector_availability
from app.connectors.nango_client import customer_connector_config
from app.routers import managed_connector_auth as routes
from app.services import managed_service_desk_tools as desk
from app.services.tool_types import ToolValidationError
from tests.e2e import nango_freshservice_fixture_server as fixture
from tests.routers.test_managed_connector_flow import Query

ORG, ENV, CONNECTOR = "org-m1", "acceptance", "33333333-3333-4333-8333-333333333333"
REVISION = "2026-12-12T07:00:00+00:00"
SECRET, SIGNING = "disposable-nango-secret", "disposable-webhook-signing"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def stack(monkeypatch):
    port = _free_port()
    nango, state = fixture.start(secret=SECRET, signing_key=SIGNING,
                                 webhook_url=f"http://127.0.0.1:{port}/api/connectors/managed-auth/webhook/nango")
    base = f"http://127.0.0.1:{nango.server_address[1]}"
    settings = SimpleNamespace(nango_secret_key=SECRET, nango_webhook_signing_key=SIGNING, nango_api_base_url=base,
                               supabase_url="https://disposable.invalid", supabase_service_role_key="service")
    store: list[dict] = []
    client = SimpleNamespace(table=lambda _t: Query(store))
    monkeypatch.setattr(routes, "create_client", lambda *_a: client)
    monkeypatch.setattr(routes, "write_audit_event", lambda *_a, **_k: None)
    managed_setup._cache.clear()

    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides.update({
        require_admin: lambda: ({"user_id": "owner-1"}, ORG),
        require_org_member: lambda: ({"user_id": "owner-1"}, ORG, "admin"),
        get_environment_context: lambda: ENV,
        get_settings: lambda: settings,
    })
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=lambda: asyncio.run(server.serve()), daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started
    try:
        yield SimpleNamespace(api=f"http://127.0.0.1:{port}", nango=base, state=state, store=store,
                              client=client, settings=settings)
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        nango.shutdown()


def _operator(base: str, path: str, body: dict) -> dict:
    request = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def _binding(connector_id: str) -> dict:
    return {
        "version": 1, "action": desk.FRESHSERVICE_STATUS_WRITE, "connectorRevision": REVISION,
        "providerWorkspaceId": 7, "providerClientId": 9, "observedStatus": 2, "dueBy": "2026-12-09T18:00:00Z",
        "scope": {"org_id": ORG, "environment_name": ENV},
        "arguments": {"connector_id": connector_id, "ticket_id": 4242, "status": 4},
    }


def test_supported_session_route_refuses_freshservice_today(stack):
    """The blocker, pinned: a customer cannot start a managed Freshservice connection."""
    response = httpx.post(f"{stack.api}/api/connectors/managed-auth/freshservice/session",
                          json={"name": "Service desk"}, timeout=30)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "INTERACTIVE_OAUTH_UNAVAILABLE"
    assert stack.store == []  # refused before any connector row exists
    assert stack.state.snapshot()["connections"] == []


def test_fixture_drives_connect_webhook_binding_and_one_write(stack, monkeypatch):
    # LABELED SUBSTITUTE for the refused session route: the pending managed row and a
    # connect session it would have created. Not a customer step; see the module docstring.
    attempt = "attempt-1"
    stack.store.append({
        "id": CONNECTOR, "org_id": ORG, "vendor": "freshservice", "type": "freshservice", "name": "Service desk",
        "environment": ENV, "status": "pending_auth", "deleted_at": None, "updated_at": REVISION,
        "config": {"auth_provider": "managed", "auth_type": "oauth", "managed_auth_pending": True,
                   "managed_integration_id": "freshservice", "managed_auth_attempt_id": attempt},
    })
    from app.connectors.nango_client import create_connect_session
    session = create_connect_session(stack.settings, end_user_id="owner-1", end_user_email=None,
                                     organization_id=ORG, organization_name=None,
                                     integration_ids=["freshservice"], connector_id=CONNECTOR,
                                     attempt_id=attempt)

    # A config-only connector is not executable before authorization.
    pending = evaluate_connector_availability(stack.client, ORG, deepcopy(stack.store[0]), stack.settings,
                                              environment_name=ENV, action_key=desk.FRESHSERVICE_STATUS_WRITE)
    assert pending["execution_available"] is False

    # The end user finishes Nango Connect: the fixture delivers the signed auth webhook
    # over HTTP to the real handler, which binds the opaque connection id.
    authorized = _operator(stack.nango, "/_fixture/authorize", {"token": session["token"]})
    assert authorized["delivered"] == 200, authorized
    row = stack.store[0]
    assert row["status"] == "active"
    assert row["config"]["managed_connection_id"] == authorized["connection_id"]
    assert row["config"]["managed_auth_pending"] is False

    # A forged or stale webhook is refused.
    forged = httpx.post(f"{stack.api}/api/connectors/managed-auth/webhook/nango",
                        content=json.dumps(authorized["payload"]).encode(),
                        headers={"X-Nango-Hmac-Sha256": "0" * 64}, timeout=30)
    assert forged.status_code == 401

    # Account pins: customer-editable config (the registered PATCH /api/connectors/{id}
    # merges through customer_connector_config), checked later against the provider.
    pins = {"freshservice_subdomain": "acme-msp", "freshservice_workspace_id": 7, "freshservice_client_id": 9,
            "managed_connection_id": "spoofed", "auth_provider": "native"}
    assert customer_connector_config(pins) == {k: pins[k] for k in list(pins)[:3]}
    row["config"] = {**row["config"], **customer_connector_config(pins)}
    row["updated_at"] = REVISION

    # The auth-status cache (20 s per process) is not invalidated by the webhook, so the
    # pre-authorization verdict above would otherwise be served again. Integration: a
    # readiness read on the same process within 20 s of connecting can still say no.
    from app.connectors import connection_health
    connection_health._auth_status_cache.clear()
    ready = evaluate_connector_availability(stack.client, ORG, deepcopy(row), stack.settings,
                                            environment_name=ENV, action_key=desk.FRESHSERVICE_STATUS_WRITE)
    assert ready["execution_available"] is True, ready

    # The shared connector contract, unpatched below the connectors table.
    monkeypatch.setattr(desk, "get_connector", lambda _c, org, cid, environment_name=None: (
        deepcopy(row) if (org, cid) == (ORG, CONNECTOR) else None))
    monkeypatch.setattr(desk, "enforce_rate_limit", lambda *_a, **_k: None)
    ctx = SimpleNamespace(client=stack.client, org_id=ORG, environment_name=ENV, connector_id=None,
                          settings=stack.settings, run_id="run-m1", actor_id="owner-1")
    params = {"connector_id": CONNECTOR, "ticket_id": 4242, "status": 4}
    verified = desk.verify_freshservice_write_binding(ctx, dict(params), _binding(CONNECTOR))
    assert (verified["connector_id"], verified["account"]) == (CONNECTOR, "acme-msp")
    assert [str(verified[k]) for k in ("ticket_id", "workspace_id", "client_id")] == ["4242", "7", "9"]
    assert [r["ticket_id"] for r in stack.state.snapshot()["reads"]] == [4242]
    result = desk._freshservice_ticket_update_status(ctx, dict(params))
    assert result.success and result.data["ticket"]["status"] == 4
    snap = stack.state.snapshot()
    assert [(w["ticket_id"], w["body"]) for w in snap["writes"]] == [(4242, {"status": 4})]
    assert snap["writes"][0]["connection_id"] == authorized["connection_id"]

    # Provider state moved after approval: the next sealed write is refused before any PUT.
    _operator(stack.nango, "/_fixture/mutate", {"subdomain": "other-msp"})
    with pytest.raises(ToolValidationError) as refused:
        desk.verify_freshservice_write_binding(ctx, dict(params), _binding(CONNECTOR))
    assert refused.value.code == "freshservice_binding_account"
    _operator(stack.nango, "/_fixture/mutate", {"subdomain": "acme-msp", "ticket": {"workspace_id": 8}})
    with pytest.raises(ToolValidationError) as refused:
        desk.verify_freshservice_write_binding(ctx, dict(params), _binding(CONNECTOR))
    assert refused.value.code == "freshservice_binding_ticket"
    assert len(stack.state.snapshot()["writes"]) == 1


def test_fixture_requires_the_disposable_secret_and_known_connection(stack):
    wrong = httpx.get(f"{stack.nango}/integrations", headers={"Authorization": "Bearer other"}, timeout=10)
    assert wrong.status_code == 401
    unknown = httpx.put(f"{stack.nango}/proxy/api/v2/tickets/4242", json={"status": 4}, timeout=10, headers={
        "Authorization": f"Bearer {SECRET}", "Connection-Id": "nope", "Provider-Config-Key": "freshservice"})
    assert unknown.status_code == 404
    assert stack.state.snapshot()["writes"] == []
