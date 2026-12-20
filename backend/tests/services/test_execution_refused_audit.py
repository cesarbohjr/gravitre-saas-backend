"""Scoped refusal audit when a confirmed connector write is blocked before it runs.

Nexus ruling (a, amended) on the phase2 approve cases: the blocked branch of
the connector turn writes ``connector_action.execution.refused`` with the facts
of the availability check it used, the integration and action, the pending
task's type and status as read, and the run id if one was persisted. A write
that passes the check and then fails at the provider writes no refusal audit.
No message text, recipient or arguments.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.conversational_execution_service import ExecutionResult
from app.services.model_router import ModelRouter
from tests.operators.test_agent_intelligence import intelligence  # noqa: F401
from tests.services.test_shortcut_scoped_audits import _stream

_SECRET = "secret-marker@test.example"
_ACTION = "connector_action.execution.refused"


def _seed(**args):
    return {
        "pending_task": {
            "type": "connector_action",
            "status": "awaiting_confirm",
            "params": {
                "label": "Send Gmail message",
                "tool_name": "gmail_messages_send",
                "integration": "gmail",
                "invoke_action": "gmail.messages.send",
                "kind": "write",
                **({"args": args} if args else {}),
            },
        }
    }


def _availability(**fields):
    row = {
        "vendor": "gmail",
        "execution_available": False,
        "auth_status": "pending_auth",
        "blocking_reason": "pending_auth",
        "display_status": "disconnected",
        "health_status": "disconnected",
        "connected": False,
    }
    row.update(fields)
    return row


async def _approve(intelligence, *, availability, state, query="aprove", conversation_id="conv-1", extra=()):  # noqa: F811
    with patch(
        "app.services.chat_connector_execution_service.find_integration_availability",
        return_value=availability,
    ), patch("app.workflows.repository.create_run", return_value={"id": "run-1"}), patch(
        "app.workflows.repository.create_step", return_value={"id": "step-1"}
    ), patch("app.workflows.repository.update_run"), patch(
        "app.workflows.repository.update_step"
    ), patch("app.workflows.repository.merge_run_parameters"), patch(
        # "aprove" is the probe's misspelt approval; the keyword path misses it and
        # the model classifier decides. Pin that decision so routing never depends
        # on timing or load.
        "app.services.pending_reply_classifier._model_pending_reply_intent",
        new=AsyncMock(return_value="confirm"),
    ), patch(
        # The persona lookup reads conversation state through its own import,
        # which _stream does not stub; keep it off the network.
        "app.services.persona_service.get_persona_service",
        return_value=MagicMock(
            get_persona_for_request=AsyncMock(
                return_value={"persona_key": "friendly_assistant", "system_prompt_modifier": ""}
            )
        ),
    ):
        from contextlib import ExitStack

        from app.services.chat_turn_cancel_service import reset_local_stops_for_tests

        # A stop left for org-1/conv-1 by an earlier test in this worker would end
        # the turn as "cancelled" before routing (seen in full-suite runs).
        reset_local_stops_for_tests()
        with ExitStack() as stack:
            # No model or provider call: every ModelRouter.complete raises, and the
            # callers on this path (parameter extraction, reply composer) fall back.
            # Without this the composer posts to the live provider with the dummy
            # key, and policy/budget/cost checks hit the fake Supabase host.
            stack.enter_context(
                patch.object(
                    ModelRouter,
                    "complete",
                    new=AsyncMock(side_effect=RuntimeError("no model call in this test")),
                )
            )
            for p in extra:
                stack.enter_context(p)
            return await _stream(
                intelligence, query=query, conversation_id=conversation_id, state=state
            )


def _refusals(submitted):
    return [a for a in submitted if a.get("action") == _ACTION]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("availability", "facts"),
    [
        (
            None,
            {
                "availability_found": False,
                "execution_available": False,
                "auth_status": None,
                "blocking_reason": None,
                "display_status": None,
                "health_status": None,
                "availability_error_code": "connector_not_connected",
            },
        ),
        (
            _availability(auth_status="auth_expired", blocking_reason="token_expired", display_status="error"),
            {
                "availability_found": True,
                "execution_available": False,
                "auth_status": "auth_expired",
                "blocking_reason": "token_expired",
                "display_status": "error",
                "health_status": "disconnected",
                "availability_error_code": "auth_expired",
            },
        ),
    ],
)
async def test_blocked_confirmation_writes_refusal_audit(intelligence, availability, facts):  # noqa: F811
    done, submitted = await _approve(
        intelligence, availability=availability, state=_seed(to=_SECRET, subject="Hi", body="Hello")
    )
    assert "Settings" in done.full_content or "connect" in done.full_content.lower()
    audits = _refusals(submitted)
    assert len(audits) == 1
    audit = audits[0]
    assert audit["resource_type"] == "conversation"
    assert audit["resource_id"] == "conv-1"
    assert audit["actor_id"] == "user-1"
    assert audit["org_id"] == "org-1"
    assert audit["metadata"] == {
        "integration": "gmail",
        "invoke_action": "gmail.messages.send",
        "pending_task_type": "connector_action",
        "pending_task_status": "awaiting_confirm",
        "run_id": "run-1",
        "error_code": "connector_not_connected",
        **facts,
    }
    assert _SECRET not in repr(audit)
    assert "aprove" not in repr(audit)


@pytest.mark.asyncio
async def test_blocked_confirmation_without_conversation_writes_no_refusal_audit(intelligence):  # noqa: F811
    _, submitted = await _approve(
        intelligence, availability=None, state=_seed(), conversation_id=None
    )
    assert not _refusals(submitted)


@pytest.mark.asyncio
async def test_provider_failure_after_the_check_writes_no_refusal_audit(intelligence):  # noqa: F811
    """A write that passes the availability check and fails at the provider is not a refusal."""
    from app.services.chat_connector_execution_service import (
        ChatConnectorExecutionService,
    )

    failed = ExecutionResult(
        success=False,
        entity_type="connector",
        entity_id="",
        title="Send Gmail message",
        body="Gmail rejected the message.",
        integration="gmail",
        error_code="provider_error",
    )
    execute = AsyncMock(return_value=failed)
    done, submitted = await _approve(
        intelligence,
        availability=_availability(
            execution_available=True, auth_status="connected", blocking_reason=None,
            display_status="connected", health_status="healthy", connected=True,
        ),
        state=_seed(to=_SECRET, subject="Hi", body="Hello"),
        query="yes, send it",
        extra=(
            patch.object(ChatConnectorExecutionService, "_execute_plan", execute),
            patch.object(ChatConnectorExecutionService, "_user_can_approve_writes", return_value=True),
        ),
    )
    assert execute.await_count >= 1, done.full_content
    assert not _refusals(submitted)


def _stored_seed(**args):
    """The seed as conversation state stores it: the write path bridges a
    params-only pending write into a canonical ExecutionPlan on save."""
    from app.services.execution_plan_adapters import enrich_task_state_patch

    seed = _seed(**args)
    return {**seed, **enrich_task_state_patch(seed, current_state={})}


def test_bridged_plan_names_the_pending_write_from_its_params():
    from app.services.execution_dispatch import resolve_executable_connector_plan

    state = _stored_seed(to=_SECRET, subject="Hi", body="Hello")
    step = state["execution_plan"]["steps"][0]
    assert (step["action_key"], step["connector_id"]) == ("gmail.messages.send", "gmail")
    plan = resolve_executable_connector_plan(state)
    assert (plan.invoke_action, plan.integration) == ("gmail.messages.send", "gmail")
    assert plan.args == {"to": _SECRET, "subject": "Hi", "body": "Hello"}


@pytest.mark.asyncio
async def test_blocked_confirmation_of_a_stored_pending_write_names_its_action(intelligence):  # noqa: F811
    """imperfect_aprove_pending: the refusal audit named "pending_action" / "connector"."""
    _, submitted = await _approve(
        intelligence, availability=None, state=_stored_seed(to=_SECRET, subject="Hi", body="Hello")
    )
    audits = _refusals(submitted)
    assert len(audits) == 1
    meta = audits[0]["metadata"]
    assert (meta["invoke_action"], meta["integration"]) == ("gmail.messages.send", "gmail")
    assert meta["availability_error_code"] == "connector_not_connected"
    assert _SECRET not in repr(audits[0])
