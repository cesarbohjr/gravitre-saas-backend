"""POST /session/turn never proceeds with an agent it could not load for this organization."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.routers import voice

ORG = "11111111-1111-4111-8111-111111111111"
AGENT = "22222222-2222-4222-8222-222222222222"


def _client(rows=None, error=None):
    client = MagicMock()
    execute = client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute
    if error is not None:
        execute.side_effect = error
    else:
        execute.return_value = SimpleNamespace(data=rows)
    return client


def _turn(client):
    started = []

    async def stream(**kwargs):
        started.append(kwargs)
        yield {"type": "voice.text.delta", "delta": "hello"}

    async def never_disconnected():
        return False

    request = SimpleNamespace(headers={"x-org-id": ORG}, is_disconnected=never_disconnected)
    body = voice.SessionTurnRequest(text="hello", agent_id=AGENT, turn_id="t-1")

    async def run():
        with patch.object(voice, "get_supabase_client", return_value=client), \
             patch.object(voice, "resolve_seat_context", return_value={}), \
             patch.object(voice, "assert_agent_voice_use", return_value=None), \
             patch.object(voice, "resolve_qa_force_voice_error", return_value=None), \
             patch("app.services.voice_session_service.stream_voice_turn_events", stream), \
             patch("app.services.voice_session_service.peek_cached_perceive_chunks", return_value=[]):
            response = await voice.post_session_turn(body, request, {"id": "user-1"}, SimpleNamespace())
            return [json.loads(chunk) async for chunk in response.body_iterator]

    return asyncio.run(run()), started


def test_agent_found_in_this_organization_starts_the_turn():
    events, started = _turn(_client(rows=[{"id": AGENT, "org_id": ORG, "name": "Ada"}]))
    assert len(started) == 1 and started[0]["agent"]["name"] == "Ada"
    assert not [e for e in events if e["type"] == "voice.error"]


@pytest.mark.parametrize("client", [_client(rows=[]), _client(error=RuntimeError("database down"))],
                         ids=["not_in_this_organization", "lookup_failed"])
def test_unloaded_agent_never_starts_a_turn(client):
    events, started = _turn(client)
    assert started == []  # no reasoning, no speech, no caller-supplied agent id
    errors = [e for e in events if e["type"] == "voice.error"]
    assert len(errors) == 1 and "Agent voice unavailable" in json.dumps(errors[0])
    assert "database down" not in json.dumps(events)
