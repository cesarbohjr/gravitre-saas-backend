from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.workflows import execution_engine_runtime as runtime
from app.workflows.batch_graph_effect_scope import batch_begin_checkpoint


def _context():
    client = Mock()
    return SimpleNamespace(
        client=client, run_id="run", org_id="org", user_id="actor",
        environment_name="test", batch_environment_id="environment", batch_id="batch",
        recovery_token=None, step_index=4, node_outputs={"n": {"ok": True}},
        skipped_nodes=[], graph=SimpleNamespace(nodes_by_id={}),
        batch_checkpoint_predecessor=batch_begin_checkpoint("batch", {
            "paused_at_node": "approval", "batch_index": 1, "step_index": None,
            "node_outputs": {"private": "not copied"},
        }),
    )


def test_executor_checkpoints_compare_against_original_begin_then_last_ack(monkeypatch):
    ctx = _context()
    ctx.client.rpc.return_value.execute.return_value.data = True
    monkeypatch.setattr(runtime._graph, "graph_edge_dicts", lambda _: [])
    unscoped = Mock()
    monkeypatch.setattr(runtime, "merge_run_parameters", unscoped)
    save = runtime._save_graph_checkpoint
    first = save(ctx, paused_at_node="write", batch_index=2, pause_reason="executor_in_flight")
    params = ctx.client.rpc.call_args.args[1]
    assert ctx.client.rpc.call_args.args[0] == "persist_scoped_batch_graph_checkpoint"
    assert params == {
        "p_org_id": "org", "p_run_id": "run", "p_actor_id": "actor",
        "p_environment_name": "test", "p_environment_id": "environment",
        "p_batch_id": "batch", "p_generation": 0, "p_lease": None,
        "p_expected": {
            "version": 1, "pause_reason": "batch_begin_unconfirmed", "batch_index": 1,
            "paused_at_node": "approval", "approval_context": {"batch_id": "batch"},
        },
        "p_checkpoint": first,
    }
    first["node_outputs"]["n"]["ok"] = False
    save(ctx, paused_at_node="second", batch_index=3, pause_reason="executor_in_flight")
    second_params = ctx.client.rpc.call_args.args[1]
    assert second_params["p_expected"]["node_outputs"]["n"]["ok"] is True
    assert second_params["p_expected"]["paused_at_node"] == "write"
    unscoped.assert_not_called()


@pytest.mark.parametrize("identity_present", [False, True])
def test_denied_checkpoint_never_falls_back_to_unscoped_write(monkeypatch, identity_present):
    ctx = _context()
    if not identity_present:
        ctx.batch_id = None
    ctx.client.rpc.return_value.execute.return_value.data = False
    monkeypatch.setattr(runtime._graph, "graph_edge_dicts", lambda _: [])
    unscoped = Mock()
    monkeypatch.setattr(runtime, "merge_run_parameters", unscoped)
    original = ctx.batch_checkpoint_predecessor
    with pytest.raises(runtime.GraphValidationError, match="checkpoint ownership changed"):
        runtime._save_graph_checkpoint(ctx, paused_at_node="write", batch_index=2, pause_reason="executor_in_flight")
    assert ctx.batch_checkpoint_predecessor is original
    assert ctx.client.rpc.call_count == int(identity_present)
    unscoped.assert_not_called()
