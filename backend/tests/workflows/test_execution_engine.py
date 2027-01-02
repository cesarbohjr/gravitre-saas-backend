"""STA-135/136/139/140: WorkflowExecutionEngine graph-native runtime tests."""
from __future__ import annotations

from tests.workflows.terminal_outcome_fixture import acknowledge_test_terminal

from unittest.mock import MagicMock

import pytest

from app.workflows.constants import RUN_STATUS_AWAITING_APPROVAL
from app.workflows.execution_engine import (
    GraphValidationError,
    build_execution_graph,
    execute_workflow_graph,
    resume_workflow_graph,
    topological_batches,
    validate_execution_graph,
)

_RUNTIME = "app.workflows.execution_engine_runtime"


def _linear_graph_nodes_edges():
    nodes = [
        {"id": "s1", "node_type": "source", "title": "Trigger"},
        {"id": "a1", "node_type": "agent", "title": "Sales", "metadata": {"agent_id": "sales", "task": "Qualify"}},
        {"id": "a2", "node_type": "agent", "title": "Marketing", "metadata": {"agent_id": "marketing", "task": "Nurture"}},
    ]
    edges = [
        {"from_node_id": "s1", "to_node_id": "a1"},
        {"from_node_id": "a1", "to_node_id": "a2"},
    ]
    return nodes, edges


def _parallel_graph_nodes_edges():
    nodes = [
        {"id": "s1", "node_type": "source", "title": "Trigger"},
        {"id": "a1", "node_type": "agent", "title": "A", "metadata": {"agent_id": "a", "task": "t1"}},
        {"id": "a2", "node_type": "agent", "title": "B", "metadata": {"agent_id": "b", "task": "t2"}},
        {"id": "a3", "node_type": "agent", "title": "C", "metadata": {"agent_id": "c", "task": "t3"}},
    ]
    edges = [
        {"from_node_id": "s1", "to_node_id": "a1"},
        {"from_node_id": "s1", "to_node_id": "a2"},
        {"from_node_id": "a1", "to_node_id": "a3"},
        {"from_node_id": "a2", "to_node_id": "a3"},
    ]
    return nodes, edges


def _approval_graph_nodes_edges():
    nodes = [
        {"id": "s1", "node_type": "source", "title": "Trigger"},
        {"id": "ap1", "node_type": "approval", "title": "Review"},
        {"id": "a2", "node_type": "agent", "title": "After", "metadata": {"agent_id": "after", "task": "Finish"}},
    ]
    edges = [
        {"from_node_id": "s1", "to_node_id": "ap1"},
        {"from_node_id": "ap1", "to_node_id": "a2"},
    ]
    return nodes, edges


def _patch_runtime(monkeypatch, handler_factory):
    monkeypatch.setattr(f"{_RUNTIME}.get_handler", handler_factory)
    monkeypatch.setattr(f"{_RUNTIME}.enforce_interrupt", lambda *a, **k: None)
    monkeypatch.setattr(f"{_RUNTIME}.resolve_active_branch", lambda _o: None)
    monkeypatch.setattr(f"{_RUNTIME}.should_skip_for_branch", lambda *a, **k: False)
    monkeypatch.setattr(
        f"{_RUNTIME}.create_step",
        lambda **kwargs: {"id": f"uuid-{kwargs['step_index']}-{kwargs['step_id']}"},
    )
    monkeypatch.setattr(f"{_RUNTIME}.claim_pending_step", lambda *a, **k: None)  # no pre-created rows
    monkeypatch.setattr(f"{_RUNTIME}.set_step_running", lambda *a, **k: None)
    monkeypatch.setattr(f"{_RUNTIME}.update_step", lambda *a, **k: None)
    monkeypatch.setattr(f"{_RUNTIME}.emit_execute_step_completed", lambda *a, **k: None)
    monkeypatch.setattr(f"{_RUNTIME}.emit_execute_step_failed", lambda *a, **k: None)
    monkeypatch.setattr(f"{_RUNTIME}.write_audit_event", lambda *a, **k: None)
    monkeypatch.setattr(f"{_RUNTIME}.get_run_with_steps", lambda *a, **k: {"steps": []})
    monkeypatch.setattr(f"{_RUNTIME}.update_run", lambda *a, **k: None)
    # Terminal fanout moved to execution_outcome → repository (not imported on runtime).
    monkeypatch.setattr(
        "app.services.execution_outcome.finalize_execution_outcome",
        acknowledge_test_terminal,
    )
    monkeypatch.setattr(f"{_RUNTIME}.merge_run_parameters", lambda *a, **k: {})


