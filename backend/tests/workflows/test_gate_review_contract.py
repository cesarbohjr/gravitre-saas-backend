"""Resolve review evidence through the graph before creating an approval request."""
import json

import pytest

from app.services import gate_write_seal
from app.workflows import approval_batch_service, execution_engine_runtime as runtime
from app.workflows.graph_model import build_execution_graph


def _gate_context(*, selection, binding=None, extra=None):
    nodes = [{"id": "selection", "node_type": "agent"}, {"id": "review", "node_type": "approval"}]
    edges = [{"from": "selection", "to": "review"}]
    for node_id, source in [("write", binding), *(([("unresolved", extra)] if extra else []))]:
        nodes.append({
            "id": node_id, "node_type": "connector", "config": {
                "action": "hubspot.deals.update",
                "params": {"properties": {"hs_next_step": "Review proposal"}},
                "param_sources": {"deal_id": source or {"from_step": "selection", "path": ["chosen", "id"]}},
            },
        })
        edges.append({"from": "review", "to": node_id})
    return runtime._GraphRunContext(
        settings=None, org_id="test-org", user_id="test-user", run_id="test-run",
        graph=build_execution_graph(nodes, edges), edge_dicts=edges, parameters={"INPUT": "other-deal"},
        client=object(), environment_name="test", node_outputs={"selection": selection}, skipped_nodes=[],
    )


def _open_gate(monkeypatch, **kwargs):
    captured = []
    monkeypatch.setattr(runtime, "enforce_interrupt", lambda *args, **kw: None)
    monkeypatch.setattr(approval_batch_service, "create_approval_batch",
                        lambda *args, **kw: captured.append(kw["approval_context"]))
    return runtime._execute_graph_node(_gate_context(**kwargs), "review", 1), captured


def test_gate_exposes_exact_record_and_values_to_the_reviewer(monkeypatch):
    result, captured = _open_gate(monkeypatch, selection={"chosen": {"id": "record-1"}})
    assert result.halt == "awaiting_approval"
    assert len(captured) == 1
    assert json.loads(result.error) == captured[0]
    write, = captured[0]["proposed_writes"]
    assert write["node_id"] == "write" and write["invoke_action"] == "hubspot.deals.update"
    assert write["arguments"] == {"deal_id": "record-1", "properties": {"hs_next_step": "Review proposal"}}
    assert write["fingerprint"]


def test_gate_with_no_resolved_record_does_not_create_an_approval_request(monkeypatch):
    result, captured = _open_gate(monkeypatch, selection={"chosen": None})
    assert result.halt == "failed"
    assert "nothing was written" in result.error
    assert not captured


def test_gate_does_not_offer_values_taken_from_ambient_run_params(monkeypatch):
    result, captured = _open_gate(monkeypatch, selection={}, binding="$INPUT")
    assert result.halt == "awaiting_approval"
    assert "proposed_writes" not in captured[0]


def test_gate_can_offer_the_resolved_write_without_offering_another_write(monkeypatch):
    result, captured = _open_gate(monkeypatch, selection={"chosen": {"id": "record-1"}},
                                  extra={"from_step": "selection", "path": ["missing", "id"]})
    assert result.halt == "awaiting_approval"
    assert [write["node_id"] for write in captured[0]["proposed_writes"]] == ["write"]


