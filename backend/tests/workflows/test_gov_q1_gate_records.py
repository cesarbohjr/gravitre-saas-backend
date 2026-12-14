"""GOV-Q1 round 2 HOLD (Nexus 7669240377).

A: a checkpoint may carry an earlier gate's decision only with the step row its resume
   wrote, and every node of an earlier batch must be carried.
B: an approval halt that loses the running -> awaiting_approval claim to an admin pause
   becomes the pause halt.
"""
from __future__ import annotations

import copy
from unittest.mock import MagicMock, patch

import pytest

import app.workflows.execution_engine_runtime as rt
from app.workflows import graph_model as gm
from app.workflows.graph_model import GraphValidationError

APPROVED = {"approved": True, "decision": "approved", "comment": None, "approval_context": {}}
REJECTED = {"approved": False, "decision": "rejected", "comment": None, "approval_context": {}}
READ = {"ok": True}


def _node(nid: str, kind: str = "connector", **extra) -> dict:
    node = {"id": nid, "node_type": kind, "name": nid}
    if kind == "connector":
        node["config"] = {"action": f"{nid}_action"}
    node.update(extra)
    return node


def _two_gates(g1_skip: bool = False) -> dict:
    g1 = _node("g1", "approval", config={"on_reject": "skip"} if g1_skip else {})
    nodes = [_node("read"), g1, _node("g2", "approval"), _node("write")]
    edges = [("read", "g1"), ("g1", "g2"), ("g2", "write")]
    return {"graph": {"nodes": nodes, "edges": [{"from_node_id": a, "to_node_id": b} for a, b in edges]}}


def _checkpoint(definition: dict, paused_at: str, outputs: dict, *, skipped=(), pause_reason=None) -> dict:
    graph, batches = rt._graph_from_run({"definition_snapshot": definition})
    checkpoint = {
        "paused_at_node": paused_at, "batch_index": rt._batch_index_for_node(batches, paused_at), "step_index": 0,
        "node_outputs": copy.deepcopy(outputs), "skipped_nodes": list(skipped), "approval_context": {},
        "nodes": copy.deepcopy(list(graph.nodes_by_id.values())), "edges": gm.graph_edge_dicts(graph),
    }
    if pause_reason:
        checkpoint["pause_reason"] = pause_reason
    return checkpoint


def _step(nid: str, output: dict, status: str = "completed", index: int = 0) -> dict:
    return {"step_id": nid, "step_index": index, "status": status, "output_snapshot": output}


def _bind(definition: dict, checkpoint: dict, steps: list[dict], *, operator_pause: bool = False):
    run = {"id": "run-1", "definition_snapshot": definition, "steps": steps,
           "parameters": {"_graph_execution": checkpoint, "paused_at_node": checkpoint["paused_at_node"]}}
    return rt._bind_checkpoint_to_definition(run, checkpoint, paused_at=checkpoint["paused_at_node"],
                                             operator_pause=operator_pause)


WAITING = {"awaiting_approval": True}


# ---------------------------------------------------------------- A: the reviewer's probe


def test_finance_approval_cannot_carry_an_unrecorded_manager_approval():
    definition = _two_gates()
    checkpoint = _checkpoint(definition, "g2", {"read": READ, "g1": APPROVED, "g2": WAITING})
    with pytest.raises(GraphValidationError):
        _bind(definition, checkpoint, [_step("read", READ)])
    _bind(definition, checkpoint, [_step("read", READ), _step("g1", APPROVED, index=1)])


def test_unrecorded_skip_rejection_of_the_first_gate_is_refused():
    definition = _two_gates(g1_skip=True)
    checkpoint = _checkpoint(definition, "g2", {"read": READ, "g1": REJECTED, "g2": WAITING}, skipped=["g1"])
    with pytest.raises(GraphValidationError):
        _bind(definition, checkpoint, [_step("read", READ)])
    _bind(definition, checkpoint, [_step("read", READ), _step("g1", REJECTED, "skipped", 1)])


def test_a_checkpoint_that_leaves_out_an_earlier_gate_is_refused():
    definition = _two_gates()
    checkpoint = _checkpoint(definition, "g2", {"read": READ, "g2": WAITING})
    with pytest.raises(GraphValidationError):
        _bind(definition, checkpoint, [_step("read", READ)])


