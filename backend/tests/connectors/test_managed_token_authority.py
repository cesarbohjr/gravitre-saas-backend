"""Vendor, scope and credential authority at the managed OAuth bridge."""
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from app.connectors.managed_oauth import managed_oauth_tokens


class TestManagedTokenAuthority(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.query = self.client.table.return_value
        for method in ("select", "eq", "is_", "limit"):
            getattr(self.query, method).return_value = self.query
        self.row = {
            "id": "c1", "org_id": "o1", "vendor": "slack", "type": "slack",
            "environment": "qa", "status": "healthy",
            "config": {"auth_provider": "managed", "managed_connection_id": "n1",
                       "managed_integration_id": "gravitre-slack"},
        }
        self.query.execute.return_value.data = [self.row]
        self.settings = SimpleNamespace()
        self.remote = patch("app.connectors.managed_oauth.scoped_connection",
                            return_value={"connection_id": "n1", "provider_config_key": "gravitre-slack",
                                          "credentials": {"access_token": "current-token",
                                                          "refresh_token": "never-export"}}).start()
        self.addCleanup(patch.stopall)

    def tokens(self, **kwargs):
        return managed_oauth_tokens(self.client, "o1", "c1", self.settings,
                                    environment_name="qa", **kwargs)

    def test_expected_vendor_gets_only_ephemeral_access_token(self):
        self.assertEqual(self.tokens(expected_vendor="slack"), {"access_token": "current-token"})
        self.remote.assert_called_once_with(self.settings, connection_id="n1", integration_id="gravitre-slack",
                                            org_id="o1", connector_id="c1")
        self.query.eq.assert_any_call("org_id", "o1")
        self.query.eq.assert_any_call("environment", "qa")
        self.query.update.assert_not_called()

    def test_wrong_vendor_denied_before_remote_lookup(self):
        with self.assertRaisesRegex(ValueError, "vendor mismatch"):
            self.tokens(expected_vendor="google_ads")
        self.remote.assert_not_called()

    def test_google_family_does_not_accept_slack(self):
        with self.assertRaisesRegex(ValueError, "vendor mismatch"):
            self.tokens(allowed_vendors=frozenset({"google_analytics", "google_ads"}))
        self.remote.assert_not_called()

    def test_wrong_integration_denied_before_remote_lookup(self):
        self.row["config"]["managed_integration_id"] = "gravitre-google-ads"
        with self.assertRaisesRegex(ValueError, "authorization is incomplete"):
            self.tokens(expected_vendor="slack")
        self.remote.assert_not_called()

    def test_pending_managed_reconnect_uses_confirmed_identity(self):
        self.row["config"].update(managed_auth_pending=True, managed_auth_pending_integration_id="wrong")
        self.assertEqual(self.tokens(expected_vendor="slack"), {"access_token": "current-token"})
        self.remote.assert_called_once()

    def test_wrong_selected_tenant_or_environment_denied(self):
        for key, value in (("org_id", "other"), ("environment", "production"), ("id", "other")):
            with self.subTest(key=key):
                original = self.row[key]
                self.row[key] = value
                with self.assertRaisesRegex(ValueError, "identity mismatch"):
                    self.tokens(expected_vendor="slack")
                self.row[key] = original
        self.remote.assert_not_called()

    def test_native_matching_account_retains_native_resolution(self):
        self.row["config"] = {"auth_type": "oauth"}
        self.assertIsNone(self.tokens(expected_vendor="slack"))
        self.remote.assert_not_called()

    def test_native_wrong_vendor_cannot_trigger_unrelated_secret_fallback(self):
        self.row["config"] = {"auth_type": "oauth"}
        with self.assertRaisesRegex(ValueError, "vendor mismatch"):
            self.tokens(expected_vendor="google_ads")
        self.remote.assert_not_called()

    def test_missing_scoped_row_is_not_native_fallback_authority(self):
        self.query.execute.return_value.data = []
        with self.assertRaisesRegex(ValueError, "authorization scope"):
            self.tokens(expected_vendor="slack")
        self.remote.assert_not_called()

    def test_proxy_only_provider_does_not_export_credentials(self):
        self.row.update(vendor="freshservice", type="freshservice")
        self.row["config"]["managed_integration_id"] = "freshservice"
        with self.assertRaisesRegex(ValueError, "authorization is incomplete"):
            self.tokens(expected_vendor="freshservice")
        self.remote.assert_not_called()

    def test_google_alias_binds_to_canonical_vendor_and_integration(self):
        self.row.update(vendor="ga4", type="google_analytics")
        self.row["config"]["managed_integration_id"] = "gravitre-google-analytics"
        self.remote.return_value["provider_config_key"] = "gravitre-google-analytics"
        self.assertEqual(self.tokens(expected_vendor="google_analytics"), {"access_token": "current-token"})
        self.remote.assert_called_once_with(self.settings, connection_id="n1",
                                            integration_id="gravitre-google-analytics",
                                            org_id="o1", connector_id="c1")

class TestGoogleVendorSessionContract(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.settings = SimpleNamespace(connector_secrets_encryption_key="synthetic")
        self.addCleanup(patch.stopall)

    def test_existing_keyword_vendor_is_supported_and_normalized(self):
        from app.connectors import google_vendor_oauth as google

        with patch("app.connectors.managed_oauth.managed_oauth_tokens",
                   return_value={"access_token": "managed"}) as managed:
            token, error = google.ensure_google_vendor_session(
                self.client, "org", "connector", self.settings, environment_name="qa", vendor="Google Ads",
            )
        self.assertEqual((token, error), ("managed", None))
        self.assertEqual(managed.call_args.kwargs["expected_vendor"], "google_ads")
        self.assertEqual(managed.call_args.kwargs["allowed_vendors"], google.GOOGLE_OAUTH_VENDORS)

    def test_managed_denial_does_not_fall_back_to_native_oauth(self):
        from app.connectors import google_vendor_oauth as google

        with (
            patch("app.connectors.managed_oauth.managed_oauth_tokens", side_effect=ValueError("vendor mismatch")),
            patch.object(google, "load_oauth_tokens") as native,
        ):
            token, error = google.ensure_google_vendor_session(
                self.client, "org", "connector", self.settings, environment_name="qa", vendor="gmail",
            )
        self.assertIsNone(token)
        self.assertIn("Managed authorization unavailable", error)
        native.assert_not_called()

    def test_correct_native_oauth_account_retains_original_path(self):
        from app.connectors import google_vendor_oauth as google

        with (
            patch("app.connectors.managed_oauth.managed_oauth_tokens", return_value=None),
            patch.object(google, "google_oauth_credentials", return_value=("client", "secret")),
            patch.object(google, "load_oauth_tokens", return_value={"access_token": "native-token"}),
            patch.object(google, "token_needs_refresh", return_value=False),
        ):
            result = google.ensure_google_vendor_session(
                self.client, "org", "connector", self.settings, environment_name="qa", vendor="gmail",
            )
        self.assertEqual(result, ("native-token", None))

    def test_analytics_resolver_requires_analytics_vendor(self):
        from app.connectors import google_analytics_oauth as analytics

        with patch("app.connectors.managed_oauth.managed_oauth_tokens",
                   return_value={"access_token": "managed"}) as managed:
            result = analytics.refresh_google_analytics_tokens_if_needed(
                self.client, "org", "connector", self.settings, environment_name="qa",
            )
        self.assertEqual(result, ({"access_token": "managed"}, None))
        self.assertEqual(managed.call_args.kwargs["expected_vendor"], "google_analytics")

class TestGovernedGoogleToolToken(unittest.TestCase):
    def test_explicit_connector_id_cannot_use_other_vendor_token(self):
        from app.services import tool_service
        from app.services.tool_types import ToolValidationError
        ctx = SimpleNamespace(client=MagicMock(), org_id="org", settings=SimpleNamespace(), environment_name="qa")
        with (
            patch.object(tool_service, "_connector_by_type", return_value={"id": "c1", "vendor": "google_ads"}),
            patch.object(tool_service, "_enforce_tool_rate_limit") as rate,
            patch("app.connectors.google_vendor_oauth.ensure_google_vendor_session") as session,
        ):
            with self.assertRaisesRegex(ToolValidationError, "vendor mismatch"):
                tool_service._google_vendor_token(ctx, "gmail", {"connector_id": "c1"})
        rate.assert_not_called()
        session.assert_not_called()

    def test_managed_google_calendar_denial_does_not_use_legacy_credential(self):
        from app.services import tool_service
        from app.services.tool_types import ToolAuthExpiredError
        ctx = SimpleNamespace(client=MagicMock(), org_id="org", settings=SimpleNamespace(), environment_name="qa")
        with (
            patch.object(tool_service, "_connector_by_type", return_value={
                "id": "c1", "vendor": "google_calendar", "config": {"auth_provider": "managed"},
            }),
            patch.object(tool_service, "_enforce_tool_rate_limit"),
            patch("app.connectors.google_vendor_oauth.ensure_google_vendor_session",
                  return_value=(None, "Managed authorization unavailable")) as session,
            patch.object(tool_service, "get_decrypted_secret") as legacy,
        ):
            with self.assertRaises(ToolAuthExpiredError):
                tool_service._google_vendor_token(ctx, "google_calendar", {"connector_id": "c1"})
        self.assertEqual(session.call_args.kwargs["vendor"], "google_calendar")
        legacy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
