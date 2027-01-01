"""Unit tests for chat orchestration run URL resolution and failure finalize bridge."""

from unittest.mock import MagicMock, patch

import pytest

from app.workflows import repository
from tests.services.outcome_rpc_fake import outcome_rpc

from app.services.chat_orchestration_runs import (
    _chat_orch_graph_from_steps,
    finalize_orchestration_run,
    orchestration_run_fully_completed,
    resolve_orchestration_result_url,
)
from app.workflows.execution_engine import validate_execution_graph, build_execution_graph
from app.workflows.execution_engine_runtime import _graph_from_run


def test_chat_orch_graph_from_steps_is_retryable():
    step_defs, nodes, edges = _chat_orch_graph_from_steps(
        [
            {
                "step_id": "s1",
                "label": "Search contacts",
                "plan": {
                    "invoke_action": "apollo.contacts.search",
                    "args": {"list_name": "MSP Prospects"},
                },
            },
            {
                "step_id": "s2",
                "label": "Search contacts",
                "plan": {"invoke_action": "hubspot.contacts.search", "args": {}},
            },
        ]
    )
    assert len(step_defs) == 2
    assert nodes[0]["config"]["tool_action"] == "apollo.contacts.search"
    graph = build_execution_graph(nodes, edges)
    validate_execution_graph(graph)  # must not raise Graph has no nodes


def test_graph_from_run_synthesizes_legacy_chat_orch_steps():
    """Legacy snapshots without graph.nodes must not crash Retry with empty graph."""
    run = {
        "parameters": {"source": "chat_orchestration"},
        "definition_snapshot": {
            "source": "chat_orchestration",
            "steps": [
                {"id": "s1", "name": "Search contacts", "type": "connector", "invoke_action": "apollo.contacts.search"},
                {"id": "s2", "name": "Post Slack", "type": "connector", "invoke_action": "slack.post_message"},
            ],
        },
    }
    graph, batches = _graph_from_run(run)
    assert len(graph.node_ids) == 2
    assert len(batches) >= 1


def test_graph_from_run_chat_orch_without_steps_has_clear_error():
    from app.workflows.execution_engine import GraphValidationError

    run = {
        "parameters": {"source": "chat_orchestration"},
        "definition_snapshot": {"source": "chat_orchestration", "steps": []},
    }
    try:
        _graph_from_run(run)
        raise AssertionError("expected GraphValidationError")
    except GraphValidationError as exc:
        assert "no executable graph" in str(exc).lower() or "re-run" in str(exc).lower()


def test_prefers_run_detail_over_vendor_url():
    url = resolve_orchestration_result_url(
        run_id="run-1",
        step_results=[{"url": "https://app.hubspot.com/contacts/1"}],
        conversation_id="conv-1",
    )
    assert url == "/runs/run-1"


def test_falls_back_to_run_when_step_urls_are_ai():
    url = resolve_orchestration_result_url(
        run_id="run-2",
        step_results=[{"url": "/ai"}, {"url": "/connectors"}],
        conversation_id="conv-1",
    )
    assert url == "/runs/run-2"


def test_conversation_fallback_without_run():
    url = resolve_orchestration_result_url(
        run_id=None,
        step_results=[],
        conversation_id="conv-9",
    )
    assert url == "/ai?c=conv-9"


def test_orchestration_run_fully_completed_rejects_partial_failure():
    assert not orchestration_run_fully_completed(
        [
            {"success": True, "label": "A"},
            {"success": False, "label": "B"},
        ]
    )


def test_orchestration_run_fully_completed_allows_skips_with_successes():
    assert orchestration_run_fully_completed(
        [
            {"success": True, "label": "A"},
            {"success": False, "skipped": True, "label": "B"},
        ]
    )


def test_orchestration_run_fully_completed_rejects_all_skipped():
    assert not orchestration_run_fully_completed(
        [{"success": False, "skipped": True, "label": "A"}]
    )


def test_finalize_orchestration_failure_orphan_emits_without_run():
    client = MagicMock()
    with (
        patch("app.services.chat_orchestration_runs.finalize_execution_outcome") as finalize,
        patch("app.services.chat_orchestration_runs.finalize_orchestration_run") as finalize_run,
    ):
        from app.services.chat_orchestration_runs import finalize_orchestration_failure

        finalize_orchestration_failure(
            client,
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            summary="Step failed",
            run_id=None,
            step_label="Post to Slack",
            integration="slack",
            invoke_action="slack.post_message",
        )
    finalize_run.assert_not_called()
    finalize.assert_called_once()
    assert finalize.call_args.kwargs["status"] == "failed"
    assert finalize.call_args.kwargs["persist_run"] is False
    assert finalize.call_args.kwargs["metadata"]["conversation_id"] == "conv-1"
    assert finalize.call_args.kwargs["metadata"]["invoke_action"] == "slack.post_message"


def test_finalize_orchestration_failure_with_run_delegates_to_run_finalize():
    client = MagicMock()
    with patch("app.services.chat_orchestration_runs.finalize_orchestration_run") as finalize_run:
        from app.services.chat_orchestration_runs import finalize_orchestration_failure

        finalize_orchestration_failure(
            client,
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            summary="Step failed",
            run_id="run-9",
        )
    finalize_run.assert_called_once()
    assert finalize_run.call_args.kwargs["run_id"] == "run-9"
    assert finalize_run.call_args.kwargs["success"] is False


