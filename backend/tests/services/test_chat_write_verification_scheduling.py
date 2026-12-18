"""Chat writes must actually schedule the verification their mode declares.

The bug this pins: `follow_up_entity_get` and `follow_up_field_assert` were wired
into the scheduler and proven against live HubSpot, but the chat path only ever
called the scheduler for *membership* writes whose inline check had already
failed. Every entity_get / field_assert write placed through chat was therefore
reported to the user at full confidence with nothing having verified it.

The earlier tests missed it because they called
`schedule_write_success_verification` directly. These drive
`_finalize_connector_outcome`, the function the chat surface actually runs.
"""
from __future__ import annotations

from contextlib import nullcontext
from unittest.mock import MagicMock, patch

import pytest

from app.services.chat_connector_execution_service import (
    ChatConnectorExecutionService,
    ConnectorActionPlan,
)
from app.services.conversational_execution_service import ExecutionResult


def _plan(action: str, integration: str, args: dict) -> ConnectorActionPlan:
    return ConnectorActionPlan(
        tool_name=action.replace(".", "_"),
        invoke_action=action,
        integration=integration,
        kind="write",
        label=f"Test {action}",
        args=args,
        requires_approval=True,
    )


def _ok_result(integration: str) -> ExecutionResult:
    return ExecutionResult(
        success=True,
        entity_type="connector",
        entity_id="conn-1",
        connector_management_url="/connectors/conn-1",
        integration=integration,
        title="Done",
        body="Done.",
        task_label="Done",
    )


def _finalize(plan: ConnectorActionPlan, result: ExecutionResult, *, account="conn-1", environment="production", with_context=True):
    """Run the real chat finalize path and expose lifecycle write spies."""
    service = ChatConnectorExecutionService()
    scheduler = MagicMock()
    terminalizer = MagicMock()
    update_run = MagicMock()
    merge_params = MagicMock()
    tool_ctx = MagicMock()
    tool_ctx.connector_id = account
    tool_ctx.environment_name = environment

    with patch(
        "app.workflows.repository.create_run", return_value={"id": "run-1"}
    ) as create_run, patch("app.workflows.repository.create_step", MagicMock()), patch(
        "app.workflows.repository.update_step", MagicMock()
    ), patch(
        "app.workflows.repository.update_run", update_run
    ), patch(
        "app.workflows.repository.merge_run_parameters", merge_params
    ), patch(
        "app.services.execution_outcome.finalize_execution_outcome", terminalizer
    ), patch(
        "app.services.write_success_verification.schedule_write_success_verification",
        scheduler,
    ):
        service._finalize_connector_outcome(
            MagicMock(),
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            plan=plan,
            result=result,
            tool_ctx=tool_ctx if with_context else None,
            connector_id=account,
            environment_name=environment,
        )
    return {
        "scheduler": scheduler,
        "terminalizer": terminalizer,
        "update_run": update_run,
        "merge_params": merge_params,
        "create_run": create_run,
    }


def test_entity_get_write_from_chat_is_scheduled_for_verification():
    """hubspot.contacts.create declares follow_up_entity_get — chat must run it."""
    plan = _plan(
        "hubspot.contacts.create",
        "hubspot",
        {"properties": {"email": "a@b.co", "firstname": "A"}},
    )
    spies = _finalize(plan, _ok_result("hubspot"))
    scheduler = spies["scheduler"]

    scheduler.assert_called_once()
    kwargs = scheduler.call_args.kwargs
    assert kwargs["invoke_action"] == "hubspot.contacts.create"
    assert kwargs["run_id"] == "run-1"
    assert kwargs["ctx"] is not None


def test_provider_acceptance_enters_verifying_before_terminal_success():
    plan = _plan(
        "hubspot.contacts.create",
        "hubspot",
        {"properties": {"email": "a@b.co", "firstname": "A"}},
    )
    spies = _finalize(plan, _ok_result("hubspot"))

    # Provider acceptance may update a run into VERIFYING, but it must not
    # emit terminal fanout until the source-of-record verifier returns.
    spies["scheduler"].assert_called_once()
    spies["terminalizer"].assert_not_called()
    assert spies["update_run"].call_count == 1
    assert spies["update_run"].call_args.args[1:] == ("run-1", "verifying")
    assert spies["merge_params"].call_args.args[1] == "run-1"
    pending = spies["merge_params"].call_args.args[2]
    assert pending["verification_status"] == "pending"
    assert pending["execution_lifecycle"] == "verifying"


