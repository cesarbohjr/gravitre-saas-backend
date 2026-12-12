"""Canvas re-save of an installed Play (M1 §3): the bound Play's runtime inputs, nothing else.

Re-saving an installed SLA Rescue canvas unchanged through
``PUT /api/workflows/{id}/builder`` failed with ``binding.dollar_unresolved`` on
its ``$TICKET_ID`` / ``$TARGET_STATUS`` bindings. The save route now declares the
bound Play's published runtime inputs, read only from stored state
(``workflow_defs.config`` binding + ``marketplaceAssetId`` -> the Play asset ->
the org's active install of this workflow -> the snapshot of the version it
installed). A listing revised after install does not change what the installed
canvas may bind.

These cases call the registered route function over the real builder (compile,
both binding checks, the stored round trip) and the published SLA Rescue steps.
Only row storage is in memory; binding validation is never patched out.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi import HTTPException

from app.marketplace.seed_catalog import catalog_assets_by_slug
from app.routers import workflows
from app.workflows import builder_sync
from tests.workflows.test_builder_declared_runtime_inputs import EXPECTED_SOURCES, PLAY, _graph, _sources, _steps

ORG, OTHER_ORG = "00000000-0000-4000-8000-0000000000a1", "00000000-0000-4000-8000-0000000000a2"
WF = UUID("00000000-0000-4000-8000-0000000000b1")
ASSET = "00000000-0000-4000-8000-0000000000c1"


class _Query:
    def __init__(self, db, table):
        self.db, self.table, self.filters, self.payload = db, table, [], None

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filters.append((col, str(val)))
        return self

    def update(self, payload, *_a, **_k):
        self.payload = payload
        return self

    def __getattr__(self, _name):
        return lambda *_a, **_k: self

    def execute(self):
        rows = [r for r in self.db.get(self.table, []) if all(str(r.get(c)) == v for c, v in self.filters)]
        if self.payload is not None:
            self.db.setdefault("updates", []).append((self.table, self.payload))
            return SimpleNamespace(data=rows)
        return SimpleNamespace(data=[dict(r) for r in rows])


class _Client:
    def __init__(self, db):
        self.db = db

    def table(self, name):
        return _Query(self.db, name)


def _install(version=1, *, org=ORG, workflow=str(WF), status="active", asset_id=ASSET):
    return {"id": f"inst-{version}-{org[-2:]}-{workflow[-2:]}", "org_id": org, "asset_id": asset_id,
            "asset_version": version, "installed_entity_type": "play", "installed_entity_id": "pi-1",
            "status": status, "metadata": {"workflowId": workflow, "workflowIds": [workflow]}}


def _snapshot(version, config, asset_id=ASSET):
    return {"asset_id": asset_id, "version_number": version, "config": config}


def _seed(*, play_key="sla-rescue", asset_type="play", asset_key="sla-rescue", asset_id=ASSET,
          workflow_org=ORG, with_asset=True, with_install=True, with_snapshot=True):
    asset = catalog_assets_by_slug()[PLAY]
    config: dict[str, Any] = {"marketplaceAssetId": asset_id}
    if play_key:
        config["play"] = {"key": play_key, "version": "1", "execution_authority": "canonical_workflow_runtime"}
    asset_config = {**asset.config, "key": asset_key}
    db: dict[str, list] = {
        "workflow_defs": [{"id": str(WF), "org_id": workflow_org, "name": "SLA Rescue", "status": "active",
                           "config": config, "version": "1", "created_by": None, "description": None}],
        "marketplace_assets": [{"id": ASSET, "asset_type": asset_type, "current_version": 1,
                                "config": asset_config}] if with_asset else [],
        "marketplace_installs": [_install(1)] if with_install else [],
        "marketplace_asset_versions": [_snapshot(1, asset_config)] if with_snapshot else [],
    }
    return db


def _revise_listing(db, inputs):
    """Publish v2 under the same asset id: the listing and a new snapshot change, installs do not."""
    v2 = {**db["marketplace_assets"][0]["config"], "runtime_inputs": inputs}
    db["marketplace_assets"][0].update(current_version=2, config=v2)
    db["marketplace_asset_versions"].append(_snapshot(2, v2))


@pytest.fixture
def save(monkeypatch):
    stored: dict[str, list] = {"nodes": [], "edges": []}

    def create_node(_client, **kwargs):
        p = kwargs["payload"]
        row = {"id": p.get("id") or f"node-{len(stored['nodes'])}", "node_type": p["node_type"],
               "title": p.get("title"), "name": p.get("name"), "description": p.get("description"),
               "config": p.get("config") or {}, "metadata": p.get("metadata") or {}, "position": p.get("position"),
               "position_x": p.get("position_x"), "position_y": p.get("position_y")}
        stored["nodes"].append(row)
        return row

    def create_edge(_client, **kwargs):
        p = kwargs["payload"]
        row = {"id": f"edge-{len(stored['edges'])}", "from_node_id": p["from_node_id"],
               "to_node_id": p["to_node_id"], "edge_type": p.get("edge_type") or "sequence",
               "condition": p.get("condition")}
        stored["edges"].append(row)
        return row

    monkeypatch.setattr(builder_sync, "create_workflow_node", create_node)
    monkeypatch.setattr(builder_sync, "create_workflow_edge", create_edge)
    monkeypatch.setattr(builder_sync, "delete_workflow_graph", lambda *_a, **_k: None)
    monkeypatch.setattr(builder_sync, "create_workflow_version", lambda *_a, **_k: {"id": "v1", "version": 1})
    monkeypatch.setattr(builder_sync, "get_next_workflow_version_number", lambda *_a, **_k: 1)
    monkeypatch.setattr(builder_sync, "set_active_workflow_version", lambda *_a, **_k: None)
    monkeypatch.setattr(builder_sync, "sync_legacy_workflow_to_contract", lambda *_a, **_k: None)
    monkeypatch.setattr(workflows, "write_audit_event", lambda *_a, **_k: None)
    monkeypatch.setattr(workflows, "get_workflow_def", lambda *_a, **_k: {"id": str(WF), "name": "SLA Rescue"})

    def run(db, steps=None, org=ORG):
        monkeypatch.setattr(workflows, "get_supabase_client", lambda *_a: _Client(db))
        nodes, edges = _graph(steps or _steps())
        body = workflows.BuilderSaveRequest.model_validate({"nodes": nodes, "edges": edges})
        return workflows.save_workflow_builder(WF, body, ({"user_id": "u-1"}, org), "production", object())

    run.stored = stored
    return run


def _definition_updates(db):
    return [p for t, p in db.get("updates", []) if t == "workflow_defs" and "definition" in p]


def test_unchanged_resave_of_an_installed_play_keeps_its_bindings(save):
    db = _seed()
    result = save(db)
    assert _sources(result["definition"]) == EXPECTED_SOURCES
    assert [_sources(u["definition"]) for u in _definition_updates(db)] == [EXPECTED_SOURCES]


@pytest.mark.parametrize("alias", ["$OTHER_ID", "$TICKET_IDX", "$ticket_id"])
def test_an_undeclared_binding_is_still_refused_and_nothing_is_written(save, alias):
    db = _seed()
    with pytest.raises(HTTPException) as refused:
        save(db, _steps(alias))
    assert refused.value.status_code == 400 and alias in str(refused.value.detail)
    assert save.stored["nodes"] == [] and _definition_updates(db) == []


@pytest.mark.parametrize("case", [
    "no_play_binding",          # an ordinary workflow keeps the strict default
    "binding_names_other_play",  # the binding and the asset disagree
    "asset_not_a_play",
    "asset_missing",
    "asset_id_malformed",
    "workflow_in_other_org",     # the lookup is org-scoped
    "not_installed",             # a bound workflow nothing installed
    "install_names_other_workflow",
    "install_uninstalled",
    "install_in_other_org",
    "installed_snapshot_missing",
    "installed_snapshot_other_play",
    "two_active_versions",       # ambiguous: refuse rather than pick one
])
def test_without_a_matching_stored_play_the_save_stays_strict(save, case):
    seeds = {
        "no_play_binding": {"play_key": None},
        "binding_names_other_play": {"play_key": "customer-rescue"},
        "asset_not_a_play": {"asset_type": "workflow"},
        "asset_missing": {"with_asset": False},
        "asset_id_malformed": {"asset_id": "sla-rescue"},
        "workflow_in_other_org": {"workflow_org": OTHER_ORG},
        "not_installed": {"with_install": False},
        "installed_snapshot_missing": {"with_snapshot": False},
    }
    db = _seed(**seeds.get(case, {}))
    if case == "install_names_other_workflow":
        db["marketplace_installs"] = [_install(1, workflow="00000000-0000-4000-8000-0000000000b2")]
    elif case == "install_uninstalled":
        db["marketplace_installs"] = [_install(1, status="uninstalled")]
    elif case == "install_in_other_org":
        db["marketplace_installs"] = [_install(1, org=OTHER_ORG)]
    elif case == "installed_snapshot_other_play":
        db["marketplace_asset_versions"][0]["config"] = {**db["marketplace_asset_versions"][0]["config"],
                                                          "key": "customer-rescue"}
    elif case == "two_active_versions":
        _revise_listing(db, ["TICKET_ID", "TARGET_STATUS"])
        db["marketplace_installs"].append(_install(2))
    with pytest.raises(HTTPException) as refused:
        save(db)
    assert refused.value.status_code == 400 and "$TICKET_ID" in str(refused.value.detail)
    assert save.stored["nodes"] == [] and _definition_updates(db) == []


def test_the_declared_set_is_read_from_stored_state_not_the_request():
    """The save request schema has no way to declare inputs."""
    fields = set(workflows.BuilderSaveRequest.model_fields)
    assert fields == {"name", "description", "nodes", "edges"}


# --- Which version governs: the installed one, not the current listing ---------

def test_listing_revised_after_install_does_not_break_the_installed_canvas(save):
    """Installed v1 binds $TARGET_STATUS; current v2 drops it. Unchanged save still passes."""
    db = _seed()
    _revise_listing(db, ["TICKET_ID"])
    result = save(db)
    assert _sources(result["definition"]) == EXPECTED_SOURCES
    assert [_sources(u["definition"]) for u in _definition_updates(db)] == [EXPECTED_SOURCES]


def test_listing_revised_after_install_does_not_widen_the_installed_canvas(save):
    """Current v2 adds $OTHER_ID; the v1 install may not bind it."""
    db = _seed()
    _revise_listing(db, ["TICKET_ID", "TARGET_STATUS", "OTHER_ID"])
    with pytest.raises(HTTPException) as refused:
        save(db, _steps("$OTHER_ID"))
    assert refused.value.status_code == 400 and "$OTHER_ID" in str(refused.value.detail)
    assert save.stored["nodes"] == [] and _definition_updates(db) == []


def test_reinstall_moves_the_governing_version(save):
    """After reinstalling v2 (the install row now records 2), v2's inputs govern."""
    db = _seed()
    _revise_listing(db, ["TICKET_ID", "TARGET_STATUS", "OTHER_ID"])
    db["marketplace_installs"] = [_install(2)]
    assert _sources(save(db, _steps("$OTHER_ID"))["definition"])[0]["ticket_id"] == "$OTHER_ID"

    db = _seed()
    _revise_listing(db, ["TICKET_ID"])
    db["marketplace_installs"] = [_install(2)]
    with pytest.raises(HTTPException) as refused:
        save(db)  # the v1-shaped canvas binds $TARGET_STATUS, which v2 does not publish
    assert refused.value.status_code == 400 and "$TARGET_STATUS" in str(refused.value.detail)
