"""GOV-Q1 round 2 (Nexus HOLD on 3ec6542b1): the remaining resume bypasses, each refused.

#1 approval policy (on_reject, reject route, batch) comes from the approved node and the
   database, never the checkpoint; batch updates are filtered by org and run.
#2/#3 carried outputs must equal the runtime's durable record of work that ran.
#4 a partial-batch reject route must be upstream of the gate.
#5 a pending pause row that did not come through request_interrupt pauses nothing.
#6 retry does not accept a paused run and claims before deleting steps.
#7 no runtime status write can undo a resume claim.
"""
from __future__ import annotations

import copy
from unittest.mock import MagicMock, patch

import pytest

import app.workflows.execution_engine_runtime as rt
from app.services import agent_interrupt_service as ais
from app.workflows import approval_batch_service as abs_mod
from app.workflows import graph_model as gm
from app.workflows.graph_model import GraphValidationError

APPROVED_GATE = {"approved": True, "decision": "approved", "comment": None, "approval_context": {}}


@pytest.fixture(autouse=True)
def _gate_records(monkeypatch):
    """The resume's gate step-row write; tested on its own in test_gov_q1_gate_records."""
    recorder = MagicMock()
    monkeypatch.setattr(rt, "_record_gate_decision", recorder)
    return recorder


@pytest.fixture(autouse=True)
def _notices(monkeypatch):
    """A resume also settles the approvers' notices; tested in test_approval_notices. These tests count the batch's own writes."""
    settled = MagicMock(return_value=0)
    monkeypatch.setattr("app.services.approval_notices.no_longer_waiting", settled)
    return settled


def _node(nid: str, kind: str = "connector", **extra) -> dict:
    node = {"id": nid, "node_type": kind, "name": nid}
    if kind == "connector":
        node["config"] = {"action": f"{nid}_action"}
    node.update(extra)
    return node


def _definition(nodes: list[dict], edges: list[tuple[str, str]]) -> dict:
    return {"graph": {"nodes": nodes, "edges": [{"from_node_id": a, "to_node_id": b} for a, b in edges]}}


# read -> gate -> write, gate rejects by failing the workflow
CHAIN = _definition([_node("read"), _node("gate", "approval"), _node("write")],
                    [("read", "gate"), ("gate", "write")])


def _checkpoint(definition: dict, paused_at: str, outputs: dict, *, skipped=(), pause_reason=None,
                approval_context=None) -> dict:
    graph, batches = rt._graph_from_run({"definition_snapshot": definition})
    checkpoint = {
        "paused_at_node": paused_at,
        "batch_index": rt._batch_index_for_node(batches, paused_at),
        "step_index": 0,
        "node_outputs": copy.deepcopy(outputs),
        "skipped_nodes": list(skipped),
        "approval_context": approval_context or {},
        "nodes": copy.deepcopy(list(graph.nodes_by_id.values())),
        "edges": gm.graph_edge_dicts(graph),
    }
    if pause_reason:
        checkpoint["pause_reason"] = pause_reason
    return checkpoint


def _step(nid: str, output: dict, status: str = "completed", index: int = 0) -> dict:
    return {"step_id": nid, "step_index": index, "status": status, "output_snapshot": output}


def _run(status: str, definition: dict, checkpoint: dict, steps: list[dict]) -> dict:
    return {
        "id": "run-1", "status": status, "definition_snapshot": definition, "steps": steps,
        "parameters": {"_graph_execution": checkpoint, "paused_at_node": checkpoint["paused_at_node"]},
    }


def _bind(run: dict, *, operator_pause: bool = False):
    checkpoint = run["parameters"]["_graph_execution"]
    return rt._bind_checkpoint_to_definition(run, checkpoint, paused_at=checkpoint["paused_at_node"],
                                             operator_pause=operator_pause)


def _approval_resume(run: dict, decision: str, client=None):
    seen: dict = {}

    def fake_batches(ctx, batches, **kw):
        seen["kw"], seen["outputs"], seen["skipped"] = kw, dict(ctx.node_outputs), list(ctx.skipped_nodes)
        return "completed", [], False

    def fake_finalize(ctx, **kw):
        seen["final"] = kw
        return kw["final_status"], [], kw["errors"], False

    client = client or MagicMock()
    with patch.object(rt, "get_run_with_steps", return_value=run), \
         patch.object(rt, "merge_run_parameters"), patch.object(rt, "update_run"), \
         patch.object(rt, "try_resume_run", return_value=True), \
         patch.object(rt, "_run_graph_batches", side_effect=fake_batches) as batches, \
         patch.object(rt, "_finalize_run", side_effect=fake_finalize):
        rt.resume_workflow_graph(MagicMock(), "org-1", "user-1", "run-1", decision=decision, client=client)
    seen["batches"] = batches
    return seen


