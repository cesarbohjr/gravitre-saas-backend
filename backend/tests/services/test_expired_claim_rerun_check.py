"""After the executing lease expires, "yes" re-runs only when the first attempt provably did not.

Agent, workflow and agent-task executions record a durable "main call started"
marker, confirmed by a strict re-read, before the call that creates or starts
the entity. After the lease, a marker means the attempt may have run: reply
uncertain and do not re-run. Assignments read their own jobs instead. If the
marker cannot be confirmed before the call, nothing runs and the task is
released for a retry.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from app.services.conversational_execution_service import ConversationalExecutionService

ORG, USER, CID = "org-1", "user-1", "conv-1"
PARAMS = {
    "create_agent": {"agent_name": "Helper"},
    "create_workflow": {"workflow_goal": "Weekly digest"},
    "execute_workflow": {"workflow_id": "wf-1", "workflow_name": "Digest"},
    "run_agent_task": {"task": "Summarize", "agent_id": "agent-1"},
    "create_assignment": {"assignment_task": "Draft a note"},
}
MAIN_CALL = {
    "create_agent": "app.operators.repository.create_operator",
    "create_workflow": "app.services.assistant_tools.tool_create_workflow",
    "execute_workflow": "app.services.assistant_tools.tool_execute_workflow",
    "run_agent_task": "app.services.assistant_tools.tool_run_agent_task",
    "create_assignment": "app.operators.agent_jobs.create_job",
}
FOUR = ["create_agent", "create_workflow", "execute_workflow", "run_agent_task"]


class _State:
    def __init__(self, pending, *, drop_marker=False):
        self.s = {"pending_task": pending}
        self.drop_marker = drop_marker

    async def get_task_state(self, cid, org, client=None, strict=False):
        return {k: dict(v) if isinstance(v, dict) else v for k, v in self.s.items()}

    async def update_task_state(self, cid, org, update, client=None):
        pending = update.get("pending_task") or {}
        if self.drop_marker and "main_call_started_at" in pending:
            return  # the write was silently dropped
        self.s.update(update)


class _Jobs:
    def __init__(self, rows, fail):
        self.rows, self.fail = rows, fail

    def __getattr__(self, name):
        return lambda *a, **k: self

    def execute(self):
        if self.fail:
            raise RuntimeError("read failed")
        return MagicMock(data=self.rows)


def _expired(task_type, **extra):
    claimed = (datetime.now(UTC) - timedelta(minutes=20)).isoformat()
    return {
        "type": task_type,
        "status": "executing",
        "params": PARAMS[task_type],
        "claimed_at": claimed,
        **extra,
    }


async def _yes(svc, task_type, *, client=None, main_result=None):
    seen = {}

    def main(*args, **kwargs):
        seen["marker"] = svc._state.s["pending_task"].get("main_call_started_at")
        raise RuntimeError("stop after the main call")

    if task_type == "run_agent_task":

        async def main_async(*args, **kwargs):
            return main(*args, **kwargs)

        target = main_async
    else:
        target = MagicMock(side_effect=main)
    with (
        patch(MAIN_CALL[task_type], new=target),
        patch("app.workflows.audit.write_audit_event"),
        patch("app.services.conversation_write_guard.assert_org_write_allowed"),
        patch("app.services.execution_outcome.finalize_execution_outcome"),
        patch.object(svc, "_record_learning_outcome"),
    ):
        result = await svc.execute_task(
            org_id=ORG,
            user_id=USER,
            conversation_id=CID,
            task_type=task_type,
            clarified=PARAMS[task_type],
            client=client or MagicMock(),
            classification={},
        )
    return result, seen


def _service(pending, **kw):
    svc = ConversationalExecutionService()
    svc._state = _State(pending, **kw)
    return svc


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", FOUR)
async def test_expired_claim_with_a_started_marker_does_not_rerun(task_type):
    svc = _service(
        _expired(task_type, main_call_started_at="2026-12-19T00:00:00+00:00")
    )
    result, seen = await _yes(svc, task_type)
    assert "marker" not in seen  # the main call did not run again
    assert result.error_code == "OUTCOME_UNCERTAIN" and not result.success
    assert svc._state.s["pending_task"]["status"] == "executing"


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", FOUR)
async def test_expired_claim_without_a_marker_reruns(task_type):
    svc = _service(_expired(task_type))
    _, seen = await _yes(svc, task_type)
    assert seen.get("marker")  # re-ran, and recorded the marker first


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", FOUR)
async def test_main_call_runs_only_after_the_marker_is_durable(task_type):
    svc = _service(
        {"type": task_type, "status": "awaiting_confirm", "params": PARAMS[task_type]}
    )
    _, seen = await _yes(svc, task_type)
    assert seen.get("marker")


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", FOUR)
async def test_unconfirmed_marker_means_nothing_runs_and_the_task_is_released(
    task_type,
):
    svc = _service(
        {"type": task_type, "status": "awaiting_confirm", "params": PARAMS[task_type]},
        drop_marker=True,
    )
    result, seen = await _yes(svc, task_type)
    assert "marker" not in seen
    assert result.error_code == "EXECUTION_NOT_STARTED"
    assert svc._state.s["pending_task"]["status"] == "awaiting_confirm"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rows", "fail", "reruns"),
    [([{"id": "job-1"}], False, False), ([], True, False), ([], False, True)],
    ids=["job_exists", "read_fails", "no_job"],
)
async def test_expired_assignment_claim_reads_its_jobs_before_rerunning(
    rows, fail, reruns
):
    svc = _service(_expired("create_assignment"))
    client = MagicMock()
    client.table.side_effect = lambda name: _Jobs(rows, fail)
    result, seen = await _yes(svc, "create_assignment", client=client)
    assert ("marker" in seen) is reruns
    if not reruns:
        assert result.error_code == "OUTCOME_UNCERTAIN"
        assert svc._state.s["pending_task"]["status"] == "executing"
