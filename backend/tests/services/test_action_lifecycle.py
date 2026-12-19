"""Crash-boundary coverage for one logical action (no second orchestrator)."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.action_lifecycle import (
    claim_pending_write,
    composer_truth_headline,
    existing_successful_write,
    persist_uncertain_outcome_patch,
    persist_write_outcome_patch,
    recover_orphaned_executing,
    semantic_stage_from_state,
    write_plan_for_action,
)
from app.services.chat_connector_models import ConnectorActionPlan
from app.services.execution_plan_adapters import enrich_task_state_patch
from app.services.execution_plan_service import ExecutionPlan, ExecutionStep, apply_observations_to_plan
from app.services.execution_plan_service import ExecutionObservation
from app.services.post_action_experience_service import enrich_execution_turn
from app.services.conversational_execution_service import ExecutionResult


def _plan() -> ConnectorActionPlan:
    return ConnectorActionPlan(
        tool_name="hubspot_contacts_create",
        invoke_action="hubspot.contacts.create",
        integration="hubspot",
        kind="write",
        label="HubSpot contact created",
        args={"email": "placeholder.isolated@gravitre-smoke.example.com"},
        requires_approval=True,
    )


def _compose_state() -> dict:
    return {
        "execution_plan": ExecutionPlan(
            plan_id="compose-1",
            summary="Respond",
            source="default_compose",
            terminal_status="running",
            steps=[
                ExecutionStep(
                    step_id="compose",
                    title="Compose answer",
                    kind="compose",
                    status="pending",
                )
            ],
        ).as_dict(),
        "pending_task": {
            "type": "connector_action",
            "status": "awaiting_confirm",
            "params": {
                "invoke_action": "hubspot.contacts.create",
                "integration": "hubspot",
                "kind": "write",
                "args": {"email": "placeholder.isolated@gravitre-smoke.example.com"},
            },
        },
    }


def test_a_claim_before_provider_invoke() -> None:
    outcome, claimed = claim_pending_write(_compose_state()["pending_task"])
    assert outcome == "claimed"
    assert claimed["status"] == "executing"
    assert claimed["execution_claim_id"]


def test_b_observation_persisted_after_invoke() -> None:
    patch = persist_write_outcome_patch(
        task_state=_compose_state(),
        connector_plan=_plan(),
        success=True,
        summary="created",
        structured={"contact": {"id": "278948763624"}, "id": "278948763624"},
        pending_task=_compose_state()["pending_task"],
        verification=None,
    )
    obs = patch["execution_observations"]
    assert obs
    assert obs[-1]["structured"]["provider_record_id"] == "278948763624"
    assert patch["execution_plan"]["terminal_status"] != "running"
    assert patch["pending_task"]["lifecycle"] == "VERIFYING"
    assert patch["pending_task"]["status"] == "verifying"
    assert semantic_stage_from_state(patch) == "VERIFYING"


def test_c_observation_then_terminalize() -> None:
    plan = write_plan_for_action(_plan(), existing=ExecutionPlan.from_dict(_compose_state()["execution_plan"]))
    obs = ExecutionObservation(
        step_id="connector_primary",
        connector_id="hubspot",
        success=True,
        summary="created",
        structured={"provider_record_id": "1"},
    )
    # A provider record id alone is acceptance, not proof: the write step waits.
    pending = apply_observations_to_plan(plan, [obs])
    assert pending.steps[0].status == "running"
    assert pending.terminal_status != "completed"
    proven = ExecutionObservation(
        step_id="connector_primary",
        connector_id="hubspot",
        success=True,
        summary="created",
        structured={
            "provider_record_id": "1",
            "verification": {"verified": True, "method": "entity_get", "read_action": "hubspot.contacts.get"},
        },
    )
    updated = apply_observations_to_plan(plan, [proven])
    assert updated.steps[0].status == "completed"
    assert updated.terminal_status == "completed"


def test_d_approval_consumed_before_execute() -> None:
    first, claimed = claim_pending_write(_compose_state()["pending_task"])
    assert first == "claimed"
    second, _ = claim_pending_write(claimed)
    assert second == "already_claimed"


def test_e_uncertain_timeout_does_not_complete() -> None:
    patch = persist_uncertain_outcome_patch(
        task_state=_compose_state(),
        connector_plan=_plan(),
        summary="timeout",
        error="timeout",
    )
    assert patch["pending_task"]["status"] == "outcome_uncertain"
    assert patch["action_lifecycle"] == "OUTCOME_UNCERTAIN"
    assert patch["execution_plan"]["terminal_status"] != "completed"


def test_f_duplicate_yes_does_not_reclaim() -> None:
    pending = dict(_compose_state()["pending_task"])
    pending["status"] = "executed"
    outcome, _ = claim_pending_write(pending)
    assert outcome == "already_done"
    session = {
        "connector_session": {
            "stepOutputs": {
                "connector_hubspot.contacts.create": {
                    "invokeAction": "hubspot.contacts.create",
                    "success": True,
                    "structured": {"id": "278948763624"},
                }
            }
        }
    }
    replay = existing_successful_write(session, invoke_action="hubspot.contacts.create")
    assert replay is not None


def test_existing_successful_write_matches_observation_invoke_action() -> None:
    state = {
        "execution_observations": [
            {
                "success": True,
                "capability_id": "hubspot.contacts.create",
                "structured": {
                    "invoke_action": "hubspot.contacts.create",
                    "provider_record_id": "279246127081",
                },
                "summary": "Created HubSpot contact",
            }
        ]
    }
    replay = existing_successful_write(state, invoke_action="hubspot.contacts.create")
    assert replay is not None
    assert replay["structured"]["provider_record_id"] == "279246127081"


def test_a_new_write_that_follows_an_earlier_one_is_not_its_replay() -> None:
    """The same email offered to a new recipient after the first went out."""
    sent = {
        "connector_session": {
            "stepOutputs": {
                "connector_gmail.messages.send": {
                    "invokeAction": "gmail.messages.send",
                    "success": True,
                    "structured": {"id": "msg-1"},
                }
            }
        },
        "execution_observations": [
            {"success": True, "capability_id": "gmail.messages.send", "resource": "msg-1", "structured": {}}
        ],
    }
    resend = {"type": "connector_action", "status": "awaiting_confirm", "follows_write": "msg-1"}
    assert existing_successful_write({**sent, "pending_task": resend}, invoke_action="gmail.messages.send") is None
    # Any other success of that action is still a replay.
    other = {**resend, "follows_write": "msg-0"}
    assert existing_successful_write({**sent, "pending_task": other}, invoke_action="gmail.messages.send")
    assert existing_successful_write(sent, invoke_action="gmail.messages.send")


def test_g_worker_restart_lease_recovery() -> None:
    pending = {
        "status": "executing",
        "execution_claim_id": "claim-1",
        "claimed_at": (datetime.now(timezone.utc) - timedelta(seconds=900)).isoformat(),
    }
    recovered = recover_orphaned_executing(pending, max_age_seconds=600)
    assert recovered is not None
    assert recovered["status"] == "awaiting_reconciliation"
    fresh = {
        "status": "executing",
        "execution_claim_id": "claim-1",
        "claimed_at": datetime.now(timezone.utc).isoformat(),
    }
    assert recover_orphaned_executing(fresh, max_age_seconds=600) is None


def test_h_refresh_resume_maps_lifecycle() -> None:
    state = persist_write_outcome_patch(
        task_state=_compose_state(),
        connector_plan=_plan(),
        success=True,
        summary="created",
        structured={"id": "99"},
        pending_task=_compose_state()["pending_task"],
        verification={"verified": True, "method": "entity_get", "read_action": "hubspot.contacts.get"},
    )
    assert semantic_stage_from_state(state) == "COMPLETED"
    assert state["execution_plan"]["terminal_status"] == "completed"


def test_i_voice_confirm_uses_same_claim() -> None:
    from app.services.conversational_execution_service import CONFIRM_PATTERN

    assert CONFIRM_PATTERN.match("yes")
    assert CONFIRM_PATTERN.match("Yes.")
    outcome, claimed = claim_pending_write(_compose_state()["pending_task"])
    assert outcome == "claimed"
    assert claim_pending_write(claimed)[0] == "already_claimed"


def test_j_multi_step_parent_not_complete_while_required_running() -> None:
    plan = ExecutionPlan(
        plan_id="wf",
        summary="multi",
        source="orchestration",
        terminal_status="running",
        steps=[
            ExecutionStep(step_id="s1", title="write", kind="write", action_key="hubspot.contacts.create"),
            ExecutionStep(step_id="s2", title="write2", kind="write", action_key="hubspot.notes.create"),
        ],
    )
    obs = ExecutionObservation(step_id="s1", connector_id="hubspot", success=True, summary="one")
    updated = apply_observations_to_plan(plan, [obs])
    assert updated.terminal_status != "completed"
    assert updated.steps[1].status == "pending"


def test_verified_write_follow_up_does_not_reset_terminal() -> None:
    state = persist_write_outcome_patch(
        task_state=_compose_state(),
        connector_plan=_plan(),
        success=True,
        summary="created",
        structured={"id": "278976365530", "email": "ops@alpha.test.gravitre.app"},
        pending_task=_compose_state()["pending_task"],
        verification={"verified": True, "method": "entity_get", "read_action": "hubspot.contacts.get"},
    )
    from app.services.execution_plan_service import reconcile_execution_plan

    continued = reconcile_execution_plan(
        message="Did that contact already get created?",
        task_state=state,
        turn_id="turn-follow",
    )
    assert continued.terminal_status == "completed"
    merged = enrich_task_state_patch(
        {"execution_plan": continued.as_dict()},
        current_state=state,
    )
    assert merged["execution_plan"]["terminal_status"] == "completed"


def test_recent_write_follow_up_uses_observation() -> None:
    from app.services.action_lifecycle import recent_write_status_turn

    state = persist_write_outcome_patch(
        task_state=_compose_state(),
        connector_plan=_plan(),
        success=True,
        summary="created",
        structured={"id": "99", "email": "placeholder.isolated@gravitre-smoke.example.com"},
        pending_task=_compose_state()["pending_task"],
        verification={"verified": True, "method": "entity_get", "read_action": "hubspot.contacts.get"},
    )
    turn = recent_write_status_turn("Did that contact already get created?", state)
    assert turn is not None
    assert turn["provider_write"] is False
    assert "yes" in turn["message"].lower()
    assert "placeholder.isolated@gravitre-smoke.example.com" not in turn["message"]
    ident = recent_write_status_turn("What email was that contact created with?", state)
    assert ident is not None
    assert "placeholder.isolated@gravitre-smoke.example.com" in ident["message"]
    assert ident["provider_write"] is False
    assert "explicit" not in ident["message"].lower()


def test_stale_pending_does_not_mask_verified_observation() -> None:
    from app.services.action_lifecycle import (
        recent_write_status_turn,
        reconcile_stale_pending_to_observation,
    )

    state = persist_write_outcome_patch(
        task_state=_compose_state(),
        connector_plan=_plan(),
        success=True,
        summary="created",
        structured={"id": "279246127081", "email": "gravitrepcmwrite20260924181201@alpha.test.gravitre.app"},
        pending_task=_compose_state()["pending_task"],
        verification={"verified": True, "method": "entity_get", "read_action": "hubspot.contacts.get"},
    )
    original_obs = list(state["execution_observations"])
    state["pending_task"]["status"] = "awaiting_confirm"
    state["execution_plan"]["terminal_status"] = "running"
    assert semantic_stage_from_state(state) == "COMPLETED"
    turn = recent_write_status_turn("Did that contact already get created?", state)
    assert turn is not None
    assert turn["provider_write"] is False
    assert "yes" in turn["message"].lower()
    assert "279246127081" not in turn["message"]
    ident = recent_write_status_turn("What email was that contact created with?", state)
    assert ident is not None
    assert "@" in ident["message"]
    assert "279246127081" in ident["message"]
    recon = reconcile_stale_pending_to_observation(state)
    assert recon is not None
    assert recon["pending_task"]["status"] == "executed"
    assert recon["execution_plan"]["terminal_status"] == "completed"
    assert "execution_observations" not in recon
    assert state["execution_observations"] == original_obs


def test_awaiting_without_observation_stays_awaiting() -> None:
    from app.services.action_lifecycle import (
        recent_write_status_turn,
        reconcile_stale_pending_to_observation,
    )

    state = _compose_state()
    assert semantic_stage_from_state(state) == "AWAITING_APPROVAL"
    turn = recent_write_status_turn("Did that contact already get created?", state)
    assert turn is not None
    assert "need your approval" in turn["message"].lower()
    assert reconcile_stale_pending_to_observation(state) is None


def test_compose_plan_cannot_mask_write_observation() -> None:
    patch = persist_write_outcome_patch(
        task_state=_compose_state(),
        connector_plan=_plan(),
        success=True,
        summary="created",
        structured={"id": "278948763624"},
        pending_task=_compose_state()["pending_task"],
    )
    merged = enrich_task_state_patch(patch, current_state=_compose_state())
    assert merged["execution_plan"]["source"] != "default_compose"
    assert merged["execution_observations"]
    assert merged["execution_plan"]["terminal_status"] in {"partial", "completed"}


def test_composer_does_not_say_done_on_unverified_invoke() -> None:
    text = composer_truth_headline(
        success=True,
        verified=False,
        uncertain=False,
        label="HubSpot contact created",
        body="created",
    )
    assert "Done" not in text
    turn = enrich_execution_turn(
        message="",
        execution=ExecutionResult(
            success=True,
            entity_type="connector",
            entity_id="278948763624",
            title="HubSpot contact created",
            body="Contact created.",
            integration="hubspot",
            structured={"id": "278948763624"},
        ),
        plan=_plan(),
        task_state={},
    )
    assert "Done —" not in turn["message"]
    assert "still checking whether it worked" in turn["message"].lower()


@pytest.mark.parametrize("durable_verified", [True, False])
def test_composer_confirmed_when_verified(durable_verified) -> None:
    turn = enrich_execution_turn(
        message="",
        execution=ExecutionResult(
            success=True,
            entity_type="connector",
            entity_id="278948763624",
            title="HubSpot contact created",
            body="Contact created.",
            integration="hubspot",
            outcome_verified=durable_verified,
            structured={
                "id": "278948763624",
                "verification": {"verified": True, "method": "entity_get", "read_action": "hubspot.contacts.get"},
                "verification_status": "verified",
            },
        ),
        plan=_plan(),
        task_state={},
    )
    if durable_verified:
        assert "confirmed" in turn["message"].lower()
    else:
        assert "I've confirmed" not in turn["message"]
        assert "still checking whether it worked" in turn["message"].lower()


def test_unauthorized_actor_cannot_claim() -> None:
    pending = {
        "status": "awaiting_confirm",
        "actor_id": "user-a",
        "params": {"invoke_action": "hubspot.contacts.create"},
    }
    outcome, _ = claim_pending_write(pending, actor_id="user-b")
    assert outcome == "unauthorized"


def test_stale_completed_cannot_reclaim() -> None:
    outcome, _ = claim_pending_write({"status": "cancelled", "actor_id": "u1"}, actor_id="u1")
    assert outcome == "conflict"


@pytest.mark.asyncio
async def test_cas_second_claim_fails() -> None:
    from app.services.conversation_state_service import ConversationStateService

    svc = ConversationStateService.__new__(ConversationStateService)
    state = {
        "pending_task": {
            "status": "awaiting_confirm",
            "actor_id": "u1",
            "type": "connector_action",
        }
    }

    # Exercise the actual revision/status predicates instead of an RPC stub:
    # the legacy RPC does not protect the approved draft revision.
    from tests.services.fake_supabase_db import FakeSupabaseDB

    db = FakeSupabaseDB()
    db.tables["conversations"] = [{"id": "c1", "org_id": "o1", "task_state": state}]
    svc._client = lambda client=None: db
    first = await svc.compare_and_set_pending_status(
        "c1",
        "o1",
        expected_status="awaiting_confirm",
        updates={"pending_task": {"status": "executing", "execution_claim_id": "a", "claimed_at": "t"}},
        actor_id="u1",
    )
    second = await svc.compare_and_set_pending_status(
        "c1",
        "o1",
        expected_status="awaiting_confirm",
        updates={"pending_task": {"status": "executing", "execution_claim_id": "b", "claimed_at": "t"}},
        actor_id="u1",
    )
    assert first is True
    assert second is False
    stored = db.tables["conversations"][0]["task_state"]
    assert stored["pending_task"]["execution_claim_id"] == "a"
    assert stored["task_revision"] == 1
    assert len(db.writes) == 1


@pytest.mark.asyncio
async def test_duplicate_confirm_skips_second_invoke() -> None:
    from app.services.chat_connector_execution_service import ChatConnectorExecutionService

    svc = ChatConnectorExecutionService.__new__(ChatConnectorExecutionService)
    svc._registry = MagicMock()
    svc._registry.execute_invoke_action = AsyncMock(side_effect=AssertionError("must not invoke"))
    svc.settings = MagicMock()
    state = {
        "pending_task": {
            "type": "connector_action",
            "status": "executed",
            "params": {"invoke_action": "hubspot.contacts.create"},
        },
        "connector_session": {
            "stepOutputs": {
                "x": {
                    "invokeAction": "hubspot.contacts.create",
                    "success": True,
                    "summary": "already",
                    "structured": {"id": "1"},
                }
            }
        },
    }
    result = await svc._replay_existing_write_result(
        state,
        plan=_plan(),
        conversation_id="c1",
        org_id="o1",
        user_id="u1",
        client=None,
        own_terminal_outcome=False,
        classification={},
    )
    assert result is not None
    assert result.structured.get("replayed") is True
    assert result.outcome_verified is False
    assert result.structured["verification_status"] == "unverified"
    svc._registry.execute_invoke_action.assert_not_called()


def test_a_resend_after_a_send_with_no_provider_id_is_not_its_replay() -> None:
    """Microsoft 365 sendMail returns no id; the resend names the earlier send by recipient."""
    from app.services.action_lifecycle import existing_successful_write
    from app.services.pending_write_revision import _sent_record_id

    first = {"params": {"invoke_action": "microsoft365.mail.send", "args": {"to": "Steph@Acme.example"}},
             "result": {"success": True, "entity_id": "connector-1", "structured": {"accepted_async": True}}}
    earlier = _sent_record_id(first)
    assert earlier == "to:steph@acme.example"
    sent = {
        "connector_session": {
            "stepOutputs": {
                "connector_microsoft365.mail.send": {
                    "invokeAction": "microsoft365.mail.send",
                    "success": True,
                    "structured": {"accepted_async": True, "to_recipients": ["steph@acme.example"]},
                }
            }
        },
    }
    resend = {"type": "connector_action", "status": "awaiting_confirm", "follows_write": earlier}
    assert existing_successful_write({**sent, "pending_task": resend}, invoke_action="microsoft365.mail.send") is None
    # The resend's own success (to the new recipient) is still a replay.
    done = {"connector_session": {"stepOutputs": {"x": {
        "invokeAction": "microsoft365.mail.send", "success": True,
        "structured": {"to_recipients": ["mike@acme.example"]}}}}}
    assert existing_successful_write({**done, "pending_task": resend}, invoke_action="microsoft365.mail.send")


def test_missing_actor_cannot_claim_actor_bound_approval():
    assert claim_pending_write({"status": "awaiting_confirm", "actor_id": "owner"})[0] == "unauthorized"


# C04 b1: the write lifecycle only moves forward. An outcome that arrives after
# the same write was already recorded COMPLETED (for example the handler's own
# "awaiting durable completion" patch landing after the durable worker finished)
# must not move it back or replace its evidence.
def _completed_state() -> dict:
    state = _compose_state()
    state.update(persist_write_outcome_patch(
        task_state=state,
        connector_plan=_plan(),
        success=True,
        summary="created",
        structured={"id": "99"},
        pending_task=state["pending_task"],
        verification={"verified": True, "method": "entity_get", "read_action": "hubspot.contacts.get"},
    ))
    assert state["pending_task"]["lifecycle"] == "COMPLETED"
    return state


@pytest.mark.parametrize("late", [
    {"success": True, "awaiting_durable_completion": True,
     "verification": {"required": True, "verified": False, "detail": "durable_run_confirmation_pending"}},
    {"success": True, "verification": {"verified": False, "terminal_inconclusive": True}},
    {"success": True, "verification": None},
    {"success": False, "verification": None, "error": "provider timeout"},
])
def test_late_weaker_outcome_never_moves_completed_back(late: dict) -> None:
    state = _completed_state()
    before = deepcopy(state)
    patch = persist_write_outcome_patch(
        task_state=state,
        connector_plan=_plan(),
        summary="late",
        structured={"id": "99"},
        pending_task=state["pending_task"],
        **late,
    )
    merged = {**state, **patch}
    assert merged["pending_task"] == before["pending_task"]
    assert merged["execution_plan"]["terminal_status"] == "completed"
    assert merged["execution_observations"] == before["execution_observations"]
    assert semantic_stage_from_state(merged) == "COMPLETED"


def test_new_claimed_write_of_the_same_action_still_records_its_outcome() -> None:
    state = _completed_state()
    state["pending_task"] = {**_compose_state()["pending_task"], "status": "executing",
                             "execution_claim_id": "claim-2"}
    patch = persist_write_outcome_patch(
        task_state=state,
        connector_plan=_plan(),
        success=True,
        summary="second write",
        structured={"id": "100"},
        pending_task=state["pending_task"],
        verification={"verified": False, "terminal_inconclusive": True},
    )
    assert patch["pending_task"]["lifecycle"] == "EXECUTED_UNVERIFIED"


def test_failed_write_can_still_be_completed_by_reconciliation() -> None:
    state = _compose_state()
    state.update(persist_write_outcome_patch(
        task_state=state, connector_plan=_plan(), success=False, summary="failed",
        structured={}, pending_task=state["pending_task"], error="timeout",
    ))
    assert state["pending_task"]["lifecycle"] == "FAILED"
    patch = persist_write_outcome_patch(
        task_state=state, connector_plan=_plan(), success=True, summary="applied",
        structured={"id": "99"}, pending_task={**state["pending_task"], "status": "executed"},
        verification={"verified": True, "method": "entity_get", "read_action": "hubspot.contacts.get"},
    )
    assert patch["pending_task"]["lifecycle"] == "COMPLETED"
