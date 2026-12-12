"""M1: a Marketplace Play's per-run inputs survive the shared workflow builder.

Installing SLA Rescue on the registered stack failed in
``sync_builder_graph._preflight_builder_definition`` with
``binding.dollar_unresolved`` for ``$TICKET_ID`` / ``$TARGET_STATUS``: the builder
validated bindings with no declared inputs, although install validation had
already accepted the Play's published ``runtime_inputs``. The Objective binding
(``compile_objective_approval_candidate``) needs those exact ``param_sources`` in
the materialized workflow.

These cases run the real builder (compile, both binding checks and the stored
round trip) over the published SLA Rescue steps; only row storage is in memory.
Binding validation is never patched out.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.marketplace.seed_catalog import catalog_assets_by_slug
from app.marketplace.workflow_contract import steps_to_rich_contract
from app.workflows import builder_sync
from app.workflows.schema import WorkflowValidationError

PLAY = "msp3-play-sla-rescue"
DECLARED = {"TICKET_ID", "TARGET_STATUS"}
EXPECTED_SOURCES = [  # sla-ticket-context, sla-ticket-activities, sla-approved-status-update
    {"ticket_id": "$TICKET_ID", "include": "stats"},
    {"ticket_id": "$TICKET_ID"},
    {"ticket_id": "$TICKET_ID", "status": "$TARGET_STATUS"},
]


def _steps(alias: str | None = None) -> list[dict[str, Any]]:
    steps = [dict(s, config=dict(s.get("config") or {})) for s in catalog_assets_by_slug()[PLAY].config["workflow_steps"]]
    if alias:
        for step in steps:
            sources = step["config"].get("param_sources")
            if isinstance(sources, dict) and sources.get("ticket_id") == "$TICKET_ID":
                step["config"]["param_sources"] = {**sources, "ticket_id": alias}
    return steps


def _graph(steps):
    nodes, edges = steps_to_rich_contract(steps)
    return nodes, [{"from_node_id": e.get("from") or e.get("from_node_id"),
                    "to_node_id": e.get("to") or e.get("to_node_id")} for e in edges]


def _sources(definition) -> list[dict]:
    """Bindings in step order (stored step ids become workflow-node row ids)."""
    return [s["config"]["param_sources"] for s in definition["steps"] if (s.get("config") or {}).get("param_sources")]


def test_published_play_declares_the_inputs_its_steps_bind():
    assert set(catalog_assets_by_slug()[PLAY].config["runtime_inputs"]) == DECLARED


def test_preflight_without_declared_inputs_still_refuses_dollar_bindings():
    """Default for canvas and assistant saves: unchanged, a $NAME binding is refused."""
    with pytest.raises(WorkflowValidationError, match=r"\$TICKET_ID"):
        builder_sync._preflight_builder_definition(*_graph(_steps()))


def test_preflight_with_the_plays_declared_inputs_keeps_the_exact_bindings():
    definition = builder_sync._preflight_builder_definition(*_graph(_steps()), declared_parameters=DECLARED)
    assert _sources(definition) == EXPECTED_SOURCES


@pytest.mark.parametrize("alias", ["$OTHER_ID", "$TICKET_IDX", "$ticket_id"])
def test_undeclared_alias_is_refused_even_with_declared_inputs(alias):
    with pytest.raises(WorkflowValidationError, match=re_escape(alias)):
        builder_sync._preflight_builder_definition(*_graph(_steps(alias)), declared_parameters=DECLARED)


def re_escape(value: str) -> str:
    import re

    return re.escape(value)


class _Store:
    """In-memory rows for the builder's own writes; nothing else is faked."""

    def __init__(self):
        self.nodes: list[dict] = []
        self.edges: list[dict] = []
        self.def_updates: list[dict] = []

    def client(self):
        store = self

        class _T:
            def __init__(self, name):
                self.name = name

            def update(self, payload, *_a, **_k):
                if self.name == "workflow_defs":
                    store.def_updates.append(payload)
                return self

            def delete(self, *_a, **_k):
                return self

            def __getattr__(self, _name):
                return lambda *_a, **_k: self

            def execute(self):
                data = [{"name": "SLA Rescue", "description": None, "status": "active", "config": {},
                         "version": "1", "created_by": None}] if self.name == "workflow_defs" else []
                return type("R", (), {"data": data})()

        return type("C", (), {"table": lambda _self, name: _T(name)})()

    def create_node(self, _client, **kwargs):
        p = kwargs["payload"]
        row = {"id": p.get("id") or f"node-{len(self.nodes)}", "node_type": p["node_type"], "title": p.get("title"),
               "name": p.get("name"), "description": p.get("description"), "config": p.get("config") or {},
               "metadata": p.get("metadata") or {}, "position": p.get("position"),
               "position_x": p.get("position_x"), "position_y": p.get("position_y")}
        self.nodes.append(row)
        return row

    def create_edge(self, _client, **kwargs):
        p = kwargs["payload"]
        row = {"id": f"edge-{len(self.edges)}", "from_node_id": p["from_node_id"], "to_node_id": p["to_node_id"],
               "edge_type": p.get("edge_type") or "sequence", "condition": p.get("condition")}
        self.edges.append(row)
        return row


