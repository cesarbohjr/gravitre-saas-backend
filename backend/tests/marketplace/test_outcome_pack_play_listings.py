"""Outcome Pack Plays are installable through the normal Marketplace route (G3-2 item 9)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.marketplace.marketplace3.outcome_pack_plays import outcome_pack_play_assets
from app.marketplace.seed_catalog import list_catalog_assets
from app.marketplace.seed_service import validate_catalog_assets
from app.marketplace.service import install_asset
from app.workflows.binding_validation import validate_bindings
from tests.marketplace.conftest import marketplace_table_mock as _table

ASSET_ID = "11111111-1111-1111-1111-111111111111"
# The Plays an Objective plan for "Increase sales next month" draws on.
G3_PLAYS = {"pipeline-progression", "stalled-deal-recovery", "deal-risk-review", "forecast-hygiene",
            "meeting-next-step-coach", "meeting-to-opportunity"}
LISTED = outcome_pack_play_assets()


def test_every_g3_play_is_listed_and_the_catalog_publishes():
    assert G3_PLAYS <= {a.config["key"] for a in LISTED}
    assert len({a.slug for a in list_catalog_assets()}) == len(list_catalog_assets())
    validate_catalog_assets()  # raises on any asset that would not publish


@pytest.mark.parametrize("seeded", LISTED, ids=lambda a: a.slug)
@patch("app.marketplace.service.ensure_active_workflow_version", return_value="version-1")
@patch("app.marketplace.service.get_plan_for_org", return_value={"agents_limit": None, "workflows_limit": None})
@patch("app.marketplace.service.validate_connectors_for_asset", return_value={
    "can_install": True, "blockers": [], "checklist": [{"connectorType": "hubspot", "connected": True, "required": True}],
})
def test_listed_play_installs_with_its_workflow_bound(_conn, _plan, version, seeded):
    asset = {
        "id": ASSET_ID, "slug": seeded.slug, "title": seeded.title, "asset_type": "play", "status": "published",
        "visibility": "public", "current_version": 1, "install_count": 0,
        "required_connectors": seeded.required_connectors, "install_variables": seeded.install_variables,
        "config": seeded.config,
    }
    assets, installs, play_installations = _table([asset]), _table([]), _table()
    client = MagicMock()
    client.table.side_effect = lambda name: {
        "marketplace_assets": assets, "marketplace_installs": installs, "play_installations": play_installations,
    }.get(name, _table())
    with patch("app.marketplace.service.write_audit_event"), patch(
        "app.marketplace.service._notify_asset_installed"
    ), patch(
        "app.plays.workflow_bindings.bind_play_to_workflow",
        return_value={"workflowId": "wf-1", "play": {"key": seeded.config["key"], "version": "1"},
                      "executionAuthority": "canonical_workflow_runtime"},
    ) as bind:
        result = install_asset(client, "org-1", ASSET_ID, actor_id="user-1")
    assert result["entities"]["entityType"] == "play"
    bind.assert_called_once()
    assert bind.call_args.kwargs["play_key"] == seeded.config["key"]
    # A Play writes under approval: never installed with the zero-approval demo policy.
    assert version.call_args.kwargs["demo_execute_policy"] is False


def _definition(action):
    return {"steps": [{"id": "s", "name": "S", "type": "invoke_tool", "config": {"action": action}}]}


def test_capability_steps_need_a_registered_capability_with_a_catalog_action():
    known = {"hubspot.deals.list"}
    with patch("app.capability_ontology.registry.capability_actions", return_value=("hubspot.deals.list",)):
        assert validate_bindings(_definition("capability.crm.pipeline.read"),
                                            registered_actions=known).errors == []
    codes = lambda action, actions: [e.code for e in validate_bindings(
        _definition(action), registered_actions=actions).errors]
    assert codes("capability.not.a.capability", known) == ["binding.action_unknown"]
    # Registered capability, but none of its alternatives is in the catalog.
    assert codes("capability.crm.pipeline.read", {"unrelated.action"}) == ["binding.action_unknown"]
    assert codes("hubspot.not.an.action", known) == ["binding.action_unknown"]