@pytest.mark.parametrize(("row", "skipped"), [
    (_step("g1", {**APPROVED, "comment": "forged"}), ()),  # row differs from the carried decision
    (_step("g1", APPROVED, "skipped"), ()),  # an approval recorded as a skip
    (_step("g1", REJECTED, "completed"), ("g1",)),  # a skip rejection recorded as completed
])
def test_the_gate_row_must_match_the_carried_decision(row, skipped):
    definition = _two_gates(g1_skip=True)
    carried = REJECTED if skipped else APPROVED
    checkpoint = _checkpoint(definition, "g2", {"read": READ, "g1": carried, "g2": WAITING}, skipped=skipped)
    with pytest.raises(GraphValidationError):
        _bind(definition, checkpoint, [_step("read", READ), row])


# ---------------------------------------------------------------- A: the resume writes the row


def _paused_at_g1(definition: dict) -> dict:
    checkpoint = _checkpoint(definition, "g1", {"read": READ, "g1": WAITING})
    return {"id": "run-1", "status": "awaiting_approval", "definition_snapshot": definition,
            "steps": [_step("read", READ)],
            "parameters": {"_graph_execution": checkpoint, "paused_at_node": "g1"}}


def _resume(run: dict, decision: str, *, record_error: Exception | None = None):
    seen: dict = {"order": []}

    def start_row(ctx, **kw):
        seen["order"].append("record")
        seen["row"] = kw
        if record_error:
            raise record_error
        return "step-uuid"

    def batches(ctx, *_a, **_k):
        seen["order"].append("batches")
        return "completed", [], False

    def finalize(ctx, **kw):
        seen["final"] = kw
        return kw["final_status"], [], kw["errors"], False

    with patch.object(rt, "get_run_with_steps", return_value=run), patch.object(rt, "merge_run_parameters"), \
         patch.object(rt, "try_resume_run", return_value=True), \
         patch.object(rt, "_start_step_row", side_effect=start_row), \
         patch.object(rt, "update_step") as update, \
         patch.object(rt, "_run_graph_batches", side_effect=batches), \
         patch.object(rt, "_finalize_run", side_effect=finalize):
        rt.resume_workflow_graph(MagicMock(), "org-1", "user-1", "run-1", decision=decision, client=MagicMock())
    seen["update"] = update
    return seen


def test_an_approval_resume_records_the_decision_before_running_on():
    seen = _resume(_paused_at_g1(_two_gates()), "approved")
    assert seen["order"] == ["record", "batches"]
    assert seen["row"]["step_id"] == "g1"
    kwargs = seen["update"].call_args.kwargs
    assert kwargs["status"] == rt.STEP_STATUS_COMPLETED
    assert kwargs["output_snapshot"]["decision"] == "approved"


def test_a_skip_rejection_records_a_skipped_row():
    seen = _resume(_paused_at_g1(_two_gates(g1_skip=True)), "rejected")
    assert seen["order"] == ["record", "batches"]
    kwargs = seen["update"].call_args.kwargs
    assert kwargs["status"] == rt.STEP_STATUS_SKIPPED
    assert kwargs["output_snapshot"]["decision"] == "rejected"


def test_an_unrecordable_decision_fails_the_run_and_runs_nothing():
    seen = _resume(_paused_at_g1(_two_gates()), "approved", record_error=RuntimeError("insert failed"))
    assert seen["order"] == ["record"]
    assert seen["final"]["final_status"] == rt.RUN_STATUS_FAILED


def test_the_recorded_decision_lets_the_next_checkpoint_bind():
    # What the runtime writes at g2 after recording g1 binds; nothing else is needed.
    definition = _two_gates()
    seen = _resume(_paused_at_g1(definition), "approved")
    decision = seen["update"].call_args.kwargs["output_snapshot"]
    checkpoint = _checkpoint(definition, "g2", {"read": READ, "g1": decision, "g2": WAITING})
    _bind(definition, checkpoint, [_step("read", READ), _step("g1", decision, index=1)])


# ---------------------------------------------------------------- B: lost approval claim


def _ctx():
    graph, _ = rt._graph_from_run({"definition_snapshot": _two_gates()})
    return rt._GraphRunContext(settings=MagicMock(), org_id="org-1", user_id="user-1", run_id="run-1", graph=graph,
                               edge_dicts=gm.graph_edge_dicts(graph), parameters={}, client=MagicMock(),
                               environment_name="default", node_outputs={"read": READ}, skipped_nodes=[])


