"""Provider-free trace through the production Voice ownership/turn fences.

The development base has tagged PCM suppression and stored business outcome
recovery, but not the separate completed-audio retry cache. These tests use
the production surfaces available on that base. They do not certify the
missing retry cache or any physical transport behavior.
"""
import asyncio
from types import SimpleNamespace

import pytest

from app.services import chat_turn_cancel_service as stop
from app.services import voice_barge_in_write as effect
from app.services.approval_expectation import (
    approval_mismatch_reason,
    bind_expected_approval,
    pending_approval_from_state,
)
from app.services.pipecat_voice import voice_connection_recovery as recovery
from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession
from app.services.react_write_gate import WRITE_COMMIT_INTERRUPTED
from app.services.tool_types import ToolValidationError
from app.services.turn_cancellation import TurnCancellation, bound_turn_cancellation


@pytest.fixture(autouse=True)
def isolated_connection_registry(monkeypatch):
    monkeypatch.setattr(recovery, "_redis", lambda _: None)
    monkeypatch.setattr(stop, "get_redis_client", lambda _: None)
    recovery.reset_for_tests()
    stop.reset_local_stops_for_tests()
    effect.reset_write_effects_for_tests()
    yield
    recovery.reset_for_tests()
    stop.reset_local_stops_for_tests()
    effect.reset_write_effects_for_tests()


@pytest.mark.asyncio
@pytest.mark.parametrize("transition", ["correction", "reconnect", "reconnect_before_token_binding"])
async def test_late_reply_and_uncommitted_approval_cannot_follow_the_new_turn(transition):
    org, conversation = "org-1", "voice-1"
    ctx = SimpleNamespace(org_id=org, conversation_id=conversation, settings=None)
    previous = current = VoicePipelineSession()
    recovery.claim_conversation(org, conversation, previous)
    old_reply = previous.begin_reply()
    previous.bind_audio_context("old-tts-context", old_reply)
    old_turn = TurnCancellation()
    if transition != "reconnect_before_token_binding":
        previous.bind_turn_work(old_turn)

    old_worker_ready = asyncio.Event()
    continue_old_worker = asyncio.Event()

    async def delayed_old_write():
        with bound_turn_cancellation(old_turn):
            old_worker_ready.set()
            await continue_old_worker.wait()
            with pytest.raises(ToolValidationError) as blocked:
                await asyncio.to_thread(effect.begin_write_effect, ctx, "gmail.send")
            assert blocked.value.code == WRITE_COMMIT_INTERRUPTED

    old_worker = asyncio.create_task(delayed_old_write())
    await old_worker_ready.wait()
    if transition == "correction":
        previous.cancel_turn_work("correction")
        previous.cancel_reply_audio(old_reply)
    else:
        current = VoicePipelineSession()
        assert recovery.claim_conversation(org, conversation, current) == previous.connection_token
        if transition == "reconnect_before_token_binding":
            # Replacement can land while the old response-start frame is awaited.
            previous.bind_turn_work(old_turn)

    # Opening a turn may clear a conversation marker, but not the old token.
    stop.clear_stop(org, conversation)
    new_turn = TurnCancellation()
    current.bind_turn_work(new_turn)
    new_reply = current.begin_reply()
    continue_old_worker.set()
    await old_worker
    assert [row["status"] for row in effect.write_effects_since(org, conversation, 0)] == [
        effect.STATUS_BLOCKED,
    ]
    late_reply = previous.bind_audio_context("old-tts-context", new_reply)
    assert late_reply == old_reply
    assert previous.reply_audio_suppressed(late_reply)
    assert not current.reply_audio_suppressed(new_reply)
    assert recovery.is_current_connection(org, conversation, current.connection_token)
    if transition != "correction":
        assert not recovery.is_current_connection(org, conversation, previous.connection_token)

    # A newly read same-Goal revision is pending, not a verified business result.
    state = {
        "goal_id": "goal-14",
        "pending_task": {
            "status": "awaiting_confirm",
            "params": {
                "approval_action_id": "approval-current",
                "bound_args_digest": "revision-current",
                "label": "Resolve the currently selected ticket",
            },
        },
    }
    with bound_turn_cancellation(new_turn):
        assert not await asyncio.to_thread(stop.is_stop_requested, org, conversation)
        recovered = recovery.classify_recovery(state)
        assert recovered.kind == recovery.PENDING
        assert not recovered.should_announce
        current.pending_approval = pending_approval_from_state(state)
        assert current.pending_approval is not None
        with bind_expected_approval("approval-stale"):
            assert approval_mismatch_reason(state["pending_task"]) == "approval_revised"
        with bind_expected_approval(current.pending_approval.approval_action_id):
            assert approval_mismatch_reason(state["pending_task"]) is None


