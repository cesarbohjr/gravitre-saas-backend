"""Inert reference fixture: Voice may submit a Play, never approve a Core write.

This tests the actual session cancellation hooks and shared Play service with
synthetic server events. It does not wire Pipecat or trust browser playback
telemetry, and process-local consumption is not a cross-worker claim.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import pytest

from app.routers import plays
from app.services.governed_opportunity_handoff import submit_confirmed_opportunity
from app.services.pipecat_voice.backchannel_classifier import is_bare_confirmation
from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession

_READBACK = "Submit the sales review Play for separate approval?"


@dataclass(frozen=True)
class _Scope:
    actor: str
    org: str
    environment_id: UUID
    environment_name: str
    conversation: UUID
    connection: str


@dataclass(frozen=True)
class _Offer:
    revision: UUID
    scope: _Scope
    reply: int
    opportunity: str
    agent_job: str
    expires_at: int


@dataclass(frozen=True)
class _ServerTurn:
    scope: _Scope
    revision: UUID
    reply: int
    text: str
    final: bool
    now: int


class _OfflineOfferBoundary:
    def __init__(self, connection, member, assessment, settings):
        self.session, self.member = connection, member
        self.assessment, self.settings = assessment, settings
        self.offer: _Offer | None = None

    async def submit(self, turn: _ServerTurn):
        offer, session = self.offer, self.session
        if offer is None:
            return None
        readback = session.recovery_record
        if (
            turn.final is not True or not is_bare_confirmation(turn.text)
            or turn.now >= offer.expires_at or turn.scope != offer.scope
            or turn.revision != offer.revision or turn.reply != offer.reply
            or session.connection_token != offer.scope.connection
            or not session.client_connected or session.superseded
            or session.pending_approval is not None
            or session.reply_id != offer.reply or session.reply_audio_suppressed(offer.reply)
            or readback is None or readback.reply_id != offer.reply or readback.text != _READBACK
            or self.member[0].get("user_id") != offer.scope.actor or self.member[1] != offer.scope.org
        ):
            return None
        # One event loop owns this fixture. No await between match and clear.
        # Do not retry ambiguous submission automatically.
        self.offer = None
        return await submit_confirmed_opportunity(
            opportunity_id=offer.opportunity, confirmed_submission=True,
            agent_job_id=offer.agent_job, member=self.member,
            environment_name=offer.scope.environment_name, settings=self.settings,
            assess_current=self.assessment,
        )


@pytest.fixture
def offer_fixture(monkeypatch):
    session = VoicePipelineSession(reply_id=3)
    session.remember_completed_reply(3, _READBACK)
    scope = _Scope("actor", "tenant", uuid4(), "synthetic", uuid4(), session.connection_token)
    assessor = Mock(return_value={
        "source_runs": {"crm": "crm-scoped", "analytics": "analytics-scoped"},
        "opportunities": [{
            "id": "sales-review", "status": "REVIEW_REQUIRED",
            "play_key": "approved-play", "installation_id": "installed", "workflow_id": "workflow",
        }],
    })
    member = ({"user_id": "actor"}, "tenant", "member")
    gate = _OfflineOfferBoundary(session, member, assessor, object())
    gate.offer = _Offer(uuid4(), scope, 3, "sales-review", "observed-job", 20)
    turn = _ServerTurn(scope, gate.offer.revision, 3, "yes", True, 10)
    canonical = AsyncMock(return_value={"status": "awaiting_approval"})
    monkeypatch.setattr(plays, "_run_play", canonical)
    return SimpleNamespace(gate=gate, turn=turn, canonical=canonical, session=session)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [
    "actor", "org", "environment_id", "environment_name", "conversation", "connection",
    "stale_revision", "wrong_reply", "expired", "interim", "not_affirmed", "clipped",
    "muted", "superseded", "disconnected", "replacement_socket", "competing_approval",
    "readback_missing", "readback_other_text",
])
async def test_non_current_voice_offer_never_submits(offer_fixture, case):
    f = offer_fixture
    t, s = f.turn, f.session
    if case in _Scope.__dataclass_fields__:
        value = uuid4() if isinstance(getattr(t.scope, case), UUID) else "different"
        t = replace(t, scope=replace(t.scope, **{case: value}))
    elif case == "stale_revision":
        t = replace(t, revision=uuid4())
    elif case == "wrong_reply":
        t = replace(t, reply=2)
    elif case == "expired":
        t = replace(t, now=20)
    elif case == "interim":
        t = replace(t, final=False)
    elif case == "not_affirmed":
        t = replace(t, text="yes, but wait")
    elif case == "clipped":
        s.cancel_reply_audio(3)
    elif case == "muted":
        s.mute_reply(3)
    elif case == "superseded":
        s.superseded = True
    elif case == "disconnected":
        s.client_connected = False
    elif case == "replacement_socket":
        f.gate.session = VoicePipelineSession(reply_id=3)
        f.gate.session.remember_completed_reply(3, _READBACK)
    elif case == "competing_approval":
        s.pending_approval = object()
    elif case == "readback_missing":
        s.recovery_record = None
    elif case == "readback_other_text":
        s.remember_completed_reply(3, "Would you like to hear more?")
    else:
        raise AssertionError(case)
    assert await f.gate.submit(t) is None
    f.gate.assessment.assert_not_called()
    f.canonical.assert_not_awaited()


@pytest.mark.asyncio
async def test_voice_submission_claimed_once_and_waits_for_core_approval(offer_fixture):
    f = offer_fixture
    entered = asyncio.Event()
    release = asyncio.Event()

    async def plan(*args, **kwargs):
        entered.set()
        await release.wait()
        return {"status": "awaiting_approval"}

    f.canonical.side_effect = plan
    first = asyncio.create_task(f.gate.submit(f.turn))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert await f.gate.submit(f.turn) is None
    finally:
        release.set()
        result = await first
    f.gate.assessment.assert_called_once()
    assert f.canonical.await_count == 1
    assert f.canonical.await_args.kwargs["agent_job_id"] == "observed-job"
    assert result["canonicalPlayResult"]["status"] == "awaiting_approval"
    assert result["approvalGrantedByIntelligence"] is False
    assert result["businessOutcome"] == "NOT_MEASURED"


@pytest.mark.asyncio
async def test_voice_does_not_retry_ambiguous_play_submission(offer_fixture):
    f = offer_fixture
    f.canonical.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        await f.gate.submit(f.turn)
    assert await f.gate.submit(f.turn) is None
    assert f.canonical.await_count == 1
