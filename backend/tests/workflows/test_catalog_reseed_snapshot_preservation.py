"""Does a changed catalog Play routed through the seed keep the installed snapshot? (#638 7657916219)

Disposable, offline, test-only. Nothing here changes product code, backfills or
rewrites a snapshot, or touches a shared catalog. The rows live in memory and the
real ``upsert_catalog_asset`` and canvas save route run against them.

Scenario (in memory; the PostgreSQL run is ``tests/db/test_catalog_seed_version_guard_pg.py``): an org installs the catalog SLA Rescue Play at v1. The catalog entry then
changes (an added runtime input, ``OTHER_ID``) and is seeded again.

* **Ordinary seed path** (``upsert_catalog_asset`` -> plain update): before the
  guard it overwrote the v1 snapshot in place (7658018526). It now refuses the
  changed entry for that asset (``CatalogVersionChangeRequired``) and writes
  nothing; an unchanged entry rewrites no snapshot.
* **Control, the versioned enrichment path** (``_update_approved_enrichment``, the
  same function the seed routes approved tranches to): keeps the v1 snapshot,
  appends v2, and moves ``current_version`` to 2. The v1 install still refuses
  ``$OTHER_ID``. A reinstall at v2 accepts it.

The before/after input sets are recorded from the catalog object and the change
itself, independently of what the database rows say afterwards.
"""
from __future__ import annotations

import copy
import dataclasses
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.marketplace.seed_catalog import catalog_assets_by_slug
from app.marketplace.seed_service import CatalogVersionChangeRequired, upsert_catalog_asset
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


# --- Ordinary seed path (guarded) ----------------------------------------------
# Before the guard, the ordinary seed overwrote v1 in place and kept current_version 1
# (7658018526: v1's runtime_inputs gained OTHER_ID and the v1 install's canvas
# accepted $OTHER_ID). The guard refuses that change for the asset instead.

def _rows(db):
    return copy.deepcopy((db["marketplace_assets"], db["marketplace_asset_versions"], db["marketplace_installs"]))


def test_ordinary_reseed_of_a_changed_entry_is_refused_and_changes_nothing(save):  # noqa: F811
    db, asset_id = _installed_catalog_play()
    before = _rows(db)
    with _no_enrichment(), pytest.raises(CatalogVersionChangeRequired) as refused:
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, CHANGED)
    assert refused.value.slug == PLAY and refused.value.fields == ("config",)
    assert refused.value.current_version == 1
    assert _rows(db) == before
    assert frozenset(_snapshot(db, asset_id, 1)["config"]["runtime_inputs"]) == ORIGINAL_INPUTS

    # The v1 install is unaffected: unchanged save passes, the new input is refused.
    assert _sources(save(db)["definition"]) == EXPECTED_SOURCES
    with pytest.raises(HTTPException) as widened:
        save(db, _steps("$OTHER_ID"))
    assert "$OTHER_ID" in str(widened.value.detail)


def test_ordinary_reseed_of_an_unchanged_entry_rewrites_no_snapshot():
    db, asset_id = _installed_catalog_play()
    snapshots_before = copy.deepcopy(db["marketplace_asset_versions"])
    with _no_enrichment():
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, ORIGINAL)
    assert db["marketplace_assets"][0]["current_version"] == 1
    assert db["marketplace_asset_versions"] == snapshots_before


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


def test_unchanged_reseed_creates_a_missing_current_snapshot_at_the_current_version():
    """An asset already at v3 whose v3 snapshot is missing gets v3 written, never v1, and stays at v3."""
    db, asset_id = _installed_catalog_play()
    db["marketplace_assets"][0]["current_version"] = 3
    db["marketplace_asset_versions"] = []
    with _no_enrichment():
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, ORIGINAL)
    assert db["marketplace_assets"][0]["current_version"] == 3
    assert [int(s["version_number"]) for s in db["marketplace_asset_versions"]] == [3]
    assert frozenset(_snapshot(db, asset_id, 3)["config"]["runtime_inputs"]) == ORIGINAL_INPUTS
