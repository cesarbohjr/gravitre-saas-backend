"""POST /session/turn says and shows nothing before the organization and seat checks pass.

Even with a warmed PERCEIVE audio chunk in the worker cache and a non-empty standing
draft, a caller without an organization or without a voice seat receives only the
acceptance byte and the refusal: no text, timing or audio events.
"""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.routers import voice

ORG = "11111111-1111-4111-8111-111111111111"
AGENT = "22222222-2222-4222-8222-222222222222"
SPEECH_EVENTS = {
    "voice.text.delta", "voice.ttft", "voice.ttfa", "voice.agent_speech.start", "voice.audio.delta",
}


def _turn(*, headers, seat_error=None):
    started = []
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = (
        SimpleNamespace(data=[{"id": AGENT, "org_id": ORG, "name": "Ada"}])
    )

    async def stream(**kwargs):
        started.append(kwargs)
        yield {"type": "voice.text.delta", "delta": "authorised reply"}

    async def never_disconnected():
        return False

    def seat(*_args, **_kwargs):
        if seat_error is not None:
            raise seat_error
        return {}

    request = SimpleNamespace(headers=headers, is_disconnected=never_disconnected)
    body = voice.SessionTurnRequest(text="hello", agent_id=AGENT, turn_id="t-1", voice="sarah")

    async def run():
        with patch.object(voice, "get_supabase_client", return_value=client), \
             patch.object(voice, "resolve_seat_context", side_effect=seat), \
             patch.object(voice, "assert_agent_voice_use", return_value=None), \
             patch.object(voice, "resolve_qa_force_voice_error", return_value=None), \
             patch("app.services.voice_slo.EARLY_PERCEIVE_DRAFT", "One moment."), \
             patch("app.services.voice_session_service.stream_voice_turn_events", stream), \
             patch("app.services.voice_session_service.peek_cached_perceive_chunks",
                   return_value=[b"cached-audio-1", b"cached-audio-2"]):
            response = await voice.post_session_turn(body, request, {"id": "user-1"}, SimpleNamespace())
            return [json.loads(chunk) async for chunk in response.body_iterator]

    return asyncio.run(run()), started


@pytest.mark.parametrize(
    ("headers", "seat_error"),
    [
        ({}, None),
        ({"x-org-id": ORG}, HTTPException(status_code=403, detail="No voice seat")),
    ],
    ids=["no_organization", "seat_check_refused"],
)
def test_refused_turn_emits_no_speech_events(headers, seat_error):
    events, started = _turn(headers=headers, seat_error=seat_error)
    assert started == []
    types = [e["type"] for e in events]
    assert types == ["voice.session.accepted", "voice.error"], types
    assert events[-1]["error_class"] == "unauthorized"
    assert not SPEECH_EVENTS & set(types)
    assert "cached-audio" not in json.dumps(events) and "One moment." not in json.dumps(events)


def test_authorised_turn_speaks_only_through_the_guarded_stream():
    events, started = _turn(headers={"x-org-id": ORG})
    assert len(started) == 1
    # The router pre-spoke nothing, so the service must not be told to skip its own gated sentence.
    assert started[0].get("skip_early_perceive", False) is False
    assert [e["type"] for e in events] == ["voice.session.accepted", "voice.text.delta"]
    assert events[1]["delta"] == "authorised reply"