@pytest.mark.parametrize("case", ["exact", "changed_selection", "rejected_item", "decision_store_failure"])
def test_resume_requires_verified_selection_and_durable_decision_before_continuation(monkeypatch, case):
    ctx = _gate_context(selection={"chosen": {"id": "record-1"}})
    shown = gate_write_seal.proposed_writes(ctx.graph, ctx.edge_dicts, "review", ctx.node_outputs, {})
    events = []
    if case == "changed_selection":
        ctx.node_outputs["selection"]["chosen"]["id"] = "record-2"
    checkpoint = {
        "paused_at_node": "review", "node_outputs": ctx.node_outputs,
        "approval_context": {"proposed_writes": shown},
    }
    monkeypatch.setattr(runtime, "get_run_with_steps", lambda *args: {
        "status": runtime.RUN_STATUS_AWAITING_APPROVAL, "parameters": {runtime._CHECKPOINT_KEY: checkpoint},
    })
    monkeypatch.setattr(runtime, "_bind_checkpoint_to_definition", lambda *args, **kwargs: (
        ctx.graph, [["selection"], ["review"], ["write"]], 1,
    ))
    monkeypatch.setattr(runtime, "_trusted_approval_context", lambda *args: {"on_reject": "fail_workflow"})
    monkeypatch.setattr(runtime, "_claim_resume", lambda *args: events.append("claimed"))
    monkeypatch.setattr(runtime, "_gate_batch", lambda *args: {"id": "batch"})
    monkeypatch.setattr(runtime, "_batch_has_rejected_item", lambda *args: case == "rejected_item")
    monkeypatch.setattr(runtime, "merge_run_parameters", lambda *args: None)
    monkeypatch.setattr(runtime, "_finalize_run",
                        lambda _ctx, *, final_status, errors, **kwargs: (final_status, errors))
    def save_seals(_client, _run, _params, gate, writes):
        assert gate == "review" and writes == shown
        events.append("seal")
        return {}

    def record(_ctx, gate, decision, *, skipped):
        assert gate == "review" and decision["approval_context"]["proposed_writes"] == shown
        if case == "decision_store_failure":
            raise RuntimeError("test decision storage unavailable")
        events.append("recorded")

    def continue_workflow(*args, **kwargs):
        events.append("continue")
        return ("completed", [], False)

    monkeypatch.setattr(gate_write_seal, "seal_gate_writes", save_seals)
    monkeypatch.setattr(runtime, "_record_gate_decision", record)
    monkeypatch.setattr(runtime, "_run_graph_batches", continue_workflow)

    status, errors = runtime.resume_workflow_graph(
        None, ctx.org_id, ctx.user_id, ctx.run_id, decision="approved", client=ctx.client,
        environment_name=ctx.environment_name,
    )
    if case == "exact":
        assert status == "completed" and not errors
        assert events == ["claimed", "seal", "recorded", "continue"]
    else:
        assert status == runtime.RUN_STATUS_FAILED and errors
        assert events == (["claimed", "seal"] if case == "decision_store_failure" else ["claimed"])


@pytest.mark.parametrize("same_selection", [True, False])
def test_provider_handler_only_passes_the_reviewed_arguments(monkeypatch, same_selection):
    from app.services.tool_types import NormalizedResult
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY
    from app.workflows import handlers
    from app.workflows.registry import StepContext

    review = _gate_context(selection={"chosen": {"id": "record-1"}})
    shown, = gate_write_seal.proposed_writes(review.graph, review.edge_dicts, "review", review.node_outputs, {})
    binding = {**shown, "gate_node_id": "review"}
    context = StepContext(
        settings=None, org_id=review.org_id, user_id=review.user_id, run_id=review.run_id,
        environment_name=review.environment_name, step_id="write", step_type="invoke_tool", step_index=2,
        config=review.graph.nodes_by_id["write"]["config"],
        parameters={APPROVAL_SCOPE_KEY: {gate_write_seal.GATE_SEALS_KEY: [binding]}, "unused": "run-metadata"},
        step_outputs={"selection": {"chosen": {"id": "record-1" if same_selection else "different"}}},
        client=object(), is_dry_run=False,
    )
    dispatched = []
    monkeypatch.setattr(handlers, "_enforce_canvas_write_authority", lambda ctx: None)
    monkeypatch.setattr(handlers, "_attach_step_verification", lambda ctx, action, args, result, snapshot: snapshot)

    def provider_stub(ctx, action, args, **kwargs):
        dispatched.append((action, args))
        return NormalizedResult(success=True, action=action, data={})

    monkeypatch.setattr(handlers, "_invoke_canvas_registered_tool", provider_stub)
    if same_selection:
        handlers.InvokeToolHandler().execute(context)
        assert dispatched == [("hubspot.deals.update", shown["arguments"])]
    else:
        with pytest.raises(handlers.ToolStepFailedError, match="differ from the approved write"):
            handlers.InvokeToolHandler().execute(context)
        assert not dispatched


