"""Canvas re-save of an installed Play (M1 §3): the bound Play's runtime inputs, nothing else.

Re-saving an installed SLA Rescue canvas unchanged through
``PUT /api/workflows/{id}/builder`` failed with ``binding.dollar_unresolved`` on
its ``$TICKET_ID`` / ``$TARGET_STATUS`` bindings. The save route now declares the
bound Play's published runtime inputs, read only from stored state
(``workflow_defs.config`` binding + ``marketplaceAssetId`` -> the Play asset).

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


def _seed(*, play_key="sla-rescue", asset_type="play", asset_key="sla-rescue", asset_id=ASSET,
          workflow_org=ORG, with_asset=True):
    asset = catalog_assets_by_slug()[PLAY]
    config: dict[str, Any] = {"marketplaceAssetId": asset_id}
    if play_key:
        config["play"] = {"key": play_key, "version": "1", "execution_authority": "canonical_workflow_runtime"}
    db: dict[str, list] = {
        "workflow_defs": [{"id": str(WF), "org_id": workflow_org, "name": "SLA Rescue", "status": "active",
                           "config": config, "version": "1", "created_by": None, "description": None}],
        "marketplace_assets": [{"id": ASSET, "asset_type": asset_type,
                                "config": {**asset.config, "key": asset_key}}] if with_asset else [],
    }
    return db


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
])
def test_without_a_matching_stored_play_the_save_stays_strict(save, case):
    seeds = {
        "no_play_binding": {"play_key": None},
        "binding_names_other_play": {"play_key": "customer-rescue"},
        "asset_not_a_play": {"asset_type": "workflow"},
        "asset_missing": {"with_asset": False},
        "asset_id_malformed": {"asset_id": "sla-rescue"},
        "workflow_in_other_org": {"workflow_org": OTHER_ORG},
    }
    db = _seed(**seeds[case])
    with pytest.raises(HTTPException) as refused:
        save(db)
    assert refused.value.status_code == 400 and "$TICKET_ID" in str(refused.value.detail)
    assert save.stored["nodes"] == [] and _definition_updates(db) == []


def test_the_declared_set_is_read_from_stored_state_not_the_request():
    """The save request schema has no way to declare inputs."""
    fields = set(workflows.BuilderSaveRequest.model_fields)
    assert fields == {"name", "description", "nodes", "edges"}
