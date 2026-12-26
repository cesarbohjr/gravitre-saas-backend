from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services.tool_service import invoke_tool, list_registered_actions
from app.services.tool_types import (
    NormalizedResult,
    ToolContext,
    ToolNotFoundError,
    ToolRateLimitedError,
    ToolValidationError,
)


@pytest.fixture
def tool_ctx() -> ToolContext:
    settings = SimpleNamespace(
        disable_connectors=False,
        connector_secrets_encryption_key="k" * 32,
        private_connector_runtime_enabled=True,
    )
    client = MagicMock()
    return ToolContext(
        settings=settings,
        client=client,
        org_id="org-1",
        actor_id="user-1",
        run_id="run-1",
        step_id="step-1",
        step_type="slack_post_message",
    )


def test_list_registered_actions():
    actions = list_registered_actions()
    assert "slack.post_message" in actions
    assert "email.send" in actions
    assert "webhook.post" in actions


def test_invoke_unknown_action(tool_ctx: ToolContext):
    with pytest.raises(ToolNotFoundError):
        invoke_tool(tool_ctx, "hubspot.contacts.archive", {})


def test_invoke_slack_success(tool_ctx: ToolContext):
    conn = {"id": "conn-slack", "org_id": "org-1", "environment": "production", "type": "slack", "status": "active"}
    with patch("app.services.write_preflight.enforce_invoke_write_preflight", side_effect=lambda _c, _a, p: p):
        with patch("app.connectors.repository.get_connector_by_type", return_value=conn), patch("app.services.tool_service.get_connector", return_value=conn):
            with patch("app.connectors.connector_tool_auth.resolve_slack_bot_token", return_value="xoxb-test"):
                with patch("app.services.tool_service.enforce_rate_limit"):
                    with patch("app.services.tool_service.send_slack_message", return_value={"ts": "123", "_latency_ms": 42}):
                        with patch("app.services.tool_service.write_audit_event"):
                            result = invoke_tool(
                                tool_ctx,
                                "slack.post_message",
                                {"channel": "#general", "message": "hello"},
                            )
    assert result.success is True
    assert result.data["ok"] is True
    assert result.connector_id == "conn-slack"


def test_invoke_validation_error_no_retry(tool_ctx: ToolContext):
    conn = {"id": "conn-slack", "org_id": "org-1", "environment": "production", "type": "slack", "status": "active"}
    with patch("app.services.write_preflight.enforce_invoke_write_preflight", side_effect=lambda _c, _a, p: p):
        with patch("app.connectors.repository.get_connector_by_type", return_value=conn), patch("app.services.tool_service.get_connector", return_value=conn):
            with patch("app.connectors.connector_tool_auth.resolve_slack_bot_token", return_value="xoxb-test"):
                with patch("app.services.tool_service.write_audit_event"):
                    with patch("app.services.tool_service.time.sleep") as sleep_mock:
                        result = invoke_tool(tool_ctx, "slack.post_message", {"channel": "", "message": "x"})
    assert result.success is False
    assert result.error_code == "validation_error"
    sleep_mock.assert_not_called()


def test_invoke_rate_limit_retries(tool_ctx: ToolContext):
    calls = {"n": 0}

    def flaky(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] < 2:
            raise ToolRateLimitedError("slow down")
        return NormalizedResult(
            success=True,
            action="slack.post_message",
            data={"ok": True},
            connector_id="c1",
        )

    with patch("app.services.write_preflight.enforce_invoke_write_preflight", side_effect=lambda _c, _a, p: p):
        with patch("app.services.tool_service._TOOL_REGISTRY", {"slack.post_message": flaky}):
            with patch("app.services.tool_service.write_audit_event"):
                with patch("app.services.tool_service.time.sleep"):
                    result = invoke_tool(tool_ctx, "slack.post_message", {})
    assert result.success is True
    assert calls["n"] == 2