def _halt_at_g1(current_status: str):
    ctx = _ctx()
    saved: list[dict] = []

    def node(fn, c, nid, i):
        c.node_outputs[nid] = WAITING
        return rt._NodeRunResult(nid, i, halt="awaiting_approval", error="{}")

    def merge(_client, _run_id, params):
        saved.append(copy.deepcopy(params))

    with patch.object(rt, "call_with_resource_retry", side_effect=node), \
         patch.object(rt, "merge_run_parameters", side_effect=merge), \
         patch.object(rt, "try_transition_run", return_value=False), \
         patch.object(rt, "_run_status", return_value=current_status):
        status, _, _ = rt._run_graph_batches(ctx, [["read"], ["g1"]], start_batch=1)
    return status, saved[-1][rt._CHECKPOINT_KEY]


def test_an_admin_pause_before_the_approval_claim_becomes_the_pause_halt():
    status, checkpoint = _halt_at_g1(rt.RUN_STATUS_PAUSED)
    assert status == rt.RUN_STATUS_PAUSED
    assert checkpoint["pause_reason"] == "operator_interrupt"
    assert "g1" not in checkpoint["node_outputs"]
    # The pause resume accepts it and reaches g1 again.
    _bind(_two_gates(), checkpoint, [_step("read", READ)], operator_pause=True)


@pytest.mark.parametrize(("current", "expected"), [
    (rt.RUN_STATUS_CANCELLED, rt.RUN_STATUS_CANCELLED),
    ("completed", rt.RUN_STATUS_FAILED),
])
def test_any_other_lost_claim_is_not_reported_as_awaiting_approval(current, expected):
    status, _ = _halt_at_g1(current)
    assert status == expected


def test_a_won_claim_still_waits_for_approval():
    ctx = _ctx()
    with patch.object(rt, "call_with_resource_retry",
                      side_effect=lambda fn, c, nid, i: rt._NodeRunResult(nid, i, halt="awaiting_approval", error="{}")), \
         patch.object(rt, "merge_run_parameters"), patch.object(rt, "try_transition_run", return_value=True):
        status, _, _ = rt._run_graph_batches(ctx, [["read"], ["g1"]], start_batch=1)
    assert status == rt.RUN_STATUS_AWAITING_APPROVAL


# ---------------------------------------------------------------- A2: stale gate row after a reroute


def test_an_old_gate_approval_does_not_cover_upstream_work_that_ran_again():
    # Nexus 0e5fef24b A: g1 approved; g2 rejected with route_upstream; read ran again and g1
    # halted again without a new decision. The old g1 row must not carry over.
    definition = _two_gates()
    new_read = {"ok": True, "rerun": 2}
    steps = [_step("read", READ, index=0), _step("g1", APPROVED, index=1), _step("read", new_read, index=2)]
    checkpoint = _checkpoint(definition, "g2", {"read": new_read, "g1": APPROVED, "g2": WAITING})
    with pytest.raises(GraphValidationError):
        _bind(definition, checkpoint, steps)
    # g1 decided again after the re-run: that newer row carries.
    _bind(definition, checkpoint, [*steps, _step("g1", APPROVED, index=3)])


def test_a_stale_skip_rejection_does_not_cover_upstream_work_that_ran_again():
    definition = _two_gates(g1_skip=True)
    new_read = {"ok": True, "rerun": 2}
    steps = [_step("read", READ, index=0), _step("g1", REJECTED, "skipped", 1), _step("read", new_read, index=2)]
    checkpoint = _checkpoint(definition, "g2", {"read": new_read, "g1": REJECTED, "g2": WAITING}, skipped=["g1"])
    with pytest.raises(GraphValidationError):
        _bind(definition, checkpoint, steps)


def test_terminal_rejection_is_durably_recorded_and_no_steps_resume():
    seen = _resume(_paused_at_g1(_two_gates()), "rejected")
    assert seen["order"] == ["record"]
    assert seen["row"]["step_id"] == "g1"
    output = seen["update"].call_args.kwargs["output_snapshot"]
    assert output["approved"] is False and output["decision"] == "rejected"
    assert seen["final"]["final_status"] == rt.RUN_STATUS_FAILED
    assert seen["final"]["run_error_message"] == "Approval rejected"