@pytest.mark.parametrize("case", ["confirmed", "missing", "audit_failure", "gate_row_failure", "rejected"])
def test_research_target_uses_same_gate_claim_and_durable_step(monkeypatch, case):
    from app.services import objective_in_run_confirmation as target
    from app.services.objective_research_confirmation import ResearchConfirmationBlocked

    ctx = _gate_context(selection={"chosen": {"id": "record-1"}})
    receipt = {"runId": ctx.run_id, "gateId": "review", "executionAuthorized": False}
    offer = {"status": "proposal", "gateId": "review", "evidenceFingerprint": "a" * 64}
    shown = gate_write_seal.proposed_writes(ctx.graph, ctx.edge_dicts, "review", ctx.node_outputs, {})
    context = {"proposed_writes": shown, target.KEY: offer}
    events = []
    checkpoint = {"paused_at_node": "review", "node_outputs": ctx.node_outputs,
                  "approval_context": context}
    monkeypatch.setattr(runtime, "get_run_with_steps", lambda *a: {
        "status": runtime.RUN_STATUS_AWAITING_APPROVAL, "parameters": {runtime._CHECKPOINT_KEY: checkpoint}})
    monkeypatch.setattr(runtime, "_bind_checkpoint_to_definition",
                        lambda *a, **k: (ctx.graph, [["selection"], ["review"], ["write"]], 1))
    monkeypatch.setattr(runtime, "_trusted_approval_context", lambda *a: {**context, "on_reject": "fail_workflow"})
    monkeypatch.setattr(runtime, "_claim_resume", lambda *a: events.append("claimed"))
    monkeypatch.setattr(runtime, "_gate_batch", lambda *a: None)
    monkeypatch.setattr(runtime, "merge_run_parameters", lambda *a: None)
    monkeypatch.setattr(runtime, "_finalize_run",
                        lambda _ctx, *, final_status, errors, **kw: (final_status, errors))

    def confirm(*args):
        assert args[-2] == offer
        events.append("checked")
        if case == "missing":
            raise ResearchConfirmationBlocked("Explicit research target confirmation required")
        return receipt

    def audit(*args):
        assert args[-1] == receipt
        events.append("audit")
        if case == "audit_failure":
            raise RuntimeError("unavailable")

    def record(_ctx, gate, decision, *, skipped):
        if case == "rejected":
            assert target.KEY not in decision and decision["approved"] is False
        else:
            assert decision[target.KEY] == receipt and decision["approved"] is True
        events.append("recorded")
        if case == "gate_row_failure":
            raise RuntimeError("unavailable")

    monkeypatch.setattr(target, "confirm_gate", confirm)
    monkeypatch.setattr(target, "record_gate_confirmation", audit)
    monkeypatch.setattr(gate_write_seal, "seal_gate_writes", lambda *args: events.append("sealed") or {})
    monkeypatch.setattr(runtime, "_record_gate_decision", record)
    monkeypatch.setattr(runtime, "_run_graph_batches", lambda *a, **kw: (events.append("continued") or "completed", [], False))
    kwargs = dict(decision="rejected" if case == "rejected" else "approved", client=ctx.client,
                  target_confirmation=None if case in {"missing", "rejected"} else {
                      "gateId": "review", "evidenceFingerprint": "a" * 64})
    if case == "missing":
        with pytest.raises(runtime.GraphValidationError):
            runtime.resume_workflow_graph(ctx.settings, ctx.org_id, ctx.user_id, ctx.run_id, **kwargs)
        assert events == ["checked"]
        return
    status, _ = runtime.resume_workflow_graph(ctx.settings, ctx.org_id, ctx.user_id, ctx.run_id, **kwargs)
    expected = {
        "confirmed": ["checked", "claimed", "audit", "sealed", "recorded", "continued"],
        "audit_failure": ["checked", "claimed", "audit"],
        "gate_row_failure": ["checked", "claimed", "audit", "sealed", "recorded"],
        "rejected": ["claimed", "recorded"],
    }
    assert events == expected[case]
    assert status == ("completed" if case == "confirmed" else runtime.RUN_STATUS_FAILED)