def _gate_run(definition=CHAIN, approval_context=None):
    checkpoint = _checkpoint(definition, "gate", {"read": {"ok": True}, "gate": {"awaiting_approval": True}},
                             approval_context=approval_context)
    return _run("awaiting_approval", definition, checkpoint, [_step("read", {"ok": True})])


# ---------------------------------------------------------------- #1 approval policy


def test_forged_skip_policy_in_the_checkpoint_does_not_continue_a_rejection():
    seen = _approval_resume(_gate_run(approval_context={"on_reject": "skip"}), "rejected")
    seen["batches"].assert_not_called()
    assert seen["final"]["final_status"] == rt.RUN_STATUS_FAILED


def test_forged_reject_route_in_the_checkpoint_is_ignored():
    definition = _definition(
        [_node("read"), _node("gate", "approval", metadata={"onReject": "route_upstream", "rejectRouteNodeId": "read"}),
         _node("write")],
        [("read", "gate"), ("gate", "write")],
    )
    run = _gate_run(definition, approval_context={"on_reject": "route_upstream", "reject_route_node_id": "write"})
    with patch.object(rt, "_resume_graph_from_node", return_value=("completed", [], [], False)) as resume:
        _approval_resume(run, "rejected")
    assert resume.call_args.kwargs["start_node_id"] == "read"


def test_reject_route_past_the_gate_in_the_approved_node_is_refused():
    definition = _definition(
        [_node("read"), _node("gate", "approval", metadata={"onReject": "route_upstream", "rejectRouteNodeId": "write"}),
         _node("write")],
        [("read", "gate"), ("gate", "write")],
    )
    with patch.object(rt, "_resume_graph_from_node") as resume:
        seen = _approval_resume(_gate_run(definition), "rejected")
    resume.assert_not_called()
    assert seen["final"]["final_status"] == rt.RUN_STATUS_FAILED


def test_approval_resolves_only_this_gates_batch_scoped_by_org_and_run():
    client = MagicMock()
    run = _gate_run(approval_context={"batch_id": "forged-batch"})
    with patch.object(abs_mod, "get_batch_for_gate", return_value={"id": "b-db", "node_id": "gate"}) as get:
        _approval_resume(run, "approved", client)
    get.assert_called_once_with(client, "org-1", "run-1", "gate")  # by gate, whatever its status
    update = client.table.return_value.update.return_value
    update.eq.assert_called_once_with("id", "b-db")
    update.eq.return_value.eq.assert_called_once_with("org_id", "org-1")
    update.eq.return_value.eq.return_value.eq.assert_called_once_with("run_id", "run-1")


def test_approval_does_not_resolve_another_gates_batch():
    client = MagicMock()
    with patch.object(abs_mod, "get_batch_for_gate", return_value={"id": "b-db", "node_id": "other"}):
        _approval_resume(_gate_run(approval_context={"batch_id": "x"}), "approved", client)
    client.table.return_value.update.assert_not_called()


# ---------------------------------------------------------------- #2 / #3 carried outputs


def test_carried_step_output_must_equal_its_step_row():
    run = _gate_run()
    _bind(run)  # the honest record binds
    run["parameters"]["_graph_execution"]["node_outputs"]["read"] = {"ok": True, "forged": 1}
    with pytest.raises(GraphValidationError):
        _bind(run)


def test_forged_branch_not_taken_on_an_earlier_node_cannot_skip_a_later_gate():
    # s1 (source) -> gate -> write: paused by an operator at write, s1 forged as an untaken
    # branch so that gate would read as untaken instead of decided.
    definition = _definition([_node("s1", "source"), _node("gate", "approval"), _node("write")],
                             [("s1", "gate"), ("gate", "write")])
    forged = {"skipped": True, "reason": "branch_not_taken"}
    untaken_gate = gm.untaken_branch_reason(rt._graph_from_run({"definition_snapshot": definition})[0], "gate",
                                            {"s1": forged}, ())
    checkpoint = _checkpoint(definition, "write", {"s1": forged, "gate": untaken_gate},
                             skipped=["s1", "gate"], pause_reason="operator_interrupt")
    with pytest.raises(GraphValidationError):
        _bind(_run("paused", definition, checkpoint, []), operator_pause=True)
    honest = _checkpoint(definition, "write", {"s1": {"passthrough": True, "node_type": "source"},
                                               "gate": APPROVED_GATE}, pause_reason="operator_interrupt")
    _bind(_run("paused", definition, honest, [_step("gate", APPROVED_GATE)]), operator_pause=True)


