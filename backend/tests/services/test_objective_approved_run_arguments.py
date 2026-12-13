"""M1 (d): the approved run executes the sealed arguments, not ``$TICKET_ID``.

Integration's registered run (#638, 7654683061) approved a prepared Objective
run whose first step then failed with ``PARAMETER_UNRESOLVED``. The compiler had
sealed ``steps[]``, but the runtime executes ``graph.nodes`` (``_graph_from_run``),
where the builder stores these steps as ``connector`` nodes that still carried
``param_sources``, and ``params_for_step`` lets ``param_sources`` win.

The definition here is the one the builder stores for an installed SLA Rescue
Play: published steps -> Marketplace pre-wiring -> the builder's compile
(``_preflight_builder_definition``, the same ``graph_to_definition`` that
``sync_builder_graph`` persists). The compiled candidate is then fed through
the runtime's own ``_graph_from_run`` -> ``_node_to_step`` -> ``params_for_step``
with run parameters that carry no ``TICKET_ID``/``TARGET_STATUS``.
"""
from __future__ import annotations

from copy import deepcopy

import pytest

from app.marketplace.seed_catalog import catalog_assets_by_slug
from app.marketplace.service import _resolve_workflow_steps
from app.marketplace.workflow_contract import steps_to_rich_contract
from app.services import objective_capability_binding as binding
from app.services.tool_service import params_for_step
from app.services.workflow_approval_scope import definition_digest_matches
from app.workflows.builder_sync import _preflight_builder_definition
from app.workflows.execution_engine_runtime import _graph_from_run, _node_to_step
from tests.services.test_objective_execute_refusals import (
    ACTION,
    CONNECTOR,
    ENV,
    OTHER,
    SCOPE,
    _prepared_plan,
)

READS = {"freshservice.tickets.get", "freshservice.tickets.activities"}
EXPECTED = {
    "freshservice.tickets.get": {"connector_id": CONNECTOR, "ticket_id": 42, "include": "stats"},
    "freshservice.tickets.activities": {"connector_id": CONNECTOR, "ticket_id": 42},
    ACTION: {"connector_id": CONNECTOR, "ticket_id": 42, "status": 4},
}


def _stored_definition() -> dict:
    asset = catalog_assets_by_slug()["msp3-play-sla-rescue"]
    steps = _resolve_workflow_steps(asset.config["workflow_steps"], agent_ids={}, connector_ids={"freshservice": CONNECTOR})
    nodes, edges = steps_to_rich_contract(steps)
    edges = [{"from_node_id": e.get("from") or e.get("from_node_id"), "to_node_id": e.get("to") or e.get("to_node_id")}
             for e in edges]
    return _preflight_builder_definition(nodes, edges, declared_parameters={"TICKET_ID", "TARGET_STATUS"})


def _graph_configs(definition: dict) -> dict[str, dict]:
    return {n["config"]["action"]: n["config"] for n in definition["graph"]["nodes"]
            if (n.get("config") or {}).get("action") in READS | {ACTION}}


def _executed_params(compiled: dict, run_parameters: dict) -> dict[str, dict]:
    """What the runtime hands each ticket step's connector, through its own functions."""
    graph, _batches = _graph_from_run({"definition_snapshot": compiled})
    edge_dicts = [{"from_node_id": a, "to_node_id": b} for a, b in graph.edges]
    out = {}
    for node_id in graph.node_ids:
        step = _node_to_step(graph.nodes_by_id[node_id], graph.nodes_by_id, edge_dicts)
        action = ((step or {}).get("config") or {}).get("action")
        if action in READS | {ACTION}:
            out[action] = params_for_step("invoke_tool", dict(step["config"]), dict(run_parameters))
    return out


def test_stored_play_graph_carries_the_bound_steps_as_connector_nodes():
    definition = _stored_definition()
    graph = _graph_configs(definition)
    assert set(graph) == READS | {ACTION}
    assert graph[ACTION]["param_sources"] == {"ticket_id": "$TICKET_ID", "status": "$TARGET_STATUS"}
    assert {n.get("node_type") or n.get("type") for n in definition["graph"]["nodes"]
            if (n.get("config") or {}).get("action") in READS | {ACTION}} == {"connector"}


def test_without_sealed_graph_the_runtime_would_drop_the_ticket():
    """The failure Integration recorded: graph copies still resolve $TICKET_ID to nothing."""
    executed = _executed_params(_stored_definition(), {})
    assert "ticket_id" not in executed["freshservice.tickets.get"]


def test_approved_run_executes_exactly_the_sealed_arguments():
    candidate = binding.compile_objective_approval_candidate(
        scope=SCOPE, prepared_plan=_prepared_plan(), definition=_stored_definition())
    compiled = candidate["definition"]
    run_parameters = {"approval_scope": candidate["approval_scope"], "_core_objective_environment": ENV}
    executed = _executed_params(compiled, run_parameters)
    for action, expected in EXPECTED.items():
        assert {k: executed[action][k] for k in expected} == expected, action
        assert not any(str(v).startswith("$") for v in executed[action].values()), action
    # Both representations agree, and the approval digest covers the executed graph.
    for config in _graph_configs(compiled).values():
        assert "param_sources" not in config and config["connector_id"] == CONNECTOR
    assert definition_digest_matches(candidate["approval_scope"], compiled)
    tampered = deepcopy(compiled)
    _graph_configs(tampered)[ACTION]["params"]["ticket_id"] = 43
    assert not definition_digest_matches(candidate["approval_scope"], tampered)


@pytest.mark.parametrize("change", [
    "graph_param_sources", "graph_foreign_connector", "graph_static_params", "graph_without_step", "graph_action_swapped",
])
def test_graph_copy_that_differs_from_its_reviewed_step_is_refused(change):
    definition = _stored_definition()
    graph = _graph_configs(definition)
    if change == "graph_param_sources":
        graph[ACTION]["param_sources"] = {"ticket_id": "$OTHER_ID", "status": "$TARGET_STATUS"}
    elif change == "graph_foreign_connector":
        graph["freshservice.tickets.get"]["connector_id"] = OTHER
    elif change == "graph_static_params":
        graph["freshservice.tickets.activities"]["params"] = {"ticket_id": 99}
    elif change == "graph_without_step":
        node = next(n for n in definition["graph"]["nodes"] if (n.get("config") or {}).get("action") == ACTION)
        node["id"] = "unreviewed-copy"
    elif change == "graph_action_swapped":
        graph["freshservice.tickets.activities"]["action"] = "freshservice.tickets.get"
    with pytest.raises(binding.CapabilityBindingRequired):
        binding.compile_objective_approval_candidate(scope=SCOPE, prepared_plan=_prepared_plan(), definition=definition)


def test_unreviewed_graph_write_is_refused():
    definition = _stored_definition()
    extra = deepcopy(next(n for n in definition["graph"]["nodes"] if (n.get("config") or {}).get("action") == ACTION))
    extra["id"], extra["config"]["action"], extra["config"]["tool_action"] = "extra", "freshservice.tickets.create", "freshservice.tickets.create"
    definition["graph"]["nodes"].append(extra)
    with pytest.raises(binding.CapabilityBindingRequired, match="write outside the reviewed step"):
        binding.compile_objective_approval_candidate(scope=SCOPE, prepared_plan=_prepared_plan(), definition=definition)
