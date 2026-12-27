"""Someone removed from a workspace is refused on their next request, not when a cache expires."""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException, Request
from pipecat.frames.frames import (
    EndFrame,
    EndWorkerFrame,
    ErrorFrame,
    LLMContextFrame,
    OutputAudioRawFrame,
    OutputTransportMessageFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection

from app.auth import dependencies, org_context_cache
from app.core.org_state_cache import invalidate_org_and_users
from app.services.pipecat_voice.access_removed_notice import AccessRemovedNoticeProcessor
from app.services.pipecat_voice.cognitive_llm import GravitreCognitiveLLMService
from app.workflows.policy import ACCESS_REMOVED_MESSAGE, not_a_member_detail

ORG = "11111111-1111-4111-8111-111111111111"
SENTENCE = "You no longer have access to this workspace. Nothing was done."


@pytest.fixture
def members(monkeypatch):
    """The live membership table: a set of user ids, read by the real dependency."""
    org_context_cache.clear_org_context_cache()
    people = {"ana", "ben"}
    monkeypatch.setattr(dependencies, "_get_cached_service_client", lambda _s: object())
    monkeypatch.setattr(dependencies, "is_platform_admin", lambda *_: False)
    monkeypatch.setattr("app.services.org_membership.list_member_org_ids", lambda _c, user: [ORG] if user in people else [])
    yield people
    org_context_cache.clear_org_context_cache()


async def enter(user: str) -> str | None:
    request = Request({"type": "http", "headers": [(b"x-org-id", ORG.encode())], "query_string": b"", "path": "/", "method": "GET"})
    return await dependencies.get_org_context(request, {"user_id": user}, SimpleNamespace(msp_parent_org_enabled=False))


@pytest.mark.asyncio
async def test_a_removed_member_is_refused_on_the_next_request(members):
    assert await enter("ana") == ORG and await enter("ben") == ORG
    members.discard("ana")
    invalidate_org_and_users(ORG, ["ana"])
    with pytest.raises(HTTPException) as refused:
        await enter("ana")
    assert refused.value.status_code == 403
    assert org_context_cache.get_cached_org_context("ben", ORG) == (ORG, False)


@pytest.mark.asyncio
async def test_a_lookup_from_before_the_removal_is_not_remembered(members, monkeypatch):
    """The lookup reads "member", the person is removed, and only then does the lookup's answer arrive."""
    looked, release = asyncio.Event(), asyncio.Event()

    async def slow(*_a, **_k):
        answer = ORG if "ana" in members else None
        looked.set()
        await release.wait()
        if answer is None:
            raise dependencies._OrgContextForbidden
        return answer

    real = dependencies._resolve_org_context_live
    monkeypatch.setattr(dependencies, "_resolve_org_context_live", slow)
    early = asyncio.create_task(enter("ana"))
    await looked.wait()
    members.discard("ana")
    invalidate_org_and_users(ORG, ["ana"])
    monkeypatch.setattr(dependencies, "_resolve_org_context_live", real)
    # A request made after the removal doesn't join the old lookup either.
    with pytest.raises(HTTPException):
        await asyncio.wait_for(enter("ana"), 5)
    release.set()
    assert await early == ORG
    with pytest.raises(HTTPException):
        await enter("ana")


@pytest.mark.asyncio
async def test_a_request_during_the_removal_never_joins_the_old_lookup(monkeypatch):
    """The removal is on another thread. A request that sees its new epoch must not still find the old lookup."""
    key, found = f"ana:{ORG}", []

    class Slow(dict):
        def pop(self, *args):
            reader.start()
            reader.join(0.2)  # Waits for the lock, or, without it, reads the half-finished state now.
            return super().pop(*args)

    reader = threading.Thread(target=lambda: found.append((org_context_cache.org_context_epoch(), key in inflight)))
    inflight = Slow({key: object()})
    monkeypatch.setattr(org_context_cache, "_INFLIGHT", inflight)
    before = org_context_cache.org_context_epoch()
    org_context_cache.forget_user_org_context("ana")
    reader.join(5)
    assert found == [(before + 1, False)]


def test_a_failing_cache_elsewhere_does_not_keep_access(monkeypatch):
    org_context_cache.set_cached_org_context("ana", ORG, org_id=ORG, forbidden=False)
    monkeypatch.setattr("app.middleware.billing_gate.invalidate_billing_gate", MagicMock(side_effect=RuntimeError("down")), raising=False)
    invalidate_org_and_users(ORG, ["ana"])
    assert org_context_cache.get_cached_org_context("ana", ORG) is None


def voice(error: Exception) -> tuple[GravitreCognitiveLLMService, list]:
    service = GravitreCognitiveLLMService(app_settings=SimpleNamespace(), org_id=ORG, user_id="ana",
                                          conversation_id="c", require_history_access=AsyncMock(side_effect=error))
    pushed: list = []

    async def push(frame, direction=FrameDirection.DOWNSTREAM):
        pushed.append((frame, direction))

    service.push_frame = push
    service.push_error = AsyncMock()
    return service, pushed


@pytest.mark.asyncio
async def test_voice_says_access_was_removed_then_ends_the_session(monkeypatch):
    service, pushed = voice(dependencies._OrgContextForbidden())
    said = AsyncMock()
    monkeypatch.setattr(service, "_speak_narration_now", said)
    await service.process_frame(LLMContextFrame(LLMContext(messages=[{"role": "user", "content": "Start my goal"}])), FrameDirection.DOWNSTREAM)
    assert said.await_args.args[0] == SENTENCE
    assert service.access_removed and service._carry_user_text is None
    assert [d for f, d in pushed if isinstance(f, EndWorkerFrame)] == [FrameDirection.UPSTREAM]
    assert not [f for f, _ in pushed if isinstance(f, ErrorFrame)]


@pytest.mark.asyncio
async def test_voice_does_not_claim_removal_when_membership_could_not_be_read(monkeypatch):
    service, pushed = voice(dependencies._OrgContextUnavailable())
    said = AsyncMock()
    monkeypatch.setattr(service, "_speak_narration_now", said)
    await service.process_frame(LLMContextFrame(LLMContext(messages=[{"role": "user", "content": "Start my goal"}])), FrameDirection.DOWNSTREAM)
    said.assert_not_awaited()
    assert not service.access_removed
    assert [f for f, _ in pushed if isinstance(f, ErrorFrame)] and not [f for f, _ in pushed if isinstance(f, EndWorkerFrame)]


@pytest.mark.asyncio
@pytest.mark.parametrize("removed", [True, False])
async def test_the_final_refusal_follows_the_speech_and_precedes_the_end(removed):
    notice, sent = AccessRemovedNoticeProcessor(removed=lambda: removed), []

    async def push(frame, _direction=FrameDirection.DOWNSTREAM):
        sent.append(frame)

    notice.push_frame = push
    await notice.process_frame(EndFrame(), FrameDirection.DOWNSTREAM)
    if not removed:
        assert [type(f) for f in sent] == [EndFrame]
        return
    assert [type(f) for f in sent] == [OutputAudioRawFrame, OutputTransportMessageFrame, EndFrame]
    assert sent[1].message == {"type": "error", "error": SENTENCE, "error_class": "forbidden"}


@pytest.mark.parametrize(("memberships", "expected"), [
    ([], {"error": SENTENCE, "error_class": "forbidden"}),
    (OSError("down"), {"error": "Voice couldn't check your workspace access. Try again.", "error_class": "service_failure"}),
])
def test_a_new_voice_connection_is_refused_in_the_same_words(monkeypatch, memberships, expected):
    from app.routers import pipecat_voice as socket

    monkeypatch.setattr(socket, "get_supabase_client", MagicMock())
    monkeypatch.setattr(socket, "is_platform_admin", lambda *_: False)
    monkeypatch.setattr(socket, "list_member_org_ids", MagicMock(
        side_effect=memberships if isinstance(memberships, Exception) else None, return_value=memberships))
    assert socket._resolve_session_access(object(), user_id="ana", requested_org=ORG, agent_id=None) == expected


def test_one_sentence():
    assert ACCESS_REMOVED_MESSAGE == SENTENCE and not_a_member_detail()["message"] == SENTENCE