def test_gate_on_an_untaken_branch_cannot_carry_an_approval():
    # c chose "no"; gate sits on the "yes" branch, so the runtime recorded it as untaken.
    # A forged approval would make write live.
    definition = {"graph": {
        "nodes": [_node("c"), _node("gate", "approval"), _node("write")],
        "edges": [
            {"from_node_id": "c", "to_node_id": "gate", "edge_type": "branch", "condition": {"branch": "yes"}},
            {"from_node_id": "gate", "to_node_id": "write"},
        ],
    }}
    graph, _ = rt._graph_from_run({"definition_snapshot": definition})
    chose = {"branch": "no"}
    untaken = gm.untaken_branch_reason(graph, "gate", {"c": chose}, ())
    assert untaken is not None
    steps = [_step("c", chose)]
    honest = _checkpoint(definition, "write", {"c": chose, "gate": untaken}, skipped=["gate"],
                         pause_reason="operator_interrupt")
    _bind(_run("paused", definition, honest, steps), operator_pause=True)
    forged = _checkpoint(definition, "write", {"c": chose, "gate": APPROVED_GATE},
                         pause_reason="operator_interrupt")
    with pytest.raises(GraphValidationError):
        _bind(_run("paused", definition, forged, steps), operator_pause=True)


def test_forged_skip_record_on_a_step_backed_node_needs_its_skipped_row():
    forged = {"skipped": True, "reason": "branch_not_taken"}
    checkpoint = _checkpoint(CHAIN, "gate", {"read": forged, "gate": {"awaiting_approval": True}}, skipped=["read"])
    with pytest.raises(GraphValidationError):
        _bind(_run("awaiting_approval", CHAIN, checkpoint, [_step("read", {"ok": True})]))


# s1 -> {x, gate} -> w : x and gate share a batch
PARALLEL = _definition([_node("s1", "source"), _node("x"), _node("gate", "approval"), _node("w")],
                       [("s1", "x"), ("s1", "gate"), ("x", "w"), ("gate", "w")])
S1 = {"passthrough": True, "node_type": "source"}


def test_operator_pause_cannot_carry_a_decision_for_a_gate_in_the_pause_batch():
    checkpoint = _checkpoint(PARALLEL, "x", {"s1": S1, "gate": APPROVED_GATE}, pause_reason="operator_interrupt")
    with pytest.raises(GraphValidationError):
        _bind(_run("paused", PARALLEL, checkpoint, []), operator_pause=True)


def test_operator_pause_carries_pause_batch_work_only_with_its_step_row():
    definition = _definition([_node("s1", "source"), _node("x"), _node("y"), _node("w")],
                             [("s1", "x"), ("s1", "y"), ("x", "w"), ("y", "w")])
    checkpoint = _checkpoint(definition, "x", {"s1": S1, "y": {"ok": True}}, pause_reason="operator_interrupt")
    with pytest.raises(GraphValidationError):
        _bind(_run("paused", definition, checkpoint, []), operator_pause=True)
    _bind(_run("paused", definition, checkpoint, [_step("y", {"ok": True})]), operator_pause=True)


def test_earlier_gate_rejection_is_carried_only_under_the_approved_skip_policy():
    definition = _definition([_node("gate", "approval"), _node("write")], [("gate", "write")])
    rejected = {"approved": False, "decision": "rejected", "comment": None, "approval_context": {}}
    checkpoint = _checkpoint(definition, "write", {"gate": rejected}, skipped=["gate"],
                             pause_reason="operator_interrupt")
    row = [_step("gate", rejected, "skipped")]
    with pytest.raises(GraphValidationError):
        _bind(_run("paused", definition, checkpoint, row), operator_pause=True)
    definition["graph"]["nodes"][0]["config"] = {"on_reject": "skip"}
    checkpoint = _checkpoint(definition, "write", {"gate": rejected}, skipped=["gate"],
                             pause_reason="operator_interrupt")
    _bind(_run("paused", definition, checkpoint, row), operator_pause=True)