def test_topological_batches_orders_dependencies():
    nodes, edges = _linear_graph_nodes_edges()
    graph = build_execution_graph(nodes, edges)
    batches = topological_batches(graph)
    flat = [node_id for batch in batches for node_id in batch]
    assert flat.index("a1") < flat.index("a2")
    assert flat[0] == "s1"


def test_topological_batches_parallel_fork():
    nodes, edges = _parallel_graph_nodes_edges()
    graph = build_execution_graph(nodes, edges)
    batches = topological_batches(graph)
    assert batches[0] == ["s1"]
    assert set(batches[1]) == {"a1", "a2"}
    assert batches[2] == ["a3"]


def test_validate_execution_graph_rejects_cycle():
    nodes = [
        {"id": "a", "node_type": "agent", "title": "A", "metadata": {"agent_id": "1", "task": "t"}},
        {"id": "b", "node_type": "agent", "title": "B", "metadata": {"agent_id": "2", "task": "t"}},
    ]
    edges = [
        {"from_node_id": "a", "to_node_id": "b"},
        {"from_node_id": "b", "to_node_id": "a"},
    ]
    graph = build_execution_graph(nodes, edges)
    with pytest.raises(GraphValidationError, match="cycle"):
        validate_execution_graph(graph)


def test_validate_execution_graph_rejects_unreachable_node():
    nodes = [
        {"id": "s1", "node_type": "source", "title": "Trigger"},
        {"id": "a1", "node_type": "agent", "title": "A", "metadata": {"agent_id": "1", "task": "t"}},
        {"id": "c1", "node_type": "agent", "title": "C", "metadata": {"agent_id": "3", "task": "t"}},
    ]
    edges = [{"from_node_id": "s1", "to_node_id": "a1"}]
    graph = build_execution_graph(nodes, edges)
    with pytest.raises(GraphValidationError, match="not reachable"):
        validate_execution_graph(graph)


def test_execute_workflow_graph_passes_upstream_outputs(monkeypatch):
    nodes, edges = _linear_graph_nodes_edges()
    captured: list[dict] = []

    class FakeHandler:
        supports_execute = True

        def execute(self, context):
            captured.append(
                {
                    "step_id": context.step_id,
                    "upstream": dict(context.parameters.get("upstream_outputs") or {}),
                    "all_outputs": dict(context.step_outputs),
                }
            )
            return {"ok": True, "step": context.step_id}

    _patch_runtime(monkeypatch, lambda _t: FakeHandler())

    settings = MagicMock()
    client = MagicMock()
    status, _steps, errors, rate_limited = execute_workflow_graph(
        settings,
        "org-1",
        "user-1",
        "run-1",
        nodes,
        edges,
        {"query": "hello"},
        client,
    )

    assert status == "completed"
    assert not errors
    assert not rate_limited
    assert len(captured) == 2
    assert "passthrough" in captured[0]["upstream"].get("s1", {})
    assert captured[1]["upstream"]["a1"]["ok"] is True


