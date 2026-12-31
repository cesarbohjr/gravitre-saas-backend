"""C04 a1: an explicit chat confirm acts only on the proposal it names.

A late or replayed Approve must not run a newer or revised proposal, and must
not run a proposal whose approval window has passed. Refusals happen before
the approval-role check and before any execution adapter is reached.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.auth.dependencies import get_current_user, get_environment_context, get_org_context
from app.config import Settings, get_settings
from app.main import app
from tests.routers.test_eco001_chat_execute_ingress import _ScopedClient


def _iso(delta_seconds: int, *, aware: bool = True) -> str:
    moment = datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)
    return (moment if aware else moment.replace(tzinfo=None)).isoformat()


def _pending(**overrides):
    row = {
        "type": "connector_action",
        "status": "awaiting_confirm",
        "id": "proposal-2",
        "expires_at": _iso(600),
        "params": {"kind": "write", "invoke_action": "hubspot.contacts.update", "hitl_action_kind": "write"},
    }
    row.update(overrides)
    return row


def _post(pending, body):
    from fastapi.testclient import TestClient
    from app.routers import assistant
    from app.services import chat_connector_execution_service, chat_orchestration_service
    from app.services import conversation_state_service
    from app.workflows import policy

    settings = Settings(
        app_env="dev", supabase_url="https://test.supabase.co", supabase_anon_key="anon-test",
        supabase_service_role_key="service-role-test", supabase_jwt_secret="jwt-secret-test",
    )
    db = _ScopedClient([{"id": "conversation-a", "org_id": "tenant-a", "user_id": "actor-a"}])
    state_service = MagicMock()
    state_service.get_task_state = AsyncMock(return_value={"pending_task": pending and {"environment_name": "synthetic", **pending}})
    hitl = MagicMock()
    hitl.can_approve.return_value = True
    policy_service = MagicMock()
    policy_service.resolve.return_value = hitl
    execution = SimpleNamespace(success=True, title="Approved write", body="Recorded.", result_url="/runs/x")
    connector = MagicMock()
    connector.execute_confirmed_task = AsyncMock(return_value=execution)
    role = MagicMock(return_value="admin")
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "actor-a"}
    app.dependency_overrides[get_org_context] = lambda: "tenant-a"
    app.dependency_overrides[get_environment_context] = lambda: "synthetic"
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with (
            patch.object(assistant, "get_supabase_client", return_value=db),
            patch.object(conversation_state_service, "get_conversation_state_service", return_value=state_service),
            patch.object(policy, "get_user_role", role),
            patch("app.services.hitl_policy_service.get_hitl_policy_service", return_value=policy_service),
            patch.object(chat_connector_execution_service, "get_chat_connector_execution_service", return_value=connector),
            patch.object(chat_orchestration_service, "get_chat_orchestration_service") as orchestration,
            patch.object(assistant, "_persist_conversation_turn", return_value=(True, "m")),
            patch("app.services.response_composer.compose_user_reply", new_callable=AsyncMock, return_value="Recorded."),
        ):
            response = TestClient(app).post("/api/assistant/conversation/conversation-a/execute", json=body)
        return response, connector, orchestration, role
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "pending, body, code",
    [
        (_pending(), {"confirm": True, "pending_action_id": "proposal-1"}, "pending_action_mismatch"),
        (_pending(id=None), {"confirm": True, "pending_action_id": "proposal-1"}, "pending_action_mismatch"),
        ({}, {"confirm": True, "pending_action_id": "proposal-1"}, "pending_action_mismatch"),
        (_pending(expires_at=_iso(-5)), {"confirm": True}, "pending_expired"),
        (_pending(expires_at=_iso(-5, aware=False)), {"confirm": True, "pending_action_id": "proposal-2"}, "pending_expired"),
        (_pending(type="connector_orchestration", status="awaiting_plan_confirm", expires_at=_iso(-5)),
         {"confirm": True}, "pending_expired"),
    ],
    ids=["older-proposal", "pending-without-id", "nothing-pending", "expired", "expired-naive", "expired-plan"],
)
def test_confirm_for_another_or_expired_proposal_is_refused_before_dispatch(pending, body, code):
    response, connector, orchestration, role = _post(pending, body)
    assert response.status_code == 409, response.text
    body_out = response.json()
    assert body_out["details"]["reason"] == code
    assert body_out["error"]  # user-facing copy for the toast
    connector.execute_confirmed_task.assert_not_awaited()
    orchestration.assert_not_called()
    role.assert_not_called()


@pytest.mark.parametrize("body", [
    {"confirm": True, "pending_action_id": "proposal-2"},
    {"confirm": True},  # clients that do not send the id yet
])
def test_confirm_binds_the_service_to_the_authorized_proposal(body):
    response, connector, _orchestration, _role = _post(_pending(), body)
    assert response.status_code == 200, response.text
    assert connector.execute_confirmed_task.await_args.kwargs["expected_pending_id"] == "proposal-2"


def test_expiry_does_not_apply_to_a_write_queued_for_admins():
    """The admin queue has its own lifecycle; the 30-minute user window is not applied to it."""
    from app.services.spoken_write_approval import confirm_target_refusal

    assert confirm_target_refusal(_pending(status="awaiting_admin_approval", expires_at=_iso(-5)), None) is None
    assert confirm_target_refusal(_pending(expires_at="not-a-date"), None) is None


@pytest.mark.asyncio
async def test_service_refuses_when_the_proposal_changed_after_the_route_authorized_it():
    from app.services.chat_connector_execution_service import ChatConnectorExecutionService

    service = ChatConnectorExecutionService.__new__(ChatConnectorExecutionService)
    service._state = MagicMock()
    service._state.get_task_state = AsyncMock(return_value={"pending_task": _pending(id="proposal-3")})
    service.execute_plan = AsyncMock()
    result = await service.execute_confirmed_task(
        org_id="tenant-a", user_id="actor-a", conversation_id="conversation-a",
        client=MagicMock(), expected_pending_id="proposal-2",
    )
    assert result.success is False
    assert result.error_code == "pending_action_mismatch"
    service.execute_plan.assert_not_awaited()
