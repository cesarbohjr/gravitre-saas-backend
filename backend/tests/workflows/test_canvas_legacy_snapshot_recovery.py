"""Legacy snapshot compatibility for the canvas declared-inputs pin (#638 7657600929).

Disposable, read-only check: no product code changes. Canvas save declares the
installed version's ``runtime_inputs`` from ``marketplace_asset_versions``
(``app/workflows/play_declared_inputs.py``). This file records what happens to a
legitimate older install whose asset has no snapshot for the installed version,
and what restores a valid unchanged save.

Observed:

1. An older install without a snapshot: the unchanged save is refused on
   ``$TICKET_ID`` (fail closed, same as development before the canvas fix).
2. A reinstall through the real ``install_asset`` re-records ``asset_version =
   current_version`` on the existing install row and writes **no** snapshot. So the
   reinstall alone does not restore save. The missing prerequisite is a snapshot
   of the asset's ``current_version``.
3. For a catalog Play, the existing seed path (``upsert_catalog_asset``) writes
   that snapshot (version 1). After it, the unchanged save passes, an undeclared
   ``$OTHER_ID`` is still refused, and saving changes no install, entitlement or
   asset rows.
"""
from __future__ import annotations

import copy
import uuid
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.marketplace.schemas import validate_asset_payload
from app.marketplace.seed_catalog import catalog_assets_by_slug
from app.marketplace.seed_service import upsert_catalog_asset
from app.marketplace import service as marketplace_service
from app.marketplace.service import install_asset
from tests.marketplace.conftest import marketplace_table_mock as _mock_table
from tests.workflows.test_builder_declared_runtime_inputs import EXPECTED_SOURCES, PLAY, _sources, _steps
from tests.workflows.test_canvas_save_play_declared_inputs import (
    ASSET,
    ORG,
    WF,
    _Client,
    _definition_updates,
    _install,
    _Query,
    _seed,
    save,  # noqa: F401  (fixture)
)

PUBLISHER = "00000000-0000-4000-8000-0000000000d1"
FRESHSERVICE_ID = "11111111-1111-4111-8111-111111111111"
_MARKETPLACE_TABLES = ("marketplace_assets", "marketplace_installs", "marketplace_asset_versions",
                       "marketplace_entitlements", "marketplace_purchases", "play_installations")


class _WritableQuery(_Query):
    """Adds insert/upsert to the canvas suite's in-memory query (seed path needs them)."""

    def __init__(self, db, table):
        super().__init__(db, table)
        self.mode = None

    def insert(self, payload, *_a, **_k):
        if self.table == "marketplace_assets" and "id" not in payload:
            payload = {**payload, "id": str(uuid.uuid4())}  # the column default
        self.mode, self.payload = "insert", payload
        return self

    def upsert(self, payload, *_a, on_conflict=None, ignore_duplicates=False, **_k):
        self.mode, self.payload, self.on_conflict = "upsert", payload, on_conflict
        self.ignore_duplicates = ignore_duplicates
        return self

    def execute(self):
        if self.mode is None:
            if self.payload is not None:  # update(...).eq(...): match first, then apply, return matched
                matched = [r for r in self.db.get(self.table, [])
                           if all(str(r.get(c)) == v for c, v in self.filters)]
                for row in matched:
                    row.update(self.payload)
                self.db.setdefault("updates", []).append((self.table, self.payload))
                return type("R", (), {"data": [dict(r) for r in matched]})()
            return super().execute()
        rows = self.db.setdefault(self.table, [])
        self.db.setdefault("writes", []).append((self.table, self.mode))
        if self.mode == "upsert" and self.on_conflict:
            keys = [k.strip() for k in self.on_conflict.split(",")]
            for row in rows:
                if all(str(row.get(k)) == str(self.payload.get(k)) for k in keys):
                    if not self.ignore_duplicates:
                        row.update(self.payload)
                    return type("R", (), {"data": [dict(row)]})()
        rows.append(dict(self.payload))
        return type("R", (), {"data": [dict(self.payload)]})()


