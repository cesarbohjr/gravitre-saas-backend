"""A loop's steps are written out for each item of the list a run is started with, before anyone is asked to approve. Nothing is repeated
in name only: a list or a step that can't be repeated stops the run from starting."""
from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.services.gate_write_seal import proposed_writes
from app.workflows.binding_validation import validate_bindings
from app.workflows.builder_sync import graph_to_definition
from app.workflows.execution_engine import build_execution_graph, topological_batches
from app.workflows.graph_model import graph_edge_dicts, validate_execution_graph
from app.workflows.repeat import loops_in, write_out_repeats
from app.workflows.handlers import NoopHandler
from app.workflows.schema import WorkflowValidationError

ACTION = "hubspot.deals.update"
THREE = {"deals": [{"id": "1", "tier": "gold"}, {"id": "2", "tier": "{{secret}}"}, {"id": "3", "tier": "$OWNER"}]}


def node(key, kind="connector", sources=None, **config):
    return {"id": key, "type": kind, "name": key.title(), "config": {**({"action": ACTION, "params": {}, "param_sources": sources or {}} if kind == "connector" else {}), **config}}


def workflow(*nodes, edges, **loop):
    nodes = [node("start", "source"), node("each", "loop", **{"collection": "deals", **loop}), *nodes]
    edges = [{"from_node_id": a, "to_node_id": b} for a, b in [("start", "each"), *edges]]
    return {**graph_to_definition(nodes, edges), "graph": {"nodes": nodes, "edges": edges}}


CHANGE = node("change", sources={"deal_id": {"from_item": ["id"]}, "properties.tier": {"from_item": ["tier"]}})
SIMPLE = workflow(CHANGE, edges=[("each", "change")])


def graph_of(definition):
    graph = build_execution_graph(definition["graph"]["nodes"], definition["graph"]["edges"])
    validate_execution_graph(graph)
    return graph


def test_three_items_give_three_steps_each_with_its_own_id_and_values():
    before = copy.deepcopy(SIMPLE)
    out = write_out_repeats(SIMPLE, THREE)
    made = [s for s in out["steps"] if s["name"].startswith("Change")]
    assert SIMPLE == before and not loops_in(out) and write_out_repeats(out, THREE) is out
    assert [s["name"] for s in made] == ["Change (1 of 3)", "Change (2 of 3)", "Change (3 of 3)"] and len({s["id"] for s in made}) == 3
    assert [s["id"] for s in made] == [s["id"] for s in write_out_repeats(SIMPLE, THREE)["steps"] if s["name"].startswith("Change")]  # The same each time.
    graph = graph_of(out)
    assert topological_batches(graph)[-1] == [s["id"] for s in made]


def test_a_list_of_plain_values_gives_the_value_itself():
    from app.services.step_values import event_value

    flow = workflow(node("change", sources={"deal_id": {"from_item": []}}), edges=[("each", "change")])
    given = {"deals": ["7", 8, {"id": "9"}]}
    specs = [s["config"]["param_sources"]["deal_id"] for s in write_out_repeats(flow, given)["steps"] if s["name"].startswith("Change")]
    assert [event_value(spec, given) for spec in specs] == ["7", 8, None] and not [e for e in validate_bindings(flow).errors if e.code.startswith("binding.event")]


def test_the_approver_sees_each_items_own_change_and_text_in_an_item_stays_text():
    gated = workflow(CHANGE, node("ok", "approval"), edges=[("each", "change")])
    gated["graph"]["edges"] = [{"from_node_id": a, "to_node_id": b} for a, b in (("start", "ok"), ("ok", "each"), ("each", "change"))]
    out = write_out_repeats(gated, THREE)
    graph = graph_of(out)
    shown = proposed_writes(graph, graph_edge_dicts(graph), "ok", {}, THREE)
    assert sorted((w["arguments"]["deal_id"], w["arguments"]["properties"]["tier"]) for w in shown) == [("1", "gold"), ("2", "{{secret}}"), ("3", "$OWNER")]
    assert all(w["from_event"] == ["deal_id", "properties.tier"] for w in shown) and len({w["fingerprint"] for w in shown}) == 3


