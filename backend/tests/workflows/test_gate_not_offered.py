"""Nexus review of the empty-gate fix: what counts as "unresolved", the stop's node output, a single
hand-back per run, no receiver after a failed source agent, and the typed provider-failure code."""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.services import gate_write_seal
from app.workflows import execution_engine_runtime as rt
from app.workflows import graph_model
from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes

_READ = {"id": "read", "name": "Read", "type": "invoke_tool",
         "config": {"action": "capability.crm.pipeline.read", "capability_id": "crm.pipeline.read"}}
_ANALYZE = {"id": "analyze", "name": "Analyze", "type": "agent", "metadata": {"task": "pick"}}
_GATE = {"id": "gate", "name": "Approve", "type": "approval", "config": {"required_approvals": 1}}


def _write(step_id: str, param_sources: dict) -> dict:
    return {"id": step_id, "name": step_id, "type": "invoke_tool",
            "config": {"action": "capability.crm.deal.update", "capability_id": "crm.deal.update",
                       "param_sources": param_sources}}


def _gate_writes(steps: list[dict], node_outputs: dict):
    definition = definition_with_sequential_graph(steps)
    nodes = _overlay_step_bindings_onto_graph_nodes(definition["graph"]["nodes"], definition["steps"])
    graph = graph_model.build_execution_graph(nodes, definition["graph"]["edges"])
    return gate_write_seal._gate_writes(graph, definition["graph"]["edges"], "gate", node_outputs, {})


_SEL = {"from_step": "analyze", "path": ["selection", "deal_id"]}


def test_an_empty_produced_input_is_unresolved():
    proposed, unresolved = _gate_writes([_READ, _ANALYZE, _GATE, _write("w", {"deal_id": _SEL})],
                                        {"read": {"records": [{"id": "D-7"}]}, "analyze": {"selection": {}}})
    assert proposed == [] and unresolved == ["w"]


def test_k11_a_write_fed_by_a_step_after_the_gate_is_not_unresolved():
    late = {"from_step": "later", "path": ["selection", "deal_id"]}
    later = {**_ANALYZE, "id": "later"}
    proposed, unresolved = _gate_writes([_READ, _ANALYZE, _GATE, later, _write("w", {"deal_id": late})],
                                        {"read": {"records": [{"id": "D-7"}]}, "analyze": {"selection": {}}})
    assert proposed == [] and unresolved == []


@pytest.mark.parametrize("static", ["", [], {}])
def test_an_empty_static_parameter_is_not_unresolved_so_its_gate_is_still_offered(static):
    """Definition-reviewed writes with an empty optional static parameter keep their gate (F1b scope)."""
    proposed, unresolved = _gate_writes(
        [_READ, _ANALYZE, _GATE, _write("w", {"deal_id": _SEL, "note": static})],
        {"read": {"records": [{"id": "D-7"}]}, "analyze": {"selection": {"deal_id": "D-7"}}})
    assert proposed == [] and unresolved == []


def test_a_write_with_no_bound_parameters_is_not_unresolved():
    proposed, unresolved = _gate_writes([_READ, _ANALYZE, _GATE, _write("w", {})], {"analyze": {}})
    assert proposed == [] and unresolved == []


# --- runtime --------------------------------------------------------------------------------------

def _ctx(**over):
    return SimpleNamespace(lock=threading.Lock(), node_outputs={}, run_id="run-1", org_id="org-1", client=None,
                           parameters={"play": {"objective_id": "obj-1"}}, handed_back=False, **over)


def test_k6_the_stop_records_why_the_gate_was_not_requested(monkeypatch):
    handed: list = []
    monkeypatch.setattr("app.services.objective_continuation.return_objective_to_member",
                        lambda *a, **k: handed.append(k))
    ctx = _ctx()
    result = rt._gate_not_offered(ctx, "gate", 3, ["fix-deal"])
    assert ctx.node_outputs["gate"] == {"approval_not_requested": True, "reason": rt.GATE_NOT_OFFERED,
                                        "unresolved_writes": ["fix-deal"]}
    assert (result.halt, result.step_index) == ("failed", 3)
    assert result.error.endswith("(fix-deal); nothing was written")
    assert handed == []  # an analysis that selected nothing keeps continuation consent


def test_the_objective_is_handed_back_once_per_run(monkeypatch):
    handed: list = []
    monkeypatch.setattr("app.services.objective_continuation.return_objective_to_member",
                        lambda *a, **k: handed.append(k["reason"]))
    ctx = _ctx()
    rt._hand_objective_back(ctx, "providers_unavailable")
    rt._hand_objective_back(ctx, "providers_unavailable")  # e.g. a resource retry of the same node
    assert handed == ["providers_unavailable"]


# --- agent ----------------------------------------------------------------------------------------

def test_a_failed_source_agent_runs_no_receiver_and_creates_no_handoff(monkeypatch):
    from app.services import handoff_service as hs

    ran: list = []

    async def agent_task(_s, *, agent, **_k):
        ran.append(agent["id"])
        return {"status": "error", "error": "boom", "error_code": "providers_unavailable"}

    monkeypatch.setattr(hs, "run_agent_task", agent_task)
    monkeypatch.setattr(hs, "settings_at_start", lambda *_: None)
    monkeypatch.setattr(hs, "get_agent", lambda _c, _o, aid: {"id": aid, "status": "active"})
    monkeypatch.setattr(hs, "create_handoff", lambda *a, **k: pytest.fail("no handoff after a failed source"))
    out = asyncio.run(hs.execute_agent_step_with_handoff(
        None, org_id="org-1", user_id="u", run_id="r", step_id="s",
        step_def={"metadata": {"agent_id": "a1", "next_agent_id": "a2", "task": "t"}},
        parameters={}, step_outputs={}, client=object()))
    assert ran == ["a1"] and out["receiver_output"] is None
    assert out["source_output"]["error_code"] == "providers_unavailable"


def test_the_provider_failure_code_comes_from_the_exception_type():
    from app.operators.react_engine import react_error_code
    from app.services.providers.base import AllProvidersFailedError

    assert react_error_code(AllProvidersFailedError([("openai", "not-configured")])) == "providers_unavailable"
    assert react_error_code(RuntimeError("All AI providers failed (spoofed)")) is None