class _WritableClient(_Client):
    def table(self, name):
        return _WritableQuery(self.db, name)

    def rpc(self, name, params):
        """In-memory stand-in for ``publish_catalog_asset_version``: keep the replaced
        version as a snapshot, append the next one, move the pointer. The transaction,
        refusals and visibility are proven on PostgreSQL in
        ``tests/db/test_catalog_seed_version_guard_pg.py``."""
        assert name == "publish_catalog_asset_version"
        fields = ("config", "required_connectors", "required_permissions", "install_variables")
        [asset] = [a for a in self.db["marketplace_assets"] if str(a["id"]) == params["p_asset_id"]]
        current = int(asset.get("current_version") or 1)
        if current != params["p_expected_version"]:
            raise RuntimeError("catalog_version_stale")
        versions = self.db.setdefault("marketplace_asset_versions", [])
        mine = [v for v in versions if str(v["asset_id"]) == str(asset["id"])]
        if not any(int(v["version_number"]) == current for v in mine):
            versions.append({"asset_id": asset["id"], "version_number": current,
                             **{k: copy.deepcopy(asset.get(k)) for k in fields},
                             "published_at": asset.get("published_at") or params["p_listing"]["published_at"]})
        next_version = max([current, *(int(v["version_number"]) for v in mine)]) + 1
        listing = params["p_listing"]
        versions.append({"asset_id": asset["id"], "version_number": next_version,
                         **{k: copy.deepcopy(listing[k]) for k in fields}, "published_at": listing["published_at"]})
        keep = {k: asset[k] for k in ("id", "publisher_id", "org_id", "slug")}
        asset.update({**listing, **keep, "current_version": next_version})
        self.db.setdefault("writes", []).append(("marketplace_asset_versions", "rpc"))
        return type("Q", (), {"execute": lambda _self: type("R", (), {"data": next_version})()})()


def _legacy_db() -> dict[str, list]:
    """A Play installed at v1 before its asset had any version snapshot."""
    db = _seed(with_snapshot=False)
    seeded = catalog_assets_by_slug()[PLAY]
    validated = validate_asset_payload(  # the versioned fields exactly as the seed stored them
        asset_type=seeded.asset_type, config=seeded.config, install_variables=seeded.install_variables,
        required_connectors=seeded.required_connectors, publish=True,
    )
    db["marketplace_assets"][0].update(
        slug=PLAY, publisher_id=PUBLISHER, org_id=None, status="published", visibility="public",
        config=validated["config"], required_connectors=validated["required_connectors"],
        required_permissions=[], install_variables=validated["install_variables"],
    )
    return db


def _marketplace_state(db) -> dict[str, Any]:
    return copy.deepcopy({t: db.get(t, []) for t in _MARKETPLACE_TABLES})


def _real_reinstall_row(asset_row: dict[str, Any]) -> dict[str, Any]:
    """Run the real ``install_asset`` as a reinstall and return what it records.

    The org already has an active install row, so ``_record_install`` updates it.
    Returns the install-row payload and every write it made to the snapshot table.
    """
    seeded = catalog_assets_by_slug()[PLAY]
    asset = {**asset_row, "title": seeded.title, "install_count": 0,
             "required_connectors": seeded.required_connectors, "install_variables": seeded.install_variables}
    assets, installs = _mock_table([asset]), _mock_table([{"id": "inst-1"}])
    versions, play_installations = _mock_table([]), _mock_table()
    tables = {"marketplace_assets": assets, "marketplace_installs": installs,
              "marketplace_asset_versions": versions, "play_installations": play_installations}
    client = MagicMock()
    client.table.side_effect = lambda name: tables.get(name, _mock_table())
    real_entity_id = marketplace_service.marketplace_entity_id

    def entity_id(org_id, asset_id, label):
        # The canvas fixture's WF stands in for the deterministic Play workflow id.
        return str(WF) if label == "play:sla-rescue" else real_entity_id(org_id, asset_id, label)

    with patch("app.marketplace.service.marketplace_entity_id", side_effect=entity_id), \
            patch("app.marketplace.pack_prewiring.materialize_pack_canvas_graph", lambda *a, **k: None), \
            patch("app.marketplace.service._find_active_connector_id", return_value=FRESHSERVICE_ID), \
            patch("app.marketplace.service.ensure_active_workflow_version", return_value="version-1"), \
            patch("app.marketplace.service.get_plan_for_org",
                  return_value={"agents_limit": None, "workflows_limit": None}), \
            patch("app.marketplace.service.validate_connectors_for_asset", return_value={
                "can_install": True, "blockers": [],
                "checklist": [{"connectorType": "freshservice", "connected": True, "required": True}]}), \
            patch("app.marketplace.service.write_audit_event"), \
            patch("app.marketplace.service._notify_asset_installed"), \
            patch("app.plays.workflow_bindings.bind_play_to_workflow",
                  return_value={"workflowId": str(WF), "play": {"key": "sla-rescue", "version": "1"},
                                "executionAuthority": "canonical_workflow_runtime"}):
        install_asset(client, ORG, ASSET, actor_id="user-1")
    assert installs.update.called and not installs.insert.called, "existing install row must be updated"
    snapshot_writes = [m for m in ("insert", "upsert", "update") if getattr(versions, m).called]
    return {"row": installs.update.call_args.args[0], "snapshot_writes": snapshot_writes}


