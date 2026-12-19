"""Two confirmations cannot both claim the same pending task.

execute_task reads the pending task, then claims it. The claim is saved only if
the stored pending task is still the one this turn read (same status, claim
time and start marker), and is confirmed by a strict re-read before anything
runs. A confirmation that loses the race replies "already running" and does not
run the main call; a claim that cannot be confirmed runs nothing.
"""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services.conversation_state_service import ConversationStateService
from app.services.conversational_execution_service import ConversationalExecutionService
from tests.services.fake_supabase_db import FakeSupabaseDB

ORG, USER, CID = "org-1", "user-1", "conv-1"
SETTINGS = SimpleNamespace(
    supabase_url="https://test.supabase.co",
    supabase_anon_key="anon-test",
    supabase_service_role_key="service-role-test",
)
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
ALL = list(PARAMS)


class _State:
    """Stored state; ``rival`` lands just before this turn's first write."""

    def __init__(self, pending, *, rival=None, drop_claim=False, strict_read_fails=False):
        self.s = {"pending_task": pending}
        self.rival = rival
        self.drop_claim = drop_claim
        self.strict_read_fails = strict_read_fails

    def _rival_lands(self):
        if self.rival is not None:
            self.s["pending_task"], self.rival = self.rival, None

    async def get_task_state(self, cid, org, client=None, strict=False):
        if strict and self.strict_read_fails:
            raise RuntimeError("read failed")
        return deepcopy(self.s)

    async def update_task_state(self, cid, org, update, client=None):
        self._rival_lands()
        self.s.update(update)

    async def update_task_state_from(self, cid, org, build_patch, client=None):
        self._rival_lands()
        patch_ = build_patch(deepcopy(self.s))
        if patch_ and not self.drop_claim:
            self.s.update(patch_)


def _rival_claim(task_type):
    return {
        "type": task_type,
        "status": "executing",
        "params": PARAMS[task_type],
        "claimed_at": datetime.now(UTC).isoformat(),
    }


def _awaiting(task_type):
    return {"type": task_type, "status": "awaiting_confirm", "params": PARAMS[task_type]}


def _expired(task_type):
    return {
        "type": task_type,
        "status": "executing",
        "params": PARAMS[task_type],
        "claimed_at": (datetime.now(UTC) - timedelta(minutes=20)).isoformat(),
    }


async def _yes(svc, task_type, *, client=None):
    calls = []

    def main(*args, **kwargs):
        calls.append(task_type)
        raise RuntimeError("stop after the main call")

    if task_type == "run_agent_task":

        async def target(*args, **kwargs):
            return main(*args, **kwargs)

    else:
        target = MagicMock(side_effect=main)
    jobs = MagicMock()
    jobs.table.return_value.select.return_value.eq.return_value.eq.return_value.contains.return_value.gte.return_value.limit.return_value.execute.return_value = MagicMock(
        data=[]
    )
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
            client=client or jobs,
            classification={},
        )
    return result, calls


def _service(pending, **kw):
    svc = ConversationalExecutionService()
    svc._state = _State(pending, **kw)
    return svc


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", ALL)
async def test_second_confirmation_loses_the_claim_and_does_not_run(task_type):
    rival = _rival_claim(task_type)
    svc = _service(_awaiting(task_type), rival=rival)
    result, calls = await _yes(svc, task_type)
    assert calls == []
    assert not result.success and result.error_code == "WRITE_IN_FLIGHT"
    assert svc._state.s["pending_task"] == rival  # the winner's claim is kept


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", ALL)
async def test_rerun_after_the_lease_loses_to_a_concurrent_rerun(task_type):
    rival = _rival_claim(task_type)
    svc = _service(_expired(task_type), rival=rival)
    result, calls = await _yes(svc, task_type)
    assert calls == []
    assert not result.success and result.error_code == "WRITE_IN_FLIGHT"
    assert svc._state.s["pending_task"] == rival


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", ALL)
async def test_dropped_claim_runs_nothing(task_type):
    svc = _service(_awaiting(task_type), drop_claim=True)
    result, calls = await _yes(svc, task_type)
    assert calls == []
    assert not result.success and result.error_code == "EXECUTION_NOT_STARTED"


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", ALL)
async def test_unconfirmed_claim_runs_nothing(task_type):
    svc = _service(_awaiting(task_type), strict_read_fails=True)
    result, calls = await _yes(svc, task_type)
    assert calls == []
    assert not result.success and result.error_code == "EXECUTION_NOT_STARTED"


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", ALL)
async def test_uncontested_claim_runs_once(task_type):
    svc = _service(_awaiting(task_type))
    _, calls = await _yes(svc, task_type)
    assert calls == [task_type]


class _RivalReplicaDB(FakeSupabaseDB):
    """Another replica commits its claim just before this turn's first conversations update."""

    def __init__(self, task_state, rival):
        super().__init__()
        self.tables["conversations"] = [{"id": CID, "org_id": ORG, "task_state": task_state}]
        self.rival = rival

    def table(self, name):
        query = super().table(name)
        db, real_execute = self, query.execute

        def execute():
            if name == "conversations" and query._op == "update" and db.rival is not None:
                row = db.tables["conversations"][0]
                stored = deepcopy(row["task_state"])
                stored["pending_task"] = db.rival
                stored["task_revision"] = int(stored.get("task_revision") or 0) + 1
                row["task_state"], db.rival = stored, None
            return real_execute()

        query.execute = execute
        return query


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", ["create_agent", "execute_workflow"])
async def test_real_state_service_fences_a_claim_committed_by_another_replica(task_type):
    rival = _rival_claim(task_type)
    db = _RivalReplicaDB({"pending_task": _awaiting(task_type), "task_revision": 1}, rival)
    svc = ConversationalExecutionService()
    svc._state = ConversationStateService(SETTINGS)
    with patch("app.services.conversation_state_service.get_supabase_client", lambda _s=None: db):
        result, calls = await _yes(svc, task_type, client=db)
    assert calls == []
    assert not result.success and result.error_code == "WRITE_IN_FLIGHT"
    assert db.tables["conversations"][0]["task_state"]["pending_task"]["claimed_at"] == rival["claimed_at"]


@pytest.mark.asyncio
@pytest.mark.parametrize("task_type", ALL)
async def test_task_restaged_with_new_params_is_not_claimed(task_type):
    # Same type and status, new parameters, saved between this turn's read and its claim.
    restaged = {**_awaiting(task_type), "params": {**PARAMS[task_type], "revised": "yes"}}
    svc = _service(_awaiting(task_type), rival=restaged)
    result, calls = await _yes(svc, task_type)
    assert calls == []
    assert not result.success and result.error_code == "EXECUTION_NOT_STARTED"
    assert svc._state.s["pending_task"] == restaged  # the newer draft is kept