def test_execute_workflow_graph_runs_parallel_batch(monkeypatch):
    nodes, edges = _parallel_graph_nodes_edges()
    active: set[str] = set()
    max_active = 0

    class FakeHandler:
        supports_execute = True

        def execute(self, context):
            active.add(context.step_id)
            nonlocal max_active
            max_active = max(max_active, len(active))
            import time

            time.sleep(0.05)
            active.discard(context.step_id)
            return {"ok": True, "step": context.step_id}

    _patch_runtime(monkeypatch, lambda _t: FakeHandler())

    settings = MagicMock()
    client = MagicMock()
    status, _, errors, _ = execute_workflow_graph(
        settings, "org-1", "user-1", "run-1", nodes, edges, {}, client,
    )

    assert status == "completed"
    assert not errors
    assert max_active >= 2


def test_execute_workflow_graph_pauses_at_approval(monkeypatch):
    nodes, edges = _approval_graph_nodes_edges()
    checkpoint_calls: list[dict] = []

    class FakeHandler:
        supports_execute = True

        def execute(self, context):
            return {"ok": True}

    def fake_merge(_client, _run_id, patch):
        checkpoint_calls.append(patch)
        return patch

    _patch_runtime(monkeypatch, lambda _t: FakeHandler())
    monkeypatch.setattr(f"{_RUNTIME}.merge_run_parameters", fake_merge)

    settings = MagicMock()
    client = MagicMock()
    status, _, errors, _ = execute_workflow_graph(
        settings, "org-1", "user-1", "run-1", nodes, edges, {}, client,
    )

    assert status == RUN_STATUS_AWAITING_APPROVAL
    assert not errors
    assert checkpoint_calls
    assert checkpoint_calls[0].get("paused_at_node") == "ap1"


def test_resume_workflow_graph_route_upstream_on_reject(monkeypatch):
    nodes = [
        {"id": "s1", "node_type": "source", "title": "Trigger"},
        {"id": "writer", "node_type": "agent", "title": "Writer", "metadata": {"agent_id": "writer", "task": "Draft"}},
        {
            "id": "ap1",
            "node_type": "approval",
            "title": "Review",
            "metadata": {"onReject": "route_upstream", "rejectRouteNodeId": "writer"},
        },
        {"id": "a2", "node_type": "agent", "title": "After", "metadata": {"agent_id": "after", "task": "Finish"}},
    ]
    edges = [
        {"from_node_id": "s1", "to_node_id": "writer"},
        {"from_node_id": "writer", "to_node_id": "ap1"},
        {"from_node_id": "ap1", "to_node_id": "a2"},
    ]
    executed: list[str] = []

    class FakeHandler:
        supports_execute = True

        def execute(self, context):
            executed.append(context.step_id)
            return {"ok": True, "step": context.step_id}

    _patch_runtime(monkeypatch, lambda _t: FakeHandler())
    monkeypatch.setattr(f"{_RUNTIME}.try_transition_run", lambda *a, **k: True)

    checkpoint = {
        "paused_at_node": "ap1",
        "batch_index": 2,
        "step_index": 2,
        "node_outputs": {
            "s1": {"passthrough": True, "node_type": "source"},
            "writer": {"draft": "v1"},
            "ap1": {"awaiting_approval": True},
        },
        "skipped_nodes": [],
        "approval_context": {
            "node_id": "ap1",
            "on_reject": "route_upstream",
            "reject_route_node_id": "writer",
        },
        "nodes": nodes,
        "edges": edges,
    }

    def fake_get_run(_client, _org, _run_id, _env):
        return {
            "status": RUN_STATUS_AWAITING_APPROVAL,
            "parameters": {"_graph_execution": checkpoint},
            "definition_snapshot": {"graph": {"nodes": nodes, "edges": edges}},
            "steps": [{"step_id": "writer", "step_index": 1, "status": "completed",
                       "output_snapshot": {"draft": "v1"}}],
        }

    monkeypatch.setattr(f"{_RUNTIME}.get_run_with_steps", fake_get_run)
    monkeypatch.setattr(f"{_RUNTIME}.try_resume_run", lambda *a, **k: True)

    settings = MagicMock()
    client = MagicMock()
    status, _, errors, _ = resume_workflow_graph(
        settings,
        "org-1",
        "user-1",
        "run-1",
        decision="rejected",
        client=client,
    )

    assert status == RUN_STATUS_AWAITING_APPROVAL
    assert not errors
    assert "writer" in executed


