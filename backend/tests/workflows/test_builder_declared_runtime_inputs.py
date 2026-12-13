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


class _InstallClient:
    """marketplace_installs rows filtered by the query's own eq() calls."""

    def __init__(self, installs):
        self.installs, self.queries = installs, []

    def table(self, name):
        assert name == "marketplace_installs", name
        client, filters = self, {}

        class _Q:
            def select(self, *_a):
                return self

            def eq(self, key, value):
                filters[key] = value
                return self

            def limit(self, _n):
                return self

            def execute(self):
                client.queries.append(dict(filters))
                rows = [r for r in client.installs if all(r.get(k) == v for k, v in filters.items())]
                return type("R", (), {"data": rows})()

        return _Q()


ASSET_ID = "asset-sla"
INSTALLED_WF = {"id": "wf-1", "config": {"marketplaceAssetId": ASSET_ID}}
ACTIVE = {"org_id": "org-1", "asset_id": ASSET_ID, "status": "active", "id": "inst-1"}


@pytest.fixture
def sla_asset(monkeypatch):
    from app.marketplace import service

    asset = catalog_assets_by_slug()[PLAY]
    row = {"id": ASSET_ID, "asset_type": "play", "config": asset.config, "install_variables": []}
    monkeypatch.setattr(service, "fetch_marketplace_asset", lambda _c, ref: dict(row) if ref == ASSET_ID else {})
    return row


def _declared(installs, wf=INSTALLED_WF, org="org-1"):
    from app.marketplace.install_ready import installed_workflow_declared_inputs

    return installed_workflow_declared_inputs(_InstallClient(installs), org, wf)


def test_installed_workflow_declares_exactly_what_install_validated(sla_asset):
    from app.marketplace.install_ready import _declared_install_keys

    assert _declared([ACTIVE]) == DECLARED == _declared_install_keys(sla_asset)


@pytest.mark.parametrize("case", ["plain_workflow", "no_install", "inactive_install", "other_org_install",
                                  "other_asset_install", "config_not_a_dict", "no_org"])
def test_anything_but_this_orgs_active_install_declares_nothing(sla_asset, case):
    wf, installs, org = INSTALLED_WF, [ACTIVE], "org-1"
    if case == "plain_workflow":
        wf = {"id": "wf-1", "config": {}}
    elif case == "no_install":
        installs = []
    elif case == "inactive_install":
        installs = [{**ACTIVE, "status": "uninstalled"}]
    elif case == "other_org_install":
        installs = [{**ACTIVE, "org_id": "org-2"}]
    elif case == "other_asset_install":
        installs = [{**ACTIVE, "asset_id": "asset-other"}]
    elif case == "config_not_a_dict":
        wf = {"id": "wf-1", "config": '{"marketplaceAssetId": "asset-sla"}'}
    elif case == "no_org":
        org = ""
    assert _declared(installs, wf, org) is None


def test_unknown_install_state_declares_nothing(sla_asset, monkeypatch):
    from app.marketplace import service

    def boom(*_a, **_k):
        raise RuntimeError("asset lookup failed")

    monkeypatch.setattr(service, "fetch_marketplace_asset", boom)
    assert _declared([ACTIVE]) is None


def _canvas_resave(store, declared):
    """GET builder output sent back unchanged through the PUT route's own payload shaping."""
    from app.routers import workflows as wr

    stored_nodes, stored_edges, _ = _sync(store, _steps(), declared_parameters=DECLARED)  # the install
    body = wr.BuilderSaveRequest(nodes=[wr._node_out(n) for n in stored_nodes],
                                 edges=[wr._edge_out(e) for e in stored_edges])
    nodes = [n.model_dump(by_alias=False) for n in body.nodes]
    for node, original in zip(nodes, body.nodes, strict=True):
        if "type" not in node and original.node_type:
            node["type"] = original.node_type
    edges = [e.model_dump(by_alias=False) for e in body.edges]
    store.def_updates.clear()
    return builder_sync.sync_builder_graph(store.client(), org_id="org-1", workflow_id="wf-1",
                                           environment_name="production", nodes=nodes, edges=edges,
                                           created_by="u", declared_parameters=declared)


def test_unchanged_canvas_resave_of_the_installed_play_keeps_its_bindings(store, sla_asset):
    _nodes, _edges, definition = _canvas_resave(store, _declared([ACTIVE]))
    assert _sources(definition) == EXPECTED_SOURCES
    assert [_sources(u["definition"]) for u in store.def_updates] == [EXPECTED_SOURCES]


def test_canvas_resave_without_the_install_record_still_refuses(store, sla_asset):
    with pytest.raises(WorkflowValidationError, match=r"\$TICKET_ID"):
        _canvas_resave(store, _declared([]))
    assert store.def_updates == []


def _route_save(monkeypatch, wf, installs, steps):
    """The real PUT /builder handler; only the database client and row storage are stubbed."""
    from app.routers import workflows as wr

    seen = {}

    def capture(_client, **kw):
        seen.update(kw)
        return [], [], {"steps": []}

    monkeypatch.setattr(wr, "get_supabase_client", lambda _s: _InstallClient(installs))
    monkeypatch.setattr(wr, "get_workflow_def", lambda *_a: wf)
    monkeypatch.setattr(wr, "sync_builder_graph", capture)
    monkeypatch.setattr(wr, "write_audit_event", lambda *_a, **_k: None)
    nodes, edges = _graph(steps)
    body = wr.BuilderSaveRequest(nodes=nodes, edges=edges)
    wr.save_workflow_builder("00000000-0000-4000-8000-000000000001", body, ({"user_id": "u"}, "org-1"),
                             "production", object())
    return seen


def test_route_declares_from_the_install_record_only(monkeypatch, sla_asset):
    assert _route_save(monkeypatch, INSTALLED_WF, [ACTIVE], _steps())["declared_parameters"] == DECLARED
    assert _route_save(monkeypatch, {"id": "wf-1", "config": {}}, [ACTIVE], _steps())["declared_parameters"] is None
    assert _route_save(monkeypatch, INSTALLED_WF, [], _steps())["declared_parameters"] is None


def test_route_request_cannot_supply_declared_inputs():
    from app.routers import workflows as wr

    assert "declared" not in " ".join(wr.BuilderSaveRequest.model_fields)


def test_assistant_canvas_edits_still_declare_nothing():
    import inspect

    from app.services import meson_canvas_edit

    assert "declared_parameters" not in inspect.getsource(meson_canvas_edit)