def test_steps_inside_one_item_use_that_items_results_and_what_follows_runs_once():
    read = {**node("read", sources={"deal_id": {"from_item": ["id"]}}), "config": {"action": "hubspot.deals.get", "param_sources": {"deal_id": {"from_item": ["id"]}}}}
    then = node("then", sources={"deal_id": {"from_step": "read", "path": ["id"]}})
    flow = workflow(read, then, node("join", "merge"), node("after", params={"deal_id": "9"}), edges=[("each", "read"), ("read", "then"), ("then", "join"), ("join", "after")])
    out = write_out_repeats(flow, THREE)
    steps = {s["name"]: s for s in out["steps"]}
    assert [steps[f"Then ({n} of 3)"]["config"]["param_sources"]["deal_id"]["from_step"] for n in (1, 2, 3)] == [steps[f"Read ({n} of 3)"]["id"] for n in (1, 2, 3)]
    graph = graph_of(out)
    assert sorted(graph.predecessors["join"]) == sorted(steps[f"Then ({n} of 3)"]["id"] for n in (1, 2, 3)) and [s["id"] for s in out["steps"]].count("after") == 1
    empty = write_out_repeats(flow, {"deals": []})
    assert [s["id"] for s in empty["steps"]] == ["each", "join", "after"] and graph_of(empty).predecessors["join"] == ["each"]


SAME = node("same", params={"deal_id": "7"})


@pytest.mark.parametrize(("flow", "parameters", "code"), [
    (SIMPLE, {}, "loop_list_missing"), (SIMPLE, {"deals": "1,2"}, "loop_list_missing"), (SIMPLE, {"deals": {"a": 1}}, "loop_list_missing"),
    (workflow(CHANGE, edges=[("each", "change")], collection=""), THREE, "loop_list_not_chosen"),
    (workflow(CHANGE, edges=[("each", "change")], collection="approval_scope.x"), THREE, "loop_list_not_chosen"),
    (workflow(CHANGE, edges=[("each", "change")], max_iterations=2), THREE, "loop_list_too_long"),
    (SIMPLE, {"deals": [{"id": n} for n in range(11)]}, "loop_list_too_long"),
    (workflow(CHANGE, edges=[("each", "change")], max_iterations=500), {"deals": [{"id": n} for n in range(60)]}, "steps_count_exceeded"),
    (workflow(edges=[]), THREE, "loop_has_no_steps"),
    (workflow(SAME, edges=[("each", "same")]), THREE, "loop_step_ignores_item"),
    (workflow(CHANGE, node("ok", "approval"), edges=[("each", "ok"), ("ok", "change")]), THREE, "loop_step_not_repeatable"),
    (workflow(CHANGE, node("who", "agent"), edges=[("each", "change"), ("change", "who")]), THREE, "loop_step_not_repeatable"),
    (workflow(CHANGE, SAME, edges=[("each", "change"), ("start", "same"), ("same", "change")]), THREE, "loop_entered_from_outside"),
    (workflow(CHANGE, node("join", "merge"), node("after", sources={"deal_id": {"from_step": "change", "path": ["id"]}}), edges=[("each", "change"), ("change", "join"), ("join", "after")]), THREE, "loop_result_ambiguous"),
    (workflow(node("change", sources={"deal_id": {"from_item": [""]}}), edges=[("each", "change")]), THREE, "loop_item_value_invalid"),
    (workflow(node("change", sources={"deal_id": {"from_item": ["id"]}, "connector_id": {"from_item": ["id"]}}), edges=[("each", "change")]), THREE, "loop_item_value_invalid"),
    (workflow(node("change", sources={"deal_id": {"from_item": ["id"]}, "connectorId": {"from_item": ["id"]}}), edges=[("each", "change")]), THREE, "loop_item_value_invalid"),
    (workflow(node("change", sources={"deal_id": {"from_item": ["id"]}}, params={"amount": {"from_item": ["id"]}}), edges=[("each", "change")]), THREE, "loop_item_value_invalid"),
    (workflow(CHANGE, node("join", "merge"), node("after", sources={"deal_id": {"from_item": ["id"]}}), edges=[("each", "change"), ("change", "join"), ("join", "after")]), THREE, "loop_item_without_loop"),
])
def test_what_cant_be_repeated_doesnt_start(flow, parameters, code):
    with pytest.raises(WorkflowValidationError) as refused:
        write_out_repeats(flow, parameters)
    assert refused.value.errors == [code]


