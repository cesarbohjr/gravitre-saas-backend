"""3.0-I: spoken yes-wait is hold, not confirm; WRITE never invoked."""
from __future__ import annotations

import pytest

from app.services.intent_gateway import GatewayContext, evaluate_intent_gateway
from app.services.offered_action_continuation import is_confirm_utterance
from app.services.pending_reply_classifier import (
    build_pending_snapshot,
    classify_pending_reply_fast,
)
from app.services.pipecat_voice.voice_tool_narration import will_execute_staged_connector_write
from app.services.react_write_gate import interrupt_blocks_write_commit
from app.services.reference_resolver import resolve_reference
from app.services.spoken_write_approval import classify_spoken_write_approval


PENDING = {
    "pending_task": {
        "id": "pa-write-1",
        "type": "connector_action",
        "status": "awaiting_confirm",
        "invoke_action": "gmail.messages.send",
    }
}


def test_yes_wait_is_hold_commit_not_confirm() -> None:
    spoken = classify_spoken_write_approval("yes wait", task_state=PENDING)
    assert spoken.decision == "hold_commit"
    assert spoken.invoke_allowed is False
    assert spoken.pending_action_id == "pa-write-1"
    assert spoken.as_trace()["provider_invoked"] is False

    ref = resolve_reference("yes wait", PENDING)
    assert ref.kind == "hold_commit"
    assert ref.matched is True

    yes = classify_spoken_write_approval("yes", task_state=PENDING)
    assert yes.decision == "confirm"
    assert yes.invoke_allowed is True
    assert yes.pending_action_id == "pa-write-1"


def test_mismatched_pending_action_does_not_confirm() -> None:
    spoken = classify_spoken_write_approval(
        "yes",
        task_state=PENDING,
        expected_pending_id="other-id",
    )
    assert spoken.invoke_allowed is False
    assert spoken.reason == "pending_action_mismatch"


def test_yes_wait_without_pending_is_still_hold_not_confirm() -> None:
    spoken = classify_spoken_write_approval("yes wait", task_state={})
    assert spoken.decision == "hold_commit"
    assert spoken.invoke_allowed is False


def test_hold_commit_fast_path_and_write_gate() -> None:
    snap = build_pending_snapshot(PENDING)
    assert classify_pending_reply_fast("yes wait", snap) == "hold_commit"
    assert classify_pending_reply_fast("yes", snap) == "confirm"
    assert is_confirm_utterance("yes wait") is False
    assert is_confirm_utterance("yes") is True
    assert interrupt_blocks_write_commit({"reason": "hold_commit"}) is True
    assert interrupt_blocks_write_commit(
        None, task_state={"last_pending_reply_intent": "hold_commit"}
    ) is True
    assert will_execute_staged_connector_write(PENDING, "yes wait") is False
    assert will_execute_staged_connector_write(PENDING, "yes") is True


def test_spoken_confirm_traces_bind_pending_and_never_invoke_on_hold() -> None:
    """3.0-I gate: spoken confirm traces (HTTP spoken_mode path, not VOICE_C mic)."""
    hold = classify_spoken_write_approval("yes wait", task_state=PENDING).as_trace()
    yes = classify_spoken_write_approval("yes", task_state=PENDING).as_trace()
    assert hold["decision"] == "hold_commit"
    assert hold["pending_action_id"] == "pa-write-1"
    assert hold["provider_invoked"] is False
    assert yes["decision"] == "confirm"
    assert yes["pending_action_id"] == "pa-write-1"
    assert yes["invoke_allowed"] is True


@pytest.mark.asyncio
async def test_gateway_shortcuts_yes_wait_before_kernel() -> None:
    decision = await evaluate_intent_gateway(
        GatewayContext(
            message="yes wait",
            spoken_mode=True,
            task_state=PENDING,
            org_id="org",
        )
    )
    assert decision.action == "shortcut"
    assert decision.candidate_id == "spoken_hold_commit"
    assert decision.answer is not None
    assert "holding off" in decision.answer.lower()
    assert "won't send" in decision.answer.lower()
    assert (decision.extras or {}).get("provider_invoked") is False
    assert (decision.extras or {}).get("spoken_write_decision") == "hold_commit"


