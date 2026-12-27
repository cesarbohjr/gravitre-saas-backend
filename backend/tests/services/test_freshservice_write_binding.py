"""Pre-write Freshservice binding: tenant, original account and ticket scope, each refused separately.

Provider responses come from documented-shape fixtures (``fixtures/freshservice``):
Freshservice API v2 "View a Ticket" and Nango's Freshservice connection body.
No network: ``scoped_connection`` and ``proxy_request`` return those fixtures.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.services import managed_service_desk_tools as desk
from app.services.tool_types import ToolValidationError

FIXTURES = Path(__file__).parent / "fixtures" / "freshservice"
TICKET_VIEW = json.loads((FIXTURES / "ticket_view.json").read_text())
NANGO_CONNECTION = json.loads((FIXTURES / "nango_connection.json").read_text())
CONNECTOR = NANGO_CONNECTION["tags"]["connector_id"]
REVISION = "2026-12-01T09:30:00+00:00"


def _binding() -> dict:
    return {
        "version": 1, "action": desk.FRESHSERVICE_STATUS_WRITE, "connectorRevision": REVISION,
        "providerWorkspaceId": 7, "providerClientId": 9, "observedStatus": 2,
        "dueBy": "2026-12-09T18:00:00Z",
        "scope": {"org_id": "org-1", "environment_name": "acceptance"},
        "arguments": {"connector_id": CONNECTOR, "ticket_id": 4242, "status": 4},
    }


class Provider:
    """Nango + Freshservice behind the managed proxy, from the documented fixtures."""

    def __init__(self):
        self.connector = {
            "id": CONNECTOR, "org_id": "org-1", "environment": "acceptance", "type": "freshservice",
            "status": "active", "updated_at": REVISION,
            "config": {"auth_provider": "managed", "managed_connection_id": "nango-connection-1",
                       "managed_integration_id": "freshservice", "freshservice_subdomain": "acme-msp",
                       "freshservice_workspace_id": 7, "freshservice_client_id": 9},
        }
        self.connection = copy.deepcopy(NANGO_CONNECTION)
        self.ticket = copy.deepcopy(TICKET_VIEW)
        self.ticket_error: Exception | None = None
        self.calls: list[tuple[str, str]] = []

    def install(self, monkeypatch):
        monkeypatch.setattr(desk, "get_connector", lambda _c, org, cid, environment_name=None: (
            dict(self.connector) if cid == self.connector["id"] else None))
        monkeypatch.setattr(desk, "enforce_rate_limit", lambda *_a, **_k: None)
        monkeypatch.setattr(desk, "scoped_connection", self._scoped)
        monkeypatch.setattr(desk, "proxy_request", self._proxy)
        # Use the real static Nango catalog, including integration and fallback rules.

    def _scoped(self, _settings, *, connection_id, integration_id, org_id, connector_id):
        body = self.connection
        tags = body["tags"]
        if (body["connection_id"] != connection_id or body["provider_config_key"] != integration_id
                or tags.get("organization_id") != org_id or tags.get("connector_id") != connector_id):
            raise ValueError("Managed connection ownership could not be verified")
        return copy.deepcopy(body)

    def _proxy(self, _settings, *, method, endpoint, connection_id, integration_id, params=None, json_body=None):
        self.calls.append((method, endpoint))
        request = httpx.Request(method, f"https://acme-msp.freshservice.com{endpoint}")
        if method == "GET":
            if self.ticket_error is not None:
                raise self.ticket_error
            return httpx.Response(200, json=self.ticket, request=request)
        return httpx.Response(200, json={"ticket": {**self.ticket["ticket"], **(json_body or {})}}, request=request)


@pytest.fixture
def provider(monkeypatch):
    p = Provider()
    p.install(monkeypatch)
    return p


def _ctx(org="org-1", env="acceptance"):
    return SimpleNamespace(client=object(), org_id=org, environment_name=env, connector_id=None,
                           expected_measurement_source=None, settings=SimpleNamespace(nango_secret_key="synthetic"))


def _params(**over):
    return {"connector_id": CONNECTOR, "ticket_id": 4242, "status": 4, **over}


def _refusal(provider, *, ctx=None, params=None, binding=None) -> str:
    with pytest.raises(ToolValidationError) as caught:
        desk.verify_freshservice_write_binding(ctx or _ctx(), params or _params(), binding or _binding())
    assert ("PUT", "/api/v2/tickets/4242") not in provider.calls  # a refusal never writes
    return caught.value.code


def test_documented_responses_verify_all_three_scopes(provider):
    verified = desk.verify_freshservice_write_binding(_ctx(), _params(), _binding())
    assert verified == {"connector_id": CONNECTOR, "account": "acme-msp", "ticket_id": 4242,
                        "workspace_id": 7, "client_id": 9,
                        "observed_before": {"status": provider.ticket["ticket"].get("status"),
                                            "updated_at": provider.ticket["ticket"].get("updated_at")}}
    assert provider.calls == [("GET", "/api/v2/tickets/4242")]


@pytest.mark.parametrize("change", [
    "other_org_context", "other_environment", "other_connector_param", "nango_tag_other_org",
    "nango_tag_other_connector", "connector_disconnected", "connector_not_managed", "binding_incomplete"])
def test_tenant_scope_refused(provider, change):
    ctx, params, binding = _ctx(), _params(), _binding()
    if change == "other_org_context":
        ctx = _ctx(org="org-2")
    elif change == "other_environment":
        ctx = _ctx(env="production")
    elif change == "other_connector_param":
        params = _params(connector_id="22222222-2222-4222-8222-222222222222")
    elif change == "nango_tag_other_org":
        provider.connection["tags"]["organization_id"] = "org-2"
    elif change == "nango_tag_other_connector":
        provider.connection["tags"]["connector_id"] = "22222222-2222-4222-8222-222222222222"
    elif change == "connector_disconnected":
        provider.connector["status"] = "disconnected"
    elif change == "connector_not_managed":
        provider.connector["config"] = {**provider.connector["config"], "auth_provider": "api_key"}
    elif change == "binding_incomplete":
        binding.pop("arguments")
    assert _refusal(provider, ctx=ctx, params=params, binding=binding) == "freshservice_binding_tenant"
    assert provider.calls == []


@pytest.mark.parametrize("change", [
    "nango_reports_other_account", "nango_reports_no_account", "account_not_pinned", "malformed_pin",
    "connector_revision_moved", "pinned_workspace_moved", "pinned_client_moved"])
def test_original_account_refused(provider, change):
    config = provider.connector["config"]
    if change == "nango_reports_other_account":
        provider.connection["connection_config"]["subdomain"] = "other-msp"
    elif change == "nango_reports_no_account":
        provider.connection.pop("connection_config")
    elif change == "account_not_pinned":
        config.pop("freshservice_subdomain")
    elif change == "malformed_pin":
        config["freshservice_subdomain"] = "acme-msp.evil.com"
    elif change == "connector_revision_moved":
        provider.connector["updated_at"] = "2026-12-02T09:30:00+00:00"
    elif change == "pinned_workspace_moved":
        config["freshservice_workspace_id"] = 8
    elif change == "pinned_client_moved":
        config["freshservice_client_id"] = 10
    assert _refusal(provider) == "freshservice_binding_account"
    assert provider.calls == []


@pytest.mark.parametrize("change", [
    "other_ticket_param", "other_status_param", "status_as_text", "ticket_in_other_workspace",
    "ticket_for_other_client", "provider_returns_other_ticket", "ticket_missing_workspace",
    "provider_not_found"])
def test_ticket_scope_refused(provider, change):
    params, ticket = _params(), provider.ticket["ticket"]
    if change == "other_ticket_param":
        params = _params(ticket_id=4243)
    elif change == "other_status_param":
        params = _params(status=5)
    elif change == "status_as_text":
        params = _params(status="4")
    elif change == "ticket_in_other_workspace":
        ticket["workspace_id"] = 8
    elif change == "ticket_for_other_client":
        ticket["client_id"] = 10
    elif change == "provider_returns_other_ticket":
        ticket["id"] = 4243
    elif change == "ticket_missing_workspace":
        ticket.pop("workspace_id")
    elif change == "provider_not_found":
        request = httpx.Request("GET", "https://acme-msp.freshservice.com/api/v2/tickets/4242")
        provider.ticket_error = httpx.HTTPStatusError("404", request=request,
                                                      response=httpx.Response(404, request=request))
    # A failed read is a refusal before dispatch (validation), never an uncertain delivery.
    assert _refusal(provider, params=params) == "freshservice_binding_ticket"


def test_no_answer_is_refused_as_unavailable_not_as_a_ticket_that_moved(provider):
    provider.ticket_error = httpx.ReadTimeout("timed out")
    assert _refusal(provider) == "connector_unavailable"


def test_shared_executor_refuses_a_connection_moved_to_another_account(provider):
    provider.connection["connection_config"]["subdomain"] = "other-msp"
    with pytest.raises(ToolValidationError) as caught:
        desk._freshservice_ticket_update_status(_ctx(), _params())
    assert caught.value.code == "freshservice_account_mismatch" and provider.calls == []
    with pytest.raises(ToolValidationError):
        desk._freshservice_tickets_get(_ctx(), {"connector_id": CONNECTOR, "ticket_id": 4242})
    assert provider.calls == []


def _source(**over):
    """The approved measurement source a receipt-bound read is constrained to."""
    return {"connector_id": CONNECTOR, "environment": "acceptance", "account": "acme-msp", "record_id": "4242", **over}


def _measure_ctx(expected, env="acceptance"):
    return SimpleNamespace(**{**vars(_ctx(env=env)), "connector_id": CONNECTOR, "expected_measurement_source": expected})


def test_receipt_bound_read_reports_the_original_source_it_measured(provider):
    read = desk._freshservice_tickets_get(_measure_ctx(_source()), {"connector_id": CONNECTOR, "ticket_id": 4242})
    assert read.success and read.connector_id == CONNECTOR
    assert read.measurement_source == _source()
    assert provider.calls == [("GET", "/api/v2/tickets/4242")]
    # An unconstrained read never claims a measurement source.
    plain = desk._freshservice_tickets_get(_ctx(), {"connector_id": CONNECTOR, "ticket_id": 4242})
    assert plain.success and plain.measurement_source is None


@pytest.mark.parametrize("change", [
    "other_requested_ticket", "other_connector_param", "other_context_environment", "expected_other_account",
    "expected_malformed", "nango_reports_other_account", "provider_returns_other_ticket",
    "provider_returns_unidentified_ticket"])
def test_receipt_bound_read_refuses_any_other_or_unproven_source(provider, change):
    expected, params, env = _source(), {"connector_id": CONNECTOR, "ticket_id": 4242}, "acceptance"
    if change == "other_requested_ticket":
        params["ticket_id"] = 4243
    elif change == "other_connector_param":
        params["connector_id"] = "22222222-2222-4222-8222-222222222222"
    elif change == "other_context_environment":
        env = "production"
    elif change == "expected_other_account":
        expected = _source(account="other-msp")
    elif change == "expected_malformed":
        expected = {**_source(), "record_id": "04242"}
    elif change == "nango_reports_other_account":
        provider.connection["connection_config"]["subdomain"] = "other-msp"
    elif change == "provider_returns_other_ticket":
        provider.ticket["ticket"]["id"] = 4243
    elif change == "provider_returns_unidentified_ticket":
        provider.ticket["ticket"].pop("id")
    with pytest.raises(ToolValidationError):
        desk._freshservice_tickets_get(_measure_ctx(expected, env=env), params)
    assert ("PUT", "/api/v2/tickets/4242") not in provider.calls


def test_unpinned_connectors_keep_their_existing_behaviour(provider):
    provider.connector["config"].pop("freshservice_subdomain")
    provider.connection["connection_config"]["subdomain"] = "anything"
    result = desk._freshservice_ticket_update_status(_ctx(), _params())
    assert result.success and provider.calls == [("PUT", "/api/v2/tickets/4242")]


@pytest.mark.parametrize("change", [None, "config_workspace", "config_client", "record_workspace",
                                    "record_client", "missing_workspace", "missing_client", "binding_ticket"])
def test_prepared_objective_read_retains_sealed_provider_scope(provider, change):
    ctx = _measure_ctx(_source())
    ctx.expected_measurement_binding = _binding()
    if change == "config_workspace":
        provider.connector["config"]["freshservice_workspace_id"] = 8
    elif change == "config_client":
        provider.connector["config"]["freshservice_client_id"] = 10
    elif change == "record_workspace":
        provider.ticket["ticket"]["workspace_id"] = 8
    elif change == "record_client":
        provider.ticket["ticket"]["client_id"] = 10
    elif change == "missing_workspace":
        provider.ticket["ticket"].pop("workspace_id")
    elif change == "missing_client":
        provider.ticket["ticket"].pop("client_id")
    elif change == "binding_ticket":
        ctx.expected_measurement_binding["arguments"]["ticket_id"] = 4243
    params = {"connector_id": CONNECTOR, "ticket_id": 4242}
    if change is None:
        assert desk._freshservice_tickets_get(ctx, params).measurement_source == _source()
    else:
        with pytest.raises(ToolValidationError):
            desk._freshservice_tickets_get(ctx, params)
        if change.startswith("config") or change == "binding_ticket":
            assert provider.calls == []
    assert all(method == "GET" for method, _ in provider.calls)