def test_skipped_list_may_name_only_verified_skips():
    checkpoint = _checkpoint(CHAIN, "gate", {"read": {"ok": True}, "gate": {"awaiting_approval": True}},
                             skipped=["read"])
    with pytest.raises(GraphValidationError):
        _bind(_run("awaiting_approval", CHAIN, checkpoint, [_step("read", {"ok": True})]))


# ---------------------------------------------------------------- #4 partial-batch route


def _partial(route_to: str):
    checkpoint = _checkpoint(CHAIN, "gate", {"read": {"ok": True}, "gate": {"awaiting_approval": True}})
    run = _run("awaiting_approval", CHAIN, checkpoint, [_step("read", {"ok": True})])
    batch = {"id": "b-1", "node_id": "gate", "items": []}
    summary = {"pending": [], "all_approved": False, "all_rejected": False,
               "approved": [{"item_key": "a", "label": "A"}],
               "rejected": [{"item_key": "b", "label": "B", "route_to_node_id": route_to}]}
    client = MagicMock()
    with patch.object(abs_mod, "get_active_batch_for_run", return_value=batch), \
         patch.object(abs_mod, "summarize_batch_items", return_value=summary), \
         patch.object(rt, "get_run_with_steps", return_value=run), \
         patch.object(rt, "try_resume_run", return_value=True) as claim, \
         patch.object(rt, "_resume_graph_from_node", return_value=("completed", [], [], False)) as resume:
        rt.resolve_approval_batch_and_resume(MagicMock(), "org-1", "user-1", "run-1", batch_id="b-1", client=client)
    return claim, resume, client


def test_partial_batch_route_past_the_gate_is_refused():
    with pytest.raises(GraphValidationError):
        _partial("write")


def test_partial_batch_route_upstream_of_the_gate_resumes_and_resolves_scoped():
    claim, resume, client = _partial("read")
    claim.assert_called_once()
    assert resume.call_args.kwargs["start_node_id"] == "read"
    update = client.table.return_value.update.return_value
    update.eq.assert_called_once_with("id", "b-1")
    update.eq.return_value.eq.assert_called_once_with("org_id", "org-1")


def test_partial_batch_of_another_gate_is_refused():
    checkpoint = _checkpoint(CHAIN, "gate", {"read": {"ok": True}, "gate": {"awaiting_approval": True}})
    run = _run("awaiting_approval", CHAIN, checkpoint, [_step("read", {"ok": True})])
    summary = {"pending": [], "all_approved": False, "all_rejected": False, "approved": [],
               "rejected": [{"item_key": "b", "label": "B", "route_to_node_id": "read"}]}
    with patch.object(abs_mod, "get_active_batch_for_run", return_value={"id": "b-1", "node_id": "other", "items": []}), \
         patch.object(abs_mod, "summarize_batch_items", return_value=summary), \
         patch.object(rt, "get_run_with_steps", return_value=run), \
         patch.object(rt, "try_resume_run") as claim, pytest.raises(GraphValidationError):
        rt.resolve_approval_batch_and_resume(MagicMock(), "org-1", "user-1", "run-1", batch_id="b-1",
                                             client=MagicMock())
    claim.assert_not_called()


# ---------------------------------------------------------------- #5 pending pause rows


def _interrupt_client(run_status: str):
    client = MagicMock()
    tables: dict = {}

    def table(name):
        if name not in tables:
            m = MagicMock()
            for op in ("select", "eq", "in_", "order", "limit", "update", "insert"):
                getattr(m, op).return_value = m
            data = [{"status": run_status}] if name == "workflow_runs" else [
                {"id": "int-1", "signal": "pause", "status": "pending"}]
            m.execute.return_value = MagicMock(data=data)
            tables[name] = m
        return tables[name]

    client.table.side_effect = table
    return client, tables


def test_pause_row_for_a_running_run_pauses_nothing():
    client, tables = _interrupt_client("running")
    with patch.object(ais, "write_audit_event") as audit, \
         patch("app.workflows.repository.try_mark_run_paused") as mark:
        ais.enforce_interrupt(client, "org-1", "workflow_run", "run-1")
    mark.assert_not_called()
    audit.assert_not_called()
    tables["agent_execution_interrupts"].update.assert_called_once()
    assert tables["agent_execution_interrupts"].update.call_args.args[0]["status"] == "expired"
    tables["workflow_runs"].update.assert_not_called()


