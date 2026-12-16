from __future__ import annotations

import pytest

from app.services.plan_resolution_service import (
    PlanResolutionMode,
    PlanResolutionRequest,
    resolve_plan,
)


def test_resolve_plan_runtime_default():
    resolved = resolve_plan(
        PlanResolutionRequest(
            surface="operator",
            task_text="Analyze sync failures",
            agent={"id": "agent-1", "name": "Ops"},
        )
    )
    assert resolved.mode == PlanResolutionMode.GENERATE_AT_RUNTIME
    assert resolved.task_text == "Analyze sync failures"
    assert resolved.metadata["planSource"] == "runtime"


def test_resolve_plan_swarm_subtask():
    resolved = resolve_plan(
        PlanResolutionRequest(
            surface="swarm",
            task_text="ignored",
            agent={"id": "agent-2", "name": "Analyst"},
            subtask_spec={
                "task": "Review connector latency",
                "objective": "Reduce downtime",
                "scopedTools": [{"name": "assistant_connector_status"}],
                "subtaskId": "sub-1",
            },
        )
    )
    assert resolved.mode == PlanResolutionMode.RESOLVE_EXISTING
    assert "Reduce downtime" in resolved.task_text
    assert "Review connector latency" in resolved.task_text
    assert resolved.permitted_tools == ["__exact_agent_tool_scope__", "assistant_connector_status"]
    assert resolved.metadata["planSource"] == "swarm_subtask"


def test_resolve_plan_swarm_subtask_connector_type():
    resolved = resolve_plan(
        PlanResolutionRequest(
            surface="swarm",
            task_text="ignored",
            agent={"id": "agent-2", "name": "Analyst"},
            subtask_spec={
                "task": "Search CRM contacts",
                "scopedTools": [{"connectorType": "hubspot", "action": "search_contacts"}],
            },
        )
    )
    assert "hubspot" not in resolved.permitted_tools
    assert "hubspot_search_contacts" in resolved.permitted_tools
    assert "hubspot_update_contact" not in resolved.permitted_tools


def test_resolve_plan_workflow_step():
    resolved = resolve_plan(
        PlanResolutionRequest(
            surface="workflow",
            task_text="fallback",
            agent={"id": "agent-3"},
            existing_plan={
                "task": "Send follow-up email",
                "step_id": "step-email",
                "step_type": "agent",
                "permittedTools": ["email_send"],
            },
            step_outputs={"step-1": {"summary": "Lead scored"}},
        )
    )
    assert resolved.mode == PlanResolutionMode.RESOLVE_EXISTING
    assert resolved.task_text == "Send follow-up email"
    assert resolved.permitted_tools == ["email_send"]
    assert resolved.upstream_context == {"step_outputs": {"step-1": {"summary": "Lead scored"}}}


@pytest.mark.asyncio
async def test_delegation_cannot_expand_agent_scope_or_admit_unlisted_tools():
    from app.services.tool_registry import get_tool_registry
    registry = get_tool_registry()
    resolved = resolve_plan(PlanResolutionRequest(surface="swarm", task_text="Read",
        agent={"systems": ["Slack"]}, subtask_spec={"task": "Read",
            "scopedTools": [{"connectorType": "hubspot", "action": "search_contacts"}]}))
    assert resolved.permitted_tools == [registry.EXACT_SCOPE]
    assert await registry.get_available_tools("tenant", resolved.permitted_tools, ["hubspot", "slack"]) == []
    empty = resolve_plan(PlanResolutionRequest(surface="swarm", task_text="Reason",
        subtask_spec={"task": "Reason", "scopedTools": []}))
    assert empty.permitted_tools == [registry.EXACT_SCOPE]
    exact = resolve_plan(PlanResolutionRequest(surface="swarm", task_text="Read",
        subtask_spec={"task": "Read", "scopedTools": [{"connectorType": "hubspot", "action": "search_contacts"}]}))
    assert registry._permitted(registry.get_spec("hubspot_search_contacts"), exact.permitted_tools)
    assert not registry._permitted(registry.get_spec("assistant_connector_status"), exact.permitted_tools)