def test_verifier_owns_completed_fanout_after_positive_source_proof():
    """Hard invariant: completed fanout happens only after source proof."""
    plan = _plan(
        "hubspot.contacts.create",
        "hubspot",
        {"properties": {"email": "a@b.co", "firstname": "A"}},
    )
    spies = _finalize(plan, _ok_result("hubspot"))
    spies["terminalizer"].assert_not_called()
    spies["scheduler"].assert_called_once()
    assert spies["update_run"].call_args.args[1:] == ("run-1", "verifying")

    from app.services.write_success_verification import _finalize_verified_write_run

    run_row = {
        "status": "verifying",
        "triggered_by": "user-1",
        "parameters": {
            "conversation_id": "conv-1",
            "verification_owns_terminal": True,
            "verification_status": "pending",
            "execution_lifecycle": "verifying",
            "integration": "hubspot",
            "label": "Test hubspot.contacts.create",
            "tool_name": "hubspot_contacts_create",
        },
    }
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
        run_row
    ]
    terminalizer = MagicMock()
    emit = MagicMock()
    with (
        patch("app.workflows.repository.merge_run_parameters"),
        patch(
            "app.services.execution_outcome.finalize_execution_outcome",
            terminalizer,
        ),
        patch("app.services.notification_emitter.emit_notification", emit),
    ):
        _finalize_verified_write_run(
            client=client,
            org_id="org-1",
            run_id="run-1",
            invoke_action="hubspot.contacts.create",
            verification_kind="entity_get",
            verification={
                "verified": True,
                "effect": "created",
                "detail": "follow_up_entity_get_confirmed",
                "entity_id": "42",
                "follow_up_attempted": True,
            },
        )

    terminalizer.assert_called_once()
    assert terminalizer.call_args.kwargs["status"] == "completed"
    emit.assert_not_called()


@pytest.mark.parametrize(
    "ack, elected",
    [
        pytest.param({"accepted": True, "status": "completed", "chat_elected": True}, True, id="elected"),
        pytest.param(None, False, id="missing-ack"),
        pytest.param({"accepted": False, "status": "completed", "chat_elected": True}, False, id="refused"),
        pytest.param({"accepted": True, "status": "verifying", "chat_elected": True}, False, id="wrong-status"),
        pytest.param({"accepted": True, "status": "completed", "chat_elected": False}, False, id="unelected"),
    ],
)
def test_positive_source_proof_requires_durable_chat_election(ack, elected):
    from app.services.write_success_verification import _finalize_verified_write_run

    run_row = {
        "status": "verifying",
        "triggered_by": "11111111-1111-1111-1111-111111111111",
        "parameters": {
            "conversation_id": "conv-1",
            "verification_owns_terminal": True,
            "verification_status": "pending",
            "execution_lifecycle": "verifying",
            "integration": "hubspot",
            "label": "Create contact",
        },
    }
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
        run_row
    ]
    persist = MagicMock()
    persist.execute.return_value.data = ack
    def rpc(name, args):
        if name == "persist_workflow_run_outcome":
            return persist
        assert name == "checkpoint_workflow_run_outcome" and elected
        assert args["p_run_id"] == "run-1" and args["p_org_id"] == "org-1"
        assert args["p_status"] == "completed" and args["p_receipt"]["run_persisted"] is True
        checkpoint = MagicMock()
        checkpoint.execute.return_value.data = {
            "accepted": True, "status": "completed",
            "receipt": {**args["p_receipt"], "status": "completed", "complete": False},
        }
        return checkpoint
    client.rpc.side_effect = rpc
    update_run = MagicMock()
    emit = MagicMock()
    with (
        patch("app.workflows.repository.merge_run_parameters"),
        patch("app.workflows.repository.update_run", update_run),
        patch("app.services.notification_emitter.emit_notification", emit),
        patch(
            "app.services.execution_outcome._write_audit",
            return_value="workflow.execute.completed",
        ),
        patch(
            "app.services.execution_outcome._record_learning",
            return_value="workflow_executed",
        ),
        patch(
            "app.services.execution_outcome._record_play_actioned_result",
            return_value=False,
        ),
        patch(
            "app.services.execution_outcome._enqueue_failure_alert_correlation",
            return_value=False,
        ),
    ):
        expected = nullcontext() if elected else pytest.raises(
            RuntimeError, match="Chat completion election was not acknowledged"
        )
        with expected:
            _finalize_verified_write_run(
                client=client,
                org_id="org-1",
                run_id="run-1",
                invoke_action="hubspot.contacts.create",
                verification_kind="entity_get",
                verification={
                    "verified": True,
                    "effect": "created",
                    "detail": "follow_up_entity_get_confirmed",
                    "entity_id": "42",
                    "follow_up_attempted": True,
                },
            )

    calls = [call.args for call in client.rpc.call_args_list]
    persistence = [args for name, args in calls if name == "persist_workflow_run_outcome"]
    assert len(persistence) == 1
    params = persistence[0]
    checkpoints = [args for name, args in calls if name == "checkpoint_workflow_run_outcome"]
    if elected:
        assert checkpoints and checkpoints[-1]["p_finalize"] is True
        assert all(not checkpoint["p_receipt"]["notification_emitted"] for checkpoint in checkpoints)
    else:
        assert len(calls) == 1
    assert params["p_status"] == "completed"
    assert params["p_completion_proven"] is True
    assert params["p_actor_id"] == run_row["triggered_by"]
    assert (params["p_org_id"], params["p_run_id"]) == ("org-1", "run-1")
    persist.execute.assert_called_once_with()
    update_run.assert_not_called()
    emit.assert_not_called()  # The elected worker owns delivery.