def test_older_install_without_a_snapshot_refuses_the_unchanged_save(save):  # noqa: F811
    db = _legacy_db()
    with pytest.raises(HTTPException) as refused:
        save(db)
    assert refused.value.status_code == 400 and "$TICKET_ID" in str(refused.value.detail)
    assert _definition_updates(db) == []


def test_reinstall_rerecords_the_version_but_writes_no_snapshot(save):  # noqa: F811
    real = marketplace_service.marketplace_entity_id
    assert real(ORG, ASSET, "play:sla-rescue") == real(ORG, ASSET, "play:sla-rescue"), "reinstall reuses the workflow id"
    db = _legacy_db()
    reinstall = _real_reinstall_row(db["marketplace_assets"][0])
    assert reinstall["snapshot_writes"] == []
    row = reinstall["row"]
    assert row["asset_version"] == 1 and row["status"] == "active"
    assert str(row["metadata"]["workflowId"]) == str(WF)

    # Apply exactly what the real reinstall recorded; the snapshot is still missing.
    db["marketplace_installs"][0].update(row)
    with pytest.raises(HTTPException) as refused:
        save(db)
    assert "$TICKET_ID" in str(refused.value.detail) and _definition_updates(db) == []


def test_catalog_seed_snapshot_plus_reinstall_restores_save_without_widening(save):  # noqa: F811
    db = _legacy_db()
    with patch("app.capabilities.agency_enrichment.enrichment_for_slug", return_value=None):
        upsert_catalog_asset(_WritableClient(db), PUBLISHER, catalog_assets_by_slug()[PLAY])
    assert ("marketplace_asset_versions", "upsert") in db["writes"]
    snapshot = [r for r in db["marketplace_asset_versions"] if str(r["asset_id"]) == ASSET]
    assert [r["version_number"] for r in snapshot] == [1]
    assert db["marketplace_assets"][0]["current_version"] == 1

    reinstall = _real_reinstall_row(db["marketplace_assets"][0])
    db["marketplace_installs"][0].update(reinstall["row"])
    before = _marketplace_state(db)

    result = save(db)
    assert _sources(result["definition"]) == EXPECTED_SOURCES
    assert _marketplace_state(db) == before, "a canvas save must not touch install, entitlement or asset rows"

    with pytest.raises(HTTPException) as refused:
        save(db, _steps("$OTHER_ID"))
    assert "$OTHER_ID" in str(refused.value.detail)
    assert _marketplace_state(db) == before


def test_install_row_for_the_workflow_is_what_links_the_snapshot(save):  # noqa: F811
    """Control: with the snapshot present, an install row naming another workflow still declares nothing."""
    db = _seed()
    db["marketplace_installs"] = [_install(1, workflow="00000000-0000-4000-8000-0000000000b2")]
    with pytest.raises(HTTPException):
        save(db)