def test_an_item_value_is_saved_only_after_a_loop_and_never_chooses_the_connection():
    def saved(definition):
        return [e.code for e in validate_bindings(definition).errors if e.code.startswith("binding.event")]

    assert saved(SIMPLE) == []
    assert saved(workflow(node("change", sources={"connector_id": {"from_item": ["id"]}}), edges=[("each", "change")])) == ["binding.event_value_refused"]
    assert saved({**graph_to_definition([CHANGE], []), "graph": {"nodes": [CHANGE], "edges": []}}) == ["binding.event_value_refused"] * 2


@pytest.mark.parametrize("conversation", [None, "c-9"])
def test_two_equal_items_are_two_writes_even_when_the_event_names_a_conversation(conversation):
    from app.services.write_invoke_idempotency import build_write_idempotency_key

    def key(step):
        where = SimpleNamespace(org_id="o", conversation_id=conversation, run_id="r", step_id=step, turn_id=None, connector_id="c")
        return build_write_idempotency_key(where, ACTION, {"deal_id": "1"})[0]

    first, second, *_ = [s["id"] for s in write_out_repeats(SIMPLE, {"deals": [{"id": "1", "tier": "a"}] * 2})["steps"] if s["name"].startswith("Change")]
    assert key(first) != key(second) and key(first) == key(first)


def test_the_loop_step_of_a_run_says_how_many_items_it_went_through():
    from app.workflows.builder_sync import _node_to_step

    def said(definition):
        loop = next(n for n in definition["graph"]["nodes"] if n["id"] == "each")
        return NoopHandler().execute(SimpleNamespace(config=_node_to_step(loop, {}, [])["config"]))["message"]

    assert said(write_out_repeats(SIMPLE, THREE)) == "Goes through 3 items." and "doesn't repeat" in said(SIMPLE)


def test_a_dry_run_shows_a_step_for_each_item(monkeypatch):
    from app.workflows import dry_run

    made: list[str] = []
    monkeypatch.setattr(dry_run, "get_supabase_client", lambda _s: None)
    monkeypatch.setattr(dry_run, "create_run", lambda **k: {"id": "r"})
    monkeypatch.setattr(dry_run, "create_step", lambda **k: made.append(k["step_name"]) or {"id": "s"})
    monkeypatch.setattr(dry_run, "get_handler", lambda _t: SimpleNamespace(simulate=lambda _c: {}))
    monkeypatch.setattr(dry_run, "get_run_with_steps", lambda *_a, **_k: {"steps": []})
    for name in ("emit_dry_run_started", "emit_dry_run_completed", "emit_dry_run_step_completed", "emit_dry_run_step_failed", "set_step_running",
                 "update_run", "update_step"):
        monkeypatch.setattr(dry_run, name, lambda *_a, **_k: None)
    dry_run.execute_dry_run(SimpleNamespace(), "o", "u", SIMPLE, THREE)
    assert [name for name in made if name.startswith("Change")] == ["Change (1 of 3)", "Change (2 of 3)", "Change (3 of 3)"]
    with pytest.raises(WorkflowValidationError):
        dry_run.execute_dry_run(SimpleNamespace(), "o", "u", SIMPLE, {})