def test_pause_applied_by_request_interrupt_halts_without_a_status_write():
    client, tables = _interrupt_client("paused")
    with patch.object(ais, "write_audit_event"), \
         patch("app.workflows.repository.try_mark_run_paused") as mark, \
         pytest.raises(ais.AgentExecutionInterrupted):
        ais.enforce_interrupt(client, "org-1", "workflow_run", "run-1")
    mark.assert_not_called()
    tables["workflow_runs"].update.assert_not_called()


# ---------------------------------------------------------------- #6 retry


def _retry_run(status: str) -> dict:
    return {"id": "run-1", "status": status, "parameters": {}, "definition_snapshot": CHAIN,
            "steps": [_step("read", {"ok": True}), {**_step("write", {}, "failed", 2), "id": "s-w"}]}


def test_retry_refuses_a_paused_run_and_deletes_nothing():
    client = MagicMock()
    with patch.object(rt, "get_run_with_steps", return_value=_retry_run("paused")), \
         patch.object(rt, "try_transition_run") as transition, pytest.raises(GraphValidationError):
        rt.retry_workflow_step(MagicMock(), "org-1", "user-1", "run-1", "s-w", client=client)
    transition.assert_not_called()
    client.table.assert_not_called()


def test_retry_that_loses_the_claim_deletes_nothing():
    client = MagicMock()
    with patch.object(rt, "get_run_with_steps", return_value=_retry_run("failed")), \
         patch.object(rt, "try_transition_run", return_value=False) as transition, \
         patch("app.services.run_stop_reason.unsettled_writes", return_value=0), \
         patch.object(rt, "_run_graph_batches") as batches, pytest.raises(GraphValidationError):
        rt.retry_workflow_step(MagicMock(), "org-1", "user-1", "run-1", "s-w", client=client)
    transition.assert_called_once_with(client, "run-1", "org-1", "failed", rt.RUN_STATUS_RUNNING, error_message=None)
    client.table.assert_not_called()
    batches.assert_not_called()


def test_retry_claims_before_it_deletes():
    order: list[str] = []
    client = MagicMock()
    client.table.side_effect = lambda name: order.append(f"table:{name}") or MagicMock()
    with patch.object(rt, "get_run_with_steps", return_value=_retry_run("failed")), \
         patch.object(rt, "try_transition_run", side_effect=lambda *a, **k: order.append("claim") or True), \
         patch.object(rt, "merge_run_parameters"), patch.object(rt, "update_run") as upd, \
         patch("app.services.run_stop_reason.unsettled_writes", return_value=0), \
         patch.object(rt, "_run_graph_batches", return_value=("completed", [], False)), \
         patch.object(rt, "_finalize_run", return_value=("completed", [], [], False)):
        rt.retry_workflow_step(MagicMock(), "org-1", "user-1", "run-1", "s-w", client=client)
    assert order[:2] == ["claim", "table:workflow_steps"]
    upd.assert_not_called()  # no unconditional status write after the claim


def _retried_with(parameters: dict) -> dict:
    """The run parameters a retried step executes with."""
    seen: dict = {}
    run = {**_retry_run("partial_success"), "parameters": parameters}
    with patch.object(rt, "get_run_with_steps", return_value=run), \
         patch.object(rt, "try_transition_run", return_value=True), patch.object(rt, "merge_run_parameters"), \
         patch.object(rt, "_run_graph_batches",
                      side_effect=lambda ctx, *a, **k: seen.update(ctx.parameters) or ("completed", [], False)), \
         patch.object(rt, "_finalize_run", return_value=("completed", [], [], False)):
        rt.retry_workflow_step(MagicMock(), "org-1", "user-1", "run-1", "s-w", client=MagicMock())
    return seen


