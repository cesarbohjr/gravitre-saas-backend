"""Does a changed catalog Play routed through the seed keep the installed snapshot? (#638 7657916219)

Disposable, offline, test-only. Nothing here changes product code, backfills or
rewrites a snapshot, or touches a shared catalog. The rows live in memory and the
real ``upsert_catalog_asset`` and canvas save route run against them.

Scenario: an org installs the catalog SLA Rescue Play at v1. The catalog entry then
changes (an added runtime input, ``OTHER_ID``) and is seeded again.

* **Ordinary seed path** (``upsert_catalog_asset`` -> plain update): observed to
  overwrite the v1 snapshot in place and keep ``current_version`` at 1. The
  installed v1 snapshot is *not* preserved, so the v1 install's canvas starts
  accepting ``$OTHER_ID``. The two preservation assertions are recorded as strict
  xfails: they fail today, and if the seed path ever starts preserving snapshots they
  will XPASS and flag that this file needs updating.
* **Control, the versioned enrichment path** (``_update_approved_enrichment``, the
  same function the seed routes approved tranches to): keeps the v1 snapshot,
  appends v2, and moves ``current_version`` to 2. The v1 install still refuses
  ``$OTHER_ID``. A reinstall at v2 accepts it.

The before/after input sets are recorded from the catalog object and the change
itself, independently of what the database rows say afterwards.
"""
from __future__ import annotations

import dataclasses
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.marketplace.seed_catalog import catalog_assets_by_slug
from app.marketplace.seed_service import upsert_catalog_asset
from tests.workflows.test_builder_declared_runtime_inputs import EXPECTED_SOURCES, PLAY, _sources, _steps
from tests.workflows.test_canvas_legacy_snapshot_recovery import PUBLISHER, _WritableClient
from tests.workflows.test_canvas_save_play_declared_inputs import (
    ORG,
    WF,
    _definition_updates,
    _install,
    save,  # noqa: F401  (fixture)
)

ORIGINAL = catalog_assets_by_slug()[PLAY]
ORIGINAL_INPUTS = frozenset(ORIGINAL.config["runtime_inputs"])        # recorded before any seed
CHANGED_INPUTS = ORIGINAL_INPUTS | {"OTHER_ID"}                         # the change, recorded independently
CHANGED = dataclasses.replace(ORIGINAL, config={**ORIGINAL.config, "runtime_inputs": sorted(CHANGED_INPUTS)})


def _no_enrichment():
    return patch("app.capabilities.agency_enrichment.enrichment_for_slug", return_value=None)


def _as_enrichment():
    return patch("app.capabilities.agency_enrichment.enrichment_for_slug",
                 side_effect=lambda slug: object() if slug == PLAY else None)


def _installed_catalog_play() -> tuple[dict, str]:
    """Seed the original catalog Play from empty, then record an org install of the canvas workflow at v1."""
    db: dict[str, list] = {"marketplace_assets": [], "marketplace_asset_versions": []}
    with _no_enrichment():
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, ORIGINAL)
    asset = db["marketplace_assets"][0]
    asset_id = str(asset["id"])
    assert asset["current_version"] == 1
    assert [frozenset(s["config"]["runtime_inputs"]) for s in db["marketplace_asset_versions"]] == [ORIGINAL_INPUTS]
    db["workflow_defs"] = [{
        "id": str(WF), "org_id": ORG, "name": "SLA Rescue", "status": "active", "version": "1",
        "created_by": None, "description": None,
        "config": {"marketplaceAssetId": asset_id,
                   "play": {"key": "sla-rescue", "version": "1", "execution_authority": "canonical_workflow_runtime"}},
    }]
    db["marketplace_installs"] = [_install(1, asset_id=asset_id)]
    return db, asset_id


def _snapshot(db, asset_id, version):
    rows = [s for s in db["marketplace_asset_versions"]
            if str(s["asset_id"]) == asset_id and int(s["version_number"]) == version]
    assert len(rows) == 1, f"expected one v{version} snapshot, found {len(rows)}"
    return rows[0]


# --- Ordinary seed path -------------------------------------------------------

def test_ordinary_reseed_overwrites_v1_in_place_observed():
    """What happens today, recorded as observed behaviour."""
    db, asset_id = _installed_catalog_play()
    with _no_enrichment():
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, CHANGED)
    assert db["marketplace_assets"][0]["current_version"] == 1
    assert [int(s["version_number"]) for s in db["marketplace_asset_versions"]] == [1]
    assert frozenset(_snapshot(db, asset_id, 1)["config"]["runtime_inputs"]) == CHANGED_INPUTS


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="ordinary seed path replaces the installed v1 snapshot (7657916219)")
def test_ordinary_reseed_preserves_the_installed_v1_snapshot():
    db, asset_id = _installed_catalog_play()
    with _no_enrichment():
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, CHANGED)
    assert frozenset(_snapshot(db, asset_id, 1)["config"]["runtime_inputs"]) == ORIGINAL_INPUTS


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="after an ordinary reseed the v1 install's canvas accepts the new input (7657916219)")
def test_ordinary_reseed_keeps_the_v1_install_from_binding_the_new_input(save):  # noqa: F811
    db, _ = _installed_catalog_play()
    with _no_enrichment():
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, CHANGED)
    try:
        save(db, _steps("$OTHER_ID"))
    except HTTPException as refused:
        assert "$OTHER_ID" in str(refused.detail)
        return
    raise AssertionError("v1 install saved a canvas binding $OTHER_ID, which v1 never published")


# --- Control: versioned enrichment path ---------------------------------------

def test_enrichment_path_keeps_v1_and_appends_v2(save):  # noqa: F811
    db, asset_id = _installed_catalog_play()
    with _as_enrichment():
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, CHANGED)

    assert db["marketplace_assets"][0]["current_version"] == 2
    assert frozenset(_snapshot(db, asset_id, 1)["config"]["runtime_inputs"]) == ORIGINAL_INPUTS
    assert frozenset(_snapshot(db, asset_id, 2)["config"]["runtime_inputs"]) == CHANGED_INPUTS
    assert _snapshot(db, asset_id, 2)["published_at"], "v2 is published once the pointer moves"

    # The v1 install is unaffected: unchanged save passes, the new input is refused.
    assert _sources(save(db)["definition"]) == EXPECTED_SOURCES
    with pytest.raises(HTTPException) as refused:
        save(db, _steps("$OTHER_ID"))
    assert "$OTHER_ID" in str(refused.value.detail)

    # Reinstalling records v2 on the same row, and v2's inputs then govern.
    db["marketplace_installs"][0]["asset_version"] = 2
    before = len(_definition_updates(db))
    assert _sources(save(db, _steps("$OTHER_ID"))["definition"])[0]["ticket_id"] == "$OTHER_ID"
    assert len(_definition_updates(db)) == before + 1


def test_enrichment_path_resume_does_not_mint_another_version():
    """Re-running the same approved change is idempotent (no v3, v1 untouched)."""
    db, asset_id = _installed_catalog_play()
    with _as_enrichment():
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, CHANGED)
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, CHANGED)
    assert sorted(int(s["version_number"]) for s in db["marketplace_asset_versions"]) == [1, 2]
    assert frozenset(_snapshot(db, asset_id, 1)["config"]["runtime_inputs"]) == ORIGINAL_INPUTS
