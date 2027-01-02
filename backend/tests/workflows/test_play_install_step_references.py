"""S2 G3-2 blocker (#638 7678144580 / 7678151583): Play installs refused ``binding.from_step_unknown``.

The shared builder gives every node whose id is not a UUID a new UUID and remapped edges only.
A Play's write inputs bind ``from_step: "<play>-analyze"`` and its analysis binds each id field
to a read step (``select_members``). Neither was remapped, so the stored version referenced
steps that no longer existed: the binding check refused the install, and an unremapped
``select_members`` would silently select nothing at run time.

These run every Play that binds from a step (the six sales and growth Plays) through the real
install materialization (``materialize_pack_canvas_graph`` → ``sync_builder_graph``: compile,
both binding checks, the stored round trip). Only row storage is in memory.
"""
from __future__ import annotations

import copy
from typing import Any

import pytest

from app.marketplace import pack_prewiring
from app.outcome_packs.registry import play_assets
from app.services.briefing_run_inputs import needs_briefing
from app.workflows import builder_sync
from app.workflows.schema import WorkflowValidationError


def _binds_from_steps(steps: list[dict[str, Any]]) -> bool:
    for step in steps:
        sources = (step.get("config") or {}).get("param_sources") or {}
        if any(isinstance(v, dict) and "from_step" in v for v in sources.values()):
            return True
        if (step.get("metadata") or {}).get("select_members"):
            return True
    return False


PLAYS = sorted(
    (play.key, [dict(s) for s in play.model_dump()["workflow_steps"]], set(play.runtime_inputs))
    for _pack, play in play_assets()
    if _binds_from_steps(play.model_dump()["workflow_steps"])
)
# The six sales and growth Plays this binding was built for, and the briefing's budget move. Other packs' Plays
# that bind from steps (MSP sla-rescue, since AUTO-3c) are covered by the
# install tests below but are not part of this count.
SALES_AND_GROWTH_PLAYS = sorted(
    play.key
    for pack, play in play_assets()
    if pack.department in {"sales", "growth"} and _binds_from_steps(play.model_dump()["workflow_steps"])
)


class _Store:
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

            def __getattr__(self, _name):
                return lambda *_a, **_k: self

            def execute(self):
                data = [{"name": "Play", "description": None, "status": "active", "config": {},
                         "version": "1", "created_by": None}] if self.name == "workflow_defs" else []
                return type("R", (), {"data": data})()

        return type("C", (), {"table": lambda _self, name: _T(name)})()

    def create_node(self, _client, **kwargs):
        p = kwargs["payload"]
        # A row id the database assigns when none is given: never the manifest's step id.
        row = {"id": p.get("id") or f"db-node-{len(self.nodes)}", "node_type": p["node_type"],
               "title": p.get("title"), "name": p.get("name"), "description": p.get("description"),
               "config": p.get("config") or {}, "metadata": p.get("metadata") or {},
               "position": p.get("position"), "position_x": p.get("position_x"),
               "position_y": p.get("position_y")}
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


def _install(store, steps, declared):
    pack_prewiring.materialize_pack_canvas_graph(
        store.client(), org_id="org-1", workflow_id="wf-1", environment_name="production",
        steps=copy.deepcopy(steps), created_by="user-1", declared_parameters=declared or None)
    return store.def_updates[-1]["definition"]


def test_the_sales_and_growth_plays_bind_from_steps():
    assert len(SALES_AND_GROWTH_PLAYS) == 7, SALES_AND_GROWTH_PLAYS
    assert set(SALES_AND_GROWTH_PLAYS) <= {key for key, *_ in PLAYS}


@pytest.mark.parametrize(("key", "steps", "declared"), PLAYS, ids=[p[0] for p in PLAYS])
def test_play_installs_and_every_step_reference_names_a_stored_node(store, key, steps, declared):
    definition = _install(store, steps, declared)
    by_manifest = {s["id"]: node["id"] for s, node in zip(steps, store.nodes, strict=True)}
    stored = {node["id"] for node in store.nodes}
    # Each write binds from the analysis; a write may also take its connection from the read it follows.
    declared_from = {(by_manifest[s["id"]], param): spec["from_step"] for s in steps
                     for param, spec in ((s.get("config") or {}).get("param_sources") or {}).items()
                     if isinstance(spec, dict) and "from_step" in spec}
    # A Play a briefing starts takes nothing from the model: its values come from the briefing and the read before the approval.
    assert (f"{key}-analyze" in declared_from.values()) is not needs_briefing(key)
    froms = members = 0
    for step in definition["steps"]:
        for param, spec in ((step.get("config") or {}).get("param_sources") or {}).items():
            if isinstance(spec, dict) and "from_step" in spec:
                assert spec["from_step"] in stored
                assert spec["from_step"] == by_manifest[declared_from[(step["id"], param)]]
                froms += 1
        for read_step in ((step.get("metadata") or {}).get("select_members") or {}).values():
            assert read_step in stored
            members += 1
    declared_members = sum(len((s.get("metadata") or {}).get("select_members") or {}) for s in steps)
    assert froms == len(declared_from) and members == declared_members


@pytest.mark.parametrize(("key", "steps", "declared"), PLAYS[:1], ids=[PLAYS[0][0]])
def test_an_unknown_from_step_still_refuses_the_install(store, key, steps, declared):
    steps = copy.deepcopy(steps)
    for step in steps:
        for spec in ((step.get("config") or {}).get("param_sources") or {}).values():
            if isinstance(spec, dict) and "from_step" in spec:
                spec["from_step"] = "no-such-step"
    with pytest.raises(WorkflowValidationError, match="from_step"):
        _install(store, steps, declared)
    assert store.nodes == []


@pytest.mark.parametrize(("key", "steps", "declared"), PLAYS[:1], ids=[PLAYS[0][0]])
def test_an_unknown_select_member_refuses_the_install(store, key, steps, declared):
    steps = copy.deepcopy(steps)
    for step in steps:
        members = (step.get("metadata") or {}).get("select_members")
        if members:
            step["metadata"]["select_members"] = {field: "no-such-read" for field in members}
    with pytest.raises(WorkflowValidationError, match="select_members"):
        _install(store, steps, declared)
    assert store.nodes == []
