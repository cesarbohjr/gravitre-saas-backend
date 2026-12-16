"""Offline provider adapter authority tests; no provider requests or secrets."""
from __future__ import annotations

import json
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import httpx

from app.connectors import (
    ahrefs_api, bamboohr, connector_tool_auth, generic_oauth, greenhouse,
    phase2_connector_tools as phase2,
)
from app.connectors.catalog_http import executor as catalog
from app.connectors.catalog_http.profiles import VENDOR_HTTP_PROFILES, VendorHttpProfile
from app.connectors.provider_adapter_authority import MANAGED_AUTH_UNAVAILABLE
from app.services.tool_types import ToolAuthExpiredError, ToolValidationError


class TestGenericRoute(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.query = self.client.table.return_value
        for method in ("select", "eq", "is_", "limit"):
            getattr(self.query, method).return_value = self.query
        self.row = {"id": "c1", "org_id": "o1", "vendor": "slack", "type": "slack",
                    "environment": "qa", "status": "healthy",
                    "config": {"auth_provider": "managed", "managed_connection_id": "n1",
                               "managed_integration_id": "gravitre-slack"}}
        self.query.execute.return_value.data = [self.row]
        self.settings = SimpleNamespace()
        self.remote = patch("app.connectors.managed_oauth.scoped_connection",
                            return_value={"connection_id": "n1", "provider_config_key": "gravitre-slack",
                                          "credentials": {"access_token": "current-token"}}).start()
        self.native = patch.object(generic_oauth, "load_oauth_tokens",
                                   return_value={"access_token": "old-native-token"}).start()
        self.addCleanup(patch.stopall)

    def session(self, vendor="slack", environment="qa"):
        return generic_oauth.ensure_generic_session(
            self.client, "o1", "c1", self.settings, vendor=vendor, environment_name=environment,
        )

    def test_reviewed_managed_route_returns_only_current_bound_token(self):
        self.assertEqual(self.session(), ("current-token", None))
        self.remote.assert_called_once_with(self.settings, connection_id="n1", integration_id="gravitre-slack",
                                            org_id="o1", connector_id="c1")
        self.native.assert_not_called()
        self.query.eq.assert_any_call("environment", "qa")

    def test_wrong_vendor_or_environment_never_reuses_native_token(self):
        for vendor, environment in (("github", "qa"), ("slack", "other")):
            with self.subTest(vendor=vendor, environment=environment):
                self.assertEqual(self.session(vendor, environment), (None, MANAGED_AUTH_UNAVAILABLE))
        self.remote.assert_not_called()
        self.native.assert_not_called()

    def test_unsupported_managed_provider_cannot_export_proxy_credentials(self):
        self.row.update(vendor="freshservice", type="freshservice")
        self.row["config"]["managed_integration_id"] = "freshservice"
        self.assertEqual(self.session("freshservice"), (None, MANAGED_AUTH_UNAVAILABLE))
        self.remote.assert_not_called()
        self.native.assert_not_called()

    def test_managed_outage_is_soft_failure_without_native_or_refresh(self):
        self.remote.side_effect = httpx.ConnectError("synthetic managed failure")
        with patch.object(generic_oauth, "refresh_generic_token") as refresh:
            self.assertEqual(self.session(), (None, MANAGED_AUTH_UNAVAILABLE))
        self.native.assert_not_called()
        refresh.assert_not_called()

    def test_managed_status_does_not_require_native_credentials(self):
        with patch.object(generic_oauth, "generic_oauth_configured", return_value=False) as configured:
            status = generic_oauth.generic_connection_auth_status(
                self.client, "o1", "c1", self.settings, vendor="slack", environment_name="qa",
            )
        self.assertEqual(status, "connected")
        configured.assert_not_called()
        self.native.assert_not_called()

    def test_native_session_and_refresh_failure_remain_compatible(self):
        self.row.update(vendor="apollo", type="apollo", config={"auth_type": "oauth"})
        with (
            patch.object(generic_oauth, "_connector_context", return_value={"subdomain": "", "instance_url": ""}),
            patch.object(generic_oauth, "token_needs_refresh", return_value=False),
        ):
            self.assertEqual(self.session("apollo"), ("old-native-token", None))
        self.native.assert_called_once()
        self.remote.assert_not_called()

    def test_native_refresh_failure_still_soft_fails(self):
        self.row.update(vendor="apollo", type="apollo", config={"auth_type": "oauth"})
        self.native.return_value = {"access_token": "stale", "refresh_token": "revoked"}
        with (
            patch.object(generic_oauth, "_connector_context", return_value={"subdomain": "", "instance_url": ""}),
            patch.object(generic_oauth, "token_needs_refresh", return_value=True),
            patch.object(generic_oauth, "generic_credentials", return_value=("cid", "secret")),
            patch.object(generic_oauth, "refresh_generic_token", side_effect=ValueError("synthetic revoked grant")),
            patch.object(generic_oauth, "mark_connector_oauth_failure") as failure,
            patch.object(generic_oauth, "store_oauth_tokens") as store,
        ):
            self.assertEqual(self.session("apollo"), (None, "Token refresh failed"))
        failure.assert_called_once()
        store.assert_not_called()


class TestDedicatedAndDualAdapters(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.settings = SimpleNamespace()
        self.ctx = SimpleNamespace(client=self.client, org_id="o1", settings=self.settings,
                                   connector_id=None, environment_name="qa")

    def test_native_key_adapters_reject_managed_marker_without_secret_read(self):
        for module, resolver, error in (
            (ahrefs_api, ahrefs_api.resolve_ahrefs_connector, ahrefs_api.AhrefsAPIError),
            (bamboohr, bamboohr.resolve_bamboohr_credentials, bamboohr.BambooHRAPIError),
            (greenhouse, greenhouse.resolve_greenhouse_api_key, greenhouse.GreenhouseAPIError),
        ):
            for config in ({"auth_provider": "managed"}, json.dumps({"auth_provider": "managed"})):
                with (
                    self.subTest(module=module.__name__, config=config),
                    patch.object(module, "get_connector", return_value={"id": "c1", "config": config}),
                    patch.object(module, "get_decrypted_secret", return_value="stale") as secret,
                ):
                    with self.assertRaises(error) as caught:
                        resolver(self.client, "o1", "c1", self.settings, environment_name="qa")
                    self.assertEqual(caught.exception.status_code, 401)
                    secret.assert_not_called()

    def test_native_key_adapters_keep_existing_credential_contracts(self):
        config = {"auth_type": "api_key", "subdomain": "acme"}
        for module, resolver, expected in (
            (ahrefs_api, ahrefs_api.resolve_ahrefs_connector, ("c1", "native")),
            (bamboohr, bamboohr.resolve_bamboohr_credentials, ("c1", "acme", "native")),
            (greenhouse, greenhouse.resolve_greenhouse_api_key, ("c1", "native")),
        ):
            with (
                self.subTest(module=module.__name__),
                patch.object(module, "get_connector", return_value={"id": "c1", "config": config}),
                patch.object(module, "get_decrypted_secret", return_value="native") as secret,
            ):
                self.assertEqual(resolver(self.client, "o1", "c1", self.settings, environment_name="qa"), expected)
                self.assertEqual(secret.call_args.kwargs["org_id"], "o1")

    def test_native_bamboohr_and_greenhouse_preserve_basic_auth_and_v1(self):
        with patch.object(httpx, "Client") as client:
            request = client.return_value.__enter__.return_value.request
            request.return_value = httpx.Response(200, json=[])
            bamboohr.list_employees("https://api.bamboohr.com/api/gateway.php/acme/v1", "native")
            self.assertEqual(request.call_args.kwargs["auth"], ("native", "x"))
            greenhouse.list_applications("native", job_id="123")
            self.assertEqual(request.call_args.args[1], "https://harvest.greenhouse.io/v1/applications")
            self.assertEqual(request.call_args.kwargs["auth"], ("native", ""))
            self.assertEqual(request.call_args.kwargs["params"], {"job_id": "123"})

    def test_dual_auth_paths_do_not_fall_back_after_managed_denial(self):
        row = {"id": "c1", "config": {"subdomain": "acme", "auth_provider": "managed"}}
        with (
            patch.object(connector_tool_auth, "ensure_generic_session", return_value=(None, MANAGED_AUTH_UNAVAILABLE)),
            patch.object(connector_tool_auth, "load_oauth_tokens", return_value={"access_token": "old"}) as native,
            patch.object(connector_tool_auth, "get_decrypted_secret", return_value="old") as key,
        ):
            self.assertIsNone(connector_tool_auth.resolve_github_access_token(self.client, "o1", "c1", self.settings))
            self.assertIsNone(connector_tool_auth.resolve_microsoft365_access_token(self.client, "o1", "c1", self.settings))
            self.assertEqual(connector_tool_auth.resolve_zendesk_auth(self.client, "o1", row, self.settings),
                             ("acme", None, None, None))
            native.assert_not_called()
            key.assert_not_called()

    def test_native_github_pat_fallback_still_works(self):
        with (
            patch.object(connector_tool_auth, "ensure_generic_session", return_value=(None, "native expired")),
            patch.object(connector_tool_auth, "load_oauth_tokens", return_value=None),
            patch.object(connector_tool_auth, "get_decrypted_secret", return_value="native-pat"),
        ):
            self.assertEqual(connector_tool_auth.resolve_github_access_token(self.client, "o1", "c1", self.settings),
                             "native-pat")

    def test_phase2_unreviewed_managed_row_denied_before_executor(self):
        for vendor in ("linear", "gitlab", "shopify", "paypal", "brevo", "meta_marketing"):
            with self.subTest(vendor=vendor), patch.object(
                phase2, "get_connector_by_type",
                return_value={"id": "c1", "config": {"auth_provider": "managed"}},
            ):
                with self.assertRaises(ToolAuthExpiredError):
                    phase2._resolve_connector(self.ctx, {}, vendor)

    def test_linear_never_reads_stale_key_after_managed_failure(self):
        with (
            patch.object(phase2, "_oauth_token", side_effect=ToolAuthExpiredError(MANAGED_AUTH_UNAVAILABLE)),
            patch.object(phase2, "get_decrypted_secret", return_value="old") as key,
        ):
            with self.assertRaises(ToolAuthExpiredError):
                phase2._linear_token(self.ctx, "c1")
            key.assert_not_called()

    def test_catalog_api_key_and_generic_oauth_do_not_export_managed_secrets(self):
        with (
            patch.object(catalog, "get_decrypted_secret", return_value="old") as key,
            patch.object(catalog, "ensure_generic_session", return_value=("unexpected", None)) as oauth,
        ):
            for vendor in ("bamboohr", "shopify", "gitlab"):
                with self.subTest(vendor=vendor), self.assertRaises(ToolAuthExpiredError):
                    catalog._resolve_auth(self.ctx, VENDOR_HTTP_PROFILES[vendor],
                                          {"id": "c1", "config": {"auth_provider": "managed"}})
            key.assert_not_called()
            oauth.assert_not_called()

    def test_catalog_slack_passes_exact_environment_to_reviewed_resolver(self):
        profile = VendorHttpProfile("slack", "slack", "https://slack.com/api", "slack_bot")
        with patch.object(catalog, "resolve_slack_bot_token", return_value="bound") as resolver:
            headers, cid = catalog._resolve_auth(
                self.ctx, profile, {"id": "c1", "config": {"auth_provider": "managed"}},
            )
        self.assertEqual((headers["Authorization"], cid), ("Bearer bound", "c1"))
        self.assertEqual(resolver.call_args.kwargs["environment_name"], "qa")


class TestShopifyRoute(unittest.TestCase):
    def test_oauth_and_execution_share_validated_store_host(self):
        spec = generic_oauth.OAUTH_PROVIDER_REGISTRY["shopify"]
        authorize = generic_oauth.generic_authorize_url(
            spec, client_id="synthetic", redirect_uri="https://test.invalid", state="state",
            subdomain="authorized-store.myshopify.com",
        )
        self.assertTrue(authorize.startswith("https://authorized-store.myshopify.com/admin/oauth/authorize?"))
        resolved = generic_oauth._resolved_spec("shopify", subdomain="authorized-store", instance_url="")
        self.assertEqual(resolved.token_url, "https://authorized-store.myshopify.com/admin/oauth/access_token")
        with self.assertRaises(ValueError):
            generic_oauth._resolved_spec("shopify", subdomain="evil.invalid/", instance_url="")
        with self.assertRaises(ValueError):
            generic_oauth.generic_authorize_url(
                spec, client_id="synthetic", redirect_uri="https://test.invalid", state="state",
                subdomain="evil.invalid/",
            )

    def test_invalid_store_cannot_trigger_token_refresh(self):
        client = MagicMock()
        query = client.table.return_value
        for method in ("select", "eq", "is_", "limit"):
            getattr(query, method).return_value = query
        query.execute.return_value.data = [{"config": {"subdomain": "evil.invalid/"}}]
        with (
            patch.object(generic_oauth, "load_oauth_tokens", return_value={"access_token": "stale", "refresh_token": "old"}),
            patch.object(generic_oauth, "refresh_generic_token") as refresh,
        ):
            self.assertEqual(generic_oauth.ensure_generic_session(
                client, "o1", "c1", SimpleNamespace(), vendor="shopify", environment_name="qa",
            ), (None, "Reconnect Shopify with a valid store subdomain"))
            refresh.assert_not_called()

    def test_same_store_bound_to_oauth_subdomain_in_both_executors(self):
        profile = VENDOR_HTTP_PROFILES["shopify"]
        for config in (
            {"subdomain": "authorized-store", "shop": "old-store"},
            {"shop_domain": "authorized-store.myshopify.com"},
            json.dumps({"subdomain": "authorized-store"}),
        ):
            row = {"config": config}
            expected = "https://authorized-store.myshopify.com/admin/api/2024-01"
            self.assertEqual(phase2._format_base_url("shopify", row), expected)
            self.assertEqual(catalog._format_base_url(profile, row), expected)

    def test_invalid_shop_cannot_construct_an_arbitrary_origin(self):
        for value in ("https://attacker.invalid", "attacker.invalid/", "evil@host", "a/b", ""):
            row = {"config": {"subdomain": value}}
            with self.subTest(value=value):
                with self.assertRaises(ToolValidationError):
                    phase2._format_base_url("shopify", row)
                with self.assertRaises(ToolValidationError):
                    catalog._format_base_url(VENDOR_HTTP_PROFILES["shopify"], row)


if __name__ == "__main__":
    unittest.main()
