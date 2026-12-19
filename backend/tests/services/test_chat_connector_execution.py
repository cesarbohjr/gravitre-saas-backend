"""Tests for governed chat connector execution."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.chat_connector_execution_service import (
    ChatConnectorExecutionService,
    ConnectorActionPlan,
)
from app.services.conversational_execution_service import ExecutionResult


@pytest.fixture
def connector_service():
    service = ChatConnectorExecutionService()
    service._state = MagicMock()
    service._state.update_task_state = AsyncMock()
    service._state.update_task_state_from = AsyncMock()
    service._state.get_task_state = AsyncMock(
        return_value={
            "clarified_params": {},
            "pending_task": None,
            "completed_steps": [],
        }
    )
    return service


def test_is_connector_intent_requires_connector_and_verb(connector_service):
    assert connector_service.is_connector_intent("search hubspot for acme contacts", {}) is True
    assert connector_service.is_connector_intent("hello there", {}) is False
    assert connector_service.is_connector_intent(
        "yes",
        {"pending_task": {"type": "connector_action"}},
    )


def test_plan_slack_send_message(connector_service):
    plan = connector_service.plan_action(
        'Post "Weekly update" to #sales in Slack',
        connected_integrations=["slack"],
        task_state={},
    )
    assert plan is not None
    assert plan.tool_name == "slack_send_message"
    assert plan.invoke_action == "slack.post_message"
    assert plan.args["channel"].lower() == "sales"
    assert "Weekly update" in plan.args["message"]


def test_plan_hubspot_search(connector_service):
    plan = connector_service.plan_action(
        "Search HubSpot for contacts at Acme",
        connected_integrations=["hubspot"],
        task_state={},
    )
    assert plan is not None
    assert plan.tool_name == "hubspot_search_contacts"
    assert plan.kind == "read"
    assert "Acme" in str(plan.args.get("query", ""))


@pytest.mark.asyncio
async def test_write_action_returns_confirm(connector_service):
    with patch.object(
        connector_service,
        "plan_action",
        return_value=ConnectorActionPlan(
            tool_name="slack_send_message",
            invoke_action="slack.post_message",
            integration="slack",
            kind="write",
            label="Post to Slack #sales",
            args={"channel": "sales", "message": "Hello"},
            requires_approval=True,
        ),
    ), patch.object(
        connector_service,
        "_evaluate_risk",
        AsyncMock(return_value={"requires_approval": True, "approval_reason": "Write action"}),
    ), patch.object(
        connector_service,
        "_verify_plan_executable",
        return_value=None,
    ), patch.object(
        connector_service,
        "_user_can_approve_writes",
        return_value=True,
    ):
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message='Post "Hello" to #sales in Slack',
            classification={"intent": "workflow_execution", "risk_level": "medium"},
            task_state={},
            connected_integrations=["slack"],
            client=MagicMock(),
        )

    assert result is not None
    assert result["dialogue_mode"] == "confirm"
    assert "approve" in result["message"].lower()
    assert result["pending_task"]["type"] == "connector_action"


@pytest.mark.asyncio
async def test_new_write_same_action_after_prior_success_stages_fresh_approval(connector_service):
    """A prior successful connector action must not block a new explicit user write."""
    prior_state = {
        "connector_session": {
            "stepOutputs": {
                "send-1": {
                    "invokeAction": "microsoft365.mail.send",
                    "success": True,
                    "summary": "Sent the first email.",
                }
            }
        },
        "pending_task": {
            "type": "connector_action",
            "status": "executed",
            "params": {
                "invoke_action": "microsoft365.mail.send",
                "integration": "microsoft365",
            },
            "result": {"success": True, "summary": "Sent the first email."},
        },
    }
    connector_service._state.get_task_state = AsyncMock(return_value=prior_state)

    with patch.object(
        connector_service,
        "plan_action",
        return_value=ConnectorActionPlan(
            tool_name="microsoft365_send_mail",
            invoke_action="microsoft365.mail.send",
            integration="microsoft365",
            kind="write",
            label="Send email",
            args={
                "to": "stephanie@example.com",
                "subject": "test 2",
                "body": "This is another email from Gravitre.",
            },
            requires_approval=True,
        ),
    ), patch.object(
        connector_service,
        "_evaluate_risk",
        AsyncMock(return_value={"requires_approval": True, "approval_reason": "Write action"}),
    ), patch.object(
        connector_service,
        "_verify_plan_executable",
        return_value=None,
    ), patch.object(
        connector_service,
        "_user_can_approve_writes",
        return_value=True,
    ):
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message="Send another email to Stephanie with subject test 2.",
            classification={"intent": "workflow_execution", "risk_level": "medium"},
            task_state=prior_state,
            connected_integrations=["microsoft365"],
            client=MagicMock(),
        )

    assert result is not None
    assert result["dialogue_mode"] == "confirm"
    assert result.get("replayed_write") is not True
    assert result["pending_task"]["status"] == "awaiting_confirm"
    assert result["pending_task"]["params"]["invoke_action"] == "microsoft365.mail.send"


@pytest.mark.asyncio
async def test_write_action_queues_for_non_approver(connector_service):
    with patch.object(
        connector_service,
        "plan_action",
        return_value=ConnectorActionPlan(
            tool_name="slack_send_message",
            invoke_action="slack.post_message",
            integration="slack",
            kind="write",
            label="Post to Slack #sales",
            args={"channel": "sales", "message": "Hello"},
            requires_approval=True,
        ),
    ), patch.object(
        connector_service,
        "_evaluate_risk",
        AsyncMock(return_value={"requires_approval": True, "approval_reason": "Write action"}),
    ), patch.object(
        connector_service,
        "_verify_plan_executable",
        return_value=None,
    ), patch.object(
        connector_service,
        "_user_can_approve_writes",
        return_value=False,
    ), patch.object(
        connector_service,
        "_queue_chat_write_for_admins",
        return_value="approval-row-1",
    ) as mock_queue:
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message='Post "Hello" to #sales in Slack',
            classification={"intent": "workflow_execution", "risk_level": "medium"},
            task_state={},
            connected_integrations=["slack"],
            client=MagicMock(),
        )

    assert result is not None
    assert result["dialogue_mode"] == "awaiting_approval"
    assert "sent for approval" in result["message"].lower()
    assert result["pending_task"]["status"] == "awaiting_admin_approval"
    assert result["pending_task"]["params"]["approval_id"] == "approval-row-1"
    mock_queue.assert_called_once()


def test_plan_slack_followup_uses_staged_channel(connector_service):
    plan = connector_service.plan_action(
        "Sure, say hi everyone at Gravitre",
        connected_integrations=["slack"],
        task_state={
            "clarified_params": {"slack_channel": "general", "intent": "slack_send"},
            "pending_task": {
                "type": "connector_action",
                "status": "awaiting_params",
                "params": {
                    "tool_name": "slack_send_message",
                    "invoke_action": "slack.post_message",
                    "integration": "slack",
                    "kind": "write",
                    "channel": "general",
                    "args": {"channel": "general"},
                },
            },
        },
    )
    assert plan is not None
    assert plan.args["channel"].lower() == "general"
    assert "hi everyone" in plan.args["message"].lower()


def test_plan_action_awaiting_params_legacy_string_args_does_not_raise(connector_service):
    """Legacy pending_task.params.args may arrive as a non-JSON string."""
    task_state = {
        "clarified_params": {},
        "pending_task": {
            "type": "connector_action",
            "status": "awaiting_params",
            "params": {
                "tool_name": "gmail_messages_send",
                "invoke_action": "gmail.messages.send",
                "integration": "gmail",
                "kind": "write",
                "label": "Send email",
                "args": "to=demo@example.com",
                "requires_approval": True,
            },
        },
        "recent_user_messages": ["Send an email using Gmail"],
    }

    plan = connector_service.plan_action(
        "Send an email",
        connected_integrations=["gmail"],
        task_state=task_state,
    )

    assert plan is not None
    assert plan.invoke_action == "gmail.messages.send"
    assert isinstance(plan.args, dict)


def test_plan_from_dict_parses_json_args_string(connector_service):
    payload = {
        "tool_name": "slack_send_message",
        "invoke_action": "slack.post_message",
        "integration": "slack",
        "kind": "write",
        "label": "Post to Slack #general",
        "args": '{"channel":"general","message":"hello"}',
    }

    plan = connector_service.plan_from_dict(payload)
    assert plan.args == {"channel": "general", "message": "hello"}


@pytest.mark.asyncio
async def test_read_action_executes_immediately(connector_service):
    mock_execution = ExecutionResult(
        success=True,
        entity_type="connector",
        entity_id="conn-1",
        connector_management_url="/connectors/conn-1",
        integration="hubspot",
        title="Search HubSpot",
        body="Found 3 contacts.",
        task_label="Search HubSpot",
    )
    with patch.object(
        connector_service,
        "plan_action",
        return_value=ConnectorActionPlan(
            tool_name="hubspot_search_contacts",
            invoke_action="hubspot.contacts.search",
            integration="hubspot",
            kind="read",
            label="Search HubSpot for Acme",
            args={"query": "Acme", "limit": 10},
            requires_approval=False,
        ),
    ), patch.object(
        connector_service,
        "_evaluate_risk",
        AsyncMock(return_value={"requires_approval": False, "can_proceed_without_approval": True}),
    ), patch.object(
        connector_service,
        "_verify_plan_executable",
        return_value=None,
    ), patch.object(
        connector_service,
        "execute_plan",
        mock_execute := AsyncMock(return_value=mock_execution),
    ):
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message="Search HubSpot for Acme contacts",
            classification={"intent": "crm_lookup", "risk_level": "low"},
            task_state={},
            connected_integrations=["hubspot"],
            client=MagicMock(),
        )

    assert result is not None
    assert result["execution_result"]["success"] is True
    mock_execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_confirmation_executes_write_action(connector_service):
    pending_params = {
        "tool_name": "slack_send_message",
        "invoke_action": "slack.post_message",
        "integration": "slack",
        "kind": "write",
        "label": "Post to Slack #sales",
        "args": {"channel": "sales", "message": "Hello"},
        "requires_approval": True,
    }
    connector_service._state.get_task_state = AsyncMock(
        return_value={
            "pending_task": {
                "type": "connector_action",
                "status": "awaiting_confirm",
                "params": pending_params,
            },
            "clarified_params": pending_params,
        }
    )
    mock_execution = ExecutionResult(
        success=True,
        entity_type="connector",
        entity_id="conn-1",
        connector_management_url="/connectors/conn-1",
        integration="slack",
        title="Post to Slack #sales",
        body="Message posted.",
        task_label="Post to Slack #sales",
    )
    with patch.object(
        connector_service,
        "_evaluate_risk",
        AsyncMock(return_value={"requires_approval": True}),
    ), patch.object(
        connector_service,
        "_verify_plan_executable",
        return_value=None,
    ), patch.object(
        connector_service,
        "execute_plan",
        mock_execute := AsyncMock(return_value=mock_execution),
    ), patch.object(
        connector_service,
        "_user_can_approve_writes",
        return_value=True,
    ):
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message="yes",
            classification={"intent": "workflow_execution"},
            task_state={
                "pending_task": {
                    "type": "connector_action",
                    "status": "awaiting_confirm",
                    "params": pending_params,
                },
                "clarified_params": pending_params,
            },
            connected_integrations=["slack"],
            client=MagicMock(),
        )

    assert result is not None
    assert result["execution_result"]["success"] is True
    mock_execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_asana_not_connected_returns_operator_blocker(connector_service):
    with patch.object(
        connector_service,
        "_live_connected_integrations",
        return_value=["apollo"],
    ), patch(
        "app.services.chat_connector_execution_service.find_integration_availability",
        return_value=None,
    ), patch.object(
        connector_service,
        "plan_action",
        return_value=None,
    ):
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message="Create a task in Asana for Sarah to review the landing page by Friday",
            classification={"intent": "workflow_execution", "risk_level": "medium"},
            task_state={},
            connected_integrations=["apollo"],
            client=MagicMock(),
        )

    assert result is not None
    assert result["stop_pipeline"] is True
    msg_lower = result["message"].lower()
    assert (
        "isn't ready" in result["message"]
        or "can't run" in msg_lower
        or "connect asana" in msg_lower
    )
    assert "Asana" in result["message"]
    assert "Connect Asana" in result["message"] or "Missing connector" in result["message"]


@pytest.mark.asyncio
async def test_apollo_list_create_plans_action(connector_service):
    plan = ConnectorActionPlan(
        tool_name="apollo_lists_create",
        invoke_action="apollo.lists.create",
        integration="apollo",
        kind="write",
        label="Create Apollo contact list",
        args={"name": "MSP Prospects", "modality": "contacts"},
        requires_approval=True,
    )
    with patch.object(
        connector_service,
        "_live_connected_integrations",
        return_value=["apollo"],
    ), patch.object(
        connector_service,
        "plan_action",
        return_value=plan,
    ), patch.object(
        connector_service,
        "_verify_plan_executable",
        return_value=None,
    ), patch.object(
        connector_service,
        "_evaluate_risk",
        AsyncMock(return_value={"requires_approval": True}),
    ), patch.object(
        connector_service,
        "_user_can_approve_writes",
        return_value=True,
    ), patch(
        "app.services.connector_action_workflows.resolve_assignee_disambiguation",
        AsyncMock(return_value=None),
    ):
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message="Create a contact list in Apollo for MSP prospects",
            classification={"intent": "workflow_execution", "risk_level": "medium"},
            task_state={},
            connected_integrations=["apollo"],
            client=MagicMock(),
        )

    assert result is not None
    assert result["dialogue_mode"] == "confirm"
    assert "MSP Prospects" in result["message"] or "Approve" in result["message"]


@pytest.mark.asyncio
async def test_list_create_ignores_react_structured_read_plan(connector_service):
    """ReAct lists.list must not shadow Apollo list-create write staging."""
    read_plan = ConnectorActionPlan(
        tool_name="apollo_lists_list",
        invoke_action="apollo.lists.list",
        integration="apollo",
        kind="read",
        label="List contact lists",
        args={"limit": 10},
        requires_approval=False,
    )
    write_plan = ConnectorActionPlan(
        tool_name="apollo_lists_create",
        invoke_action="apollo.lists.create",
        integration="apollo",
        kind="write",
        label="Create contact list",
        args={"name": "gravitre-planforce", "modality": "contacts"},
        requires_approval=True,
    )

    def _plan_action(message, *, connected_integrations, task_state, structured_plan=None):
        if structured_plan is not None:
            return structured_plan
        return write_plan

    with patch.object(
        connector_service,
        "_live_connected_integrations",
        return_value=["apollo"],
    ), patch.object(
        connector_service,
        "plan_action",
        side_effect=_plan_action,
    ), patch(
        "app.services.chat_connector_execution_service.find_integration_availability",
        return_value={"execution_available": True},
    ), patch.object(
        connector_service,
        "_build_unresolved_turn",
        return_value={
            "stop_pipeline": True,
            "dialogue_mode": "confirm",
            "message": "Approve create list",
            "task_state": {
                "pending_task": {
                    "type": "connector_action",
                    "status": "awaiting_confirm",
                    "params": {
                        **connector_service.plan_to_dict(write_plan),
                        "status": "awaiting_confirm",
                        "source": "apollo_list_create_autoplan",
                    },
                }
            },
            "pending_task": {
                "type": "connector_action",
                "status": "awaiting_confirm",
                "params": {
                    **connector_service.plan_to_dict(write_plan),
                    "status": "awaiting_confirm",
                    "source": "apollo_list_create_autoplan",
                },
            },
            "persist_pending_task": False,
        },
    ) as build_unresolved:
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message=(
                "Create an Apollo contact list named exactly 'gravitre-planforce'. "
                "Please plan the steps before executing."
            ),
            classification={"intent": "workflow_execution", "risk_level": "medium"},
            task_state={},
            connected_integrations=["apollo"],
            client=MagicMock(),
            structured_plan=read_plan,
        )

    assert build_unresolved.called, "structured read plan must be cleared so autoplan runs"
    assert result is not None
    assert result.get("stop_pipeline") is True
    pending = result.get("pending_task") or {}
    assert pending.get("status") == "awaiting_confirm"
    assert "lists.create" in str((pending.get("params") or {}).get("invoke_action") or "")


@pytest.mark.asyncio
async def test_hubspot_token_expired_returns_reconnect_message(connector_service):
    with patch(
        "app.services.chat_connector_execution_service.find_integration_availability",
        return_value={
            "execution_available": False,
            "blocking_reason": "token_expired",
            "recovery_action": "HubSpot is configured, but authentication has expired. Reconnect HubSpot.",
        },
    ), patch.object(
        connector_service,
        "plan_action",
        return_value=None,
    ):
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message="Search HubSpot for Acme contacts",
            classification={"intent": "crm_lookup", "risk_level": "low"},
            task_state={},
            connected_integrations=["hubspot"],
            client=MagicMock(),
        )

    assert result is not None
    assert "authentication has expired" in result["message"].lower()
    assert result["stop_pipeline"] is True


@pytest.mark.asyncio
async def test_hubspot_missing_scope_returns_precise_message(connector_service):
    with patch.object(
        connector_service,
        "plan_action",
        return_value=ConnectorActionPlan(
            tool_name="hubspot_search_contacts",
            invoke_action="hubspot.contacts.search",
            integration="hubspot",
            kind="read",
            label="Search HubSpot contacts",
            args={"query": "Acme", "limit": 10},
            requires_approval=False,
        ),
    ), patch.object(
        connector_service,
        "_verify_plan_executable",
        return_value=(
            "HubSpot is connected, but hubspot contacts search is not executable because "
            "required OAuth scopes are missing."
        ),
    ):
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message="Search HubSpot for Acme contacts",
            classification={"intent": "crm_lookup", "risk_level": "low"},
            task_state={},
            connected_integrations=["hubspot"],
            client=MagicMock(),
        )

    assert result is not None
    assert "scopes are missing" in result["message"].lower()
    assert result["stop_pipeline"] is True


@pytest.mark.asyncio
async def test_hubspot_unsupported_action_returns_precise_message(connector_service):
    with patch.object(
        connector_service,
        "plan_action",
        return_value=ConnectorActionPlan(
            tool_name="hubspot_search_contacts",
            invoke_action="hubspot.contacts.search",
            integration="hubspot",
            kind="read",
            label="Search HubSpot contacts",
            args={"query": "Acme", "limit": 10},
            requires_approval=False,
        ),
    ), patch.object(
        connector_service,
        "_verify_plan_executable",
        return_value=(
            "HubSpot is connected, but hubspot contacts search is not executable because "
            "the action is not supported yet."
        ),
    ):
        result = await connector_service.process_turn(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            message="Search HubSpot for Acme contacts",
            classification={"intent": "crm_lookup", "risk_level": "low"},
            task_state={},
            connected_integrations=["hubspot"],
            client=MagicMock(),
        )

    assert result is not None
    assert "not executable" in result["message"].lower()
    assert result["stop_pipeline"] is True


def test_summarize_apollo_list_create_includes_name_and_id(connector_service):
    plan = ConnectorActionPlan(
        tool_name="apollo_lists_create",
        invoke_action="apollo.lists.create",
        integration="apollo",
        kind="write",
        label="Create Apollo contact list",
        args={"name": "MSP Prospects", "modality": "contacts"},
        requires_approval=True,
    )
    summary = connector_service._summarize_result(
        plan,
        {"label": {"id": "list-123", "name": "MSP Prospects"}},
        {"success": True},
    )
    assert 'MSP Prospects' in summary
    assert "list-123" in summary


def test_summarize_apollo_list_create_already_existed_is_honest(connector_service):
    plan = ConnectorActionPlan(
        tool_name="apollo_lists_create",
        invoke_action="apollo.lists.create",
        integration="apollo",
        kind="write",
        label="Create contact list",
        args={"name": "MSP Prospects", "modality": "contacts"},
        requires_approval=True,
    )
    summary = connector_service._summarize_result(
        plan,
        {
            "already_existed": True,
            "label": {"id": "6a4d6a98461b000010c5ae7b", "name": "MSP Prospects"},
        },
        {"success": True},
    )
    assert "Found existing" in summary
    assert "MSP Prospects" in summary
    assert "No contacts were added" in summary
    assert "no HubSpot sync" in summary


@pytest.mark.asyncio
@pytest.mark.parametrize("durable_status", [None, "verifying", "verification_inconclusive", "failed", "flagged_for_review", "partial_success", "cancelled"])
async def test_execute_plan_apollo_list_create_keeps_links_when_confirmation_pending(connector_service, durable_status):
    from app.services.tool_registry import get_tool_registry

    plan = ConnectorActionPlan(
        tool_name="apollo_lists_create",
        invoke_action="apollo.lists.create",
        integration="apollo",
        kind="write",
        label="Create Apollo contact list",
        args={"name": "MSP Prospects", "modality": "contacts"},
        requires_approval=True,
    )
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = (
        [{"status": durable_status}] if durable_status else []
    )
    registry = get_tool_registry()
    registry.execute_invoke_action = AsyncMock(
        return_value={
            "success": True,
            "connector_id": "conn-apollo",
            "result": {"label": {"id": "list-123", "name": "MSP Prospects"}},
        }
    )
    with patch("app.connectors.repository.get_connector_by_type", return_value={
        "id": "conn-apollo", "org_id": "org-1", "environment": "production",
        "type": "apollo", "status": "active",
    }), patch.object(connector_service, "_registry", registry), patch.object(
        connector_service, "_record_outcomes", AsyncMock()
    ), patch(
        "app.workflows.repository.create_run",
        return_value={"id": "run-test-1"},
    ), patch(
        "app.services.notification_emitter.emit_notification"
    ) as notify:
        result = await connector_service.execute_plan(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            plan=plan,
            client=client,
            classification={},
        )

    assert result.success is True
    assert result.result_url == "/runs/run-test-1"
    assert result.outcome_verified is False
    assert result.notification_type == "system"
    assert result.external_url == "https://app.apollo.io/#/lists/list-123"
    assert result.connector_management_url == "/connectors/conn-apollo"
    assert result.integration == "apollo"
    assert result.structured["durable_run_status"] == (durable_status or "unavailable")
    pending = durable_status in {None, "verifying"}
    assert result.structured["durable_confirmation_pending"] is pending
    assert result.structured["durable_run_id"] == "run-test-1"
    assert result.structured["verification_status"] == ("unverified" if pending else "inconclusive")
    assert result.body == (
        "The provider accepted the request. Run confirmation is pending."
        if pending else
        "The provider accepted the request, but independent confirmation did not establish success. I did not retry it."
    )
    registry.execute_invoke_action.assert_awaited_once()


@pytest.mark.asyncio
async def test_execute_plan_write_without_body_or_url_fails_verifiability_gate(connector_service):
    from app.services.tool_registry import get_tool_registry

    plan = ConnectorActionPlan(
        tool_name="apollo_lists_create",
        invoke_action="apollo.lists.create",
        integration="apollo",
        kind="write",
        label="Create Apollo contact list",
        args={"name": "Empty"},
        requires_approval=True,
    )
    registry = get_tool_registry()
    registry.execute_invoke_action = AsyncMock(
        return_value={
            "success": True,
            "connector_id": "conn-apollo",
            "result": {},
        }
    )
    with patch("app.connectors.repository.get_connector_by_type", return_value={
        "id": "conn-apollo", "org_id": "org-1", "environment": "production",
        "type": "apollo", "status": "active",
    }), patch.object(connector_service, "_registry", registry), patch.object(
        connector_service,
        "_summarize_result",
        return_value="",
    ), patch.object(connector_service, "_record_outcomes", AsyncMock()), patch(
        "app.services.chat_connector_execution_service.emit_notification"
    ) as notify:
        result = await connector_service.execute_plan(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            plan=plan,
            client=MagicMock(),
            classification={},
        )

    assert result.success is False
    assert result.error_code == "unverifiable_output"
    assert "can't confirm" in str(result.body or "").lower()


@pytest.mark.asyncio
async def test_execute_plan_orch_step_skips_module_a_fanout(connector_service):
    """Orchestration owns the terminal — per-step execute must not double-notify."""
    plan = ConnectorActionPlan(
        tool_name="slack_post_message",
        invoke_action="slack.post_message",
        integration="slack",
        kind="write",
        label="Post to Slack",
        args={"channel": "C1", "text": "hi"},
        requires_approval=False,
    )
    with patch.object(
        connector_service,
        "_registry",
        MagicMock(
            execute_invoke_action=AsyncMock(
                return_value={
                    "success": False,
                    "connector_id": "conn-slack",
                    "error": "channel_not_found",
                    "error_code": "channel_not_found",
                }
            )
        ),
    ), patch.object(
        connector_service,
        "_finalize_connector_outcome",
    ) as finalize:
        result = await connector_service.execute_plan(
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            plan=plan,
            client=MagicMock(),
            classification={},
            own_terminal_outcome=False,
        )

    assert result.success is False
    finalize.assert_not_called()

def test_eco002_chat_hubspot_write_uses_same_tenant_connector_as_executor():
    from types import SimpleNamespace
    from app.services.chat_connector_execution_service import _bind_approved_write_connector
    from app.services.tool_types import ToolContext

    ctx = ToolContext(
        settings=SimpleNamespace(), client=MagicMock(), org_id="org-a",
        actor_id="actor-a", conversation_id="chat-a",
    )
    with patch(
        "app.connectors.repository.get_connector_by_type",
        return_value={"id": "hubspot-account-a", "org_id": "org-a", "environment": "production", "vendor": "hubspot"},
    ) as lookup:
        bound = _bind_approved_write_connector(
            ctx, client=ctx.client, org_id="org-a",
            environment_name="production", integration="hubspot", args={"email": "qa@example.invalid"},
        )
    lookup.assert_called_once_with(
        ctx.client, "org-a", "hubspot", environment_name="production",
    )
    assert bound.connector_id == "hubspot-account-a"
    assert ctx.connector_id is None  # immutable original context remains intact


def test_eco002_chat_explicit_hubspot_connector_cannot_escape_tenant():
    from types import SimpleNamespace
    from app.services.chat_connector_execution_service import _bind_approved_write_connector
    from app.services.tool_types import ToolContext, ToolConnectorNotConnectedError

    ctx = ToolContext(settings=SimpleNamespace(), client=MagicMock(),
                      org_id="org-a", actor_id="actor-a")
    with patch(
        "app.connectors.repository.get_connector",
        return_value={"id": "foreign-account", "org_id": "org-b", "environment": "production", "vendor": "hubspot"},
    ) as lookup:
        with pytest.raises(ToolConnectorNotConnectedError, match="tenant"):
            _bind_approved_write_connector(
                ctx, client=ctx.client, org_id="org-a",
                environment_name="production", integration="hubspot", args={"connector_id": "foreign-account"},
            )
    lookup.assert_called_once_with(
        ctx.client, "org-a", "foreign-account", environment_name="production",
    )


@pytest.mark.parametrize("connector", [
    None,
    {"id": "other-account", "org_id": "org-a", "environment": "production", "vendor": "slack"},
    {"id": "", "org_id": "org-a", "environment": "production", "vendor": "hubspot"},
])
def test_eco002_chat_missing_or_wrong_provider_identity_fails_closed(connector):
    from types import SimpleNamespace
    from app.services.chat_connector_execution_service import _bind_approved_write_connector
    from app.services.tool_types import ToolContext, ToolConnectorNotConnectedError

    ctx = ToolContext(settings=SimpleNamespace(), client=MagicMock(),
                      org_id="org-a", actor_id="actor-a")
    with patch("app.connectors.repository.get_connector_by_type", return_value=connector):
        with pytest.raises(ToolConnectorNotConnectedError):
            _bind_approved_write_connector(
                ctx, client=ctx.client, org_id="org-a",
                environment_name="production", integration="hubspot", args={},
            )


@pytest.mark.parametrize("vendor", ["gmail", "asana"])
def test_eco002_chat_native_and_catalog_provider_accounts_are_fenced(vendor):
    """Both provider executors use the same typed repository lookup."""
    from types import SimpleNamespace
    from app.services.chat_connector_execution_service import _bind_approved_write_connector
    from app.services.tool_types import ToolContext, ToolConnectorNotConnectedError

    ctx = ToolContext(settings=SimpleNamespace(), client=MagicMock(),
                      org_id="org-a", actor_id="actor-a")
    connector = {"id": f"{vendor}-account", "org_id": "org-a", "environment": "production", "vendor": vendor}
    with patch("app.connectors.repository.get_connector_by_type", return_value=connector) as lookup:
        bound = _bind_approved_write_connector(
            ctx, client=ctx.client, org_id="org-a",
            environment_name="production", integration=vendor, args={"resource_id": "qa"},
        )
    lookup.assert_called_once_with(
        ctx.client, "org-a", vendor, environment_name="production",
    )
    assert bound.connector_id == f"{vendor}-account"
    assert ctx.connector_id is None

    with patch("app.connectors.repository.get_connector", return_value=connector) as lookup:
        explicit = _bind_approved_write_connector(
            ctx, client=ctx.client, org_id="org-a",
            environment_name="production", integration=vendor,
            args={"connector_id": f"{vendor}-account"},
        )
    assert explicit.connector_id == f"{vendor}-account"
    lookup.assert_called_once_with(
        ctx.client, "org-a", f"{vendor}-account", environment_name="production",
    )
    with patch("app.connectors.repository.get_connector", return_value={
        "id": "foreign", "org_id": "org-b", "environment": "production", "vendor": vendor,
    }):
        with pytest.raises(ToolConnectorNotConnectedError, match="tenant"):
            _bind_approved_write_connector(
                ctx, client=ctx.client, org_id="org-a",
                environment_name="production", integration=vendor,
                args={"connector_id": "foreign"},
            )


def test_eco002_chat_unknown_provider_is_not_assigned_guessed_account():
    from types import SimpleNamespace
    from app.services.chat_connector_execution_service import _bind_approved_write_connector
    from app.services.tool_types import ToolContext

    ctx = ToolContext(settings=SimpleNamespace(), client=MagicMock(),
                      org_id="org-a", actor_id="actor-a")
    with patch("app.connectors.repository.get_connector_by_type") as lookup:
        original = _bind_approved_write_connector(
            ctx, client=ctx.client, org_id="org-a",
            environment_name="production", integration="unverified_provider", args={},
        )
    assert original is ctx
    lookup.assert_not_called()


@pytest.mark.asyncio
async def test_eco005_missing_connected_account_does_not_consume_chat_approval(connector_service):
    """An absent tenant-owned provider account must block before pending claim."""
    client = MagicMock()
    plan = ConnectorActionPlan(
        tool_name="hubspot_contacts_create",
        invoke_action="hubspot.contacts.create",
        integration="hubspot", kind="write", label="Create contact",
        args={"email": "qa@example.invalid"}, requires_approval=True,
    )
    # Import before patching: write_preflight binds is_f1_write_action by name on
    # first import, so importing it under the patch would keep the mock for every
    # later test in this worker.
    import app.services.write_preflight  # noqa: F401

    with (
        patch.object(connector_service._registry, "execute_invoke_action", AsyncMock()) as invoke,
        patch(
            "app.services.approval_action_binding.assert_plan_matches_binding",
        ),
        patch(
            "app.services.object_resolution.revalidate_bound_targets",
            return_value=None,
        ),
        patch(
            "app.services.sync_back_policy_service.is_crm_sync_invoke_action",
            return_value=False,
        ),
        patch(
            "app.connectors.action_catalog.f1_write_slice.is_f1_write_action",
            return_value=False,
        ),
        patch.object(
            connector_service, "_replay_existing_write_result",
            AsyncMock(return_value=None),
        ),
        patch.object(
            connector_service, "_claim_write_before_invoke",
            AsyncMock(),
        ) as claim,
        patch.object(
            connector_service, "_persist_recent_connector_invocation",
            AsyncMock(),
        ),
        patch.object(
            connector_service, "_finalize_connector_outcome",
        ),
        patch(
            "app.connectors.repository.get_connector_by_type",
            return_value=None,
        ),
    ):
        result = await connector_service._execute_plan(
            org_id="tenant-a", user_id="user-a", conversation_id="conversation-a",
            plan=plan, client=client, classification={},
        )
    assert result.success is False
    claim.assert_not_awaited()
    invoke.assert_not_awaited()
    connector_service._state.update_task_state.assert_not_awaited()
    connector_service._state.update_task_state_from.assert_not_awaited()


@pytest.mark.parametrize("inactive_status", [
    "needs_connection", "pending_auth", "disconnected", "disabled", "revoked",
])
def test_eco005_explicit_unconnected_account_cannot_be_bound_for_write(inactive_status):
    from types import SimpleNamespace
    from app.services.chat_connector_execution_service import _bind_approved_write_connector
    from app.services.tool_types import ToolContext, ToolConnectorNotConnectedError

    ctx = ToolContext(
        settings=SimpleNamespace(), client=MagicMock(),
        org_id="tenant-a", actor_id="user-a",
    )
    with patch("app.connectors.repository.get_connector", return_value={
        "id": "stub-1", "org_id": "tenant-a", "environment": "production",
        "vendor": "hubspot", "status": inactive_status,
    }):
        with pytest.raises(ToolConnectorNotConnectedError, match="not connected"):
            _bind_approved_write_connector(
                ctx, client=ctx.client, org_id="tenant-a",
                environment_name="production", integration="hubspot",
                args={"connector_id": "stub-1"},
            )
    assert ctx.connector_id is None


def test_approved_write_rejects_repository_production_fallback():
    from types import SimpleNamespace
    from app.services.chat_connector_execution_service import _bind_approved_write_connector
    from app.services.tool_types import ToolContext, ToolConnectorNotConnectedError

    ctx = ToolContext(settings=SimpleNamespace(), client=MagicMock(), org_id="org-a",
                      actor_id="actor-a", environment_name="staging")
    with patch("app.connectors.repository.get_connector_by_type", return_value={
        "id": "prod-account", "org_id": "org-a", "type": "hubspot",
        "environment": "production", "status": "active",
    }):
        with pytest.raises(ToolConnectorNotConnectedError, match="workspace"):
            _bind_approved_write_connector(ctx, client=ctx.client, org_id="org-a",
                                           environment_name="staging", integration="hubspot", args={})


# C04 a2: a pending write that carries no actor is bound to the conversation's
# owner at claim time. Nobody else can claim it, and nothing is claimed when
# the owner cannot be established.
def _owner_client(rows):
    client = MagicMock()
    query = client.table.return_value.select.return_value
    query.eq.return_value = query
    query.limit.return_value = query
    query.execute.return_value = MagicMock(data=rows)
    return client


def _unstamped_state() -> dict:
    return {"pending_task": {
        "type": "connector_action", "status": "awaiting_confirm",
        "params": {"invoke_action": "hubspot.contacts.create", "integration": "hubspot", "kind": "write",
                   "args": {"email": "a@example.com"}},
    }}


def _write_plan():
    from app.services.chat_connector_models import ConnectorActionPlan

    return ConnectorActionPlan(tool_name="hubspot_contacts_create", invoke_action="hubspot.contacts.create",
                               integration="hubspot", kind="write", label="Create contact",
                               args={"email": "a@example.com"}, requires_approval=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("rows,requester", [
    ([{"user_id": "owner-1"}], "someone-else"),
    ([{"user_id": "owner-1"}], None),
    ([], "owner-1"),
    ([{"user_id": ""}], "owner-1"),
])
async def test_unstamped_pending_write_is_claimed_only_by_the_conversation_owner(
    connector_service, rows, requester,
):
    connector_service._state.compare_and_set_pending_status = AsyncMock(return_value=True)
    gate = await connector_service._claim_write_before_invoke(
        "conv-1", "org-1", _unstamped_state(), client=_owner_client(rows),
        plan=_write_plan(), actor_id=requester,
    )
    assert gate is not None and gate.error_code == "WRITE_CLAIM_UNAUTHORIZED"
    connector_service._state.compare_and_set_pending_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_unreadable_conversation_owner_refuses_with_a_distinct_retryable_code(connector_service):
    """A failed read of the conversation still refuses the claim, but does not tell
    the owner they are unauthorized: it says the owner could not be checked."""
    client = MagicMock()
    query = client.table.return_value.select.return_value
    query.eq.return_value = query
    query.limit.return_value = query
    query.execute.side_effect = RuntimeError("conversations read failed")
    connector_service._state.compare_and_set_pending_status = AsyncMock(return_value=True)
    gate = await connector_service._claim_write_before_invoke(
        "conv-1", "org-1", _unstamped_state(), client=client,
        plan=_write_plan(), actor_id="owner-1",
    )
    assert gate is not None and gate.error_code == "WRITE_CLAIM_OWNER_UNAVAILABLE"
    assert "another person" not in gate.body
    connector_service._state.compare_and_set_pending_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_owner_claims_an_unstamped_pending_write_and_the_claim_records_them(connector_service):
    class _State:
        def __init__(self):
            self.calls = []

        async def compare_and_set_pending_status(self, conversation_id, org_id, **kwargs):
            self.calls.append(kwargs)
            return True

        async def update_task_state(self, *args, **kwargs):
            return None

    state = _State()
    connector_service._state = state
    stored = _unstamped_state()
    gate = await connector_service._claim_write_before_invoke(
        "conv-1", "org-1", stored, client=_owner_client([{"user_id": "owner-1"}]),
        plan=_write_plan(), actor_id="owner-1",
    )
    assert gate is None
    (call,) = state.calls
    # The compare-and-set compares against the task as stored, without the binding.
    assert call["expected_pending"] == stored["pending_task"]
    claimed = call["updates"]["pending_task"]
    assert claimed["status"] == "executing" and claimed["actor_id"] == "owner-1"


@pytest.mark.asyncio
@pytest.mark.parametrize("replaced", [False, True], ids=["current", "replaced"])
async def test_staged_write_reply_names_the_stored_proposal(connector_service, replaced):
    """C04 a1: the turn's pending_task carries the stored proposal's id and expiry,
    so the client can name exactly that proposal when it approves it."""
    store: dict = {"clarified_params": {}, "pending_task": None, "completed_steps": []}

    staged = None

    async def update(_conversation_id, _org_id, patch_, **_kwargs):
        nonlocal staged
        store.update(patch_)
        if "pending_task" in patch_:
            staged = patch_["pending_task"]
            if replaced:
                # Turn B commits after A is stored and before A rereads conversation state.
                store["pending_task"] = {
                    **staged, "id": "proposal-b",
                    "params": {**staged["params"], "label": "A different Slack message"},
                }

    async def read(_conversation_id, _org_id, **_kwargs):
        return dict(store)

    connector_service._state.update_task_state = AsyncMock(side_effect=update)
    connector_service._state.get_task_state = AsyncMock(side_effect=read)
    plan = ConnectorActionPlan(
        tool_name="slack_send_message", invoke_action="slack.post_message", integration="slack",
        kind="write", label="Post to Slack #sales", args={"channel": "sales", "message": "Hello"},
        requires_approval=True,
    )
    with patch.object(connector_service, "plan_action", return_value=plan), patch.object(
        connector_service, "_evaluate_risk",
        AsyncMock(return_value={"requires_approval": True, "approval_reason": "Write action"}),
    ), patch.object(connector_service, "_verify_plan_executable", return_value=None), patch.object(
        connector_service, "_user_can_approve_writes", return_value=True,
    ):
        result = await connector_service.process_turn(
            org_id="org-1", user_id="user-1", conversation_id="conv-1",
            message='Post "Hello" to #sales in Slack',
            classification={"intent": "workflow_execution", "risk_level": "medium"},
            task_state={}, connected_integrations=["slack"], client=MagicMock(),
        )

    displayed = result["pending_task"]
    assert displayed["id"] == staged["id"]
    assert displayed["expires_at"] == staged["expires_at"]
    assert displayed["params"] == staged["params"]
    if replaced:
        from fastapi import HTTPException
        from app.routers import assistant

        replacement = dict(store["pending_task"])
        assert replacement["id"] != displayed["id"]
        assert result["task_state"]["pending_task"] == replacement
        with patch.object(assistant, "get_supabase_client", return_value=MagicMock()), patch(
            "app.services.conversation_state_service.get_conversation_state_service",
            return_value=connector_service._state,
        ), pytest.raises(HTTPException) as refused:
            await assistant.execute_conversation_task(
                conversation_id="conv-1",
                body=assistant.ConversationExecuteRequest(confirm=True, pending_action_id=displayed["id"]),
                current_user={"user_id": "user-1"}, org_id="org-1",
                environment_name="development", settings=connector_service.settings,
            )
        assert refused.value.status_code == 409
        assert refused.value.detail["reason"] == "pending_action_mismatch"
        assert store["pending_task"] == replacement
        assert replacement["status"] == "awaiting_confirm"