def test_natural_yes_create_it_confirms_bound_pending() -> None:
    spoken = classify_spoken_write_approval("Yes, create it.", task_state=PENDING)
    assert spoken.decision == "confirm"
    assert spoken.invoke_allowed is True
    assert will_execute_staged_connector_write(PENDING, "Yes, create it.") is True


def test_ambiguous_yes_does_not_invoke() -> None:
    spoken = classify_spoken_write_approval("yes maybe", task_state=PENDING)
    assert spoken.decision == "clarify"
    assert spoken.invoke_allowed is False
    assert will_execute_staged_connector_write(PENDING, "yes maybe") is False


def test_cancelled_and_expired_pending_refuse_confirm() -> None:
    cancelled = {
        "pending_task": {
            **PENDING["pending_task"],
            "status": "cancelled",
        }
    }
    spoken = classify_spoken_write_approval("yes", task_state=cancelled)
    assert spoken.invoke_allowed is False
    assert spoken.decision == "stale"

    expired = {
        "pending_task": {
            **PENDING["pending_task"],
            "expires_at": "2020-01-01T00:00:00+00:00",
        }
    }
    spoken = classify_spoken_write_approval("yes", task_state=expired)
    assert spoken.invoke_allowed is False
    assert spoken.reason == "pending_expired"


def test_completed_pending_does_not_duplicate_write() -> None:
    done = {
        "pending_task": {
            **PENDING["pending_task"],
            "status": "completed",
        }
    }
    spoken = classify_spoken_write_approval("yes", task_state=done)
    assert spoken.invoke_allowed is False
    assert spoken.reason == "already_done"


def test_foreign_actor_and_org_cannot_confirm() -> None:
    bound = {
        "pending_task": {
            **PENDING["pending_task"],
            "org_id": "org-a",
            "actor_id": "user-a",
            "conversation_id": "conv-a",
        }
    }
    foreign_user = classify_spoken_write_approval(
        "yes",
        task_state=bound,
        expected_org_id="org-a",
        expected_actor_id="user-b",
        expected_conversation_id="conv-a",
    )
    assert foreign_user.invoke_allowed is False
    assert foreign_user.reason == "foreign_actor"
    foreign_org = classify_spoken_write_approval(
        "yes",
        task_state=bound,
        expected_org_id="org-b",
        expected_actor_id="user-a",
        expected_conversation_id="conv-a",
    )
    assert foreign_org.invoke_allowed is False
    assert foreign_org.reason == "foreign_org"


def test_in_flight_claim_blocks_second_yes() -> None:
    flying = {
        "pending_task": {
            **PENDING["pending_task"],
            "status": "executing",
            "execution_claim_id": "claim-1",
        }
    }
    spoken = classify_spoken_write_approval("yes", task_state=flying)
    assert spoken.invoke_allowed is False
    assert spoken.reason == "already_claimed"


@pytest.mark.asyncio
async def test_gateway_shortcuts_ambiguous_confirm() -> None:
    decision = await evaluate_intent_gateway(
        GatewayContext(
            message="yes maybe",
            spoken_mode=True,
            task_state=PENDING,
            org_id="org",
            user_id="user-a",
            conversation_id="conv-a",
        )
    )
    assert decision.action == "shortcut"
    assert decision.candidate_id == "spoken_write_clarify"
    assert (decision.extras or {}).get("provider_invoked") is False



@pytest.mark.parametrize("utterance", [
    "Yes, wait.", "Yeah wait a sec", "Yep, hold up", "Okay, hold on please",
    "Sure, not yet", "Yes please wait", "Yes, go ahead. Wait!",
    "Yeah, send it, actually wait", "OK, just a second",
    "Yes, give me a second", "Yes, hang on", "Yes, pause",
    "Yes, don't send it", "Yes, do not send", "Yes, stop",
])
def test_natural_yes_wait_variants_never_authorize_write(utterance: str) -> None:
    result = classify_spoken_write_approval(utterance, task_state=PENDING)
    assert result.decision == "hold_commit"
    assert result.invoke_allowed is False
    assert result.as_trace()["provider_invoked"] is False
    assert will_execute_staged_connector_write(PENDING, utterance) is False


