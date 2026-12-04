"""Exercise the actual Voice frame boundary, with no providers or external effects."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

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
    return scope, send, dict(settings=settings, submission=scope,
                             member=({"user_id": "actor"}, "org", "member"),
                             opportunity_id="sales-review", assess_current=Mock())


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
