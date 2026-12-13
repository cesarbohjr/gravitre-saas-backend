"""A listed G3 Play goes from Marketplace install to the shared start preflight.

Disposable: Supabase is mocked, nothing is published or applied. Install starts
in OBSERVE and the preflight refuses; enabling to ACT WITH APPROVAL starts only
with a bound workflow that requires approval and has an active definition.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.marketplace.marketplace3.outcome_pack_plays import outcome_pack_play_assets
from app.marketplace.service import install_asset
from app.plays.catalog import get_platform_play
from app.routers.plays import play_start_preflight
from tests.marketplace.conftest import marketplace_table_mock as _table

ASSET_ID = "11111111-1111-1111-1111-111111111111"
G3_PLAYS = ("pipeline-progression", "stalled-deal-recovery", "deal-risk-review", "forecast-hygiene",
            "meeting-next-step-coach", "meeting-to-opportunity")
LISTED = {a.config["key"]: a for a in outcome_pack_play_assets()}
BOUND = [{"workflowId": "wf-1"}]


def _install(seeded) -> dict:
    asset = {
        "id": ASSET_ID, "slug": seeded.slug, "title": seeded.title, "asset_type": "play", "status": "published",
        "visibility": "public", "current_version": 1, "install_count": 0,
        "required_connectors": seeded.required_connectors, "install_variables": seeded.install_variables,
        "config": seeded.config,
    }
    play_installations = _table()
    tables = {"marketplace_assets": _table([asset]), "marketplace_installs": _table([]),
              "play_installations": play_installations}
    client = MagicMock()
    client.table.side_effect = lambda name: tables.get(name, _table())
    with patch("app.marketplace.service.ensure_active_workflow_version", return_value="version-1"), patch(
        "app.marketplace.service.get_plan_for_org", return_value={"agents_limit": None, "workflows_limit": None}
    ), patch("app.marketplace.service.validate_connectors_for_asset", return_value={
        "can_install": True, "blockers": [], "checklist": [{"connectorType": "hubspot", "connected": True, "required": True}],
    }), patch("app.marketplace.service.write_audit_event"), patch(
        "app.marketplace.service._notify_asset_installed"
    ), patch("app.plays.workflow_bindings.bind_play_to_workflow", return_value={
        "workflowId": "wf-1", "play": {"key": seeded.config["key"], "version": "1"},
        "executionAuthority": "canonical_workflow_runtime",
    }):
        install_asset(client, "org-1", ASSET_ID, actor_id="user-1")
    writes = [c.args[0] for name in ("insert", "upsert") for c in getattr(play_installations, name).call_args_list]
    rows = [w for w in writes if isinstance(w, dict) and w.get("play_key") == seeded.config["key"]]
    assert rows, "install wrote no play_installations row"
    return rows[-1]


def _preflight(installation, *, ready=True, bindings=BOUND, approvals=1, active=True):
    play = get_platform_play(installation["play_key"])
    assert play is not None
    with patch("app.routers.plays.connected_vendors", return_value={"hubspot"}), patch(
        "app.routers.plays.resolve_play_readiness", return_value=SimpleNamespace(act_with_approval_ready=ready)
    ), patch("app.routers.plays._observed_signals", return_value=set()), patch(
        "app.routers.plays.list_play_workflow_bindings", return_value=bindings
    ), patch("app.routers.plays.get_workflow_def", return_value={"id": "wf-1"}), patch(
        "app.routers.plays.resolve_policy", return_value=(approvals, ["admin"])
    ), patch("app.workflows.repository.get_active_workflow_version",
             return_value={"definition": {"steps": []}} if active else None):
        return play_start_preflight(MagicMock(), MagicMock(), org_id="org-1", environment_name="production",
                                    play=play, installation=installation, require_active_definition=True)


@pytest.mark.parametrize("key", G3_PLAYS)
def test_installed_play_starts_only_once_enabled_and_bound(key):
    installation = _install(LISTED[key])
    assert installation["operating_mode"] == "OBSERVE"
    with pytest.raises(HTTPException) as observe:
        _preflight(installation)
    assert observe.value.status_code == 409 and "operating mode" in observe.value.detail

    enabled = {**installation, "operating_mode": "ACT WITH APPROVAL"}
    assert _preflight(enabled) == BOUND


@pytest.mark.parametrize(("change", "detail"), [
    ({"bindings": []}, "No workflows are linked"),
    ({"approvals": 0}, "must require approval"),
    ({"active": False}, "no active definition"),
    ({"ready": False}, "not ready"),
])
def test_enabled_play_is_refused_when_unbound_or_unready(change, detail):
    enabled = {**_install(LISTED["pipeline-progression"]), "operating_mode": "ACT WITH APPROVAL"}
    with pytest.raises(HTTPException) as refused:
        _preflight(enabled, **change)
    assert refused.value.status_code == 409 and detail in refused.value.detail


def test_a_play_install_fails_when_its_workflow_version_cannot_be_created():
    # Nexus 7669250998: a swallowed version-create failure reported a Play installed
    # that could never start.
    from app.marketplace.service import MarketplaceError

    seeded = LISTED["pipeline-progression"]
    with patch("app.marketplace.service.ensure_active_workflow_version", side_effect=RuntimeError("db down")), \
         pytest.raises(MarketplaceError) as refused:
        _install_with_version_patched(seeded)
    assert refused.value.code == "INSTALL_FAILED"


def _install_with_version_patched(seeded) -> None:
    asset = {
        "id": ASSET_ID, "slug": seeded.slug, "title": seeded.title, "asset_type": "play", "status": "published",
        "visibility": "public", "current_version": 1, "install_count": 0,
        "required_connectors": seeded.required_connectors, "install_variables": seeded.install_variables,
        "config": seeded.config,
    }
    tables = {"marketplace_assets": _table([asset]), "marketplace_installs": _table([]), "play_installations": _table()}
    client = MagicMock()
    client.table.side_effect = lambda name: tables.get(name, _table())
    with patch("app.marketplace.service.get_plan_for_org", return_value={"agents_limit": None, "workflows_limit": None}), \
         patch("app.marketplace.service.validate_connectors_for_asset", return_value={
             "can_install": True, "blockers": [], "checklist": []}), \
         patch("app.marketplace.service.write_audit_event"), patch("app.marketplace.service._notify_asset_installed"), \
         patch("app.plays.workflow_bindings.bind_play_to_workflow", return_value={"workflowId": "wf-1"}):
        install_asset(client, "org-1", ASSET_ID, actor_id="user-1")