@pytest.fixture
def store(monkeypatch):
    s = _Store()
    monkeypatch.setattr(builder_sync, "create_workflow_node", s.create_node)
    monkeypatch.setattr(builder_sync, "create_workflow_edge", s.create_edge)
    monkeypatch.setattr(builder_sync, "delete_workflow_graph", lambda *_a, **_k: None)
    monkeypatch.setattr(builder_sync, "create_workflow_version", lambda *_a, **k: {"id": "v1", "version": 1})
    monkeypatch.setattr(builder_sync, "get_next_workflow_version_number", lambda *_a, **_k: 1)
    monkeypatch.setattr(builder_sync, "set_active_workflow_version", lambda *_a, **_k: None)
    monkeypatch.setattr(builder_sync, "sync_legacy_workflow_to_contract", lambda *_a, **_k: None)
    return s


def _sync(store, steps, **kw):
    nodes, edges = _graph(steps)
    return builder_sync.sync_builder_graph(store.client(), org_id="org-1", workflow_id="wf-1",
                                           environment_name="production", nodes=nodes, edges=edges,
                                           created_by="user-1", **kw)


def test_builder_round_trip_persists_the_bindings_the_objective_needs(store):
    _nodes, _edges, definition = _sync(store, _steps(), declared_parameters=DECLARED)
    assert _sources(definition) == EXPECTED_SOURCES
    # The stored definition (what the Objective binding later reads) keeps them too.
    assert [_sources(u["definition"]) for u in store.def_updates] == [EXPECTED_SOURCES]


def test_builder_save_without_declared_inputs_writes_nothing(store):
    with pytest.raises(WorkflowValidationError, match=r"\$TICKET_ID"):
        _sync(store, _steps())
    assert store.nodes == [] and store.def_updates == []


def test_builder_save_with_undeclared_alias_writes_nothing(store):
    with pytest.raises(WorkflowValidationError, match=r"\$OTHER_ID"):
        _sync(store, _steps("$OTHER_ID"), declared_parameters=DECLARED)
    assert store.nodes == [] and store.def_updates == []


def test_marketplace_materialization_passes_the_install_declared_set(monkeypatch):
    """pack_prewiring forwards exactly the set install validation used; others pass none."""
    from app.marketplace import pack_prewiring

    seen = {}
    monkeypatch.setattr(builder_sync, "sync_builder_graph", lambda *_a, **kw: seen.update(kw))
    pack_prewiring.materialize_pack_canvas_graph(object(), org_id="o", workflow_id="w", environment_name="production",
                                                 steps=_steps(), created_by="u", declared_parameters=DECLARED)
    assert seen["declared_parameters"] == DECLARED
    seen.clear()
    pack_prewiring.materialize_pack_canvas_graph(object(), org_id="o", workflow_id="w", environment_name="production",
                                                 steps=_steps(), created_by="u")
    assert seen["declared_parameters"] is None


def test_canvas_save_route_declares_only_the_bound_plays_inputs():
    """The user-facing builder save declares only what stored state says the bound
    Play publishes (``bound_play_runtime_inputs``); assistant/Meson edits declare none.
    Route behaviour: tests/workflows/test_canvas_save_play_declared_inputs.py."""
    import inspect

    from app.routers import workflows
    from app.services import meson_canvas_edit

    route = inspect.getsource(workflows.save_workflow_builder)
    assert "declared_parameters=bound_play_runtime_inputs(client, org_id, str(workflow_id))" in route
    assert inspect.getsource(workflows).count("declared_parameters") == 1
    assert "declared_parameters" not in inspect.getsource(meson_canvas_edit)