def _atomic_run_client():
    client = MagicMock()
    row = {"status": "running", "parameters": {}, "workflow_id": "workflow-test"}
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [row]
    client.rpc.side_effect = lambda name, args: outcome_rpc(row, name, args)
    return client, row


def test_finalize_orchestration_run_failure_emits_audit_and_notification():
    client, row = _atomic_run_client()
    with (
        patch("app.workflows.repository.persist_run_outcome", wraps=repository.persist_run_outcome) as update_run,
        patch("app.workflows.repository.emit_execute_failed", return_value=True) as emit_failed,
        patch("app.services.notification_emitter.emit_notification", return_value="notification-test") as emit_note,
    ):
        finalize_orchestration_run(
            client,
            org_id="org-1",
            run_id="run-9",
            success=False,
            summary="Step X failed",
            user_id="user-1",
        )
    update_run.assert_called_once()
    assert update_run.call_args.kwargs["status"] == "failed"
    assert update_run.call_args.kwargs["org_id"] == "org-1"
    assert row["status"] == "failed"
    assert "verified_output" in row["parameters"]
    emit_failed.assert_called_once()
    failed_args = emit_failed.call_args[0]
    assert failed_args[:4] == (client, "org-1", "user-1", "run-9")
    assert "Step X failed" not in str(emit_failed.call_args)  # The run keeps its words; the audit log points to it.
    emit_note.assert_called_once()
    assert emit_note.call_args.kwargs["event_type"] == "run_failed"
    assert emit_note.call_args.kwargs["entity_ref"]["entity_id"] == "run-9"


def test_finalize_orchestration_run_success_skips_failure_emit():
    client, row = _atomic_run_client()
    with (
        patch("app.workflows.repository.persist_run_outcome", wraps=repository.persist_run_outcome) as update_run,
        patch("app.workflows.repository.emit_execute_failed", return_value=True) as emit_failed,
        patch("app.workflows.repository.emit_execute_completed", return_value=True) as emit_completed,
        patch("app.services.notification_emitter.emit_notification", return_value="notification-test") as emit_note,
    ):
        finalize_orchestration_run(
            client,
            org_id="org-1",
            run_id="run-9",
            success=True,
            summary="ok",
            user_id="user-1",
        )
    update_run.assert_called_once()
    assert update_run.call_args.kwargs["status"] == "completed"
    assert update_run.call_args.kwargs["org_id"] == "org-1"
    assert row["status"] == "completed"
    assert "verified_output" in row["parameters"]
    emit_failed.assert_not_called()
    emit_completed.assert_called_once()
    emit_note.assert_called_once()
    assert emit_note.call_args.kwargs["event_type"] == "run_completed"


def test_orchestration_finalizer_exception_never_falls_back_to_raw_status_stamp():
    from app.services import chat_orchestration_runs as bridge
    with (
        patch.object(bridge, "finalize_execution_outcome", side_effect=RuntimeError("canonical outage")),
        patch("app.workflows.repository.update_run") as raw_update,
        patch("app.workflows.audit.write_audit_event", return_value=True) as alert,
    ):
        bridge.finalize_orchestration_run(MagicMock(), org_id="org-1", run_id="run-9",
            success=True, summary="Uncommitted result", user_id="user-1")
    raw_update.assert_not_called()
    alert.assert_called_once()
    assert alert.call_args.args[6]["terminal_stamp_suppressed"] is True


def test_orchestration_finalizer_declined_persistence_never_stamps_raw_status():
    from app.services import chat_orchestration_runs as bridge
    from app.services.execution_outcome import FinalizeExecutionOutcomeResult
    receipt = FinalizeExecutionOutcomeResult("completed", "run-9", None, None, None, "",
                                             {"persistence_failed": True})
    with (
        patch.object(bridge, "finalize_execution_outcome", return_value=receipt),
        patch("app.workflows.repository.update_run") as raw_update,
        patch("app.workflows.audit.write_audit_event", return_value=True) as alert,
    ):
        bridge.finalize_orchestration_run(MagicMock(), org_id="org-1", run_id="run-9",
                                          success=True, summary="Uncommitted result", user_id="user-1")
    raw_update.assert_not_called()
    alert.assert_called_once()


@pytest.mark.parametrize("code,stored", [("OUTCOME_UNCERTAIN", "outcome_uncertain"), ("validation_failed", None), (None, None)])
def test_an_unconfirmed_chat_change_is_stored_on_its_step(monkeypatch, code, stored):
    """Without the code, a retry took it for a plain failure and could send the change again."""
    from app.services import chat_orchestration_runs as runs

    saved, client = {}, MagicMock()
    query = client.table.return_value.select.return_value
    query.eq.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{"id": "s-1"}]
    monkeypatch.setattr(runs, "update_step", lambda _client, _id, **values: saved.update(values))
    runs.sync_orchestration_step(client, org_id="o", run_id="r", step_id="a", success=False, summary="x", error_code=code)
    assert saved["status"] == "failed" and saved["error_code"] == stored