def test_a_retry_sends_what_was_approved_and_not_the_last_attempts_result():
    """The finished run keeps its result beside its inputs. Sent with the write, the result made
    every retried approved change differ from the one approved, so none was ever made."""
    from app.services.tool_service import params_for_step
    from app.services.workflow_approval_scope import block_invoke_by_approval_scope, seal_approval_scope

    action = "freshservice.tickets.update_status"
    config = {"action": action, "connector_id": "c-1", "params": {"ticket_id": 42, "status": 4}}
    definition = {"steps": [{"id": "write", "type": "invoke_tool", "config": config}]}
    scope = {"approval_scope": seal_approval_scope(definition)}
    recorded = {"summary": "1 of 2 changes confirmed", "step_results": [{}], "verification": {"verified": False},
                "outcome_rollup": {"failed": 1}, "verified_output": {}, "outcome_finalized": True,
                "work_object_id": "w-1", "paused_at_node": "write", "_graph_execution": {}, "approval_context": {}}

    def refusal(parameters: dict, step_config: dict = config) -> str | None:
        block = block_invoke_by_approval_scope(
            invoke_action=action, run_row={"required_approvals": 1}, run_parameters=scope, definition=definition,
            invoke_params=params_for_step("invoke_tool", step_config, parameters))
        return block and block["error_code"]

    retried = _retried_with({**scope, **recorded, "region": "EU"})
    assert retried == {**scope, "region": "EU"}  # the run's own inputs stay
    assert refusal({**scope, **recorded}) is None  # Nor would the result go along if it were still there.
    assert refusal(_retried_with({**scope, **recorded})) is None
    changed = {**config, "params": {"ticket_id": 42, "status": 5}}
    assert refusal(_retried_with({**scope, **recorded}), changed) == "approval_scope_args_mismatch"


def test_a_retry_is_refused_when_the_result_replaced_an_input_the_step_needs():
    """Sent on without it, the change would be missing something the customer gave."""
    from app.services.execution_outcome import overwritten_inputs

    bound = {"params": {"summary": "$summary", "ticket_id": "$ticket_id"}}
    assert overwritten_inputs(bound, {"summary": "1 of 2 done", "ticket_id": 4}, {}) == ["summary"]
    assert overwritten_inputs(bound, {"ticket_id": 4}, {}) == []  # it was never given
    assert overwritten_inputs({"body_input_key": "summary"}, {"summary": "1 of 2 done"}, {}) == ["summary"]
    assert overwritten_inputs({"params": {"summary": "Printer"}}, {"summary": "1 of 2 done"}, {}) == []

    definition = copy.deepcopy(CHAIN)
    next(n for n in definition["graph"]["nodes"] if n["id"] == "write")["config"] = {**bound, "action": "jira.issues.create"}
    run = {**_retry_run("partial_success"), "parameters": {"summary": "1 of 2 done"},
           "definition_snapshot": definition}
    client = MagicMock()
    with patch.object(rt, "get_run_with_steps", return_value=run), patch.object(rt, "try_transition_run") as claim, \
         pytest.raises(GraphValidationError, match="replaced the value it was given for summary"):
        rt.retry_workflow_step(MagicMock(), "org-1", "user-1", "run-1", "s-w", client=client)
    claim.assert_not_called()
    client.table.assert_not_called()


def _retry_beside(steps: list[dict], *, edges=(), parameters=None, configs=None, target="s-a", unsettled=0, branches=None):
    """Retry step a of a graph whose nodes are the given steps; returns what was run and deleted."""
    definition = _definition([_node(s["step_id"]) for s in steps], list(edges))
    for edge in definition["graph"]["edges"]:
        if label := (branches or {}).get((edge["from_node_id"], edge["to_node_id"])):
            edge["branch"] = label
    for node in definition["graph"]["nodes"]:
        node["config"].update((configs or {}).get(node["id"], {}))
    run = {"id": "run-1", "status": "partial_success", "parameters": parameters or {}, "definition_snapshot": definition,
           "steps": [{**s, "id": f"s-{s['step_id']}"} for s in steps]}
    client, seen = MagicMock(), {}
    with patch.object(rt, "get_run_with_steps", return_value=run), patch.object(rt, "merge_run_parameters"), \
         patch.object(rt, "try_transition_run", return_value=True) as claim, \
         patch("app.services.run_stop_reason.unsettled_writes", return_value=unsettled), \
         patch.object(rt, "_run_graph_batches", side_effect=lambda ctx, *a, **k: seen.update(
             kept=set(ctx.node_outputs), index=ctx.step_index) or ("completed", [], False)), \
         patch.object(rt, "_finalize_run", return_value=("completed", [], [], False)):
        try:
            rt.retry_workflow_step(MagicMock(), "org-1", "user-1", "run-1", target, client=client)
        except GraphValidationError as exc:
            claim.assert_not_called()
            client.table.assert_not_called()
            return str(exc)
    seen["deleted"] = client.table.return_value.delete.return_value.eq.return_value.in_.call_args.args
    return seen