def test_field_assert_write_from_chat_passes_the_requested_value():
    """Without request_params the assert has nothing to compare against."""
    plan = _plan(
        "hubspot.deals.update_stage",
        "hubspot",
        {"deal_id": "42", "stage": "closedwon"},
    )
    spies = _finalize(plan, _ok_result("hubspot"))
    scheduler = spies["scheduler"]

    scheduler.assert_called_once()
    kwargs = scheduler.call_args.kwargs
    assert kwargs["invoke_action"] == "hubspot.deals.update_stage"
    assert kwargs["request_params"] == {"deal_id": "42", "stage": "closedwon"}


def test_failed_write_is_not_scheduled_for_verification():
    """Nothing was written, so there is nothing to read back."""
    plan = _plan("hubspot.contacts.create", "hubspot", {"properties": {"email": "a@b.co"}})
    failed = ExecutionResult(
        success=False,
        entity_type="connector",
        entity_id="conn-1",
        connector_management_url="/connectors/conn-1",
        integration="hubspot",
        title="Failed",
        body="Vendor rejected the write.",
        task_label="Failed",
    )
    _finalize(plan, failed)["scheduler"].assert_not_called()


def test_accepted_async_write_is_not_scheduled():
    """No declared read-back mode means no follow-up to schedule."""
    from app.services.write_success_verification import resolve_success_verification

    action = "slack.post_message"
    assert resolve_success_verification(action).mode == "accepted_async"

    plan = _plan(action, "slack", {"channel": "C1", "text": "hi"})
    spies = _finalize(plan, _ok_result("slack"))
    spies["scheduler"].assert_not_called()
    spies["terminalizer"].assert_called_once()
    assert spies["terminalizer"].call_args.kwargs["status"] == "verification_inconclusive"


@pytest.mark.parametrize(
    "action",
    ["hubspot.contacts.create", "hubspot.deals.update_stage"],
)
def test_declared_followup_modes_are_recognised_as_needing_a_read(action: str):
    from app.services.write_success_verification import action_requires_followup_read

    assert action_requires_followup_read(action) is True


def test_accepted_async_actions_do_not_claim_a_followup_read():
    from app.services.write_success_verification import action_requires_followup_read

    assert action_requires_followup_read("slack.post_message") is False
    assert action_requires_followup_read("") is False