@pytest.mark.parametrize("decision, win", [("approved", True), ("rejected", True), ("rejected", False)])
def test_resume_workflow_graph_records_one_claimed_decision(monkeypatch, decision, win):
    nodes, edges = _approval_graph_nodes_edges()
    executed: list[str] = []

    class FakeHandler:
        supports_execute = True

        def execute(self, context):
            executed.append(context.step_id)
            return {"ok": True}

    _patch_runtime(monkeypatch, lambda _t: FakeHandler())
    monkeypatch.setattr(f"{_RUNTIME}.try_transition_run", lambda *a, **k: True)

    checkpoint = {
        "paused_at_node": "ap1",
        "batch_index": 1,
        "step_index": 1,
        "node_outputs": {
            "s1": {"passthrough": True, "node_type": "source"},
            "ap1": {"awaiting_approval": True},
        },
        "skipped_nodes": [],
        "approval_context": {"node_id": "ap1", "on_reject": "fail_workflow"},
        "nodes": nodes,
        "edges": edges,
    }

    def fake_get_run(_client, _org, _run_id, _env):
        return {
            "status": RUN_STATUS_AWAITING_APPROVAL,
            "parameters": {"_graph_execution": checkpoint},
            "definition_snapshot": {"graph": {"nodes": nodes, "edges": edges}},
            "steps": [],
        }

    monkeypatch.setattr(f"{_RUNTIME}.get_run_with_steps", fake_get_run)
    claim = MagicMock(return_value=win)
    record = MagicMock()
    monkeypatch.setattr(f"{_RUNTIME}.try_resume_run", claim)
    monkeypatch.setattr(f"{_RUNTIME}.update_step", record)
    client = MagicMock()
    call = lambda: resume_workflow_graph(MagicMock(), "org-1", "user-1", "run-1",
                                        decision=decision, client=client)
    if not win:
        with pytest.raises(GraphValidationError, match="already resumed"):
            call()
        assert executed == []
        record.assert_not_called()
        return

    status, _, errors, _ = call()
    assert status == ("completed" if decision == "approved" else "failed")
    assert errors == ([] if decision == "approved" else ["Approval rejected"])
    assert executed == (["a2"] if decision == "approved" else [])
    claim.assert_called_once_with(client, "run-1", "org-1", RUN_STATUS_AWAITING_APPROVAL)
    decisions = [c.kwargs["output_snapshot"] for c in record.call_args_list
                 if isinstance(c.kwargs.get("output_snapshot"), dict) and "decision" in c.kwargs["output_snapshot"]]
    assert [x["decision"] for x in decisions] == [decision]
    assert decisions[0]["approved"] is (decision == "approved")


def test_on_failure_skip_continues_graph(monkeypatch):
    nodes = [
        {"id": "s1", "node_type": "source", "title": "Trigger"},
        {
            "id": "bad",
            "node_type": "agent",
            "title": "Bad",
            "metadata": {"agent_id": "bad", "task": "fail"},
            "config": {"on_failure": "skip"},
        },
        {"id": "next", "node_type": "agent", "title": "Next", "metadata": {"agent_id": "next", "task": "go"}},
    ]
    edges = [
        {"from_node_id": "s1", "to_node_id": "bad"},
        {"from_node_id": "bad", "to_node_id": "next"},
    ]
    executed: list[str] = []

    class FailThenOkHandler:
        supports_execute = True

        def execute(self, context):
            executed.append(context.step_id)
            if context.step_id == "bad":
                raise RuntimeError("boom")
            return {"ok": True}

    _patch_runtime(monkeypatch, lambda _t: FailThenOkHandler())

    settings = MagicMock()
    client = MagicMock()
    status, _, errors, _ = execute_workflow_graph(
        settings, "org-1", "user-1", "run-1", nodes, edges, {}, client,
    )

    assert status == "completed"
    assert not errors
    assert executed == ["bad", "next"]


