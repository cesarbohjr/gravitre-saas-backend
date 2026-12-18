"""A run continued by stale-run recovery skips its completed nodes.

Completed and skipped step rows keep their recorded outputs; the continuation
(``RECOVERY_CONTINUATION``) goes on with the first node that has none, on a fresh
step index. New runs, redelivered ordinary jobs and retries start from the first
node (``app.workflows.recovery_continuation``).
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from app.workflows import execution_engine_runtime as rt
from app.workflows.recovery_continuation import RECOVERY_CONTINUATION

NODES = [
    {"id": "read", "type": "noop", "config": {}},
    {"id": "write", "type": "noop", "config": {}},
    {"id": "notify", "type": "noop", "config": {}},
]
EDGES = [{"from": "read", "to": "write"}, {"from": "write", "to": "notify"}]


class _Steps:
    def __init__(self, rows: list[dict[str, Any]], *, fail: bool = False):
        self.rows, self.fail, self.filters = rows, fail, {}

    def select(self, *_a, **_k):
        return self

    def eq(self, k, v):
        self.filters[k] = v
        return self

    def execute(self):
        if self.fail:
            raise RuntimeError("db down")
        return SimpleNamespace(data=[r for r in self.rows if r["run_id"] == self.filters.get("run_id")])


class _Client:
    def __init__(self, rows, *, fail=False):
        self.rows, self.fail = rows, fail

    def table(self, name):
        assert name == "workflow_steps", name
        return _Steps(self.rows, fail=self.fail)


def _execute(client, *, continuation: bool = False):
    executed: list[tuple[str, int]] = []
    seen_outputs: dict[str, Any] = {}

    def node(ctx, node_id, step_index):
        executed.append((node_id, step_index))
        seen_outputs.update(ctx.node_outputs)
        ctx.node_outputs[node_id] = {"ran": node_id}
        return rt._NodeRunResult(node_id, step_index + 1)

    token = RECOVERY_CONTINUATION.set(continuation)
    try:
        with patch.object(rt, "_execute_graph_node", node), \
                patch.object(rt, "_finalize_run", lambda ctx, **kw: (kw["final_status"], [], kw["errors"], False)):
            status, *_ = rt.execute_workflow_graph(
                SimpleNamespace(), "o1", "u1", "r1", NODES, EDGES, {}, client,
            )
    finally:
        RECOVERY_CONTINUATION.reset(token)
    return status, executed, seen_outputs


def test_completed_nodes_are_not_executed_again_and_their_outputs_flow_downstream():
    rows = [
        {"run_id": "r1", "step_id": "read", "step_index": 0, "status": "completed", "output_snapshot": {"c": 1}},
        {"run_id": "r1", "step_id": "write", "step_index": 1, "status": "completed",
         "output_snapshot": {"reconciled": True}},
        {"run_id": "other", "step_id": "notify", "step_index": 0, "status": "completed", "output_snapshot": {}},
    ]
    status, executed, seen = _execute(_Client(rows), continuation=True)
    assert status == "completed"
    assert executed == [("notify", 2)]
    assert seen["write"] == {"reconciled": True} and seen["read"] == {"c": 1}


def test_an_interrupted_node_runs_again_on_a_fresh_step_index():
    rows = [
        {"run_id": "r1", "step_id": "read", "step_index": 0, "status": "completed", "output_snapshot": {"c": 1}},
        {"run_id": "r1", "step_id": "write", "step_index": 1, "status": "running", "output_snapshot": None},
    ]
    _status, executed, _ = _execute(_Client(rows), continuation=True)
    assert executed == [("write", 2), ("notify", 3)]


def test_first_execution_and_unreadable_rows_start_from_the_first_node():
    for client in (_Client([]), _Client([], fail=True)):
        _status, executed, _ = _execute(client)
        assert executed == [("read", 0), ("write", 1), ("notify", 2)]
