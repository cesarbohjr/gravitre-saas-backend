"""Self-test of the M1 acceptance fixture: real Gravitre code against the loopback Nango stand-in.

Everything crosses real HTTP on 127.0.0.1: the managed-auth router served by
uvicorn, the fixture server, ``nango_client`` and the managed Freshservice
executor. Only the connectors table is an in-memory stand-in.

The connector is created by the supported session route (Freshservice is
admitted through Nango's hosted credential entry; the API key never reaches
Gravitre), bound by the signed webhook, and pinned to the subdomain the owner
entered. Contract: ``docs/delivery/m1-acceptance-fixture.md``.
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

ORG, ENV = "org-m1", "acceptance"
REVISION = "2026-12-12T07:00:00+00:00"
SECRET, SIGNING = "disposable-nango-secret", "disposable-webhook-signing"
SENTINEL = "fs-apikey-SENTINEL-7c1d"  # stands in for the Freshservice API key Nango holds


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def stack(monkeypatch):
    port = _free_port()
    nango, state = fixture.start(secret=SECRET, signing_key=SIGNING, credential_sentinel=SENTINEL,
                                 webhook_url=f"http://127.0.0.1:{port}/api/connectors/managed-auth/webhook/nango")
    base = f"http://127.0.0.1:{nango.server_address[1]}"
    settings = SimpleNamespace(nango_secret_key=SECRET, nango_webhook_signing_key=SIGNING, nango_api_base_url=base,
                               supabase_url="https://disposable.invalid", supabase_service_role_key="service")
    store: list[dict] = []
    client = SimpleNamespace(table=lambda _t: Query(store))
    monkeypatch.setattr(routes, "create_client", lambda *_a: client)
    audits: list[dict] = []
    monkeypatch.setattr(routes, "write_audit_event", lambda *_a, **k: audits.append(k))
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
                              client=client, settings=settings, audits=audits)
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


def test_session_route_admits_only_freshservice_with_a_valid_subdomain(stack):
    url = f"{stack.api}/api/connectors/managed-auth/{{}}/session"
    for body in ({"name": "Service desk"}, {"name": "Service desk", "connectionConfig": {"subdomain": "a.b"}},
                 {"name": "Service desk", "connectionConfig": {"subdomain": "acme", "api_key": "secret"}}):
        assert httpx.post(url.format("freshservice"), json=body, timeout=30).status_code == 400
    # Other BASIC-auth providers stay refused before any row exists.
    refused = httpx.post(url.format("gong"), json={"name": "Calls"}, timeout=30)
    assert refused.status_code == 503 and refused.json()["detail"]["code"] == "INTERACTIVE_OAUTH_UNAVAILABLE"
    assert stack.store == [] and stack.state.snapshot()["connections"] == []


def test_fixture_drives_connect_webhook_binding_and_one_write(stack, monkeypatch):
    # The owner starts a managed Freshservice connection through the supported route.
    started = httpx.post(f"{stack.api}/api/connectors/managed-auth/freshservice/session", timeout=30,
                         json={"name": "Service desk", "connectionConfig": {"subdomain": "acme-msp"}})
    assert started.status_code == 200, started.text
    session = started.json()
    assert session["connectionConfig"] == {"subdomain": "acme-msp"} and session["reconnect"] is False
    connector_id = session["connectorId"]
    row = stack.store[0]
    assert (row["id"], row["status"]) == (connector_id, "pending_auth")
    # An unconfirmed session is not yet an authorized account pin.
    assert "freshservice_subdomain" not in row["config"]
    assert row["config"]["managed_auth_pending_connection_config"] == {"subdomain": "acme-msp"}
    assert row["config"]["managed_auth_pending"] is True
    row["updated_at"] = REVISION  # what the connectors_set_updated_at trigger maintains

    # A config-only connector is not executable before authorization.
    pending = evaluate_connector_availability(stack.client, ORG, deepcopy(stack.store[0]), stack.settings,
                                              environment_name=ENV, action_key=desk.FRESHSERVICE_STATUS_WRITE)
    assert pending["execution_available"] is False

    # The end user finishes Nango Connect: the fixture delivers the signed auth webhook
    # over HTTP to the real handler, which binds the opaque connection id.
    authorized = _operator(stack.nango, "/_fixture/authorize", {"token": session["sessionToken"]})
    assert authorized["delivered"] == 200, authorized
    row = stack.store[0]
    assert row["status"] == "active"
    assert row["config"]["freshservice_subdomain"] == "acme-msp"
    assert "managed_auth_pending_connection_config" not in row["config"]
    assert row["config"]["managed_connection_id"] == authorized["connection_id"]
    assert row["config"]["managed_auth_pending"] is False
    assert row["config"]["managed_auth_confirmed_attempt_id"] == session["attemptId"]

    # A forged or stale webhook is refused.
    forged = httpx.post(f"{stack.api}/api/connectors/managed-auth/webhook/nango",
                        content=json.dumps(authorized["payload"]).encode(),
                        headers={"X-Nango-Hmac-Sha256": "0" * 64}, timeout=30)
    assert forged.status_code == 401

    # The subdomain pin came from the session; the workspace and client ids are
    # customer-editable config (the registered PATCH /api/connectors/{id} merges through
    # customer_connector_config), and every pin is checked against the provider.
    pins = {"freshservice_workspace_id": 7, "freshservice_client_id": 9,
            "managed_connection_id": "spoofed", "auth_provider": "native"}
    assert customer_connector_config(pins) == {k: pins[k] for k in list(pins)[:2]}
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
        deepcopy(row) if (org, cid) == (ORG, connector_id) else None))
    monkeypatch.setattr(desk, "enforce_rate_limit", lambda *_a, **_k: None)
    ctx = SimpleNamespace(client=stack.client, org_id=ORG, environment_name=ENV, connector_id=None,
                          expected_measurement_source=None, settings=stack.settings, run_id="run-m1", actor_id="owner-1")
    # The SLA Rescue Play's evidence steps, through the real executors: step 0 reads the
    # ticket, step 1 reads its activity (the route Integration's M1 run reached first).
    read = {"connector_id": connector_id, "ticket_id": 4242}
    ticket = desk._freshservice_tickets_get(ctx, {**read, "include": "stats"})
    assert ticket.success and ticket.data["ticket"]["id"] == 4242
    activity = desk._freshservice_ticket_activities(ctx, dict(read))
    assert activity.success and activity.data["ticket_id"] == "4242"
    assert activity.data["activities"] == fixture._load("ticket_activities.json")["activities"]

    params = {"connector_id": connector_id, "ticket_id": 4242, "status": 4}
    verified = desk.verify_freshservice_write_binding(ctx, dict(params), _binding(connector_id))
    assert (verified["connector_id"], verified["account"]) == (connector_id, "acme-msp")
    assert [str(verified[k]) for k in ("ticket_id", "workspace_id", "client_id")] == ["4242", "7", "9"]
    reads = stack.state.snapshot()["reads"]
    assert [(r["resource"], r["ticket_id"]) for r in reads] == [
        ("ticket", 4242), ("activities", 4242), ("ticket", 4242)]
    assert {r["connection_id"] for r in reads} == {authorized["connection_id"]}
    assert stack.state.snapshot()["writes"] == []  # evidence reads never write
    result = desk._freshservice_ticket_update_status(ctx, dict(params))
    assert result.success and result.data["ticket"]["status"] == 4
    snap = stack.state.snapshot()
    assert [(w["ticket_id"], w["body"]) for w in snap["writes"]] == [(4242, {"status": 4})]
    assert snap["writes"][0]["connection_id"] == authorized["connection_id"]

    # Provider state moved after approval: the next sealed write is refused before any PUT.
    _operator(stack.nango, "/_fixture/mutate", {"subdomain": "other-msp"})
    with pytest.raises(ToolValidationError) as refused:
        desk.verify_freshservice_write_binding(ctx, dict(params), _binding(connector_id))
    assert refused.value.code == "freshservice_binding_account"
    _operator(stack.nango, "/_fixture/mutate", {"subdomain": "acme-msp", "ticket": {"workspace_id": 8}})
    with pytest.raises(ToolValidationError) as refused:
        desk.verify_freshservice_write_binding(ctx, dict(params), _binding(connector_id))
    assert refused.value.code == "freshservice_binding_ticket"
    assert len(stack.state.snapshot()["writes"]) == 1


def test_fixture_requires_the_disposable_secret_and_known_connection(stack):
    wrong = httpx.get(f"{stack.nango}/integrations", headers={"Authorization": "Bearer other"}, timeout=10)
    assert wrong.status_code == 401
    unknown = httpx.put(f"{stack.nango}/proxy/api/v2/tickets/4242", json={"status": 4}, timeout=10, headers={
        "Authorization": f"Bearer {SECRET}", "Connection-Id": "nope", "Provider-Config-Key": "freshservice"})
    assert unknown.status_code == 404
    assert stack.state.snapshot()["writes"] == []


def test_activities_route_needs_the_secret_and_an_authorized_connection(stack):
    started = httpx.post(f"{stack.api}/api/connectors/managed-auth/freshservice/session", timeout=30,
                         json={"name": "Service desk", "connectionConfig": {"subdomain": "acme-msp"}})
    connection_id = _operator(stack.nango, "/_fixture/authorize",
                              {"token": started.json()["sessionToken"]})["connection_id"]
    url = f"{stack.nango}/proxy/api/v2/tickets/{{}}/activities"
    good = {"Authorization": f"Bearer {SECRET}", "Connection-Id": connection_id,
            "Provider-Config-Key": "freshservice"}
    assert httpx.get(url.format(4242), timeout=10, headers={**good, "Authorization": "Bearer other"}
                     ).status_code == 401
    assert httpx.get(url.format(4242), timeout=10, headers={**good, "Connection-Id": "nope"}).status_code == 404
    assert stack.state.snapshot()["reads"] == []  # refused before anything is recorded
    assert httpx.get(url.format(9999), timeout=10, headers=good).status_code == 404
    served = httpx.get(url.format(4242), timeout=10, headers=good)
    assert served.status_code == 200
    assert served.json() == {"activities": fixture._load("ticket_activities.json")["activities"]}
    snap = stack.state.snapshot()
    assert [(r["resource"], r["ticket_id"]) for r in snap["reads"]] == [("activities", 9999), ("activities", 4242)]
    assert snap["writes"] == []
    # Only GET: the activities path is not a write route.
    assert httpx.put(url.format(4242), json={"status": 4}, timeout=10, headers=good).status_code == 404
    assert stack.state.snapshot()["writes"] == []


def test_reconnect_never_replaces_the_original_account_pin(stack):
    url = f"{stack.api}/api/connectors/managed-auth/freshservice/session"
    first = httpx.post(url, json={"name": "Service desk", "connectionConfig": {"subdomain": "acme-msp"}}, timeout=30)
    assert first.status_code == 200, first.text
    connector_id = first.json()["connectorId"]
    authorized = _operator(stack.nango, "/_fixture/authorize", {"token": first.json()["sessionToken"]})
    assert authorized["delivered"] == 200
    again = httpx.post(url, timeout=30, json={"name": "Service desk", "connectorId": connector_id,
                                              "connectionConfig": {"subdomain": "other-msp"}})
    assert again.status_code == 400, again.text
    assert len(stack.store) == 1
    assert stack.store[0]["config"]["freshservice_subdomain"] == "acme-msp"
    assert stack.store[0]["config"]["managed_connection_id"] == authorized["connection_id"]
    assert stack.store[0]["config"]["managed_auth_pending"] is False


def test_the_provider_credential_never_leaves_connector_code(stack, monkeypatch, caplog):
    """Nango's connection read carries the Freshservice API key; nothing Gravitre returns,
    stores, audits or logs may contain it, on the success path or on a refusal."""
    import logging
    caplog.set_level(logging.DEBUG)
    seen: list[str] = []
    started = httpx.post(f"{stack.api}/api/connectors/managed-auth/freshservice/session", timeout=30,
                         json={"name": "Service desk", "connectionConfig": {"subdomain": "acme-msp"}})
    seen.append(started.text)
    session = started.json()
    connector_id = session["connectorId"]
    authorized = _operator(stack.nango, "/_fixture/authorize", {"token": session["sessionToken"]})
    assert authorized["delivered"] == 200
    seen.append(json.dumps(authorized["payload"]))
    # Nango's connection read really does carry it: the check below is not vacuous.
    conn = httpx.get(f"{stack.nango}/connections/{authorized['connection_id']}", timeout=10,
                     params={"provider_config_key": "freshservice"}, headers={"Authorization": f"Bearer {SECRET}"})
    assert conn.json()["credentials"]["username"] == SENTINEL

    status = httpx.get(f"{stack.api}/api/connectors/managed-auth/{connector_id}/status", timeout=30)
    reconnect = httpx.post(f"{stack.api}/api/connectors/managed-auth/freshservice/session", timeout=30,
                           json={"name": "Service desk", "connectorId": connector_id,
                                 "connectionConfig": {"subdomain": "acme-msp"}})
    catalog = httpx.get(f"{stack.api}/api/connectors/managed-auth/catalog", timeout=30)
    seen += [status.text, reconnect.text, catalog.text]
    assert reconnect.status_code == 200, reconnect.text  # reconnect reads the connection (scoped_connection)

    row = stack.store[0]
    row["config"] = {**row["config"], "managed_auth_pending": False, "freshservice_workspace_id": 7,
                     "freshservice_client_id": 9}
    row["status"], row["updated_at"] = "active", REVISION
    monkeypatch.setattr(desk, "get_connector", lambda _c, org, cid, environment_name=None: (
        deepcopy(row) if (org, cid) == (ORG, connector_id) else None))
    monkeypatch.setattr(desk, "enforce_rate_limit", lambda *_a, **_k: None)
    ctx = SimpleNamespace(client=stack.client, org_id=ORG, environment_name=ENV, connector_id=None,
                          expected_measurement_source=None, settings=stack.settings, run_id="run-m1", actor_id="owner-1")
    params = {"connector_id": connector_id, "ticket_id": 4242, "status": 4}
    seen.append(repr(desk.verify_freshservice_write_binding(ctx, dict(params), _binding(connector_id))))
    seen.append(repr(desk._freshservice_ticket_update_status(ctx, dict(params))))
    _operator(stack.nango, "/_fixture/mutate", {"subdomain": "other-msp"})
    with pytest.raises(ToolValidationError) as refused:
        desk.verify_freshservice_write_binding(ctx, dict(params), _binding(connector_id))
    seen += [str(refused.value), repr(getattr(refused.value, "details", None))]

    seen += [json.dumps(stack.store, default=str), json.dumps(stack.audits, default=str), caplog.text]
    leaks = [i for i, text in enumerate(seen) if SENTINEL in text]
    assert leaks == [], leaks