def test_a_step_whose_connection_was_gone_says_to_reconnect(monkeypatch):
    from app.services.run_stop_reason import STEP_NOT_CONNECTED
    from app.services.tool_types import ToolConnectorNotConnectedError, ToolValidationError

    saved: list[tuple] = []
    for raised in (ToolConnectorNotConnectedError("no HubSpot for org 42"), ToolValidationError("bad id 42")):
        class Gone:
            supports_execute = True

            def execute(self, ctx, raised=raised):
                raise raised

        _patch_runtime(monkeypatch, lambda _t: Gone())
        monkeypatch.setattr(f"{_RUNTIME}.update_step", lambda *a, **k: saved.append((k.get("error_code"), k.get("error_message"))) if k.get("error_code") else None)
        execute_workflow_graph(
            MagicMock(), "org-1", "user-1", "run-1",
            [{"id": "s1", "node_type": "source", "title": "Trigger"}, {"id": "a1", "node_type": "agent", "title": "A", "metadata": {"agent_id": "a", "task": "x"}}],
            [{"from_node_id": "s1", "to_node_id": "a1"}], {}, MagicMock(),
        )
    assert ("connector_not_connected", STEP_NOT_CONNECTED) in saved and ("step_failed", "Step execution failed") in saved and len(saved) == 2
    assert "42" not in str(saved)


def test_execute_workflow_steps_delegates_to_graph_engine(monkeypatch):
    from app.workflows.execute import execute_workflow_steps

    nodes, edges = _linear_graph_nodes_edges()
    definition = {
        "schema_version": "v1",
        "steps": [{"id": "legacy", "name": "Legacy", "type": "noop"}],
        "graph": {"nodes": nodes, "edges": edges},
    }
    graph_mock = MagicMock(return_value=("completed", [], [], False))
    monkeypatch.setattr("app.workflows.execution_engine.execute_workflow_graph", graph_mock)

    settings = MagicMock()
    client = MagicMock()
    execute_workflow_steps(
        settings,
        "org-1",
        "user-1",
        "run-1",
        definition,
        {},
        client,
    )

    graph_mock.assert_called_once()
    assert graph_mock.call_args.args[4] == nodes
    assert graph_mock.call_args.args[5] == edges


def test_if_node_runs_only_the_taken_branch(monkeypatch):
    from app.workflows.handlers import ConditionHandler

    executed: list[str] = []

    class _AgentHandler:
        supports_execute = True

        def execute(self, context):
            executed.append(context.step_id)
            return {"ok": True}

    def factory(step_type):
        return ConditionHandler() if step_type == "condition" else _AgentHandler()

    _patch_runtime(monkeypatch, factory)
    nodes = [
        {"id": "s1", "node_type": "source", "title": "Trigger"},
        {"id": "if1", "node_type": "task", "title": "Ready?", "metadata": {"builder_node_type": "if"},
         "config": {"expression": "$score > 80 and $region == EMEA"}},
        {"id": "yes", "node_type": "agent", "title": "Yes", "metadata": {"agent_id": "a", "task": "t"}},
        {"id": "no", "node_type": "agent", "title": "No", "metadata": {"agent_id": "b", "task": "t"}},
        {"id": "after_yes", "node_type": "agent", "title": "After yes", "metadata": {"agent_id": "c", "task": "t"}},
        {"id": "join", "node_type": "agent", "title": "Join", "metadata": {"agent_id": "d", "task": "t"}},
    ]
    edges = [
        {"from_node_id": "s1", "to_node_id": "if1"},
        {"from_node_id": "if1", "to_node_id": "yes", "condition": {"branch": "true"}},
        {"from_node_id": "if1", "to_node_id": "no", "condition": {"branch": "false"}},
        {"from_node_id": "yes", "to_node_id": "after_yes"},
        {"from_node_id": "after_yes", "to_node_id": "join"},
        {"from_node_id": "no", "to_node_id": "join"},
    ]
    status, *_ = execute_workflow_graph(
        MagicMock(), "org", "user", "run-1", nodes, edges, {"score": 50, "region": "EMEA"}, MagicMock()
    )
    assert status == "completed"
    assert sorted(executed) == ["join", "no"]