def test_a_retry_keeps_a_finished_step_that_ran_beside_the_failed_one():
    steps = [_step("a", {}, "failed", 0), _step("b", {"ok": 1}, "completed", 1), _step("c", {}, "failed", 2)]
    assert _retry_beside(steps, edges=[("a", "c"), ("b", "c")]) == {"kept": {"b"}, "index": 2, "deleted": ("id", ["s-a", "s-c"])}


def test_a_retry_is_refused_when_a_later_step_already_made_its_change():
    steps = [_step("a", {}, "failed", 0), {**_step("b", {"ok": 1}, "completed", 1), "step_name": "Close the ticket"}]
    write, read = {"action": "freshservice.tickets.update_status"}, {"action": "freshservice.tickets.get"}
    said = _retry_beside(steps, edges=[("a", "b")], configs={"b": write})
    assert "“Close the ticket” comes after it and already ran" in said
    assert _retry_beside(steps, edges=[("a", "b")], configs={"b": read})["deleted"] == ("id", ["s-a", "s-b"])


@pytest.mark.parametrize("left", [{"error_code": "outcome_uncertain"}, {"status": "running"}, {"error_code": "interrupted"}])
@pytest.mark.parametrize("state,refused", [("unknown", True), ("applied", True), ("not_applied", False)])
def test_a_retry_checks_every_unconfirmed_change_it_would_send_again(left, state, refused):
    from types import SimpleNamespace

    steps = [_step("a", {}, "failed", 0), {**_step("b", {}, "failed", 1), **left}]
    found = SimpleNamespace(state=state, evidence={"authoritative_absence": True, "verified": True})
    with patch.object(rt, "_reconcile_step", return_value=found) as read:
        result = _retry_beside(steps)
    read.assert_called_once()
    assert isinstance(result, str) is refused


def test_a_retry_is_refused_while_a_sent_change_is_unsettled():
    write = {"a": {"action": "freshservice.tickets.update_status"}}
    assert "cannot yet confirm" in _retry_beside([_step("a", {}, "failed", 0)], configs=write, unsettled=1)
    assert _retry_beside([_step("a", {}, "failed", 0)], configs=write)["kept"] == set()


def test_a_step_on_a_branch_that_was_not_taken_does_not_stop_a_retry():
    steps = [_step("c", {"branch": "yes"}, "completed", 0), _step("a", {}, "failed", 1),
             _step("b", {"skipped": True, "reason": "branch_not_taken"}, "skipped", 2), _step("d", {}, "skipped", 3)]
    needs = {n: {"action": "jira.issues.create", "params": {"summary": "$summary"}} for n in "bd"}

    def retried(chosen: str):
        steps[0]["output_snapshot"] = {"branch": chosen}
        return _retry_beside(steps, edges=[("c", "a"), ("c", "b"), ("b", "d")], configs=needs,
                             parameters={"summary": "0 of 2 done"}, branches={("c", "a"): "yes", ("c", "b"): "no"})

    assert retried("yes")["kept"] == {"c"}
    assert "replaced the value" in retried("no")


def test_a_retry_stops_before_anything_when_sent_changes_cannot_be_read():
    client = MagicMock()
    with patch.object(rt, "get_run_with_steps", return_value=_retry_run("failed")), \
         patch("app.services.run_stop_reason.unsettled_writes", side_effect=RuntimeError("down")), \
         patch.object(rt, "try_transition_run") as claim, pytest.raises(RuntimeError):
        rt.retry_workflow_step(MagicMock(), "org-1", "user-1", "run-1", "s-w", client=client)
    claim.assert_not_called()
    client.table.assert_not_called()


def test_a_retry_is_refused_when_a_later_step_lost_its_input():
    steps = [_step("a", {}, "failed", 0), _step("b", {}, "failed", 1)]
    needs = {"b": {"action": "jira.issues.create", "params": {"summary": "$summary"}}}
    said = _retry_beside(steps, edges=[("a", "b")], configs=needs, parameters={"summary": "0 of 2 done"})
    assert "replaced the value it was given for summary" in said
    assert _retry_beside(steps, edges=[("a", "b")], configs=needs)["kept"] == set()  # it was never given


@pytest.mark.parametrize("said", ['{{summary}} == "urgent"', 'summary == "urgent"', "$summary contains urgent", "$Summary == urgent",
                                  "steps.b.ok and params.summary == urgent", "not (Parameters.Summary.first == urgent)"])