@pytest.mark.parametrize("utterance", [
    "yes maybe", "yes I think", "yeah probably", "okay not sure",
    "sure I guess", "yes sort of", "yes if you want",
])
def test_ambiguous_speech_never_authorizes_write(utterance: str) -> None:
    result = classify_spoken_write_approval(utterance, task_state=PENDING)
    assert result.invoke_allowed is False
    assert will_execute_staged_connector_write(PENDING, utterance) is False


YES_COMMA = ("Yes,", "yes,", " YES , ", "Yes ,")
NOT_A_PLAIN_YES = (
    "Yes, but change the subject", "Yes, but", "Yes, and", "Yes, if it's under ten", "Yes, no", "Yes, wait", "Yes, hold on",
    "Yes, maybe", "Yes, I think so", "Yes, what does it do?", "Yes, send it to Dana instead", "Yes, the other one",
    "Yes, yes", "Yes,,", "Yes,?", "Yes?", "Yes...", "Yes -", "Yes;", ", yes but", "Yes,\nbut not today",
    # Only the word itself was agreed. The others still need to be said without a comma.
    "Okay,", "Ok,", "Sure,", "Yeah,", "Yep,", "Y,", "Go ahead,", "Do it,", "Confirm,", "Approve,", "Approved,", "Sounds good,",
)


@pytest.mark.parametrize("said", YES_COMMA)
def test_yes_with_a_comma_counts_as_yes(said: str) -> None:
    spoken = classify_spoken_write_approval(said, task_state=PENDING)
    assert (spoken.decision, spoken.invoke_allowed, spoken.pending_action_id) == ("confirm", True, "pa-write-1")
    assert resolve_reference(said, PENDING) == resolve_reference("yes", PENDING)
    assert classify_pending_reply_fast(said, build_pending_snapshot(PENDING)) == "confirm"
    assert is_confirm_utterance(said) is True
    assert will_execute_staged_connector_write(PENDING, said) is True


@pytest.mark.parametrize("said", NOT_A_PLAIN_YES)
def test_anything_more_than_yes_and_a_comma_approves_nothing(said: str) -> None:
    from app.services.conversational_execution_service import CONFIRM_PATTERN

    assert CONFIRM_PATTERN.match(said) is None
    assert classify_spoken_write_approval(said, task_state=PENDING).invoke_allowed is False
    assert resolve_reference(said, PENDING).kind != "confirm"
    assert will_execute_staged_connector_write(PENDING, said) is False


@pytest.mark.parametrize("change, asked, reason", [
    ({}, {"expected_pending_id": "other-id"}, "pending_action_mismatch"),
    ({"org_id": "org-1"}, {"expected_org_id": "org-2"}, "foreign_org"),
    ({"actor_id": "ana"}, {"expected_actor_id": "ben"}, "foreign_actor"),
    ({"conversation_id": "c-1"}, {"expected_conversation_id": "c-2"}, "foreign_conversation"),
    ({"expires_at": "2020-01-01T00:00:00+00:00"}, {}, "pending_expired"),
    ({"status": "executed"}, {}, "already_done"),
    ({"status": "executing"}, {}, "already_claimed"),
    ({"status": "awaiting_params"}, {}, "pending_collecting_details"),
])
def test_yes_with_a_comma_is_refused_wherever_yes_is(change: dict, asked: dict, reason: str) -> None:
    state = {"pending_task": {**PENDING["pending_task"], **change}}
    for said in ("yes", "Yes,"):
        spoken = classify_spoken_write_approval(said, task_state=state, **asked)
        assert (spoken.invoke_allowed, spoken.reason) == (False, reason), said


def test_yes_with_a_comma_and_nothing_waiting_approves_nothing() -> None:
    assert classify_spoken_write_approval("Yes,", task_state={}) == classify_spoken_write_approval("yes", task_state={})
    assert classify_spoken_write_approval("Yes,", task_state={}).invoke_allowed is False
