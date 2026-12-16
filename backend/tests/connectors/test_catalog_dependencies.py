"""Offline tests for declared catalog dependencies and provider-route audit."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from dataclasses import dataclass

from app.connectors.catalog_dependencies import declared_dependencies, normalize_dependency

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "catalog_dependency_audit", ROOT / "scripts" / "audit-catalog-connector-dependencies.py",
)
assert SPEC and SPEC.loader
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)

NATIVE_SOURCE = """
const sample = [{ vendorKey: "hubspot" }, { vendorKey: "slack" }];
export const OAUTH_VENDOR_KEYS = new Set(["hubspot", "slack"])
"""


class TestDependencyExtraction(unittest.TestCase):
    def test_actual_play_and_outcome_contract_fields(self):
        payload = {
            "required_connector_groups": [["hubspot", "salesforce"]],
            "connector_alternatives": [["google ads", "GA4"]],
            "optional_connectors": ["freshservice"],
            "required_read_action_groups": [["drive.files.list"]],
            "read_action_groups": [["gmail.messages.list"]],
            "write_action_groups": [["slack.post_message", "unknown.action"]],
            "verification_recipes": [{"source_system": "hubspot",
                                      "read_action": "hubspot.contacts.get",
                                      "match_actions": ["hubspot.contacts.update"]}],
            "write_actions": [{"action": "jira.issues.create"}],
            "runtime_profiles": [{"provider": "freshdesk", "actions": ["freshdesk.tickets.get"]}],
            "verification_requirements": [{"action_tool": "jira.issues.get"}],
        }
        found = declared_dependencies(payload, action_vendors={
            "google_drive", "gmail", "slack", "hubspot", "jira",
        })
        self.assertEqual(set(found), {
            "hubspot", "salesforce", "google_ads", "google_analytics", "freshservice",
            "google_drive", "gmail", "slack", "jira", "freshdesk",
        })
        self.assertIn("$.required_read_action_groups[0][0]", found["google_drive"])
        self.assertIn("$.verification_recipes[0].read_action", found["hubspot"])
        self.assertIn("$.runtime_profiles[0].provider", found["freshdesk"])
        self.assertIn("$.verification_requirements[0].action_tool", found["jira"])

    def test_prose_and_provider_params_are_not_declarations(self):
        found = declared_dependencies({
            "description": '{"vendor":"private_name"}',
            "prompt": "Use HubSpot or Slack",
            "config": '{"connectorType":"freshservice","action":"freshservice.tickets.list"}',
            "params": {"vendor": "supplier", "tool": "slack.post_message"},
            "connector": "http://example.invalid/private",
            "required_connectors": ["fhir", "new_adapter", "1234-5678", "user@example.invalid"],
            "tools": ["slack.post_message", "slack.example?secret=value", "unregistered.foo"],
        }, action_vendors={"slack", "freshservice"})
        self.assertEqual(set(found), {"freshservice", "fhir", "new_adapter", "slack"})
        self.assertEqual(found["slack"], ["$.tools[0]"])

    def test_aliases_reuse_runtime_normalizer(self):
        for value, expected in {
            "GoogleAds": "google_ads", "analytics": "google_analytics",
            "gsc": "google_search_console", "drive": "google_drive",
            "halo": "halo_psa", "Microsoft 365": "microsoft365",
        }.items():
            self.assertEqual(normalize_dependency(value), expected)

    def test_redacted_paths_contain_only_structural_keys(self):
        found = declared_dependencies(
            {"hidden_customer_id": {"config": {"requiredConnectors": ["hubspot"]}}},
            redact_paths=True,
        )
        self.assertEqual(found, {"hubspot": ["$.<field>.config.requiredConnectors[0]"]})


@dataclass
class Play:
    key: str
    required_connector_groups: tuple
    write_action_groups: tuple


class TestAudit(unittest.TestCase):
    def test_actual_development_registry_modes_not_pr_upgrade_assumptions(self):
        native, oauth = audit.native_routes(NATIVE_SOURCE)
        freshservice = audit.dependency_route("freshservice", native, oauth, {"freshservice"})
        self.assertEqual(freshservice["provider_auth_mode"], "BASIC")
        self.assertEqual(freshservice["integration_id"], "freshservice")
        self.assertIn("activation_unverified", freshservice["state"])
        slack = audit.dependency_route("slack", native, oauth, {"slack"})
        self.assertEqual(slack["state"], "native_oauth_preserved_live_grant_unverified")
        self.assertEqual(slack["fallback_integration_id"], "gravitre-slack")
        syncro = audit.dependency_route("syncro", native, oauth, set())
        self.assertEqual(syncro["state"], "managed_provider_mapping_missing")

    def test_governed_knowledge_sources_do_not_become_external_oauth(self):
        row = audit.dependency_route("crunchbase", set(), set(), {"crunchbase"})
        self.assertEqual(row["tenant_auth_mode"], "gravitre_managed")
        self.assertEqual(row["activation_gate"], "governance_stop_line")
        self.assertEqual(row["state"], "platform_knowledge_source_activation_unverified")
        row = audit.dependency_route("fhir", set(), set(), {"fhir"})
        self.assertEqual(row["state"], "generic_adapter_requires_specific_provider_selection")

    def test_inventory_references_each_catalog_and_redacts_live_values(self):
        workflow = SimpleNamespace(id="example", to_dict=lambda **kwargs: {"action": "hubspot.contacts.get"})
        catalog = {"hubspot": SimpleNamespace(vendor="hubspot", demo_workflows=[workflow]),
                   "slack": SimpleNamespace(vendor="slack", demo_workflows=[])}
        assets = [SimpleNamespace(slug="seed", asset_type="workflow", required_connectors=["freshservice"], config={})]
        packs = [SimpleNamespace(pack_id="pack", raw_config={"plays": [{"key": "play", "systems": ["slack"]}],
                                                            "agents": [{"systems": ["hubspot"]}]})]
        platform = [Play("platform", (("custom_adapter",),), (("slack.post_message",),))]
        live = {"agents": [{"name": "private_name", "private_person": {
            "connectorType": "hubspot", "optional_connectors": ["private_unknown"]}}],
            "private_collection": [{"vendor": "private_secret"}]}
        report = audit.build_report(catalog, assets, packs, platform, NATIVE_SOURCE, live)
        self.assertEqual(report["counts"]["items"], 7)
        self.assertEqual(report["counts"]["vendors"], 4)
        self.assertEqual(report["counts"]["redacted_unknown_live_vendors"], 1)
        self.assertNotIn("private_", json.dumps(report))
        routes = {row["vendor"]: row for row in report["dependencies"]}
        self.assertEqual(routes["custom_adapter"]["state"], "missing_catalog_connector_requires_provider_review")
        self.assertIn("live_snapshot:agents:agents:1", routes["hubspot"]["used_by"])
        self.assertEqual(report["scope"], "declared_dependencies_not_inferred_recommendations_or_live_acceptance")

    def test_native_declaration_drift_is_not_silently_empty(self):
        with self.assertRaises(ValueError):
            audit.native_routes("export const somethingElse = new Set([])")


if __name__ == "__main__":
    unittest.main()