def test_recovery_continuation_holds_when_completed_steps_are_unreadable(monkeypatch):
    from app.workflows.recovery_continuation import RECOVERY_CONTINUATION
    nodes, edges = _linear_graph_nodes_edges()
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.execute.side_effect = RuntimeError("unavailable")
    hold = MagicMock(return_value=("flagged_for_review", [], [], False))
    monkeypatch.setattr("app.workflows.recovery_continuation.hold_continuation", hold)
    batch = MagicMock(side_effect=AssertionError("must not restart"))
    monkeypatch.setattr(f"{_RUNTIME}._run_graph_batches", batch)
    token = RECOVERY_CONTINUATION.set(True)
    try:
        result = execute_workflow_graph(MagicMock(), "org-1", "user-1", "run-1", nodes, edges, {}, client)
    finally:
        RECOVERY_CONTINUATION.reset(token)
    assert result[0] == "flagged_for_review"
    hold.assert_called_once_with(client, "org-1", "run-1")
    batch.assert_not_called()


def test_recovery_continuation_preserves_completed_prefix(monkeypatch):
    from app.workflows.recovery_continuation import RECOVERY_CONTINUATION
    nodes, edges = _linear_graph_nodes_edges()
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
        {"step_id": "s1", "step_index": 0, "status": "completed", "output_snapshot": {}},
        {"step_id": "a1", "step_index": 1, "status": "completed", "output_snapshot": {"settled": True}},
    ]
    executed = []

    class Handler:
        supports_execute = True

        def execute(self, ctx):
            executed.append(ctx.step_id)
            return {"ok": True}

    _patch_runtime(monkeypatch, lambda *_: Handler())
    token = RECOVERY_CONTINUATION.set(True)
    try:
        result = execute_workflow_graph(MagicMock(), "org-1", "user-1", "run-1", nodes, edges, {}, client)
    finally:
        RECOVERY_CONTINUATION.reset(token)
    assert result[0] == "completed"
    assert executed == ["a2"]


@pytest.mark.parametrize("dependent", [False, True])
@pytest.mark.parametrize("failed_part", ["source_output", "receiver_output"])
def test_agent_error_stops_only_a_consumer(monkeypatch, dependent, failed_part):
    from app.workflows import handlers

    nodes, edges = _linear_graph_nodes_edges()
    cfg = {"tool_action": "hubspot.contacts.search"}
    if dependent:
        cfg["param_sources"] = {"query": {"from_step": "a1", "path": ["summary"]}}
    nodes[2] = {"id": "a2", "node_type": "connector", "config": cfg}
    output = {failed_part: {"status": "error", "tool_calls": []}}

    async def agent(*args, **kwargs):
        return output

    downstream = MagicMock()
    downstream.execute.return_value = {"ok": True}
    _patch_runtime(monkeypatch, lambda kind: handlers.AgentStepHandler() if kind == "agent" else downstream)
    monkeypatch.setattr(handlers, "execute_agent_step_with_handoff", agent)
    rows = []
    monkeypatch.setattr(f"{_RUNTIME}.update_step", lambda **row: rows.append(row))
    status, _, _, _ = execute_workflow_graph(MagicMock(), "org", "user", "run", nodes, edges, {}, MagicMock())
    failed = [row for row in rows if row.get("status") == "failed"]
    assert len(failed) == 1
    assert failed[0]["output_snapshot"] == output
    assert failed[0]["error_code"] == ("agent_analysis_required" if dependent else "agent_analysis_optional")
    assert status == ("failed" if dependent else "completed")
    assert downstream.execute.call_count == int(not dependent)


