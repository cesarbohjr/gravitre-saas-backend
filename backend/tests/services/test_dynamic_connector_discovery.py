"""Registry and discovery caches must not widen tenant action authority."""
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from app.services import connector_execution_matrix as matrix
from app.services import connector_snapshot_cache as snapshots
from app.services import chat_tool_visibility as visibility
from app.services import tool_service, tool_registry


class TestRegistryChange(unittest.TestCase):
    def setUp(self):
        self.registry = {"synthetic.items.list": object()}
        self.partner = ["other.items.get"]
        self.addCleanup(patch.stopall)
        patch.object(tool_service, "_TOOL_REGISTRY", self.registry).start()
        patch("app.connectors.sdk.registry.list_partner_actions", side_effect=lambda: list(self.partner)).start()

    def test_fingerprint_detects_one_for_one_native_and_partner_changes(self):
        initial = tool_service.registered_actions_fingerprint()
        self.assertEqual(initial[1:3], (frozenset({"synthetic.items.list"}), frozenset({"other.items.get"})))
        self.registry.pop("synthetic.items.list")
        self.registry["synthetic.items.get"] = object()
        native = tool_service.registered_actions_fingerprint()
        self.assertIs(native[0], initial[0])
        self.assertNotEqual(native[1], initial[1])
        self.partner[:] = ["other.items.list"]
        partner = tool_service.registered_actions_fingerprint()
        self.assertNotEqual(partner[2], native[2])
        self.assertEqual(initial[1], frozenset({"synthetic.items.list"}))

    def test_registry_keyed_builder_rebuilds_without_count_change(self):
        calls = []

        @matrix.registry_keyed_cache
        def build():
            calls.append(True)
            return frozenset(self.registry) | frozenset(self.partner)

        original = build()
        self.assertIs(build(), original)
        self.registry["synthetic.items.get"] = self.registry.pop("synthetic.items.list")
        second = build()
        self.assertEqual(second, {"synthetic.items.get", "other.items.get"})
        self.partner[:] = ["other.items.list"]
        third = build()
        self.assertEqual(third, {"synthetic.items.get", "other.items.list"})
        self.assertEqual(len(calls), 3)

    def test_process_registry_rebuilds_for_same_size_key_swap(self):
        with (
            patch.object(tool_registry, "_tool_registry_singleton", None),
            patch.object(tool_registry, "_tool_registry_fingerprint", None),
            patch.object(tool_registry, "ToolRegistry", side_effect=lambda: object()) as ctor,
        ):
            first = tool_registry.get_tool_registry()
            self.assertIs(tool_registry.get_tool_registry(), first)
            self.registry["synthetic.items.get"] = self.registry.pop("synthetic.items.list")
            self.assertIsNot(tool_registry.get_tool_registry(), first)
            self.assertEqual(ctor.call_count, 2)


class TestChatVisibility(unittest.TestCase):
    def test_empty_connected_set_is_not_unfiltered_catalog(self):
        entries = [
            SimpleNamespace(connector_id="gmail", chat_executable=True),
            SimpleNamespace(connector_id="google_ads", chat_executable=True),
            SimpleNamespace(connector_id="hubspot", chat_executable=False),
        ]
        with patch.object(matrix, "build_connector_execution_matrix", return_value=entries):
            self.assertEqual(matrix.chat_executable_entries(connected_integrations=[]), [])
            self.assertEqual(matrix.chat_executable_entries(connected_integrations=None), entries[:2])
            self.assertEqual(matrix.chat_executable_entries(connected_integrations=["GoogleAds"]), [entries[1]])

    def test_visible_dynamic_tools_refresh_after_replacement(self):
        current = {"hubspot_contacts_search": object()}
        with (
            patch.object(visibility, "build_dynamic_chat_tool_specs", side_effect=lambda: dict(current)),
            patch.object(visibility, "chat_executable_entries", side_effect=lambda **kwargs: [
                SimpleNamespace(tool_registry_key=key) for key in current]),
            patch("app.services.tool_registry.get_tool_registry",
                  return_value=SimpleNamespace(get_tools_for_agent=lambda *args: [])),
        ):
            self.assertEqual(visibility.chat_visible_connector_tool_names(connected_integrations=["hubspot"]),
                             frozenset(current))
            current.clear()
            current["hubspot_contacts_get"] = object()
            self.assertEqual(visibility.chat_visible_connector_tool_names(connected_integrations=["hubspot"]),
                             frozenset(current))


class TestSnapshotAuthority(unittest.TestCase):
    def setUp(self):
        snapshots.clear_connector_snapshot_cache()
        self.addCleanup(snapshots.clear_connector_snapshot_cache)
        self.client = MagicMock()
        self.settings = SimpleNamespace()
        patch("app.config.get_settings", return_value=self.settings).start()
        self.evaluate = patch("app.connectors.connector_availability_service.list_executable_integrations").start()
        self.addCleanup(patch.stopall)

    def test_action_query_cannot_use_or_poison_generic_snapshot(self):
        snapshots.set_cached_connected("org", ["hubspot", "slack"], environment_name="qa")
        self.evaluate.return_value = []
        self.assertEqual(snapshots.list_connected_integrations_cached(
            self.client, "org", environment_name="qa", force_live=False, action_key="hubspot.contacts.create"), [])
        self.evaluate.assert_called_once_with(self.client, "org", self.settings, environment_name="qa",
                                               force_live=False, action_key="hubspot.contacts.create")
        self.assertEqual(snapshots.get_cached_connected("org", "qa"), ["hubspot", "slack"])

    def test_action_scope_revocation_rechecked_without_force_live(self):
        self.evaluate.side_effect = [["hubspot"], []]
        for expected in (["hubspot"], []):
            self.assertEqual(snapshots.list_connected_integrations_cached(
                self.client, "org", force_live=False, action_key="hubspot.contacts.create"), expected)
        self.assertIsNone(snapshots.get_cached_connected("org"))
        self.assertEqual(self.evaluate.call_count, 2)

    def test_forced_outage_returns_no_stale_positive(self):
        snapshots.set_cached_connected("org", ["hubspot"])
        self.evaluate.side_effect = RuntimeError("synthetic outage")
        self.assertEqual(snapshots.list_connected_integrations_cached(self.client, "org", force_live=True), [])

    def test_explicit_permission_denial_invalidates_only_affected_org(self):
        snapshots.set_cached_connected("org", ["hubspot"])
        snapshots.set_cached_connected("org", ["slack"], environment_name="qa")
        snapshots.set_cached_connected("other", ["gmail"])
        self.evaluate.side_effect = PermissionError("denied")
        with self.assertRaises(PermissionError):
            snapshots.list_connected_integrations_cached(self.client, "org", force_live=True)
        self.assertIsNone(snapshots.get_cached_connected("org"))
        self.assertIsNone(snapshots.get_cached_connected("org", "qa"))
        self.assertEqual(snapshots.get_cached_connected("other"), ["gmail"])

    def test_nonforced_discovery_retains_independent_cache_copy(self):
        snapshots.set_cached_connected("org", ["hubspot"])
        result = snapshots.list_connected_integrations_cached(self.client, "org", force_live=False)
        result.append("not-real")
        self.assertEqual(snapshots.get_cached_connected("org"), ["hubspot"])
        self.evaluate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