@pytest.mark.parametrize("overrides,action,expected", [
    ({}, "hubspot.contacts.create", True),
    ({"outcome_finalized": True}, "hubspot.contacts.create", False),
    ({"outcome_actor_id": "other"}, "hubspot.contacts.create", False),
    ({"verification": {"verified": True}}, "hubspot.contacts.create", False),
    ({}, "hubspot.contacts.update", False),
])
def test_terminal_chat_callback_resumes_only_bound_committed_proof(overrides, action, expected):
    from app.services.write_success_verification import _finalize_verified_write_run

    proof = {"verified": True, "method": "isolated_readback", "entity_id": "original"}
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{
        "status": "completed", "triggered_by": "actor",
        "parameters": {
            "terminal_outcome_version": 2, "outcome_fanout_version": 1,
            "outcome_finalized": False, "verification_owns_terminal": True,
            "invoke_action": "hubspot.contacts.create", "outcome_actor_id": "actor",
            "conversation_id": "conv", "verified_output": {"entity_id": "original"},
            "verification": proof, **overrides,
        },
    }]
    with patch("app.services.execution_outcome.finalize_execution_outcome") as finalize:
        _finalize_verified_write_run(
            client=client, org_id="org", run_id="run", invoke_action=action,
            verification_kind="entity_get",
            verification={"verified": False, "entity_id": "conflicting"},
        )
        if expected:
            finalize.assert_called_once()
            assert finalize.call_args.kwargs["metadata"]["verification"] == proof
            assert finalize.call_args.kwargs["require_chat_election"] is True
        else:
            finalize.assert_not_called()


def test_record_identity_is_not_a_connector_account_for_verification():
    plan = _plan("hubspot.contacts.create", "hubspot", {"email": "a@example.invalid"})
    spies = _finalize(plan, _ok_result("hubspot"), account=None)
    spies["scheduler"].assert_not_called()
    assert spies["terminalizer"].call_args.kwargs["status"] == "verification_inconclusive"


def test_pre_dispatch_failure_run_keeps_requested_workspace():
    plan = _plan("hubspot.contacts.create", "hubspot", {"email": "a@example.invalid"})
    from dataclasses import replace
    spies = _finalize(plan, replace(_ok_result("hubspot"), success=False),
                      account=None, environment="staging", with_context=False)
    assert spies["create_run"].call_args.kwargs["environment_name"] == "staging"
    spies["scheduler"].assert_not_called()


# --- Recovered from historical PR #611 (e2e6c84f): cases development lacked ---


def _finalize_pr611(
    plan: ConnectorActionPlan, result: ExecutionResult, *,
    environment="production", with_context=True, ingress_environment=None,
):
    """Run the real chat finalize path and expose lifecycle write spies."""
    service = ChatConnectorExecutionService()
    scheduler = MagicMock()
    terminalizer = MagicMock()
    update_run = MagicMock()
    merge_params = MagicMock()
    tool_ctx = MagicMock()
    tool_ctx.connector_id = "conn-1"
    tool_ctx.environment_name = environment
    if not with_context:
        tool_ctx = None

    with patch(
        "app.workflows.repository.create_run", return_value={"id": "run-1"}
    ) as create_run, patch("app.workflows.repository.create_step", MagicMock()), patch(
        "app.workflows.repository.update_step", MagicMock()
    ), patch(
        "app.workflows.repository.update_run", update_run
    ), patch(
        "app.workflows.repository.merge_run_parameters", merge_params
    ), patch(
        "app.services.execution_outcome.finalize_execution_outcome", terminalizer
    ), patch(
        "app.services.write_success_verification.schedule_write_success_verification",
        scheduler,
    ):
        service._finalize_connector_outcome(
            MagicMock(),
            org_id="org-1",
            user_id="user-1",
            conversation_id="conv-1",
            plan=plan,
            result=result,
            tool_ctx=tool_ctx,
            connector_id="conn-1",
            environment_name=ingress_environment,
        )
    return {
        "create_run": create_run,
        "scheduler": scheduler,
        "terminalizer": terminalizer,
        "update_run": update_run,
        "merge_params": merge_params,
    }


@pytest.mark.parametrize("success", [True, False])
@pytest.mark.parametrize("context_environment,with_context,ingress_environment,expected", [
    ("synthetic", True, "production", "synthetic"),
    ("staging", True, None, "staging"),
    (None, False, "synthetic", "synthetic"),
    (None, False, None, "production"),
])
def test_connector_outcome_persists_the_execution_environment(
    success, context_environment, with_context, ingress_environment, expected
):
    from dataclasses import replace
    plan = _plan("hubspot.contacts.create", "hubspot", {"properties": {"firstname": "QA"}})
    result = replace(_ok_result("hubspot"), success=success)
    spies = _finalize_pr611(plan, result, environment=context_environment,
                      with_context=with_context, ingress_environment=ingress_environment)
    spies["create_run"].assert_called_once()
    assert spies["create_run"].call_args.kwargs["environment_name"] == expected
