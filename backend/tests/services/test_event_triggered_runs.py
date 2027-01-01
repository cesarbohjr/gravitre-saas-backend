"""Event-triggered runs (webhook, HubSpot, Salesforce, Segment, PagerDuty) follow manual-run governance.

Before 2026-10-07 every event trigger created a run already "approved" with
required_approvals=0, so the canvas write gate blocked each write step: event
workflows could read but never write. They now resolve policy and the write
approval floor, and a workflow with writes opens a pending approval through the
same helper the canonical runner uses.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import app.operators  # noqa: F401
import app.routers.workflows  # noqa: F401

from app.services.event_triggered_runs import start_event_triggered_run

SETTINGS = SimpleNamespace(
    policy_allowed_envs="",
    policy_max_steps=0,
    policy_max_runtime_seconds=0,
    disable_connectors=False,
    event_trigger_use_workflow_queue=False,
)
READ_ONLY = {"schema_version": "v1", "steps": [{"id": "s1", "name": "Note", "type": "noop"}]}
WRITES = {"schema_version": "v1", "steps": [{"id": "s1", "name": "Tell the team", "type": "slack_post_message"}]}


async def _start(definition, *, policy=(0, []), execution=None):
    execution = execution or AsyncMock()
    execution.execute_workflow = AsyncMock(return_value=SimpleNamespace(status="completed"))
    with (
        patch("app.workflows.policy.resolve_policy", return_value=policy),
        patch("app.services.event_triggered_runs.create_execute_run", return_value={"id": "run-1"}) as create,
        patch("app.billing.service.get_plan_for_org", return_value={}),
        patch(
            "app.routers.workflows._open_pending_approval_run",
            return_value={"run_id": "run-p", "status": "pending_approval"},
        ) as pending,
    ):
        out = await start_event_triggered_run(
            SETTINGS,
            MagicMock(),
            org_id="org-1",
            workflow_id="wf-1",
            definition=definition,
            parameters={"event": "x"},
            actor_id="user-1",
            trigger_type="webhook",
            source="webhook_trigger",
            execution_service=execution,
        )
    return out, create, pending, execution


@pytest.mark.asyncio
async def test_read_only_event_workflow_runs_immediately():
    out, create, pending, execution = await _start(READ_ONLY)
    assert out == {"workflow_id": "wf-1", "run_id": "run-1", "status": "completed"}
    pending.assert_not_called()
    execution.execute_workflow.assert_awaited_once()


@pytest.mark.asyncio
async def test_event_workflow_with_writes_waits_for_approval_instead_of_failing():
    out, create, pending, execution = await _start(WRITES)
    assert out["status"] == "pending_approval" and out["run_id"] == "run-p"
    kwargs = pending.call_args.kwargs
    assert kwargs["required_approvals"] == 1 and kwargs["approval_floor_applied"] is True
    assert kwargs["trigger_type"] == "webhook"
    create.assert_not_called()
    execution.execute_workflow.assert_not_called()


@pytest.mark.asyncio
async def test_org_policy_requiring_approval_is_honoured_for_events():
    out, _, pending, execution = await _start(READ_ONLY, policy=(2, ["admin"]))
    assert out["status"] == "pending_approval"
    assert pending.call_args.kwargs["required_approvals"] == 2
    execution.execute_workflow.assert_not_called()


@pytest.mark.asyncio
async def test_policy_resolution_failure_fails_closed():
    from app.workflows.policy import PolicyResolutionError

    with patch("app.workflows.policy.resolve_policy", side_effect=PolicyResolutionError("db down")):
        out = await start_event_triggered_run(
            SETTINGS,
            MagicMock(),
            org_id="org-1",
            workflow_id="wf-1",
            definition=WRITES,
            parameters={},
            actor_id="user-1",
            trigger_type="hubspot",
            source="hubspot_trigger",
            execution_service=AsyncMock(),
        )
    assert out["status"] == "failed"


HIGH_RISK = {"schema_version": "v1", "steps": [
    {"id": "s1", "name": "Delete the contact", "type": "invoke_tool", "config": {"action": "hubspot.contacts.delete"}}]}


@pytest.mark.asyncio
@pytest.mark.parametrize(("rule_on", "expected"), [(True, 2), (False, 1)])
async def test_the_high_risk_two_approval_rule_applies_to_event_runs(rule_on, expected):
    """Nexus N4 review N1: event runs opened with one approval although the org requires two for a
    high-risk step, as manual and scheduled runs do; the dispatch fence then refused every write."""
    with patch("app.services.org_approval_rules.load_approval_rules",
               return_value=SimpleNamespace(two_approvals_high_risk=rule_on)):
        out, create, pending, _ = await _start(HIGH_RISK)
    assert out["status"] == "pending_approval"
    assert pending.call_args.kwargs["required_approvals"] == expected
    create.assert_not_called()


def _published(definition, version="version-1"):
    return patch("app.services.event_triggered_runs.get_active_workflow_version", return_value={"id": version, "definition": definition})


@pytest.mark.asyncio
async def test_an_event_runs_the_published_version_and_not_what_was_saved_last():
    """Restoring an older version, or saving without publishing, used to leave events on the last save."""
    with _published(READ_ONLY):
        out, create, pending, execution = await _start(WRITES)
    pending.assert_not_called()  # The saved draft writes, and would have asked for approval.
    assert out["status"] == "completed"
    assert create.call_args.kwargs["definition_snapshot"] == READ_ONLY and create.call_args.kwargs["workflow_version_id"] == "version-1"
    assert execution.execute_workflow.await_args.kwargs["definition"] == READ_ONLY

    with _published(WRITES, "version-2"):
        out, create, pending, _ = await _start(READ_ONLY)
    create.assert_not_called()  # And a draft without writes can't take the approval away.
    assert out["status"] == "pending_approval"
    assert pending.call_args.kwargs["definition"] == WRITES and pending.call_args.kwargs["workflow_version_id"] == "version-2"


@pytest.mark.asyncio
@pytest.mark.parametrize("nothing", [{}, None, {"schema_version": "v1", "steps": []}, {"steps": [], "graph": {"nodes": [], "edges": []}}])
async def test_a_published_version_without_steps_starts_nothing(nothing):
    with _published(nothing):
        out, create, pending, _ = await _start(WRITES)
    assert out == {"workflow_id": "wf-1", "status": "skipped", "reason": "published_version_empty"}
    create.assert_not_called()
    pending.assert_not_called()


@pytest.mark.asyncio
async def test_when_the_published_version_cannot_be_read_nothing_starts_and_the_sender_may_try_again():
    with patch("app.services.event_triggered_runs.get_active_workflow_version", side_effect=RuntimeError("database down")):
        out, create, pending, _ = await _start(READ_ONLY)
    assert out["status"] == "failed" and out["retryable"] is True and "database" not in str(out)
    create.assert_not_called()
    pending.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("has_versions, expected", [(False, "completed"), (True, "skipped")])
async def test_without_a_published_version_only_a_workflow_with_no_versions_at_all_runs(has_versions, expected):
    """Saving in Staging alone makes a Staging version and changes the last save. An event used to run that in Production."""
    with (patch("app.services.event_triggered_runs.get_active_workflow_version", return_value=None),
          patch("app.services.event_triggered_runs._has_a_version", return_value=has_versions)):
        out, create, _, _ = await _start(READ_ONLY)
    assert out["status"] == expected
    if has_versions:
        assert out["reason"] == "not_published_in_this_environment"
        create.assert_not_called()
    else:
        assert create.call_args.kwargs["workflow_version_id"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("published, ran", [({"default": "old"}, "old"), ({"production": "new", "default": "old"}, "new"), ({"staging": "test"}, None)])
async def test_a_version_published_under_the_old_name_for_production_runs(published, ran):
    def active(_client, _org, _workflow, environment):
        return {"id": published[environment], "definition": READ_ONLY} if environment in published else None

    with (patch("app.services.event_triggered_runs.get_active_workflow_version", side_effect=active),
          patch("app.services.event_triggered_runs._has_a_version", return_value=True)):
        out, create, _, _ = await _start(WRITES)
    if ran:
        assert out["status"] == "completed" and create.call_args.kwargs["workflow_version_id"] == ran
    else:
        assert out["reason"] == "not_published_in_this_environment"


@pytest.mark.asyncio
async def test_a_version_published_while_a_run_waits_does_not_change_that_run():
    """The waiting run holds v1. When it continues, it reads its own copy; the workflow's versions and last save aren't asked."""
    from app.services.execution_service import ExecutionService

    asked, client = [], MagicMock()
    row = {"definition_snapshot": READ_ONLY, "triggered_by": "user-1", "environment": "production"}

    def table(name):
        asked.append(name)
        found = MagicMock()
        found.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = (
            [row] if name == "workflow_runs" else [{"id": "version-2", "definition": WRITES}])
        return found

    client.table.side_effect = table
    with (patch("app.services.execution_service.get_supabase_client", return_value=client),
          patch("app.services.execution_service.execute_workflow_steps", return_value=("completed", [], [], False)) as ran):
        await ExecutionService().execute_workflow(org_id="org-1", workflow_id="wf-1", run_id="run-1", user_id="user-1")
    assert [step["type"] for step in ran.call_args.args[4]["steps"]] == ["noop"] and set(asked) == {"workflow_runs"}


CANVAS = [{"id": "n1", "node_type": "agent", "config": {"agent_id": "00000000-0000-4000-8000-000000000001"}},
          {"id": "n2", "node_type": "tool", "config": {"tool_action": "hubspot.contacts.create"}}]


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", [{}, {"schema_version": "v1", "steps": []}])
async def test_steps_that_are_only_on_the_canvas_are_what_is_checked_and_kept_with_the_run(empty):
    with (patch("app.services.event_triggered_runs.get_active_workflow_version", return_value=None),
          patch("app.services.event_triggered_runs._has_a_version", return_value=False),
          patch("app.workflows.definition_resolver.list_workflow_nodes", return_value=CANVAS) as canvas,
          patch("app.workflows.definition_resolver.list_workflow_edges", return_value=[])):
        out, _create, pending, _execution = await _start(empty)
    assert canvas.call_args.args[1:] == ("org-1", "wf-1", "production")  # The environment the event runs in.
    assert out["status"] == "pending_approval"  # Its write is seen, so it waits for a person.
    kept = pending.call_args.kwargs["definition"]
    assert "00000000-0000-4000-8000-000000000001" in str(kept["steps"])


@pytest.mark.asyncio
async def test_when_the_canvas_cannot_be_read_nothing_starts_and_the_sender_may_try_again():
    with (patch("app.services.event_triggered_runs.get_active_workflow_version", return_value=None),
          patch("app.services.event_triggered_runs._has_a_version", return_value=False),
          patch("app.workflows.definition_resolver.list_workflow_nodes", side_effect=RuntimeError)):
        out, create, pending, _execution = await _start({})
    assert out["retryable"] is True and not create.called and not pending.called
