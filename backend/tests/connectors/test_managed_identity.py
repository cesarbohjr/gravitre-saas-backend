"""Exact managed integration lookup and confirmed-account health contracts."""
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from app.connectors.managed_health import managed_auth_status
from app.connectors.nango_registry import get_nango_connector_spec


class TestManagedIdentity(unittest.TestCase):
    def test_existing_freshservice_provider_is_not_switched_by_registry_upgrade(self):
        spec = get_nango_connector_spec("freshservice")
        self.assertEqual((spec.integration_id, spec.auth_mode), ("freshservice", "BASIC"))
        self.assertIs(get_nango_connector_spec("freshservice", integration_id="freshservice"), spec)
        self.assertIsNone(get_nango_connector_spec("freshservice", integration_id="gravitre-freshservice-oauth"))

    def test_exact_registry_identity_cannot_cross_vendors(self):
        self.assertIsNone(get_nango_connector_spec("front", integration_id="freshservice"))
        self.assertIsNone(get_nango_connector_spec("slack", integration_id="front"))
        self.assertEqual(get_nango_connector_spec("Slack", integration_id="gravitre-slack").vendor, "slack")

    def status(self, config, status="active"):
        client = MagicMock()
        q = client.table.return_value
        for method in ("select", "eq", "is_", "limit"):
            getattr(q, method).return_value = q
        q.execute.return_value.data = [{"vendor": "freshservice", "type": "freshservice",
                                        "config": config, "status": status}]
        settings = SimpleNamespace(nango_secret_key="synthetic", nango_webhook_signing_key="synthetic")
        with patch("app.connectors.managed_health.httpx.Client") as http:
            value = managed_auth_status(client, "org", "connector", settings, environment_name="qa")
        http.assert_not_called()
        q.eq.assert_any_call("org_id", "org")
        q.eq.assert_any_call("environment", "qa")
        return value

    def test_pending_attempt_does_not_change_confirmed_health(self):
        self.assertEqual(self.status({
            "auth_provider": "managed", "managed_connection_id": "current",
            "managed_integration_id": "freshservice", "managed_auth_pending": True,
            "managed_auth_pending_integration_id": "unknown",
        }), "connected")

    def test_wrong_confirmed_integration_fails_closed(self):
        self.assertEqual(self.status({
            "auth_provider": "managed", "managed_connection_id": "current",
            "managed_integration_id": "front",
        }), "misconfigured")

    def test_unconfirmed_new_connector_is_pending(self):
        self.assertEqual(self.status({"auth_provider": "managed"}, "pending_auth"), "pending_auth")


if __name__ == "__main__":
    unittest.main()
