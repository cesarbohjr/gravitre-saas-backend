"""Exercise the actual Voice frame boundary, with no providers or external effects."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.services.governed_opportunity_handoff import OpportunityReadback
from app.services.offline_play_submission import OfflinePlaySubmission
from app.services.pipecat_voice.offline_play_offer import REVIEW, UNRESOLVED
from tests.master_qa.offline_voice_play_acceptance import drive_finalized_offer


@pytest.fixture
def fixture(monkeypatch):
    settings = SimpleNamespace(
        app_env="test", disable_connectors=True, domain_adaptive_learning_enabled=False,
        nexus_durable_core_handoff_enabled=False,
    )
    scope = OfflinePlaySubmission(uuid4(), uuid4(), uuid4(), uuid4(), "org", "actor", "member")
    send = AsyncMock(return_value={"canonicalPlayResult": {"status": "completed"}})
    monkeypatch.setattr("app.services.pipecat_voice.offline_play_offer.submit_confirmed_opportunity", send)
    assessment = {"opportunities": [{"id": "sales-review", "status": "REVIEW_REQUIRED",
        "play_key": "sales", "installation_id": "install", "workflow_id": str(scope.workflow_id)}],
        "source_runs": {"crm": "crm-run", "analytics": "analytics-run"}}
    return scope, send, dict(settings=settings, submission=scope,
                             member=({"user_id": "actor"}, "org", "member"),
                             opportunity_id="sales-review", assess_current=Mock(return_value=assessment))


@pytest.mark.parametrize("scenario", [
    "wrong_stop", "not_finalized", "browser", "hold_disabled", "clipped", "pending",
    "guardrail", "lost_during_guard", "provisional", "membership_revoked", "mismatched_context",
])
@pytest.mark.asyncio
async def test_real_voice_bridge_never_submits_non_authoritative_turns(monkeypatch, fixture, scenario):
    _scope, send, kwargs = fixture
    message = await drive_finalized_offer(monkeypatch, **kwargs, case=scenario)
    assert message == (None if scenario == "provisional" else REVIEW)
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_voice_never_announces_success_for_unrecognized_core_result(monkeypatch, fixture):
    _scope, send, kwargs = fixture
    assert await drive_finalized_offer(monkeypatch, **kwargs) == UNRESOLVED
    assert send.await_count == 1
    assert send.await_args.kwargs["confirmed_submission"] is True
    assert send.await_args.kwargs["offline_submission"] is kwargs["submission"]


@pytest.mark.asyncio
async def test_uncertain_voice_transport_is_not_announced_as_submitted(monkeypatch, fixture):
    _scope, send, kwargs = fixture
    send.side_effect = TimeoutError
    assert await drive_finalized_offer(monkeypatch, **kwargs) == UNRESOLVED
    assert send.await_count == 1


@pytest.mark.parametrize("case", ["match", "different_revision", "different_text", "expired", "future", "replaced"])
def test_server_readback_binds_one_completed_reply_and_original_expiry(fixture, monkeypatch, case):
    from dataclasses import replace
    from time import monotonic

    from app.services.pipecat_voice.offline_play_offer import OfflineVoicePlayOffer, READBACK_TTL_SECONDS
    from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession

    scope, send, kwargs = fixture
    now = [monotonic()]
    session = VoicePipelineSession(reply_id=7 if case == "different_revision" else 6)
    controller = OfflineVoicePlayOffer(
        settings=kwargs["settings"], session=session, submission=scope,
        reviewed_opportunity=OpportunityReadback.from_assessment(
            kwargs["assess_current"].return_value, kwargs["opportunity_id"]), readback="Review this Play?",
        expected_reply_id=6, environment_name="synthetic",
        resolve_member=lambda: kwargs["member"], assess_current=kwargs["assess_current"],
        clock=lambda: now[0],
    )
    session.offline_play_offer = controller
    assert controller.attest_readback() is False  # No completed reply yet.
    session.remember_completed_reply(session.reply_id, "Other offer?" if case == "different_text" else "Review this Play?")
    record = session.recovery_record
    assert record is not None
    if case == "future":
        session.recovery_record = replace(record, completed_at=record.completed_at + 10)
    if case == "replaced":
        session.offline_play_offer = None
    now[0] = record.completed_at + (READBACK_TTL_SECONDS if case == "expired" else 1)
    assert controller.attest_readback() is (case == "match")
    assert controller.expects_confirmation is (case == "match")
    if case == "match":
        assert controller._presented.expires_at == record.completed_at + READBACK_TTL_SECONDS
        assert controller.attest_readback() is False  # Never refresh the original deadline.
    send.assert_not_awaited()


@pytest.mark.parametrize("field", ["installation_id", "workflow_id", "play_key", "crm", "analytics", "status", "ambiguous"])
@pytest.mark.asyncio
async def test_voice_readback_rechecks_original_opportunity_before_canonical_dispatch(monkeypatch, fixture, field):
    from copy import deepcopy

    from app.routers import plays
    from app.services.governed_opportunity_handoff import submit_confirmed_opportunity

    scope, _mock_send, kwargs = fixture
    monkeypatch.setattr("app.services.pipecat_voice.offline_play_offer.submit_confirmed_opportunity",
                        submit_confirmed_opportunity)
    dispatch = AsyncMock()
    monkeypatch.setattr(plays, "_run_play", dispatch)
    original = kwargs["assess_current"].return_value
    updated = deepcopy(original)
    if field in ("crm", "analytics"):
        updated["source_runs"][field] = "substituted-run"
    elif field == "ambiguous":
        updated["opportunities"].append(deepcopy(updated["opportunities"][0]))
    else:
        updated["opportunities"][0][field] = "changed"
    assessor = Mock(side_effect=[original, updated])
    assert await drive_finalized_offer(monkeypatch, **{**kwargs, "assess_current": assessor}) == REVIEW
    assert assessor.call_count == 2
    dispatch.assert_not_awaited()
