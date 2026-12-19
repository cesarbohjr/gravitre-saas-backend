"""Characterization: which provider voice every voice selection resolves to.

Captured from development BEFORE the voice identity/catalogue resolution code
(code-health register CH-44) was ported, and required to pass unchanged after
it. The expected ids are literals on purpose: no voice may change for any user
until an approved voice list is chosen.

Four paths reach the speech provider, and they are pinned separately because
they do not agree with each other for short custom ids:

- ``resolve_voice_id``: preset keys, the configured default, raw ids.
- live session: ``resolve_voice_and_tts_model`` (Pipecat WebSocket).
- HTTP turn: ``stream_voice_turn_events`` -> provider request URL.
- one-shot synthesis: ``synthesize_speech`` / ``synthesize_speech_stream`` and
  the ``/tts`` + ``/preview`` endpoints -> provider request URL.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent

SARAH = "EXAVITQu4vr4xnSDxMaL"
RACHEL = "21m00Tcm4TlvDq8ikWAM"
ADAM = "pNInz6obpgDQGcFmaJgB"
JOSH = "TxGEqnHWrfWFTfGW9XjX"
ERIC = "cjVigY5qzO86Huf0OWal"
OVERRIDE = "OverrideCaseSensitive123"
CUSTOM = "AbC123def456GHI789"  # 18 chars: a raw, case-sensitive provider id
SHORT = "CustomShort"  # 11 chars: below the raw-id length threshold


def _settings(**kwargs: Any) -> SimpleNamespace:
    base: dict[str, Any] = dict(
        elevenlabs_api_key="k",
        elevenlabs_tts_model="eleven_flash_v2_5",
        elevenlabs_default_voice="sarah",
        elevenlabs_voice_sarah="",
        elevenlabs_voice_rachel="",
        elevenlabs_voice_adam="",
        elevenlabs_voice_josh="",
        elevenlabs_voice_eric="",
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


def _plain() -> SimpleNamespace:
    return _settings()


def _overridden() -> SimpleNamespace:
    """Sarah preset points at a custom voice; the configured default is Adam."""
    return _settings(elevenlabs_voice_sarah=OVERRIDE, elevenlabs_default_voice="adam")


# (settings factory, requested voice) -> (key, provider voice id)
RESOLVE_VOICE_ID_TABLE = [
    (_plain, None, ("sarah", SARAH)),
    (_plain, "", ("sarah", SARAH)),
    (_plain, "   ", ("sarah", SARAH)),
    (_plain, "sarah", ("sarah", SARAH)),
    (_plain, "rachel", ("rachel", RACHEL)),
    (_plain, "adam", ("adam", ADAM)),
    (_plain, "josh", ("josh", JOSH)),
    (_plain, "eric", ("eric", ERIC)),
    (_plain, "SARAH", ("sarah", SARAH)),
    (_plain, " Adam ", ("adam", ADAM)),
    (_plain, CUSTOM, (CUSTOM, CUSTOM)),
    (_plain, CUSTOM.lower(), (CUSTOM.lower(), CUSTOM.lower())),
    (_plain, f"  {CUSTOM}  ", (CUSTOM, CUSTOM)),
    (_plain, "A" * 16, ("A" * 16, "A" * 16)),
    (_plain, "A" * 15, ("sarah", SARAH)),
    (_plain, SHORT, ("sarah", SARAH)),
    (_plain, "unknown", ("sarah", SARAH)),
    (_overridden, None, ("adam", ADAM)),
    (_overridden, "", ("adam", ADAM)),
    (_overridden, "sarah", ("sarah", OVERRIDE)),
    (_overridden, "rachel", ("rachel", RACHEL)),
    (_overridden, SHORT, ("sarah", OVERRIDE)),
    (_overridden, CUSTOM, (CUSTOM, CUSTOM)),
    (lambda: _settings(elevenlabs_default_voice="josh"), None, ("josh", JOSH)),
    (lambda: _settings(elevenlabs_default_voice=""), None, ("sarah", SARAH)),
    (lambda: _settings(elevenlabs_default_voice="nobody"), None, ("sarah", SARAH)),
    (lambda: _settings(elevenlabs_default_voice=CUSTOM), None, (CUSTOM, CUSTOM)),
    (lambda: _settings(elevenlabs_voice_eric=f" {OVERRIDE} "), "eric", ("eric", OVERRIDE)),
]


@pytest.mark.parametrize("factory,requested,expected", RESOLVE_VOICE_ID_TABLE)
def test_resolve_voice_id_table(factory, requested, expected):
    from app.services.tier1_voice_service import resolve_voice_id

    assert resolve_voice_id(factory(), requested) == expected


def _profile(**kwargs: Any) -> dict[str, Any]:
    return {"voice_profile": dict(kwargs)}


def _camel(**kwargs: Any) -> dict[str, Any]:
    return {"voiceProfile": dict(kwargs)}


# (settings factory, agent row, requested voice) -> provider voice id, per path.
# ``live`` is the Pipecat WebSocket session; ``http`` is the HTTP voice turn.
# They differ only where an agent stores an explicit ``voice_id`` that is not a
# 16+ character raw id: live speaks it verbatim, the HTTP turn resolves it like
# any requested voice. That divergence is development behaviour and is pinned,
# not fixed, here.
AGENT_TABLE = [
    # no agent voice: the request, then the configured default
    (_plain, None, None, SARAH, SARAH),
    (_plain, {}, None, SARAH, SARAH),
    (_plain, {"id": "agent-1"}, None, SARAH, SARAH),
    (_plain, {}, "rachel", RACHEL, RACHEL),
    (_plain, {}, " RACHEL ", RACHEL, RACHEL),
    (_plain, {}, CUSTOM, CUSTOM, CUSTOM),
    (_plain, {}, SHORT, SARAH, SARAH),
    (_plain, {"voice_profile": None}, "josh", JOSH, JOSH),
    (_plain, {"voice_profile": "not-a-dict"}, "josh", JOSH, JOSH),
    (_overridden, None, None, ADAM, ADAM),
    (_overridden, {}, "sarah", OVERRIDE, OVERRIDE),
    # agent voice_key wins over the request
    (_plain, _profile(voice_key="adam"), None, ADAM, ADAM),
    (_plain, _profile(voice_key="adam"), "rachel", ADAM, ADAM),
    (_plain, _profile(voice_key=" SARAH "), "rachel", SARAH, SARAH),
    (_overridden, _profile(voice_key=" SARAH "), "rachel", OVERRIDE, OVERRIDE),
    (_plain, _profile(voice_key=CUSTOM), "rachel", CUSTOM, CUSTOM),
    (_plain, _profile(voice_key=SHORT), "rachel", SARAH, SARAH),
    (_plain, _camel(voice_key="josh"), "rachel", JOSH, JOSH),
    # agent voice_id wins over voice_key and the request
    (_plain, _profile(voice_id=CUSTOM), None, CUSTOM, CUSTOM),
    (_plain, _profile(voice_id=CUSTOM, voice_key="adam"), "rachel", CUSTOM, CUSTOM),
    (_plain, _profile(voice_id=f"  {CUSTOM}  "), "rachel", CUSTOM, CUSTOM),
    (_plain, _profile(voice_id=CUSTOM, voice_source="custom_voice_v3"), None, CUSTOM, CUSTOM),
    (_plain, _camel(voice_id=CUSTOM), "rachel", CUSTOM, CUSTOM),
    (_plain, _profile(voice_id="   ", voice_key="eric"), "rachel", ERIC, ERIC),
    # explicit voice_id that is not a 16+ character raw id: the paths diverge
    (_plain, _profile(voice_id=SHORT), "rachel", SHORT, SARAH),
    (_overridden, _profile(voice_id=SHORT), "rachel", SHORT, OVERRIDE),
    (_plain, _profile(voice_id="adam"), "rachel", "adam", ADAM),
    (_plain, _profile(voice_id="Sarah", voice_key="josh"), None, "Sarah", SARAH),
    # ...and a camelCase profile is not treated as explicit on the live path
    (_plain, _camel(voice_id=SHORT, voice_key="adam"), "rachel", SARAH, SARAH),
    (_plain, _camel(voice_id="adam"), "rachel", ADAM, ADAM),
]


@pytest.mark.parametrize("factory,agent,requested,live,_http", AGENT_TABLE)
def test_live_session_voice_table(factory, agent, requested, live, _http):
    from app.services.pipecat_voice.pipeline import resolve_voice_and_tts_model

    voice_id, model = resolve_voice_and_tts_model(factory(), agent=agent, voice_key=requested)
    assert voice_id == live
    assert model == "eleven_flash_v2_5"


class _OneSentence:
    async def execute_task_streaming(self, **_: Any) -> AsyncIterator[Any]:
        yield AssistantStreamEvent(
            sse_type="text-delta", payload={"delta": "Your pipeline has four open deals."}
        )
        yield AssistantStreamComplete(
            full_content="Your pipeline has four open deals.",
            tool_results=[],
            react_result=None,
            model="gpt-test",
            message_id="msg-1",
        )


def _provider_client() -> MagicMock:
    """Stand-in for the ElevenLabs HTTP client: records requests, returns bytes."""
    stream_resp = MagicMock(status_code=200)
    stream_resp.iter_bytes.return_value = [b"ID3audio"]
    stream_cm = MagicMock()
    stream_cm.__enter__.return_value = stream_resp
    client = MagicMock()
    client.is_closed = False
    client.stream.return_value = stream_cm
    client.post.return_value = MagicMock(status_code=200, content=b"ID3audio", headers={})
    return client


def _voice_ids_requested(client: MagicMock) -> list[str]:
    urls = [c.args[1] for c in client.stream.call_args_list]
    urls += [c.args[0] for c in client.post.call_args_list]
    return [u.split("/text-to-speech/")[1].split("?")[0].split("/")[0] for u in urls]


@pytest.mark.asyncio
@pytest.mark.parametrize("factory,agent,requested,_live,http", AGENT_TABLE)
async def test_http_turn_voice_table(monkeypatch, mock_settings, factory, agent, requested, _live, http):
    from app.services import tier1_voice_service as tvs
    from app.services import voice_session_service

    wanted = factory()
    for name in vars(wanted):
        setattr(mock_settings, name, getattr(wanted, name))
    # No database in this test: fail the turn's best-effort reads at once
    # instead of sleeping through the client's connection retries.
    mock_settings.supabase_url = "http://127.0.0.1:9"
    monkeypatch.setattr(
        "postgrest._sync.request_builder.get_retry_delay", lambda _attempt: 0, raising=False
    )
    monkeypatch.setattr(
        "app.operators.agent_intelligence.get_agent_intelligence", lambda: _OneSentence()
    )
    monkeypatch.setattr(voice_session_service, "_PERCEIVE_TTS_CACHE", {})
    client = _provider_client()
    with patch.object(tvs, "_get_elevenlabs_http_client", return_value=client):
        events = [
            e
            async for e in voice_session_service.stream_voice_turn_events(
                settings=mock_settings,
                org_id="org-1",
                user_id="user-1",
                text="How is my pipeline?",
                agent=agent,
                conversation_id="conv-1",
                voice_id=requested,
            )
        ]
    assert any(e.get("type") == "voice.audio.delta" for e in events)
    requested_ids = _voice_ids_requested(client)
    assert requested_ids and set(requested_ids) == {http}


# One-shot synthesis without the exact-id flag: (settings factory, voice) -> id
SYNTHESIS_TABLE = [
    (_plain, None, SARAH),
    (_plain, "adam", ADAM),
    (_plain, "ADAM", ADAM),
    (_plain, CUSTOM, CUSTOM),
    (_plain, SHORT, SARAH),
    (_overridden, None, ADAM),
    (_overridden, "sarah", OVERRIDE),
    (_overridden, SHORT, OVERRIDE),
]


@pytest.mark.parametrize("factory,voice,expected", SYNTHESIS_TABLE)
def test_one_shot_synthesis_voice_table(factory, voice, expected):
    from app.services import tier1_voice_service as tvs

    client = _provider_client()
    with patch.object(tvs, "_get_elevenlabs_http_client", return_value=client):
        _audio, _ctype, meta = tvs.synthesize_speech(factory(), text="Hello", voice_key=voice)
        assert list(tvs.synthesize_speech_stream(factory(), text="Hello", voice_key=voice))
    assert _voice_ids_requested(client) == [expected, expected]
    assert meta["voice_id"] == expected


@pytest.mark.parametrize("factory,voice,expected", [r for r in SYNTHESIS_TABLE if r[1]])
def test_preview_and_tts_endpoints_voice_table(factory, voice, expected):
    """A request that does not ask for an exact id resolves as it always has."""
    from app.routers import voice as voice_router
    from app.services import tier1_voice_service as tvs

    client = _provider_client()
    with patch.object(tvs, "_get_elevenlabs_http_client", return_value=client), patch.object(
        voice_router, "get_supabase_client", return_value=MagicMock()
    ), patch.object(voice_router, "assert_agent_voice_use", return_value=None):
        preview = voice_router.post_voice_preview(
            voice_router.PreviewRequest(voice=voice), {}, None, {}, factory()
        )
        request = MagicMock()
        request.headers = {}
        tts = voice_router.post_tts(
            voice_router.TtsRequest(text="Hello", voice=voice), request, {}, "org-1", {}, factory()
        )
    assert preview.status_code == tts.status_code == 200
    assert _voice_ids_requested(client) == [expected, expected]
