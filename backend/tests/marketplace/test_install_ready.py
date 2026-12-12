"""Install-ready gate + MSP Apollo/Clay required metadata."""
from __future__ import annotations

from app.marketplace.install_ready import evaluate_binding_install_ready, merge_install_ready
import pytest

from app.marketplace.seed_catalog import catalog_assets_by_slug
from app.marketplace.workflows.msp_enrichment_workflow import WORKFLOW_SLUG


def test_msp_enrichment_requires_apollo_and_clay():
    asset = catalog_assets_by_slug()[WORKFLOW_SLUG]
    by_type = {c["connectorType"]: c for c in asset.required_connectors}
    assert by_type["apollo"]["required"] is True
    assert by_type["clay"]["required"] is True
    assert by_type["hubspot"]["required"] is True


def test_msp_enrichment_bindings_install_ready():
    asset = catalog_assets_by_slug()[WORKFLOW_SLUG]
    row = {
        "slug": asset.slug,
        "asset_type": asset.asset_type,
        "config": asset.config,
        "install_variables": asset.install_variables,
        "required_connectors": asset.required_connectors,
    }
    binding = evaluate_binding_install_ready(row)
    assert binding["installReady"] is True, binding["installReadyErrors"]
    merged = merge_install_ready(connector_can_install=True, asset=row)
    assert merged["installReady"] is True


def test_prospecting_pack_requires_clay():
    asset = catalog_assets_by_slug()["prospecting-intelligence-pack"]
    clay = next(c for c in asset.required_connectors if c["connectorType"] == "clay")
    assert clay["required"] is True


def test_sta337_honesty_gates_cleared_after_live_pass():
    asset = {
        "asset_type": "workflow",
        "config": {"schema_version": "2025.1", "steps": [{"id": "a", "name": "A", "type": "noop", "config": {}}]},
        "install_variables": [],
        "required_connectors": [
            {"connectorType": "microsoft365", "required": True, "label": "M365"},
            {"connectorType": "google_ads", "required": True, "label": "Ads"},
            {"connectorType": "google_analytics", "required": True, "label": "GA"},
        ],
    }
    merged = merge_install_ready(connector_can_install=True, asset=asset)
    connectors = {m["connector"] for m in merged["manualSetupRequired"]}
    assert "microsoft365" not in connectors
    assert "google_ads" not in connectors
    assert "google_analytics" not in connectors
    assert merged["manualSetupRequired"] == []


@pytest.mark.parametrize("asset", [a for a in catalog_assets_by_slug().values() if a.asset_type == "ai_agent"], ids=lambda a: a.slug)
def test_entire_agent_catalog_install_readiness_independent_of_connectors(asset):
    from dataclasses import asdict

    row = asdict(asset)
    disconnected = merge_install_ready(connector_can_install=False, asset=row)
    connected = merge_install_ready(connector_can_install=True, asset=row)
    assert disconnected["installReady"] == connected["installReady"]
    assert not merge_install_ready(connector_can_install=False, asset=row, entitlement_blocks=True)["installReady"]


def test_non_agent_connector_requirements_still_block_install():
    for asset_type in ("workflow", "play", "department_pack", "outcome_pack", "intelligence_pack"):
        assert not merge_install_ready(connector_can_install=False, asset={"asset_type": asset_type, "config": {}})["installReady"]


def test_agent_binding_errors_still_block_without_connectors():
    asset = {"asset_type": "ai_agent", "config": {"steps": [{"id": "broken", "type": "action", "config": {"action": "hubspot.contacts.list", "param_sources": {"records": {"from_step": "missing", "path": ["records"]}}}}]}}
    result = merge_install_ready(connector_can_install=False, asset=asset)
    assert not result["installReady"]
    assert result["bindingBlockers"]


@pytest.mark.parametrize(
    "asset",
    [a for a in catalog_assets_by_slug().values() if a.asset_type == "play"],
    ids=lambda a: a.slug,
)
def test_published_play_runtime_inputs_do_not_block_install(asset):
    """Install must accept the bindings publish accepted: a Play's runtime inputs are per-run."""
    row = {"slug": asset.slug, "asset_type": "play", "config": asset.config, "install_variables": asset.install_variables}
    binding = evaluate_binding_install_ready(row)
    assert binding["installReady"] is True, binding["installReadyErrors"]


def test_undeclared_play_alias_still_refused():
    row = {
        "asset_type": "play",
        "config": {
            "runtime_inputs": ["TICKET_ID"],
            "workflow_steps": [
                {
                    "id": "s",
                    "name": "S",
                    "type": "invoke_tool",
                    "config": {"action": "freshservice.tickets.get", "param_sources": {"ticket_id": "$OTHER_ID"}},
                }
            ],
        },
        "install_variables": [],
    }
    binding = evaluate_binding_install_ready(row)
    assert binding["installReady"] is False
    assert any("$OTHER_ID" in e["message"] for e in binding["installReadyErrors"])


def test_runtime_inputs_not_declared_for_non_play_assets():
    row = {
        "asset_type": "workflow",
        "config": {
            "schema_version": "2025.1",
            "runtime_inputs": ["TICKET_ID"],
            "steps": [
                {
                    "id": "s",
                    "name": "S",
                    "type": "invoke_tool",
                    "config": {"action": "freshservice.tickets.get", "param_sources": {"ticket_id": "$TICKET_ID"}},
                }
            ],
        },
        "install_variables": [],
    }
    assert evaluate_binding_install_ready(row)["installReady"] is False
