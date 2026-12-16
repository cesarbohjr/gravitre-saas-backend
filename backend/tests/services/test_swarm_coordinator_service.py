"""STA-119: Multi-agent swarm coordinator."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from app.outcome_packs.memory_store import MemoryStore

import asyncio
import pytest

from app.services.swarm_coordinator_service import (
    SwarmCoordinatorError,
    SwarmSubtaskSpec,
    _options_from_subtask_results,
    _swarm_execution_verified,
    _swarm_run_execution_verified,
    aggregate_swarm_run,
    cancel_swarm_run,
    list_swarm_runs,
    run_swarm_subtask_job,
    start_swarm,
)


def _table(select_data: list | None = None) -> MagicMock:
    mock = MagicMock()
    mock.select.return_value = mock
    mock.eq.return_value = mock
    mock.order.return_value = mock
    mock.limit.return_value = mock
    mock.execute.return_value = MagicMock(data=select_data or [])

    insert_mock = MagicMock()
    insert_mock.execute.return_value = MagicMock(data=[])
    mock.insert.return_value = insert_mock

    update_mock = MagicMock()
    update_mock.eq.return_value = update_mock
    update_mock.execute.return_value = MagicMock(data=[])
    mock.update.return_value = update_mock

    return mock


@patch("app.services.swarm_coordinator_service.get_agent")
@pytest.mark.asyncio
async def test_start_swarm_requires_subtasks(mock_get_agent):
    mock_get_agent.return_value = {"id": "parent", "name": "Lead"}
    client = MagicMock()
    with pytest.raises(SwarmCoordinatorError, match="At least one subtask"):
        await start_swarm(
            client,
            org_id="org-1",
            parent_agent_id="parent",
            objective="Evaluate vendor",
            subtasks=[],
            actor_id="user-1",
        )


@patch("app.workers.queue.enqueue_agent_execution_job", new_callable=AsyncMock)
@patch("app.operators.agent_jobs.create_job")
@patch("app.services.swarm_coordinator_service.write_audit_event")
@patch("app.services.swarm_coordinator_service.get_agent")
@pytest.mark.asyncio
async def test_start_swarm_creates_jobs(mock_get_agent, mock_audit, mock_create_job, mock_enqueue):
    mock_get_agent.return_value = {"id": "agent-1", "name": "Analyst", "role": "analyst", "config": {}}
    mock_create_job.return_value = {"id": "job-1"}

    swarm_row = {
        "id": "swarm-1",
        "org_id": "org-1",
        "parent_agent_id": "parent",
        "objective": "Evaluate vendor",
        "status": "running",
        "decision_method": "majority_vote",
        "created_at": "2026-06-08T00:00:00+00:00",
        "updated_at": "2026-06-08T00:00:00+00:00",
    }
    subtask_row = {
        "id": "sub-1",
        "swarm_run_id": "swarm-1",
        "org_id": "org-1",
        "agent_id": "agent-1",
        "task_prompt": "Check pricing",
        "scoped_tools": [{"connectorType": "hubspot", "action": "search_contacts"}],
        "sort_order": 0,
        "status": "queued",
        "created_at": "2026-06-08T00:00:00+00:00",
    }
    runs = _table([])
    runs.insert.return_value.execute.return_value = MagicMock(data=[{**swarm_row, "status": "pending"}])
    runs.update.return_value.execute.return_value = MagicMock(data=[swarm_row])
    subtasks = _table([])
    subtasks.insert.return_value.execute.return_value = MagicMock(data=[subtask_row])
    subtasks.update.return_value.execute.return_value = MagicMock(
        data=[{**subtask_row, "agent_job_id": "job-1"}]
    )

    client = MagicMock()

    def table(name):
        if name == "agent_swarm_runs":
            return runs
        if name == "agent_swarm_subtasks":
            return subtasks
        staged = _table([])
        staged.update.return_value.execute.return_value = MagicMock(data=[{"id": "job-1"}])
        return staged

    client.table.side_effect = table

    result = await start_swarm(
        client,
        org_id="org-1",
        parent_agent_id="parent",
        objective="Evaluate vendor",
        subtasks=[
            SwarmSubtaskSpec(
                agentId="agent-1",
                task="Check pricing",
                scopedTools=[{"connectorType": "hubspot", "action": "search_contacts"}],
            )
        ],
        actor_id="user-1",
    )

    assert result["status"] == "running"
    assert len(result["subtasks"]) == 1
    assert result["subtasks"][0]["agentJobId"] == "job-1"
    mock_audit.assert_called_once()


def test_options_from_subtask_results():
    subtasks = [
        {
            "sort_order": 0,
            "task_prompt": "Check pricing",
            "result": {"recommendedAction": "approve vendor", "summary": "Looks good"},
        },
        {
            "sort_order": 1,
            "task_prompt": "Check legal",
            "result": {"summary": "Needs review"},
        },
    ]
    options = _options_from_subtask_results(subtasks)
    assert options[0] == "approve vendor"
    assert "Needs review" in options[1]


@patch("app.services.swarm_coordinator_service.emit_notification")
@patch("app.services.swarm_coordinator_service.get_council_service")
@patch("app.services.swarm_coordinator_service.write_audit_event")
@pytest.mark.asyncio
async def test_aggregate_swarm_run_uses_council(
    mock_audit, mock_get_council, mock_notify
):
    swarm = {
        "id": "swarm-1",
        "org_id": "org-1",
        "objective": "Pick vendor",
        "status": "running",
        "decision_method": "majority_vote",
        "created_by": "user-1",
    }
    subtasks = [
        {
            "id": "sub-1",
            "swarm_run_id": "swarm-1",
            "agent_id": "agent-1",
            "task_prompt": "Pricing",
            "status": "completed",
            "sort_order": 0,
            "result": {"recommendedAction": "approve", "summary": "Good pricing"},
        }
    ]
    runs = _table([swarm])
    runs.update.return_value.execute.return_value = MagicMock(
        data=[
            {
                **swarm,
                "status": "completed",
                "final_recommendation": "approve",
                "final_confidence": 0.9,
                "aggregate_result": {},
            }
        ]
    )
    subtasks_table = _table(subtasks)

    council = MagicMock()
    mock_session = MagicMock()
    mock_session.id = "council-1"
    mock_session.final_recommendation = "approve"
    mock_session.final_confidence = 0.9
    mock_session.dissenting_opinions = []
    mock_session.debate_rounds = []
    council.start_council = AsyncMock(return_value=mock_session)
    mock_get_council.return_value = council

    client = MagicMock()
    client.table.side_effect = lambda name: runs if name == "agent_swarm_runs" else subtasks_table

    with patch("app.services.swarm_coordinator_service.get_agent", return_value={"name": "A", "role": "analyst"}):
        result = await aggregate_swarm_run(client, "org-1", "swarm-1")

    assert result["status"] == "completed"
    assert result["finalRecommendation"] == "approve"
    council.start_council.assert_awaited_once()
    mock_audit.assert_called_once()
    mock_notify.assert_called_once()


@patch("app.services.swarm_coordinator_service.get_council_service")
@patch("app.services.swarm_coordinator_service.write_audit_event")
@pytest.mark.asyncio
async def test_aggregate_swarm_run_rejects_fresh_aggregating(mock_audit, mock_get_council):
    swarm = {
        "id": "swarm-1",
        "org_id": "org-1",
        "objective": "Pick vendor",
        "status": "aggregating",
        "decision_method": "majority_vote",
        "created_by": "user-1",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    runs = _table([swarm])
    client = MagicMock()
    client.table.side_effect = lambda name: runs if name == "agent_swarm_runs" else _table([])

    with pytest.raises(SwarmCoordinatorError, match="already aggregating"):
        await aggregate_swarm_run(client, "org-1", "swarm-1")

    mock_get_council.assert_not_called()


@patch("app.services.swarm_coordinator_service.get_council_service")
@patch("app.services.swarm_coordinator_service.write_audit_event")
@pytest.mark.asyncio
async def test_aggregate_swarm_run_retries_stale_aggregating(mock_audit, mock_get_council):
    stale_ts = (datetime.now(timezone.utc) - timedelta(seconds=240)).isoformat()
    swarm = {
        "id": "swarm-1",
        "org_id": "org-1",
        "objective": "Pick vendor",
        "status": "aggregating",
        "decision_method": "majority_vote",
        "created_by": "user-1",
        "updated_at": stale_ts,
    }
    subtasks = [
        {
            "id": "sub-1",
            "swarm_run_id": "swarm-1",
            "agent_id": "agent-1",
            "task_prompt": "Pricing",
            "status": "completed",
            "sort_order": 0,
            "result": {"recommendedAction": "approve", "summary": "Good pricing"},
        }
    ]
    runs = _table([swarm])
    runs.update.return_value.execute.return_value = MagicMock(
        data=[
            {
                **swarm,
                "status": "completed",
                "final_recommendation": "approve",
                "final_confidence": 0.9,
                "aggregate_result": {},
            }
        ]
    )
    subtasks_table = _table(subtasks)

    council = MagicMock()
    mock_session = MagicMock()
    mock_session.id = "council-1"
    mock_session.final_recommendation = "approve"
    mock_session.final_confidence = 0.9
    mock_session.dissenting_opinions = []
    mock_session.debate_rounds = []
    council.start_council = AsyncMock(return_value=mock_session)
    mock_get_council.return_value = council

    client = MagicMock()
    client.table.side_effect = lambda name: runs if name == "agent_swarm_runs" else subtasks_table

    with patch("app.services.swarm_coordinator_service.get_agent", return_value={"name": "A", "role": "analyst"}):
        result = await aggregate_swarm_run(client, "org-1", "swarm-1")

    assert result["status"] == "completed"
    council.start_council.assert_awaited_once()


@patch("app.services.swarm_coordinator_service.get_council_service")
@patch("app.services.swarm_coordinator_service.write_audit_event")
@pytest.mark.asyncio
async def test_aggregate_swarm_run_marks_failed_when_council_raises(mock_audit, mock_get_council):
    swarm = {
        "id": "swarm-1",
        "org_id": "org-1",
        "objective": "Pick vendor",
        "status": "running",
        "decision_method": "majority_vote",
        "created_by": "user-1",
    }
    subtasks = [
        {
            "id": "sub-1",
            "swarm_run_id": "swarm-1",
            "agent_id": "agent-1",
            "task_prompt": "Pricing",
            "status": "completed",
            "sort_order": 0,
            "result": {"recommendedAction": "approve", "summary": "Good pricing"},
        }
    ]
    runs = _table([swarm])
    runs.update.return_value.execute.return_value = MagicMock(
        data=[{**swarm, "status": "failed", "error_message": "council timeout"}]
    )
    subtasks_table = _table(subtasks)

    council = MagicMock()
    council.start_council = AsyncMock(side_effect=RuntimeError("council boom"))
    mock_get_council.return_value = council

    client = MagicMock()
    client.table.side_effect = lambda name: runs if name == "agent_swarm_runs" else subtasks_table

    with patch("app.services.swarm_coordinator_service.get_agent", return_value={"name": "A", "role": "analyst"}):
        with pytest.raises(SwarmCoordinatorError, match="council aggregation failed"):
            await aggregate_swarm_run(client, "org-1", "swarm-1")

    failed_update = runs.update.call_args_list[-1]
    assert failed_update[0][0]["status"] == "failed"


@patch("app.services.swarm_coordinator_service.get_council_service")
@patch("app.services.swarm_coordinator_service.write_audit_event")
@pytest.mark.asyncio
async def test_aggregate_swarm_run_marks_failed_when_council_times_out(mock_audit, mock_get_council):
    swarm = {
        "id": "swarm-1",
        "org_id": "org-1",
        "objective": "Pick vendor",
        "status": "running",
        "decision_method": "majority_vote",
        "created_by": "user-1",
    }
    subtasks = [
        {
            "id": "sub-1",
            "swarm_run_id": "swarm-1",
            "agent_id": "agent-1",
            "task_prompt": "Pricing",
            "status": "completed",
            "sort_order": 0,
            "result": {"recommendedAction": "approve", "summary": "Good pricing"},
        }
    ]
    runs = _table([swarm])
    runs.update.return_value.execute.return_value = MagicMock(
        data=[{**swarm, "status": "failed", "error_message": "timed out"}]
    )
    subtasks_table = _table(subtasks)

    council = MagicMock()

    async def _slow_council(*args, **kwargs):
        await asyncio.sleep(999)

    council.start_council = _slow_council
    mock_get_council.return_value = council

    client = MagicMock()
    client.table.side_effect = lambda name: runs if name == "agent_swarm_runs" else subtasks_table

    with patch("app.services.swarm_coordinator_service.get_agent", return_value={"name": "A", "role": "analyst"}):
        with patch(
            "app.services.swarm_coordinator_service.COUNCIL_AGGREGATE_TIMEOUT_SECONDS",
            0.01,
        ):
            with pytest.raises(SwarmCoordinatorError, match="timed out"):
                await aggregate_swarm_run(client, "org-1", "swarm-1")


@patch("app.services.agent_interrupt_service.request_interrupt")
@patch("app.services.swarm_coordinator_service.write_audit_event")
def test_cancel_swarm_run(mock_audit, mock_interrupt):
    swarm = {
        "id": "swarm-1",
        "org_id": "org-1",
        "status": "running",
        "objective": "Test",
        "decision_method": "majority_vote",
        "created_at": "2026-06-08T00:00:00+00:00",
        "updated_at": "2026-06-08T00:00:00+00:00",
    }
    subtasks = [
        {
            "id": "sub-1",
            "swarm_run_id": "swarm-1",
            "agent_id": "agent-1",
            "task_prompt": "Do work",
            "status": "queued",
            "agent_job_id": "job-1",
            "sort_order": 0,
            "scoped_tools": [],
        }
    ]
    runs = _table([swarm])
    cancelled_swarm = {**swarm, "status": "cancelled", "completed_at": "2026-06-08T01:00:00+00:00"}
    runs.execute.side_effect = [
        MagicMock(data=[swarm]),
        MagicMock(data=[cancelled_swarm]),
    ]
    runs.update.return_value.execute.return_value = MagicMock(data=[cancelled_swarm])
    subtasks_table = _table(subtasks)
    subtasks_table.update.return_value.execute.return_value = MagicMock(data=[{**subtasks[0], "status": "cancelled"}])

    client = MagicMock()
    client.table.side_effect = lambda name: runs if name == "agent_swarm_runs" else subtasks_table

    result = cancel_swarm_run(client, "org-1", "swarm-1", "user-1")
    assert result["status"] == "cancelled"
    mock_interrupt.assert_called_once()
    mock_audit.assert_called_once()


def test_swarm_execution_verified_requires_successful_tool_calls():
    scoped = [{"connectorType": "hubspot", "action": "search_contacts"}]
    assert _swarm_execution_verified(scoped, []) is False
    read = {"result": {"success": True, "action": "hubspot.contacts.search"}}
    assert _swarm_execution_verified(scoped, [read]) is True
    assert _swarm_execution_verified([], [read]) is False
    # An unproven write is execution, not verification.
    write = {"result": {"success": True, "action": "hubspot.contacts.update"}}
    assert _swarm_execution_verified(scoped, [read, write]) is False


def test_swarm_run_execution_verified_all_scoped_subtasks():
    subtasks = [
        {"scoped_tools": [{"connectorType": "hubspot"}], "execution_verified": True},
        {"scoped_tools": [], "execution_verified": False},
        {"scoped_tools": [{"connectorType": "slack"}], "execution_verified": True},
    ]
    assert _swarm_run_execution_verified(subtasks) is True
    subtasks[2]["execution_verified"] = False
    assert _swarm_run_execution_verified(subtasks) is False


@patch("app.operators.agent_intelligence.AgentIntelligence")
@patch("app.operators.agent_intelligence.resolve_agent_record")
@patch("app.workflows.repository.get_supabase_client")
@pytest.mark.asyncio
async def test_run_swarm_subtask_job_uses_execution_core(mock_client, mock_resolve, mock_intel_cls):
    db = MemoryStore()
    db.tables["agent_swarm_runs"] = [{"id": "swarm-1", "org_id": "org-1", "status": "running",
                                     "objective": "Evaluate vendor"}]
    db.tables["agent_swarm_subtasks"] = [{"id": "sub-1", "org_id": "org-1", "swarm_run_id": "swarm-1",
        "agent_job_id": "job-1", "agent_id": "agent-1", "status": "queued", "task_prompt": "Check pricing",
        "scoped_tools": [{"connectorType": "hubspot", "action": "search_contacts"}]}]
    mock_client.return_value = db
    mock_resolve.return_value = {"id": "agent-1", "name": "Analyst"}
    agent_result = MagicMock()
    agent_result.summary = "Pricing looks competitive"
    agent_result.answer = "Vendor pricing is within budget"
    agent_result.recommended_actions = ["approve vendor"]
    agent_result.confidence = 82
    agent_result.tool_calls = [{"tool": "hubspot_search_contacts", "result": {"success": True}}]
    agent_result.react_status = "completed"
    agent_result.execution_verified = True
    agent_result.outcome_verified = True
    agent_result.outcome = {}
    agent_result.error = None
    agent_result.execution_mode = "tools_executed"
    agent_result.tool_call_count = 1
    agent_result.tools_available = 1
    mock_intel_cls.return_value.execute_task = AsyncMock(return_value=agent_result)

    job = {
        "id": "job-1",
        "org_id": "org-1",
        "kind": "swarm_subtask",
        "environment": "sandbox",
        "status": "running",
        "created_by": "user-1",
        "payload": {
            "agentId": "agent-1",
            "task": "Check pricing",
            "objective": "Evaluate vendor",
            "scopedTools": [{"connectorType": "hubspot", "action": "search_contacts"}],
            "subtaskId": "sub-1",
            "swarmRunId": "swarm-1",
        },
    }

    db.tables["agent_jobs"] = [job]
    with patch("app.operators.agent_jobs._assert_job_runnable"):
        result = await run_swarm_subtask_job(MagicMock(), job)

    assert result["executionVerified"] is True
    assert result["executionMode"] == "tools_executed"
    assert result["toolCallCount"] == 1
    assert result["recommendedAction"] == "approve vendor"
    mock_intel_cls.return_value.execute_task.assert_awaited_once()
    call_kwargs = mock_intel_cls.return_value.execute_task.await_args.kwargs
    assert call_kwargs["environment_name"] == "sandbox"
    assert call_kwargs["parameters"]["surface"] == "swarm"
    assert call_kwargs["parameters"]["subtask_spec"]["scopedTools"][0]["connectorType"] == "hubspot"


def _swarm_row(run_id: str) -> dict:
    return {
        "id": run_id,
        "org_id": "org-1",
        "status": "completed",
        "objective": f"Question {run_id}",
        "decision_method": "majority_vote",
        "created_at": "2026-10-09T00:00:00+00:00",
        "updated_at": "2026-10-09T00:00:00+00:00",
    }


def _subtask_row(sub_id: str, run_id: str, agent_id: str, order: int) -> dict:
    return {
        "id": sub_id,
        "swarm_run_id": run_id,
        "agent_id": agent_id,
        "task_prompt": "Weigh in",
        "status": "completed",
        "sort_order": order,
        "scoped_tools": [],
    }


def test_list_swarm_runs_includes_each_runs_participants_in_one_read():
    runs = _table([_swarm_row("run-1"), _swarm_row("run-2")])
    subtasks_table = _table(
        [
            _subtask_row("s1", "run-1", "agent-a", 0),
            _subtask_row("s2", "run-1", "agent-b", 1),
            _subtask_row("s3", "run-2", "agent-c", 0),
        ]
    )
    subtasks_table.in_.return_value = subtasks_table
    client = MagicMock()
    client.table.side_effect = lambda name: runs if name == "agent_swarm_runs" else subtasks_table

    result = list_swarm_runs(client, "org-1", limit=30)

    assert [len(r["subtasks"]) for r in result] == [2, 1]
    assert [s["agentId"] for s in result[0]["subtasks"]] == ["agent-a", "agent-b"]
    subtasks_table.in_.assert_called_once_with("swarm_run_id", ["run-1", "run-2"])


def test_list_swarm_runs_still_lists_runs_when_participants_fail_to_load():
    runs = _table([_swarm_row("run-1")])
    subtasks_table = _table([])
    subtasks_table.in_.side_effect = RuntimeError("boom")
    client = MagicMock()
    client.table.side_effect = lambda name: runs if name == "agent_swarm_runs" else subtasks_table

    result = list_swarm_runs(client, "org-1")

    assert result[0]["id"] == "run-1"
    assert result[0]["subtasks"] == []


def _durable_swarm():
    db = MemoryStore()
    parent = {"id": "run", "org_id": "tenant", "status": "running", "objective": "Compare",
              "decision_method": "majority_vote", "updated_at": datetime.now(timezone.utc).isoformat()}
    child = {"id": "child", "org_id": "tenant", "swarm_run_id": "run", "agent_id": "agent",
             "agent_job_id": "job", "task_prompt": "Analyze", "status": "queued", "scoped_tools": []}
    job = {"id": "job", "org_id": "tenant", "kind": "swarm_subtask", "status": "completed",
           "payload": {"subtaskId": "child", "swarmRunId": "run", "agentId": "agent"},
           "result": {"executionMode": "tools_executed", "reactStatus": "completed", "executionVerified": True}}
    db.tables.update(agent_swarm_runs=[parent], agent_swarm_subtasks=[child], agent_jobs=[job])
    return db, job


def test_foreign_wrong_job_and_cancelled_child_never_accept_late_completion():
    from app.services.swarm_coordinator_service import _sync_subtask_from_job
    db, job = _durable_swarm()
    assert _sync_subtask_from_job(db, {**job, "org_id": "other"}) is None
    assert _sync_subtask_from_job(db, {**job, "id": "other"}) is None
    assert db.rows("agent_swarm_subtasks")[0]["status"] == "queued"
    db.tables["agent_swarm_subtasks"][0]["status"] = "cancelled"
    assert _sync_subtask_from_job(db, job)["status"] == "cancelled"
    assert db.rows("agent_swarm_subtasks")[0].get("execution_verified") is not True


@pytest.mark.asyncio
async def test_council_claim_reconciles_missed_callback_and_cancellation_wins(monkeypatch):
    from app.services import swarm_coordinator_service as coord
    db, _ = _durable_swarm()
    entered = asyncio.Event()
    release = asyncio.Event()
    async def council(**_kwargs):
        entered.set()
        await release.wait()
        return MagicMock(id="council", final_recommendation="recommend", final_confidence=.8,
                         dissenting_opinions=[], debate_rounds=[])
    monkeypatch.setattr(coord, "get_council_service", lambda: MagicMock(start_council=council))
    monkeypatch.setattr(coord, "get_agent", lambda *_: {"name": "agent", "role": "analyst"})
    audit = MagicMock()
    notify = MagicMock()
    monkeypatch.setattr(coord, "write_audit_event", audit)
    monkeypatch.setattr(coord, "emit_notification", notify)
    task = asyncio.create_task(coord.aggregate_swarm_run(db, "tenant", "run"))
    await entered.wait()
    assert db.rows("agent_swarm_subtasks")[0]["status"] == "completed"
    with pytest.raises(SwarmCoordinatorError, match="already aggregating"):
        await coord.aggregate_swarm_run(db, "tenant", "run")
    assert coord.cancel_swarm_run(db, "tenant", "run", "actor")["status"] == "cancelled"
    release.set()
    assert (await task)["status"] == "cancelled"
    assert db.rows("agent_swarm_subtasks")[0]["status"] == "completed"
    notify.assert_not_called()
    assert audit.call_count == 1


@pytest.mark.asyncio
async def test_degraded_child_is_not_a_successful_council_vote(monkeypatch):
    from app.services import swarm_coordinator_service as coord
    db, job = _durable_swarm()
    job["result"]["executionMode"] = "degraded"
    council = MagicMock()
    monkeypatch.setattr(coord, "get_council_service", council)
    result = await coord.aggregate_swarm_run(db, "tenant", "run")
    assert result["status"] == "failed"
    assert result["subtasks"][0]["status"] == "failed"
    council.assert_not_called()


@pytest.mark.asyncio
async def test_staging_all_children_precedes_any_queue_wakeup(monkeypatch):
    from app.services import swarm_coordinator_service as coord
    from app.operators import agent_jobs
    db = MemoryStore()
    monkeypatch.setattr(coord, "get_agent", lambda *_: {"name": "Agent", "status": "active"})
    monkeypatch.setattr(coord, "write_audit_event", lambda *_a, **_kw: None)
    called = []
    async def enqueue(job_id):
        assert len(db.rows("agent_swarm_subtasks")) == 2
        assert all(child.get("agent_job_id") for child in db.rows("agent_swarm_subtasks"))
        assert all(job["status"] == "queued" for job in db.rows("agent_jobs"))
        assert db.rows("agent_swarm_runs")[0]["status"] == "running"
        called.append(job_id)
    monkeypatch.setattr("app.workers.queue.enqueue_agent_execution_job", enqueue)
    result = await coord.start_swarm(db, org_id="tenant", parent_agent_id="parent", objective="compare",
        subtasks=[SwarmSubtaskSpec(agentId="a", task="a"), SwarmSubtaskSpec(agentId="b", task="b")],
        actor_id="actor", environment="sandbox")
    assert len(called) == len(result["subtasks"]) == 2
    assert all(job["max_attempts"] == 1 and job["environment"] == "sandbox" for job in db.rows("agent_jobs"))


def test_each_tool_dispatch_requires_current_parent_and_workspace():
    from app.services.swarm_coordinator_service import swarm_tool_dispatch_allowed
    db, job = _durable_swarm()
    job.update(status="running", environment="sandbox")
    assert swarm_tool_dispatch_allowed(db, "tenant", "job", "sandbox")
    assert not swarm_tool_dispatch_allowed(db, "tenant", "job", "production")
    db.tables["agent_swarm_runs"][0]["status"] = "cancelled"
    assert not swarm_tool_dispatch_allowed(db, "tenant", "job", "sandbox")