@pytest.mark.parametrize("where", ["expression", "condition", "paths", "named_paths"])
def test_a_retry_is_refused_when_the_result_replaced_a_value_a_later_condition_reads(said, where):
    """Without it the run would take the other branch, and make that branch's change."""
    steps = [_step("a", {}, "failed", 0), _step("c", {}, "pending", 1), _step("w", {}, "pending", 2)]
    config = {"paths": {"paths": [{"id": "yes", "condition": said}, {"id": "no", "is_default": True}]},
              "named_paths": {"paths": {"yes": said}}}.get(where, {where: said})
    edges = [("a", "c"), ("c", "w")]
    refused = _retry_beside(steps, edges=edges, configs={"c": config}, parameters={"summary": "0 of 1 done"})
    assert "replaced the value it was given for summary" in refused
    assert _retry_beside(steps, edges=edges, configs={"c": config})["kept"] == set()  # it was never given


@pytest.mark.parametrize("said", ['$status == "summary"', "steps.summary.ok", "input.summary == urgent", '$priority == "$summary"', "(("])
def test_a_retry_goes_ahead_when_a_condition_only_mentions_the_name(said):
    steps = [_step("a", {}, "failed", 0), _step("c", {}, "pending", 1)]
    assert isinstance(_retry_beside(steps, edges=[("a", "c")], configs={"c": {"expression": said}},
                                    parameters={"summary": "0 of 1 done", "status": "open"}), dict)


# ---------------------------------------------------------------- #7 runtime status writes


def _ctx(**kw) -> rt._GraphRunContext:
    graph, _ = rt._graph_from_run({"definition_snapshot": CHAIN})
    return rt._GraphRunContext(settings=MagicMock(), org_id="org-1", user_id="u", run_id="run-1", graph=graph,
                               edge_dicts=gm.graph_edge_dicts(graph), parameters={}, client=MagicMock(),
                               environment_name="default", node_outputs={}, skipped_nodes=[], **kw)


def test_operator_pause_halt_writes_no_run_status():
    ctx = _ctx()
    with patch.object(rt, "call_with_resource_retry",
                      side_effect=lambda fn, c, nid, i: rt._NodeRunResult(nid, i, halt="paused")), \
         patch.object(rt, "merge_run_parameters"), patch.object(rt, "update_run") as upd, \
         patch.object(rt, "try_transition_run") as transition:
        status, _, _ = rt._run_graph_batches(ctx, [["read"]])
    assert status == rt.RUN_STATUS_PAUSED
    upd.assert_not_called()
    transition.assert_not_called()


def test_approval_halt_moves_status_only_from_running():
    ctx = _ctx()
    with patch.object(rt, "merge_run_parameters"), patch.object(rt, "update_run") as upd, \
         patch.object(rt, "try_transition_run") as transition:
        rt._save_checkpoint(ctx, paused_at_node="gate", batch_index=1, approval_context={})
    upd.assert_not_called()
    transition.assert_called_once_with(ctx.client, "run-1", "org-1", rt.RUN_STATUS_RUNNING,
                                       rt.RUN_STATUS_AWAITING_APPROVAL)


@pytest.mark.parametrize("final", [rt.RUN_STATUS_PAUSED, rt.RUN_STATUS_AWAITING_APPROVAL])
def test_finalize_of_a_halt_does_not_rewrite_the_status(final):
    ctx = _ctx()
    with patch.object(rt, "update_run") as upd, patch.object(rt, "get_run_with_steps", return_value={"steps": []}):
        rt._finalize_run(ctx, final_status=final, errors=[], run_error_message=None, rate_limited=False)
    upd.assert_not_called()


def test_a_decided_gate_stops_asking_and_an_operators_pause_settles_nothing(_notices):
    with patch.object(rt, "try_resume_run", return_value=True):
        rt._claim_resume(MagicMock(), "org-1", "run-1", rt.RUN_STATUS_PAUSED)
        _notices.assert_not_called()
        rt._claim_resume(MagicMock(), "org-1", "run-1", rt.RUN_STATUS_AWAITING_APPROVAL)
    assert _notices.call_args.kwargs == {"org_id": "org-1", "entity_id": "run-1"}


def test_a_lost_claim_settles_nothing(_notices):
    with patch.object(rt, "try_resume_run", return_value=False), pytest.raises(GraphValidationError):
        rt._claim_resume(MagicMock(), "org-1", "run-1", rt.RUN_STATUS_AWAITING_APPROVAL)
    _notices.assert_not_called()