def test_resume_carries_only_recorded_optional_agent_failure():
    from app.workflows.execution_engine_runtime import _recorded_step_outputs

    row = {"step_id": "a", "step_type": "agent", "status": "failed",
           "error_code": "agent_analysis_optional", "output_snapshot": {"source_output": {"status": "error"}}}
    assert "a" in _recorded_step_outputs({"steps": [row]})
    for change in ({"error_code": "agent_analysis_required"}, {"step_type": "invoke_tool"}):
        assert not _recorded_step_outputs({"steps": [{**row, **change}]})


@pytest.mark.parametrize("dependent", [True, False])
def test_linear_agent_failure_records_step_and_honors_binding(monkeypatch, dependent):
    from app.workflows import execute
    from app.workflows.agent_dependency import AgentAnalysisFailed

    producer, consumer = MagicMock(), MagicMock()
    producer.execute.side_effect = AgentAnalysisFailed({"source_output": {"status": "error", "tool_calls": []}})
    consumer.execute.return_value = {"ok": True}
    monkeypatch.setattr(execute, "get_handler", lambda kind: producer if kind == "agent" else consumer)
    rows = []
    for name in ("enforce_interrupt", "set_step_running", "write_audit_event",
                 "emit_execute_step_completed", "emit_execute_step_failed", "update_run"):
        monkeypatch.setattr(execute, name, MagicMock())
    monkeypatch.setattr(execute, "update_step", lambda **row: rows.append(row))
    monkeypatch.setattr(execute, "create_step", lambda **row: {"id": row["step_id"]})
    monkeypatch.setattr(execute, "get_run_with_steps", lambda *args: {"steps": []})
    monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", acknowledge_test_terminal)
    cfg = {"param_sources": {"query": {"from_step": "a"}}} if dependent else {}
    steps = [{"type": "agent", "id": "a", "name": "Agent"},
             {"type": "invoke_tool", "id": "b", "name": "Later", "config": cfg}]
    status, _, _, _ = execute.execute_workflow_steps(MagicMock(), "org", "user", "run",
                                                       {"steps": steps}, {}, MagicMock())
    assert status == ("failed" if dependent else "completed")
    assert consumer.execute.call_count == int(not dependent)
    assert rows[0]["status"] == "failed"


def test_approval_checkpoint_accepts_only_the_durable_optional_failure():
    from app.workflows.execution_engine_runtime import _verify_carried_state

    nodes, edges = _approval_graph_nodes_edges()
    nodes.insert(1, {"id": "analysis", "node_type": "agent", "metadata": {"agent_id": "reader"}})
    edges[0] = {"from_node_id": "s1", "to_node_id": "analysis"}
    edges.append({"from_node_id": "analysis", "to_node_id": "ap1"})
    graph = build_execution_graph(nodes, edges)
    batches = topological_batches(graph)
    snapshot = {"source_output": {"status": "error", "tool_calls": []}}
    row = {"step_id": "analysis", "step_type": "agent", "status": "failed", "step_index": 1,
           "error_code": "agent_analysis_optional", "output_snapshot": snapshot}
    outputs = {"s1": {"passthrough": True, "node_type": "source"}, "analysis": snapshot}
    def verify(record, carried):
        _verify_carried_state({"steps": [record]}, graph, batches, 2, "ap1", carried, [])
    verify(row, outputs)
    with pytest.raises(GraphValidationError):
        verify({**row, "error_code": "agent_analysis_required"}, outputs)
    with pytest.raises(GraphValidationError):
        verify(row, {**outputs, "analysis": {"approved": True}})