def test_supersession_does_not_retire_an_already_started_effect():
    org, conversation = "org-1", "voice-1"
    ctx = SimpleNamespace(org_id=org, conversation_id=conversation, settings=None)
    previous, current = VoicePipelineSession(), VoicePipelineSession()
    recovery.claim_conversation(org, conversation, previous)
    old_turn = TurnCancellation()
    previous.bind_turn_work(old_turn)
    with bound_turn_cancellation(old_turn):
        committed = effect.begin_write_effect(ctx, "gmail.send")
        assert committed is not None
        recovery.claim_conversation(org, conversation, current)
        assert old_turn.cancelled
        effect.finish_write_effect(committed, effect.STATUS_COMPLETED)
    assert [row["status"] for row in effect.write_effects_since(org, conversation, 0)] == [
        effect.STATUS_COMPLETED,
    ]


def test_redis_rejected_connection_is_fenced_before_startup(monkeypatch):
    """Another worker claimed a higher sequence before this connection's EVAL."""
    org, conversation = "org-1", "voice-1"
    key = f"voice:conn:{org}:{conversation}"
    owner = "new-worker@18"

    class ContendedOwner:
        def incr(self, name):
            assert name == "voice:conn-seq"
            return 17

        def eval(self, script, keys, target, attempt, seq, ttl):
            assert keys == 1 and target == key and seq == 17
            assert attempt.endswith("@17")
            assert ttl == recovery.OWNER_TTL_SECONDS
            return owner.encode()

    shared = ContendedOwner()
    monkeypatch.setattr(recovery, "_redis", lambda _: shared)
    events = []
    session = VoicePipelineSession()
    work = TurnCancellation()
    session.bind_turn_work(work)
    reply_id = session.begin_reply()

    assert recovery.claim_conversation(
        org, conversation, session, on_superseded=lambda: events.append("superseded")
    ) == "new-worker"

    assert session.superseded, "the rejected claim must not start as a current conversation"
    assert work.cancelled
    assert session.reply_audio_suppressed(reply_id)
    assert events == ["superseded"]

    # A confirmed loss must stay closed even if Redis goes away afterwards.
    monkeypatch.setattr(recovery, "_redis", lambda _: None)
    assert not recovery.is_current_connection(org, conversation, session.connection_token)


def test_redis_accepted_connection_not_fenced_by_an_older_owner(monkeypatch):
    shared = type("Accepted", (), {
        "incr": lambda self, key: 18,
        "eval": lambda self, *args: b"old-worker@17",
    })()
    monkeypatch.setattr(recovery, "_redis", lambda _: shared)
    session = VoicePipelineSession()
    work = TurnCancellation()
    session.bind_turn_work(work)
    assert recovery.claim_conversation("org-1", "voice-1", session) == "old-worker"
    assert not session.superseded
    assert not work.cancelled


def test_later_shared_ownership_loss_cancels_bound_work_and_survives_outage(monkeypatch):
    class SharedOwner:
        winner = None

        def incr(self, _key):
            return 17

        def eval(self, *_args):
            return None

        def get(self, _key):
            return self.winner

    shared = SharedOwner()
    monkeypatch.setattr(recovery, "_redis", lambda _: shared)
    notices = []
    session = VoicePipelineSession()
    turn = TurnCancellation()
    session.bind_turn_work(turn)
    recovery.claim_conversation("org-1", "voice-1", session, on_superseded=lambda: notices.append("lost"))
    assert recovery.is_current_connection("org-1", "voice-1", session.connection_token)
    assert not turn.cancelled

    shared.winner = b"other-worker@18"
    assert not recovery.is_current_connection("org-1", "voice-1", session.connection_token)
    assert turn.cancelled
    assert session.superseded
    assert notices == ["lost"]

    monkeypatch.setattr(recovery, "_redis", lambda _: None)
    assert not recovery.is_current_connection("org-1", "voice-1", session.connection_token)
    assert notices == ["lost"]
    with bound_turn_cancellation(turn), pytest.raises(ToolValidationError) as blocked:
        effect.begin_write_effect(SimpleNamespace(org_id="org-1", conversation_id="voice-1", settings=None),
                                  "gmail.send")
    assert blocked.value.code == WRITE_COMMIT_INTERRUPTED
