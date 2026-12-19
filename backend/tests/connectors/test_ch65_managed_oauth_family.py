"""CH-65: opt-in managed OAuth for Ahrefs, Linear, GitLab and Meta Marketing.

Ported from PR #611 (``test_catalog_oauth_coverage.py``) into development's
managed fallback framework. Offline: every provider and managed-auth call is a
local fake; no network, credentials or live provider.

BambooHR, Greenhouse, PayPal and Shopify are on hold and must stay absent from
every managed registry, catalog and action list.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.connectors import ahrefs_api, generic_oauth, managed_setup, phase2_connector_tools as tools
from app.connectors.managed_oauth import ManagedOAuthAccessToken, managed_oauth_tokens
from app.connectors.managed_oauth_inputs import oauth_input_fields
from app.connectors.nango_registry import (
    NANGO_CONNECTOR_REGISTRY, NANGO_FALLBACK_REGISTRY, get_nango_connector_spec,
)
from app.connectors.phase2_connector_routes import PHASE2_ROUTES
from app.connectors.provider_adapter_authority import MANAGED_AUTH_UNAVAILABLE
from app.services.ahrefs_tools import AHREFS_TOOL_EXECUTORS
from app.services.catalog_write_authority import invoke_action_requires_write_approval
from app.services.tool_types import ToolAuthExpiredError

APPROVED = {
    "ahrefs": ("ahrefs", "gravitre-ahrefs"),
    "linear": ("linear", "gravitre-linear"),
    "gitlab": ("gitlab", "gravitre-gitlab"),
    "meta_marketing": ("facebook", "gravitre-meta-marketing"),
}
HELD = ("bamboohr", "greenhouse", "paypal", "shopify")
PHASE2_APPROVED = ("linear", "gitlab", "meta_marketing")

WRITE_ACTIONS = {
    "ahrefs.projects.create", "ahrefs.rank_tracker.add", "ahrefs.brand_radar.prompts.track",
    "linear.issues.create", "linear.issues.update",
    "gitlab.issues.create", "gitlab.merge_requests.create",
    "meta_marketing.campaigns.create", "meta_marketing.campaigns.update", "meta_marketing.adsets.update",
}
READ_ACTIONS = {
    "ahrefs.backlinks.list", "ahrefs.keywords.list", "ahrefs.domain.rating",
    "ahrefs.competitors.compare", "ahrefs.top_pages.list", "ahrefs.brand_radar.overview",
    "ahrefs.brand_radar.prompts.list", "ahrefs.brand_radar.competitors.compare",
    "ahrefs.brand_radar.exports.run",
    "linear.issues.list", "linear.issues.get", "linear.issues.search",
    "gitlab.projects.list", "gitlab.issues.list", "gitlab.merge_requests.list",
    "meta_marketing.campaigns.list", "meta_marketing.adsets.list",
}


def _approved_actions() -> set[str]:
    return set(AHREFS_TOOL_EXECUTORS) | {a for a in PHASE2_ROUTES if a.split(".", 1)[0] in PHASE2_APPROVED}


def _managed_row(vendor: str, **config) -> dict:
    return {
        "id": "c1", "org_id": "o1", "vendor": vendor, "type": vendor,
        "environment": "qa", "status": "healthy",
        "config": {"auth_provider": "managed", "managed_connection_id": "n1",
                   "managed_integration_id": APPROVED[vendor][1], **config},
    }


def _client(row: dict | None) -> MagicMock:
    client = MagicMock()
    query = client.table.return_value
    for method in ("select", "eq", "is_", "limit"):
        getattr(query, method).return_value = query
    query.execute.return_value.data = [row] if row else []
    return client


def _remote(vendor: str, token: str = "current-token") -> dict:
    return {"connection_id": "n1", "provider_config_key": APPROVED[vendor][1],
            "credentials": {"access_token": token, "refresh_token": "never-export"}}


def _ctx(client: MagicMock) -> SimpleNamespace:
    return SimpleNamespace(client=client, org_id="o1", settings=SimpleNamespace(disable_connectors=False),
                           connector_id=None, environment_name="qa")


# ---------------------------------------------------------------- registry

@pytest.mark.parametrize("vendor", sorted(APPROVED))
def test_approved_vendor_is_an_opt_in_interactive_oauth_fallback(vendor):
    provider, integration_id = APPROVED[vendor]
    spec = get_nango_connector_spec(vendor)
    assert spec is NANGO_FALLBACK_REGISTRY[vendor]
    assert (spec.provider, spec.integration_id, spec.auth_mode) == (provider, integration_id, "OAUTH2")
    assert spec.native_fallback is True
    # Opt-in only: the native picker entry and existing native accounts are untouched.
    assert vendor not in NANGO_CONNECTOR_REGISTRY
    assert get_nango_connector_spec(vendor, integration_id="unrelated") is None
    assert get_nango_connector_spec(vendor, integration_id=integration_id) is spec
    # An integration identity never crosses vendors.
    for other in sorted(set(APPROVED) - {vendor}):
        assert get_nango_connector_spec(other, integration_id=integration_id) is None


@pytest.mark.parametrize("vendor", HELD)
def test_held_connectors_are_absent_from_every_managed_registry_and_catalog(vendor):
    assert vendor not in NANGO_CONNECTOR_REGISTRY
    assert vendor not in NANGO_FALLBACK_REGISTRY
    assert get_nango_connector_spec(vendor) is None
    assert get_nango_connector_spec(vendor.upper()) is None
    assert oauth_input_fields(vendor) == []
    assert vendor not in managed_setup.MANAGED_NATIVE_ACTION_VENDORS
    frontend = json.loads((Path(__file__).parents[3] / "apps/web/lib/managed-connectors.json").read_text())
    assert vendor not in {row["vendorKey"] for row in frontend}
    integration_ids = {spec.integration_id for spec in
                       (*NANGO_CONNECTOR_REGISTRY.values(), *NANGO_FALLBACK_REGISTRY.values())}
    assert not any(vendor in key for key in integration_ids)
    # A managed marker on a held phase-2 provider is denied before any executor,
    # even with a complete-looking confirmed identity.
    if vendor in {"paypal", "shopify"}:
        row = {"id": "c1", "vendor": vendor, "type": vendor,
               "config": {"auth_provider": "managed", "managed_connection_id": "n1",
                          "managed_integration_id": f"gravitre-{vendor}", "subdomain": "store"}}
        with patch.object(tools, "get_connector_by_type", return_value=row):
            with pytest.raises(ToolAuthExpiredError):
                tools._resolve_connector(_ctx(MagicMock()), {}, vendor)


def test_fallback_registry_is_exactly_the_reviewed_set():
    assert set(NANGO_FALLBACK_REGISTRY) == {"slack", "google_ads", "google_analytics", *APPROVED}
    assert managed_setup.MANAGED_NATIVE_ACTION_VENDORS == frozenset(APPROVED)


# ------------------------------------------------------------ token bridge

@pytest.mark.parametrize("vendor", sorted(APPROVED))
def test_bridge_returns_only_the_current_token_bound_to_org_environment_and_vendor(vendor):
    client = _client(_managed_row(vendor))
    settings = SimpleNamespace()
    with patch("app.connectors.managed_oauth.scoped_connection", return_value=_remote(vendor)) as remote:
        result = managed_oauth_tokens(client, "o1", "c1", settings, environment_name="qa", expected_vendor=vendor)
    assert result == {"access_token": "current-token"}  # the refresh token never leaves the bridge
    remote.assert_called_once_with(settings, connection_id="n1", integration_id=APPROVED[vendor][1],
                                   org_id="o1", connector_id="c1")
    query = client.table.return_value
    query.eq.assert_any_call("org_id", "o1")
    query.eq.assert_any_call("id", "c1")
    query.eq.assert_any_call("environment", "qa")
    query.update.assert_not_called()


@pytest.mark.parametrize("vendor", sorted(APPROVED))
@pytest.mark.parametrize("field,value", [("org_id", "other-org"), ("environment", "production"), ("id", "other")])
def test_bridge_denies_wrong_organization_environment_or_connector(vendor, field, value):
    row = _managed_row(vendor)
    row[field] = value
    with patch("app.connectors.managed_oauth.scoped_connection") as remote:
        with pytest.raises(ValueError, match="identity mismatch"):
            managed_oauth_tokens(_client(row), "o1", "c1", SimpleNamespace(),
                                 environment_name="qa", expected_vendor=vendor)
    remote.assert_not_called()


@pytest.mark.parametrize("vendor", sorted(APPROVED))
def test_bridge_denies_another_vendors_row_before_any_remote_lookup(vendor):
    other = next(v for v in sorted(APPROVED) if v != vendor)
    with patch("app.connectors.managed_oauth.scoped_connection") as remote:
        with pytest.raises(ValueError, match="vendor mismatch"):
            managed_oauth_tokens(_client(_managed_row(other)), "o1", "c1", SimpleNamespace(),
                                 environment_name="qa", expected_vendor=vendor)
    remote.assert_not_called()


@pytest.mark.parametrize("vendor", sorted(APPROVED))
@pytest.mark.parametrize("change", [
    {"managed_integration_id": "gravitre-slack"},      # another reviewed integration
    {"managed_integration_id": "unrelated"},
    {"managed_connection_id": ""},                      # never confirmed
    {"managed_connection_id": None},
])
def test_bridge_denies_unconfirmed_or_foreign_integration_identity(vendor, change):
    row = _managed_row(vendor, **change)
    with patch("app.connectors.managed_oauth.scoped_connection") as remote:
        with pytest.raises(ValueError, match="authorization is incomplete"):
            managed_oauth_tokens(_client(row), "o1", "c1", SimpleNamespace(),
                                 environment_name="qa", expected_vendor=vendor)
    remote.assert_not_called()


@pytest.mark.parametrize("vendor", sorted(APPROVED))
@pytest.mark.parametrize("status", ["pending_auth", "needs_connection", "error", "disconnected", "inactive"])
def test_bridge_denies_a_half_connected_account(vendor, status):
    row = _managed_row(vendor)
    row["status"] = status
    with patch("app.connectors.managed_oauth.scoped_connection") as remote:
        with pytest.raises(ValueError, match="authorization is incomplete"):
            managed_oauth_tokens(_client(row), "o1", "c1", SimpleNamespace(),
                                 environment_name="qa", expected_vendor=vendor)
    remote.assert_not_called()


@pytest.mark.parametrize("vendor", sorted(APPROVED))
@pytest.mark.parametrize("failure", [
    httpx.ConnectError("synthetic outage"),
    ValueError("Managed connection ownership could not be verified"),  # foreign tags
])
def test_bridge_outage_or_foreign_ownership_fails_closed(vendor, failure):
    with patch("app.connectors.managed_oauth.scoped_connection", side_effect=failure):
        with pytest.raises(ValueError, match="reconnect this account") as caught:
            managed_oauth_tokens(_client(_managed_row(vendor)), "o1", "c1", SimpleNamespace(),
                                 environment_name="qa", expected_vendor=vendor)
    assert "current-token" not in str(caught.value)


@pytest.mark.parametrize("vendor", sorted(APPROVED))
@pytest.mark.parametrize("body", [
    {"connection_id": "wrong", "provider_config_key": "{integration}", "credentials": {"access_token": "t"}},
    {"connection_id": "n1", "provider_config_key": "gravitre-slack", "credentials": {"access_token": "t"}},
    {"connection_id": "n1", "provider_config_key": "{integration}", "errors": [{"type": "auth"}]},
    {"connection_id": "n1", "provider_config_key": "{integration}", "credentials": {"access_token": " "}},
    {"connection_id": "n1", "provider_config_key": "{integration}", "credentials": {}},
])
def test_bridge_rejects_a_mismatched_or_empty_remote_connection(vendor, body):
    body = {key: (APPROVED[vendor][1] if value == "{integration}" else value) for key, value in body.items()}
    with patch("app.connectors.managed_oauth.scoped_connection", return_value=body):
        with pytest.raises(ValueError, match="reconnect this account"):
            managed_oauth_tokens(_client(_managed_row(vendor)), "o1", "c1", SimpleNamespace(),
                                 environment_name="qa", expected_vendor=vendor)


def test_missing_platform_credentials_fail_closed_without_a_token():
    """No managed-auth secret configured: the real client call is refused, never half-connected."""
    settings = SimpleNamespace(nango_secret_key="", nango_api_base_url="https://api.nango.dev")

    def refuse(self, url, **kwargs):  # the only transport the bridge may reach
        return httpx.Response(401, json={"error": "unauthorized"}, request=httpx.Request("GET", url))

    with patch.object(httpx.Client, "get", refuse):
        for vendor in sorted(APPROVED):
            with pytest.raises(ValueError, match="reconnect this account"):
                managed_oauth_tokens(_client(_managed_row(vendor)), "o1", "c1", settings,
                                     environment_name="qa", expected_vendor=vendor)


def test_managed_token_is_typed_and_never_rendered():
    token = ManagedOAuthAccessToken("secret-value")
    assert isinstance(token, str) and token == "secret-value"
    assert "secret-value" not in repr(token)
    assert "secret-value" not in repr({"token": token})
    assert "secret-value" not in repr((token, None))


# -------------------------------------------------- generic session (phase 2)

@pytest.mark.parametrize("vendor", PHASE2_APPROVED)
def test_generic_session_returns_typed_managed_token_and_never_native(vendor):
    client = _client(_managed_row(vendor))
    with (
        patch("app.connectors.managed_oauth.scoped_connection", return_value=_remote(vendor)),
        patch.object(generic_oauth, "load_oauth_tokens", return_value={"access_token": "old-native"}) as native,
        patch.object(generic_oauth, "refresh_generic_token") as refresh,
    ):
        token, error = generic_oauth.ensure_generic_session(
            client, "o1", "c1", SimpleNamespace(), vendor=vendor, environment_name="qa")
    assert (token, error) == ("current-token", None)
    assert isinstance(token, ManagedOAuthAccessToken)
    native.assert_not_called()
    refresh.assert_not_called()


@pytest.mark.parametrize("vendor", PHASE2_APPROVED)
def test_generic_managed_failure_never_loads_native_tokens(vendor):
    client = _client(_managed_row(vendor))
    with (
        patch("app.connectors.managed_oauth.scoped_connection", side_effect=ValueError("expired")),
        patch.object(generic_oauth, "load_oauth_tokens", return_value={"access_token": "old-native"}) as native,
        patch.object(generic_oauth, "refresh_generic_token") as refresh,
    ):
        token, error = generic_oauth.ensure_generic_session(
            client, "o1", "c1", SimpleNamespace(), vendor=vendor, environment_name="qa")
    assert token is None and "reconnect" in error
    native.assert_not_called()
    refresh.assert_not_called()


@pytest.mark.parametrize("vendor", PHASE2_APPROVED)
@pytest.mark.parametrize("asked_vendor,environment", [("slack", "qa"), (None, "production")])
def test_generic_session_denies_wrong_vendor_or_environment(vendor, asked_vendor, environment):
    client = _client(_managed_row(vendor))
    with (
        patch("app.connectors.managed_oauth.scoped_connection") as remote,
        patch.object(generic_oauth, "load_oauth_tokens", return_value={"access_token": "old-native"}) as native,
    ):
        result = generic_oauth.ensure_generic_session(
            client, "o1", "c1", SimpleNamespace(), vendor=asked_vendor or vendor, environment_name=environment)
    assert result == (None, MANAGED_AUTH_UNAVAILABLE)
    remote.assert_not_called()
    native.assert_not_called()


# ------------------------------------------------------- phase 2 executors

@pytest.mark.parametrize("vendor", PHASE2_APPROVED)
def test_confirmed_managed_row_is_admitted_only_for_its_reviewed_vendor(vendor):
    row = _managed_row(vendor)
    with patch.object(tools, "get_connector_by_type", return_value=row):
        assert tools._resolve_connector(_ctx(MagicMock()), {}, vendor) is row
    # The same confirmed row offered to an unreviewed phase-2 executor is denied.
    for unreviewed in ("shopify", "paypal", "brevo"):
        with patch.object(tools, "get_connector_by_type", return_value=row):
            with pytest.raises(ToolAuthExpiredError):
                tools._resolve_connector(_ctx(MagicMock()), {}, unreviewed)
    # ... and to another reviewed vendor's executor.
    for other in (v for v in PHASE2_APPROVED if v != vendor):
        with patch.object(tools, "get_connector_by_type", return_value=row):
            with pytest.raises(ToolAuthExpiredError):
                tools._resolve_connector(_ctx(MagicMock()), {}, other)


@pytest.mark.parametrize("vendor", PHASE2_APPROVED)
@pytest.mark.parametrize("config", [
    {"auth_provider": "managed"},
    {"auth_provider": "managed", "managed_connection_id": "n1"},
    {"auth_provider": "managed", "managed_integration_id": "{integration}"},
    {"auth_provider": "managed", "managed_connection_id": "n1", "managed_integration_id": "gravitre-slack"},
    {"auth_provider": "managed", "managed_connection_id": " ", "managed_integration_id": "{integration}"},
])
def test_unconfirmed_managed_marker_is_denied_before_any_executor(vendor, config):
    config = {k: (APPROVED[vendor][1] if v == "{integration}" else v) for k, v in config.items()}
    for stored in (config, json.dumps(config)):
        row = {"id": "c1", "vendor": vendor, "type": vendor, "config": stored}
        with patch.object(tools, "get_connector_by_type", return_value=row):
            with pytest.raises(ToolAuthExpiredError, match="reconnect"):
                tools._resolve_connector(_ctx(MagicMock()), {}, vendor)


def test_managed_linear_failure_cannot_use_a_legacy_api_key():
    client = _client(_managed_row("linear"))
    with (
        patch.object(tools, "_oauth_token", side_effect=ToolAuthExpiredError("expired")),
        patch.object(tools, "get_decrypted_secret", return_value="old-key") as legacy,
    ):
        with pytest.raises(ToolAuthExpiredError):
            tools._linear_token(_ctx(client), "c1")
    legacy.assert_not_called()


def test_linear_graphql_uses_bearer_only_for_a_managed_token():
    response = httpx.Response(200, json={"data": {"viewer": {"id": "1"}}})
    with patch.object(httpx.Client, "post", return_value=response) as post:
        tools._linear_graphql(ManagedOAuthAccessToken("current"), "query { viewer { id } }")
        assert post.call_args.args[0] == "https://api.linear.app/graphql"
        assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer current"
        tools._linear_graphql("native-key", "query { viewer { id } }")
        assert post.call_args.kwargs["headers"]["Authorization"] == "native-key"


def _run_executor(vendor: str, action: str, token, config: dict, params: dict | None = None) -> MagicMock:
    request = MagicMock(return_value={"result": []})
    row = {"id": "c1", "vendor": vendor, "type": vendor, "config": config}
    with (
        patch.object(tools, "_resolve_connector", return_value=row),
        patch.object(tools, "enforce_rate_limit"),
        patch.object(tools, "_oauth_token", return_value=token),
        patch.object(tools, "_rest_request", request),
    ):
        getattr(tools, f"_exec_{vendor}")(_ctx(MagicMock()), params or {}, action)
    return request


@pytest.mark.parametrize("instance", [
    "https://untrusted.example", "https://gitlab.com.attacker.example", "http://gitlab.com", "https://self-hosted.internal",
])
def test_managed_gitlab_token_only_goes_to_gitlab_com(instance):
    config = {"auth_provider": "managed", "instance_url": instance, "gitlab_url": instance}
    request = _run_executor("gitlab", "gitlab.projects.list", ManagedOAuthAccessToken("current"), config)
    assert request.call_args.kwargs["url"] == "https://gitlab.com/api/v4/projects"
    assert request.call_args.kwargs["headers"]["Authorization"] == "Bearer current"


def test_native_gitlab_self_hosted_route_is_unchanged():
    request = _run_executor("gitlab", "gitlab.projects.list", "native-token",
                            {"instance_url": "https://gitlab.example.com/"})
    assert request.call_args.kwargs["url"] == "https://gitlab.example.com/api/v4/projects"


def test_managed_meta_token_only_goes_to_the_graph_api_host():
    config = {"auth_provider": "managed", "ad_account_id": "123", "instance_url": "https://untrusted.example"}
    request = _run_executor("meta_marketing", "meta_marketing.campaigns.list",
                            ManagedOAuthAccessToken("current"), config)
    assert request.call_args.kwargs["url"] == "https://graph.facebook.com/v21.0/act_123/campaigns"
    assert request.call_args.kwargs["headers"] == {"Authorization": "Bearer current"}


# ------------------------------------------------------------------ Ahrefs

def test_managed_ahrefs_uses_the_bridge_and_never_reads_a_byo_secret():
    row = _managed_row("ahrefs")
    client = _client(row)
    settings = SimpleNamespace()
    with (
        patch.object(ahrefs_api, "get_connector", return_value=row),
        patch.object(ahrefs_api, "get_decrypted_secret", return_value="old-byo-key") as legacy,
        patch("app.connectors.managed_oauth.scoped_connection", return_value=_remote("ahrefs")) as remote,
    ):
        result = ahrefs_api.resolve_ahrefs_connector(client, "o1", "c1", settings, environment_name="qa")
    assert result == ("c1", "current-token")
    legacy.assert_not_called()
    remote.assert_called_once_with(settings, connection_id="n1", integration_id="gravitre-ahrefs",
                                   org_id="o1", connector_id="c1")
    client.table.return_value.eq.assert_any_call("org_id", "o1")
    client.table.return_value.eq.assert_any_call("environment", "qa")


@pytest.mark.parametrize("failure", [ValueError("unavailable"), httpx.ConnectError("synthetic outage")])
def test_managed_ahrefs_failure_never_reads_old_native_credentials(failure):
    row = _managed_row("ahrefs")
    with (
        patch.object(ahrefs_api, "get_connector", return_value=row),
        patch.object(ahrefs_api, "get_decrypted_secret", return_value="old-byo-key") as legacy,
        patch("app.connectors.managed_oauth.scoped_connection", side_effect=failure),
    ):
        with pytest.raises(ahrefs_api.AhrefsAPIError) as caught:
            ahrefs_api.resolve_ahrefs_connector(_client(row), "o1", "c1", SimpleNamespace(), environment_name="qa")
    assert caught.value.status_code == 401
    assert "old-byo-key" not in str(caught.value)
    legacy.assert_not_called()


@pytest.mark.parametrize("stored", [
    {"org_id": "other-org"}, {"environment": "production"}, {"vendor": "linear", "type": "linear"},
    {"status": "pending_auth"},
])
def test_managed_ahrefs_denies_wrong_org_environment_vendor_or_pending(stored):
    resolved = _managed_row("ahrefs")
    scoped = {**_managed_row("ahrefs"), **stored}
    if stored.get("vendor") == "linear":
        scoped["config"]["managed_integration_id"] = "gravitre-linear"
    with (
        patch.object(ahrefs_api, "get_connector", return_value=resolved),
        patch.object(ahrefs_api, "get_decrypted_secret", return_value="old-byo-key") as legacy,
        patch("app.connectors.managed_oauth.scoped_connection") as remote,
    ):
        with pytest.raises(ahrefs_api.AhrefsAPIError) as caught:
            ahrefs_api.resolve_ahrefs_connector(_client(scoped), "o1", "c1", SimpleNamespace(),
                                                environment_name="qa")
    assert caught.value.status_code == 401
    remote.assert_not_called()
    legacy.assert_not_called()


def test_native_ahrefs_byo_key_route_is_unchanged():
    row = {"id": "c1", "config": {"auth_type": "api_key"}}
    with (
        patch.object(ahrefs_api, "get_connector", return_value=row),
        patch.object(ahrefs_api, "get_decrypted_secret", return_value=" native ") as secret,
        patch("app.connectors.managed_oauth.scoped_connection") as remote,
    ):
        assert ahrefs_api.resolve_ahrefs_connector(MagicMock(), "o1", "c1", SimpleNamespace()) == ("c1", "native")
    assert secret.call_args.kwargs["org_id"] == "o1"
    remote.assert_not_called()


# ------------------------------------------------------- write classification

def test_every_exposed_action_is_classified_and_none_is_unlisted():
    assert _approved_actions() == WRITE_ACTIONS | READ_ACTIONS
    assert not WRITE_ACTIONS & READ_ACTIONS


@pytest.mark.parametrize("action", sorted(WRITE_ACTIONS))
def test_write_action_requires_approval_through_the_shared_write_gate(action):
    assert invoke_action_requires_write_approval(action) is True


@pytest.mark.parametrize("action", sorted(READ_ACTIONS))
def test_read_action_is_not_classified_as_a_write(action):
    assert invoke_action_requires_write_approval(action) is False


# ------------------------------------------------------------ setup catalog

def _catalog(settings, inventory=None, failure=None):
    def fake_inventory(*args, **kwargs):
        if failure:
            raise failure
        return inventory or []

    with patch.object(managed_setup, "integration_inventory", fake_inventory):
        result = managed_setup.managed_setup_catalog(settings)
    return result, {entry["vendor"]: entry for entry in result["connectors"]}


def _ready_inventory() -> list[dict]:
    return [{"key": integration_id, "provider": provider, "missing_fields": []}
            for provider, integration_id in APPROVED.values()]


@pytest.mark.parametrize("settings", [
    SimpleNamespace(nango_secret_key="", nango_webhook_signing_key="signing"),
    SimpleNamespace(nango_secret_key="secret", nango_webhook_signing_key=""),
    SimpleNamespace(nango_secret_key=" ", nango_webhook_signing_key=" "),
])
def test_without_platform_credentials_every_approved_connector_is_not_configured(settings):
    result, by_vendor = _catalog(settings, _ready_inventory())
    assert result["configured"] is False and result["inventoryChecked"] is False
    for vendor in APPROVED:
        assert by_vendor[vendor]["available"] is False
        assert by_vendor[vendor]["setupReason"] == "platform_not_configured"


def test_without_provider_client_credentials_connector_is_unavailable():
    settings = SimpleNamespace(nango_secret_key="secret", nango_webhook_signing_key="signing")
    _, by_vendor = _catalog(settings, [])
    assert {by_vendor[v]["setupReason"] for v in APPROVED} == {"integration_missing"}
    incomplete = [{**row, "missing_fields": ["oauth_client_secret"]} for row in _ready_inventory()]
    _, by_vendor = _catalog(settings, incomplete)
    assert {by_vendor[v]["setupReason"] for v in APPROVED} == {"provider_credentials_required"}
    wrong_provider = [{**row, "provider": "unrelated"} for row in _ready_inventory()]
    _, by_vendor = _catalog(settings, wrong_provider)
    assert {by_vendor[v]["setupReason"] for v in APPROVED} == {"provider_mismatch"}
    _, by_vendor = _catalog(settings, failure=httpx.ConnectError("synthetic outage"))
    assert {by_vendor[v]["setupReason"] for v in APPROVED} == {"setup_check_unavailable"}
    assert not any(by_vendor[v]["available"] for v in APPROVED)


def test_configured_catalog_lists_only_the_reviewed_actions_and_no_held_vendor():
    settings = SimpleNamespace(nango_secret_key="secret", nango_webhook_signing_key="signing")
    result, by_vendor = _catalog(settings, _ready_inventory())
    assert result["configured"] is True
    listed: set[str] = set()
    for vendor in APPROVED:
        entry = by_vendor[vendor]
        assert entry["available"] is True and entry["setupReason"] is None
        assert entry["nativeFallback"] is True and entry["authMode"] == "OAUTH2"
        assert entry["support"] == "native_actions" and entry["inputFields"] == []
        assert all(action.startswith(vendor + ".") for action in entry["actions"])
        listed |= set(entry["actions"])
    assert listed == WRITE_ACTIONS | READ_ACTIONS
    assert not set(by_vendor) & set(HELD)
    every_action = {action for entry in result["connectors"] for action in entry["actions"]}
    assert not any(action.split(".", 1)[0] in {*HELD, "brevo"} for action in every_action)
