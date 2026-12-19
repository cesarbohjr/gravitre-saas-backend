"""Raised agent/workflow/agent-task executions: fixed text, and the claim is held unless nothing happened.

The claim is released only when the call that creates or starts the entity
never began, or when an agent insert (a single row) got a definite database
answer. Workflow creation, workflow runs and agent tasks make several writes or
have side effects, so any failure once they start stays uncertain and holds the
claim. Replies never contain the exception text.
"""

import json
from unittest.mock import MagicMock, patch

import httpx
import pytest
from postgrest.exceptions import APIError

from app.services.conversational_execution_service import ConversationalExecutionService

ORG, USER, CID = "org-1", "user-1", "conv-1"
SECRET = "PGRST116 internal detail"
PARAMS = {
    "create_agent": {"agent_name": "Helper", "agent_purpose": "triage"},
    "create_workflow": {"workflow_goal": "Weekly digest"},
    "execute_workflow": {"workflow_id": "wf-1", "workflow_name": "Digest"},
    "run_agent_task": {"task": "Summarize", "agent_id": "agent-1"},
}
MAIN_CALL = {
    "create_agent": "app.operators.repository.create_operator",
    "create_workflow": "app.services.assistant_tools.tool_create_workflow",
    "execute_workflow": "app.services.assistant_tools.tool_execute_workflow",
    "run_agent_task": "app.services.assistant_tools.tool_run_agent_task",
}


def _coded():
    return APIError({"message": SECRET, "code": "PGRST116"})


class _State:
    def __init__(self, task_type):
        self.s = {
            "pending_task": {
                "type": task_type,
                "status": "awaiting_confirm",
                "params": PARAMS[task_type],
            }
        }

    async def get_task_state(self, cid, org, client=None, strict=False):
        return dict(self.s)

    async def update_task_state(self, cid, org, update, client=None):
        self.s.update(update)


async def _run(svc, task_type, *, main=None, audit=None):
    main_mock = MagicMock(side_effect=main)
    if task_type == "run_agent_task":

        async def main_async(*args, **kwargs):
            return main_mock(*args, **kwargs)

        main_patch = patch(MAIN_CALL[task_type], new=main_async)
    else:
        main_patch = patch(MAIN_CALL[task_type], new=main_mock)
    with (
        main_patch,
        patch("app.workflows.audit.write_audit_event", side_effect=audit),
        patch("app.services.execution_outcome.finalize_execution_outcome") as finalize,
        patch.object(svc, "_record_learning_outcome"),
    ):
        result = await svc.execute_task(
            org_id=ORG,
            user_id=USER,
            conversation_id=CID,
            task_type=task_type,
            clarified=PARAMS[task_type],
            client=MagicMock(),
            classification={},
        )
    return result, main_mock, finalize


def _service(task_type):
    svc = ConversationalExecutionService()
    svc._state = _State(task_type)
    return svc


def _assert_held(svc, result, finalize):
    assert svc._state.s["pending_task"]["status"] == "executing"
    assert result.error_code == "OUTCOME_UNCERTAIN" and not result.success
    assert SECRET not in result.body and SECRET not in result.title
    finalize.assert_not_called()


def _assert_released(svc, result, finalize):
    pending = svc._state.s["pending_task"]
    assert pending["status"] == "awaiting_confirm"
    assert result.error_code == pending["error_code"] == "EXECUTION_NOT_STARTED"
    assert SECRET not in result.body and SECRET not in str(pending)
    assert [c.kwargs["status"] for c in finalize.call_args_list] == ["failed"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "task_type", ["create_agent", "execute_workflow", "run_agent_task"]
)
async def test_failure_before_the_main_call_releases_the_claim(task_type):
    svc = _service(task_type)
    result, main, finalize = await _run(svc, task_type, audit=_coded())
    main.assert_not_called()
    _assert_released(svc, result, finalize)
    # A retry is a real attempt, not "already running".
    retry, _, _ = await _run(svc, task_type, audit=_coded())
    assert retry.error_code == "EXECUTION_NOT_STARTED"


@pytest.mark.asyncio
async def test_definite_agent_insert_failure_releases_the_claim():
    svc = _service("create_agent")
    result, main, finalize = await _run(svc, "create_agent", main=_coded())
    main.assert_called_once()
    _assert_released(svc, result, finalize)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [httpx.ReadTimeout(SECRET), RuntimeError(SECRET)],
    ids=["timeout", "unclassified"],
)
async def test_ambiguous_agent_insert_failure_holds_the_claim(error):
    svc = _service("create_agent")
    result, _, finalize = await _run(svc, "create_agent", main=error)
    _assert_held(svc, result, finalize)
    replay, again, _ = await _run(svc, "create_agent", main=error)
    assert replay.error_code == "WRITE_IN_FLIGHT"
    again.assert_not_called()


@pytest.mark.asyncio
async def test_failure_after_the_agent_exists_holds_the_claim_even_when_coded():
    svc = _service("create_agent")
    calls = {"n": 0}

    def audit(*args, **kwargs):
        calls["n"] += 1
        if (
            calls["n"] > 1
        ):  # requested audit passes; completed audit fails after the insert
            raise _coded()

    result, _, finalize = await _run(
        svc, "create_agent", main=[{"id": "agent-9"}], audit=audit
    )
    _assert_held(svc, result, finalize)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "task_type", ["create_workflow", "execute_workflow", "run_agent_task"]
)
@pytest.mark.parametrize(
    "error", [_coded(), httpx.ReadTimeout(SECRET)], ids=["coded", "timeout"]
)
async def test_failure_inside_a_multi_write_call_holds_the_claim(task_type, error):
    svc = _service(task_type)
    result, main, finalize = await _run(svc, task_type, main=error)
    main.assert_called_once()
    _assert_held(svc, result, finalize)


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["08006", "40003", "57P01", "PGRST001"])
async def test_coded_connection_loss_on_the_agent_insert_holds_the_claim(code):
    svc = _service("create_agent")
    result, _, finalize = await _run(
        svc, "create_agent", main=APIError({"message": SECRET, "code": code})
    )
    _assert_held(svc, result, finalize)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [json.JSONDecodeError("truncated", "{", 1), ValueError(SECRET)],
    ids=["truncated_success", "value_error"],
)
async def test_local_errors_after_the_agent_insert_starts_hold_the_claim(error):
    # A truncated success response can follow a commit (Nexus R1-a): only a coded
    # database answer proves the insert did not happen.
    svc = _service("create_agent")
    result, _, finalize = await _run(svc, "create_agent", main=error)
    _assert_held(svc, result, finalize)
