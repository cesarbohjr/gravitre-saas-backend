"""A protected batch journal must not be removed while its outcome is uncertain."""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi import HTTPException

from app.routers import workflows
from app.workflows import execution_engine_runtime as runtime


RUN = "24ca41ab-e294-41c4-b504-5ca7849ec507"
ORG = "ec633986-3e9a-43d2-a471-a24745f059b8"


def dispatch_started(status, checkpoint):
    return {
        "id": RUN,
        "status": status,
        "workflow_id": "workflow",
        "parameters": {
            "_workflow_batch_continuation": {"version": 1, "phase": "dispatch_started"},
            **({"_graph_execution": checkpoint} if checkpoint is not None else {}),
        },
    }


@pytest.mark.parametrize("status", ["failed", "cancelled", "partial_success", "verification_inconclusive"])
@pytest.mark.parametrize("checkpoint", [None, {"pause_reason": "executor_in_flight"}, {"pause_reason": "approval"}])
def test_step_retry_preserves_unresolved_batch_journal(monkeypatch, status, checkpoint):
    client = Mock()
    monkeypatch.setattr(runtime, "get_run_with_steps", lambda *_: dispatch_started(status, checkpoint))
    with pytest.raises(runtime.GraphValidationError, match="Resolve the original batch action"):
        runtime.retry_workflow_step(None, ORG, "actor", RUN, "step", client=client, environment_name="test")
    assert client.mock_calls == []


@pytest.mark.parametrize("status", ["running", "failed", "cancelled"])
def test_run_retry_does_not_cancel_or_restart_a_started_batch(monkeypatch, status):
    client = Mock()
    read = client.table.return_value.select.return_value.eq.return_value.eq.return_value.eq.return_value
    read.limit.return_value.execute.return_value.data = [dispatch_started(status, None)]
    start = Mock()
    interrupt = Mock()
    monkeypatch.setattr(workflows, "get_supabase_client", lambda _: client)
    monkeypatch.setattr(workflows, "_execute_workflow_with_context", start)
    monkeypatch.setattr("app.services.agent_interrupt_service.request_interrupt", interrupt)
    with pytest.raises(HTTPException) as stopped:
        workflows.retry_run_alias(UUID(RUN), ({"user_id": "actor"}, ORG), "test",
                                  SimpleNamespace(disable_execute=False))
    assert stopped.value.status_code == 409
    start.assert_not_called()
    interrupt.assert_not_called()