@pytest.mark.parametrize(("action", "expected_code"), [
    ("hubspot.deals.create", "approval_scope_args_mismatch"),
    ("hubspot.deals.update", "approval_scope_mismatch"),
])
def test_approval_scope_refusal_records_no_provider_effect(tool_ctx, action, expected_code):
    """The shared invocation must record the refusal, not just the request."""
    from contextlib import ExitStack
    from app.services import tool_service
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY, seal_approval_scope
    from app.services.write_authority import write_authority

    # Real scope evaluator: an approved plan with a runtime-resolved create
    # but no gate seal for this proposed invocation. The update is outside it.
    definition = {"steps": [{"id": "step-1", "type": "invoke_tool", "config": {
        "action": "hubspot.deals.create", "param_sources": {"properties": {"from_step": "research"}},
    }}]}
    run = {"id": tool_ctx.run_id, "required_approvals": 1,
           "parameters": {APPROVAL_SCOPE_KEY: seal_approval_scope(definition)},
           "definition_snapshot": definition}
    executor = MagicMock()
    with ExitStack() as stack:
        stack.enter_context(write_authority("run", tool_ctx.run_id))
        for target, value in {
            "app.services.capability_availability.is_capability_action": False,
            "app.services.capability_availability.scoped_connected_hint": [],
            "app.capability_ontology.resolver.resolve_capability_invoke_action": None,
            "app.services.canvas_write_gate.require_approved_authority_run": run,
            "app.services.conversation_write_guard.assert_org_write_allowed": None,
            "app.services.agent_interrupt_service.enforce_interrupt": None,
            "app.services.tool_service._resolve_tool_executor": executor,
            "app.services.connector_execution_authority.bind_write_account": tool_ctx,
            "app.services.hipaa_service.enforce_hipaa_for_tool_invoke": None,
            "app.services.agent_guardrail_limits.enforce_agent_guardrail_limits": None,
            "app.services.tool_service.assert_agent_tool_permission": None,
        }.items():
            stack.enter_context(patch(target, return_value=value))
        audit = stack.enter_context(patch.object(tool_service, "write_audit_event"))
        claim = stack.enter_context(patch("app.services.write_invoke_idempotency.claim_write_invoke"))
        with pytest.raises(ToolValidationError) as exc:
            invoke_tool(tool_ctx, action, {"properties": {"dealname": "PRIVATE FIXTURE PAYLOAD"}})
    assert exc.value.code == expected_code
    executor.assert_not_called()
    claim.assert_not_called()
    assert [c.kwargs["action"] for c in audit.call_args_list] == ["tool.invoke.requested", "tool.invoke.failed"]
    failed = audit.call_args_list[-1].kwargs
    assert failed["resource_id"] == tool_ctx.run_id
    assert failed["metadata"]["step_id"] == tool_ctx.step_id
    assert failed["metadata"]["error_code"] == expected_code
    assert failed["metadata"]["provider_invoked"] is False
    assert failed["metadata"]["refusal_stage"] == "approval_scope"
    assert "not made" in failed["metadata"]["explanation"]
    assert "PRIVATE FIXTURE PAYLOAD" not in repr(failed)


@pytest.mark.parametrize("local_admission", [True, False])
def test_rate_limit_deferred_audit_distinguishes_local_admission(tool_ctx, local_admission):
    from app.connectors.rate_limit import RateLimitError
    from app.services import tool_service

    attempted = []
    def limited(*_args, **_kwargs):
        attempted.append(True)
        if len(attempted) == 1:
            raise (RateLimitError if local_admission else ToolRateLimitedError)("deferred")
        return NormalizedResult(success=True, action="slack.post_message", connector_id="c1")

    with (patch("app.services.write_preflight.enforce_invoke_write_preflight", side_effect=lambda _c, _a, p: p),
          patch.object(tool_service, "_TOOL_REGISTRY", {"slack.post_message": limited}),
          patch.object(tool_service, "write_audit_event") as audit,
          patch.object(tool_service.time, "sleep")):
        assert invoke_tool(tool_ctx, "slack.post_message", {}).success
    deferred = [c.kwargs["metadata"] for c in audit.call_args_list
                if c.kwargs.get("action") == "tool.invoke.deferred"]
    assert len(deferred) == 1
    assert deferred[0]["error_code"] == "rate_limited"
    assert deferred[0]["attempt"] == 1
    if local_admission:
        assert deferred[0]["provider_invoked"] is False
        assert deferred[0]["refusal_stage"] == "connector_admission"
    else:
        assert deferred[0].get("refusal_stage") != "connector_admission"
    assert len(attempted) == 2


@pytest.mark.parametrize("action", ["hubspot.deals.get", "hubspot.contacts.update"])
def test_connector_account_refusal_is_recorded_without_foreign_identifier(tool_ctx, action):
    from contextlib import ExitStack
    from app.services import tool_service
    from app.services.tool_types import ToolConnectorNotConnectedError
    from app.services.write_authority import write_authority

    # Exercise the real repository account binding against a foreign row.
    foreign = "foreign-fixture-connector"
    executor = MagicMock()
    with ExitStack() as stack:
        stack.enter_context(write_authority("run", tool_ctx.run_id))
        for target, value in {
            "app.services.capability_availability.is_capability_action": False,
            "app.services.capability_availability.scoped_connected_hint": [],
            "app.capability_ontology.resolver.resolve_capability_invoke_action": None,
            "app.services.canvas_write_gate.require_approved_authority_run": {"id": tool_ctx.run_id},
            "app.services.conversation_write_guard.assert_org_write_allowed": None,
            "app.services.agent_interrupt_service.enforce_interrupt": None,
            "app.services.tool_service._resolve_tool_executor": executor,
            "app.services.connector_execution_authority.account_vendor": "hubspot",
            "app.connectors.repository.get_connector": {"id": foreign, "org_id": "foreign-org"},
        }.items():
            stack.enter_context(patch(target, return_value=value))
        audit = stack.enter_context(patch.object(tool_service, "write_audit_event"))
        with pytest.raises(ToolConnectorNotConnectedError):
            invoke_tool(tool_ctx, action, {"connector_id": foreign})
    executor.assert_not_called()
    audit.assert_called_once()
    event = audit.call_args.kwargs
    assert event["resource_id"] == tool_ctx.run_id
    assert event["action"] == "tool.invoke.failed"
    assert event["metadata"]["error_code"] == "connector_not_connected"
    assert event["metadata"]["provider_invoked"] is False
    assert event["metadata"]["refusal_stage"] == "connector_account"
    assert foreign not in repr(event)


def test_every_approval_refusal_says_the_change_was_not_made():
    from app.services.workflow_approval_scope import _REFUSALS, refusal_explanation

    texts = [refusal_explanation(code) for code in _REFUSALS]
    assert all("not made" in text for text in texts) and len(set(texts)) == len(_REFUSALS)
