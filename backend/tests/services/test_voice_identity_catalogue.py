"""Voice identity and catalogue resolution (code-health register CH-44).

What a selection speaks with is pinned, unchanged, by
test_voice_identity_characterization.py. These tests cover what was added:

- ``resolve_effective_voice``: one read-only answer to "which provider voice".
- ``exact_voice_id``: a preview/synthesis request for an exact provider id.
- ``selected_key`` / ``effective_voice`` on the voice library.
- the approved catalogue: empty by default, filters discovery only.
- the standing-draft audio cache, keyed by exact provider voice id.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.operators.stream_events import AssistantStreamComplete, AssistantStreamEvent
from app.services import voice_session_service
from app.services.tier1_voice_service import DEFAULT_VOICES, VoiceProviderError, resolve_voice_id

SARAH = DEFAULT_VOICES["sarah"]["id"]
RACHEL = DEFAULT_VOICES["rachel"]["id"]
ADAM = DEFAULT_VOICES["adam"]["id"]
OVERRIDE = "OverrideCaseSensitive123"
CUSTOM = "AbC123def456GHI789"
SHORT = "CustomShort"


def _settings(approved: str = "", **kwargs: Any) -> SimpleNamespace:
    base: dict[str, Any] = dict(
        voice_3_approved_voice_ids=approved,
        elevenlabs_api_key="k",
        elevenlabs_tts_model="eleven_flash_v2_5",
        elevenlabs_default_voice="sarah",
        **{f"elevenlabs_voice_{name}": "" for name in DEFAULT_VOICES},
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


def _catalog() -> list[dict[str, Any]]:
    return [
        {"voice_id": "ApprovedCaseSensitive123", "name": "Approved", "categories": ["general"]},
        {"voice_id": "approvedcasesensitive123", "name": "Different", "categories": ["general"]},
        {"voice_id": SARAH, "name": "Sarah", "categories": ["general"]},
    ]


def _provider_client() -> MagicMock:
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
    urls = [c.args[0] for c in client.post.call_args_list]
    urls += [c.args[1] for c in client.stream.call_args_list]
    return [u.split("/text-to-speech/")[1].split("?")[0].split("/")[0] for u in urls]


# --- resolve_effective_voice -------------------------------------------------


def test_effective_voice_precedence_origin_and_source():
    from app.services.voice_agent_profile import resolve_effective_voice

    settings = _settings(elevenlabs_voice_sarah=OVERRIDE, elevenlabs_default_voice="adam")
    custom = {"voice_source": "custom_voice_v3", "voice_id": SHORT, "voice_key": "sarah",
              "unknown": {"preserve": True}}
    before = {**custom, "unknown": dict(custom["unknown"])}
    cases = [
        ({"voice_profile": custom}, "rachel", SHORT, "agent_id"),
        ({"voice_profile": {"voice_id": CUSTOM, "voice_key": "adam"}}, "rachel", CUSTOM, "agent_id"),
        ({"voice_profile": {"voice_key": " SARAH "}}, "rachel", OVERRIDE, "agent_key"),
        ({}, "rachel", RACHEL, "request"),
        (None, None, ADAM, "default"),
    ]
    for agent, requested, expected, origin in cases:
        result = resolve_effective_voice(settings, agent, requested)
        assert (result["voice_id"], result["resolution"]) == (expected, origin)
    assert resolve_effective_voice(settings, {"voice_profile": custom})["voice_source"] == (
        "custom_voice_v3"
    )
    assert resolve_effective_voice(settings)["voice_source"] is None
    # Read-only: the saved profile is never rewritten.
    assert custom == before


def test_effective_voice_ignores_the_approved_catalogue():
    """A saved voice outside the approved list still resolves to itself."""
    from app.services.voice_agent_profile import resolve_effective_voice

    listed = _settings("ApprovedCaseSensitive123")
    unlisted = _settings()
    for agent, requested in [
        (None, None),
        ({}, "adam"),
        ({"voice_profile": {"voice_key": "rachel"}}, None),
        ({"voice_profile": {"voice_id": CUSTOM}}, None),
    ]:
        assert resolve_effective_voice(listed, agent, requested) == resolve_effective_voice(
            unlisted, agent, requested
        )
    assert resolve_voice_id(listed, "sarah") == ("sarah", SARAH)


def test_live_session_resolves_through_effective_voice():
    from app.services.pipecat_voice import pipeline
    from app.services.voice_agent_profile import resolve_effective_voice

    settings = _settings(elevenlabs_default_voice="adam")
    seen: list[tuple[Any, Any]] = []

    def _spy(s: Any, agent: Any = None, requested: Any = None) -> dict[str, Any]:
        seen.append((agent, requested))
        return resolve_effective_voice(s, agent, requested)

    agent = {"voice_profile": {"voice_id": SHORT, "voice_key": "adam"}}
    with patch("app.services.voice_agent_profile.resolve_effective_voice", _spy):
        assert pipeline.resolve_voice_and_tts_model(settings, agent=agent, voice_key="sarah") == (
            SHORT, "eleven_flash_v2_5",
        )
    assert seen == [(agent, "sarah")]


# --- exact_voice_id ----------------------------------------------------------


@pytest.mark.parametrize("voice", [SHORT, "adam", "Sarah", CUSTOM, CUSTOM.lower(), "A" * 15])
def test_exact_voice_id_is_sent_verbatim_by_batch_and_stream(voice):
    """An exact id is never read as a preset name and never replaced by the default."""
    from app.services import tier1_voice_service as tvs

    settings = _settings(elevenlabs_voice_sarah=OVERRIDE, elevenlabs_default_voice="adam")
    client = _provider_client()
    with patch.object(tvs, "_get_elevenlabs_http_client", return_value=client):
        _audio, _ctype, meta = tvs.synthesize_speech(
            settings, text="Hello", voice_key=f"  {voice} ", exact_voice_id=True
        )
        assert list(
            tvs.synthesize_speech_stream(settings, text="Hello", voice_key=voice, exact_voice_id=True)
        )
    assert _voice_ids_requested(client) == [voice, voice]
    assert (meta["voice_id"], meta["voice_key"]) == (voice, voice)


@pytest.mark.parametrize("voice", [None, "", "   "])
def test_exact_voice_id_without_an_id_is_refused_before_any_provider_call(voice):
    from app.services import tier1_voice_service as tvs

    settings = _settings()
    with patch.object(tvs, "_get_elevenlabs_http_client") as client:
        with pytest.raises(VoiceProviderError) as batch:
            tvs.synthesize_speech(settings, text="hello", voice_key=voice, exact_voice_id=True)
        with pytest.raises(VoiceProviderError) as stream:
            list(tvs.synthesize_speech_stream(
                settings, text="hello", voice_key=voice, exact_voice_id=True
            ))
    assert batch.value.status_code == stream.value.status_code == 400
    assert str(batch.value) == str(stream.value) == "voice ID is required"
    client.assert_not_called()


def test_exact_and_keyed_requests_differ_only_in_the_voice():
    """The flag changes which voice is addressed and nothing else about the request."""
    from app.services import tier1_voice_service as tvs

    settings = _settings()
    client = _provider_client()
    kwargs = dict(text="Hello there", model_id="eleven_turbo_v2_5", expression_tier="deep")
    with patch.object(tvs, "_get_elevenlabs_http_client", return_value=client):
        tvs.synthesize_speech(settings, voice_key="adam", **kwargs)
        tvs.synthesize_speech(settings, voice_key=ADAM, exact_voice_id=True, **kwargs)
        list(tvs.synthesize_speech_stream(settings, voice_key="adam", **kwargs))
        list(tvs.synthesize_speech_stream(settings, voice_key=ADAM, exact_voice_id=True, **kwargs))
    keyed, exact = client.post.call_args_list
    assert keyed == exact
    keyed_stream, exact_stream = client.stream.call_args_list
    assert keyed_stream == exact_stream


def _preview(body: Any, settings: Any) -> Any:
    from app.routers import voice as voice_router

    return voice_router.post_voice_preview(body, {}, None, {}, settings)


@pytest.mark.parametrize("voice", [SHORT, "adam", CUSTOM])
def test_preview_endpoint_honours_exact_voice_id(voice):
    """The web client's preview request: ``{voice, exact_voice_id: true, model}``."""
    from app.routers import voice as voice_router
    from app.services import tier1_voice_service as tvs

    body = voice_router.PreviewRequest.model_validate(
        {"voice": voice, "exact_voice_id": True, "model": "eleven_flash_v2_5"}
    )
    assert body.exact_voice_id is True
    client = _provider_client()
    with patch.object(tvs, "_get_elevenlabs_http_client", return_value=client):
        response = _preview(body, _settings(elevenlabs_default_voice="adam"))
    assert response.status_code == 200
    assert _voice_ids_requested(client) == [voice]
    assert response.headers["X-Voice-Key"] == voice


def test_preview_endpoint_without_the_flag_is_unchanged():
    from app.routers import voice as voice_router

    assert voice_router.PreviewRequest(voice="adam").exact_voice_id is False
    seen: list[dict[str, Any]] = []

    def _synth(_settings: Any, **kwargs: Any) -> tuple[bytes, str, dict[str, Any]]:
        seen.append(kwargs)
        return b"a", "audio/mpeg", {"voice_key": "adam"}

    with patch.object(voice_router, "synthesize_speech", _synth):
        _preview(voice_router.PreviewRequest(voice="adam", exact_voice_id=False), _settings())
        _preview(voice_router.PreviewRequest(voice=CUSTOM, exact_voice_id=True), _settings())
    assert "exact_voice_id" not in seen[0]
    assert seen[1]["exact_voice_id"] is True and seen[1]["voice_key"] == CUSTOM


# --- library: selected_key / effective_voice / approved catalogue ------------


def _library(settings: Any, **kwargs: Any) -> dict[str, Any]:
    from app.services.voice_library_service import list_voice_library

    with patch(
        "app.services.voice_library_service.fetch_elevenlabs_shared_voices",
        return_value=_catalog(),
    ):
        return list_voice_library(settings, **kwargs)


def test_library_reports_the_effective_voice_of_the_saved_selection():
    """What the web client reads: ``effective_voice: {voice_id, name}``."""
    for key in (None, "sarah", " SARAH "):
        effective = _library(_settings(), selected_key=key)["effective_voice"]
        assert (effective["voice_id"], effective["name"]) == (SARAH, "Sarah")
    assert _library(_settings(), selected_key="adam")["effective_voice"] == {
        "voice_id": ADAM, "resolution": "agent_key", "voice_source": None, "name": None,
    }
    assert _library(_settings())["effective_voice"]["resolution"] == "default"
    # A re-pointed preset reports the voice it actually speaks with.
    repointed = _settings(elevenlabs_voice_sarah="ApprovedCaseSensitive123")
    effective = _library(repointed, selected_key="sarah")["effective_voice"]
    assert (effective["voice_id"], effective["name"]) == ("ApprovedCaseSensitive123", "Approved")


def test_library_endpoint_passes_selected_key():
    from app.routers import voice as voice_router

    with patch(
        "app.services.voice_library_service.fetch_elevenlabs_shared_voices",
        return_value=_catalog(),
    ):
        body = voice_router.get_voice_library({}, None, {}, _settings(), selected_key="adam")
        plain = voice_router.get_voice_library({}, None, {}, _settings())
    assert body["effective_voice"]["voice_id"] == ADAM
    assert plain["effective_voice"]["voice_id"] == SARAH
    assert [v["name"] for v in body["voices"]] == ["Approved", "Different", "Sarah"]


def test_no_approved_list_by_default_and_discovery_is_unfiltered():
    """Until a list is chosen nothing is filtered: today's voices are the approved set."""
    from app.config import Settings

    assert Settings.model_fields["voice_3_approved_voice_ids"].default == ""
    for settings in (_settings(), _settings("  "), _settings(" , ,")):
        library = _library(settings)
        assert [v["name"] for v in library["voices"]] == ["Approved", "Different", "Sarah"]
        assert library["count"] == library["total_unfiltered"] == 3
    # A settings object that predates the field behaves the same.
    legacy = _settings()
    del legacy.voice_3_approved_voice_ids
    assert _library(legacy)["count"] == 3


def test_approved_list_filters_discovery_and_recommendations_only():
    from app.services.voice_library_service import recommend_voices_for_agent

    settings = _settings(" ApprovedCaseSensitive123, ApprovedCaseSensitive123 ")
    library = _library(settings, selected_key="sarah")
    assert [v["name"] for v in library["voices"]] == ["Approved"]
    assert library["total_unfiltered"] == 1
    with patch(
        "app.services.voice_library_service.fetch_elevenlabs_shared_voices",
        return_value=_catalog(),
    ):
        assert [v["name"] for v in recommend_voices_for_agent(settings)] == ["Approved"]
    # The saved voice is outside the list: still reported, named and resolvable.
    assert (library["effective_voice"]["voice_id"], library["effective_voice"]["name"]) == (
        SARAH, "Sarah",
    )
    assert resolve_voice_id(settings, "sarah") == ("sarah", SARAH)
    # Ids are case-sensitive, and a list naming no known voice offers nothing.
    assert _library(_settings("approvedcasesensitive123"))["voices"][0]["name"] == "Different"
    assert _library(_settings("MissingApprovedVoice123"))["voices"] == []


# --- standing-draft audio cache ----------------------------------------------


STANDING = "Your pipeline has four open deals."


class _OneSentence:
    async def execute_task_streaming(self, **_: Any) -> AsyncIterator[Any]:
        yield AssistantStreamEvent(sse_type="text-delta", payload={"delta": STANDING})
        yield AssistantStreamComplete(
            full_content=STANDING, tool_results=[], react_result=None,
            model="gpt-test", message_id="msg-1",
        )


async def _turn(settings: Any, *, agent: Any = None, voice: str | None = None) -> list[bytes]:
    import base64

    events = [
        e
        async for e in voice_session_service.stream_voice_turn_events(
            settings=settings, org_id="org-1", user_id="user-1", text="How is my pipeline?",
            agent=agent, conversation_id="conv-1", voice_id=voice,
        )
    ]
    return [
        base64.b64decode(str(e["audio_base64"]))
        for e in events
        if e.get("type") == "voice.audio.delta"
    ]


@pytest.fixture
def standing_turn(monkeypatch, mock_settings):
    """A turn whose only sentence is a cacheable standing draft, with a labelled fake provider."""
    mock_settings.elevenlabs_api_key = "k"
    mock_settings.supabase_url = "http://127.0.0.1:9"
    monkeypatch.setattr(
        "postgrest._sync.request_builder.get_retry_delay", lambda _attempt: 0, raising=False
    )
    monkeypatch.setattr(
        "app.operators.agent_intelligence.get_agent_intelligence", lambda: _OneSentence()
    )
    monkeypatch.setattr(voice_session_service, "_PERCEIVE_TTS_CACHE", {})
    monkeypatch.setattr(voice_session_service, "_standing_draft_texts", lambda: {STANDING})
    calls: list[dict[str, Any]] = []

    def _synth(s: Any, **kwargs: Any) -> Iterator[bytes]:
        _key, voice_id = (
            (kwargs["voice_key"], kwargs["voice_key"])
            if kwargs.get("exact_voice_id")
            else resolve_voice_id(s, kwargs.get("voice_key"))
        )
        calls.append({**kwargs, "provider_voice_id": voice_id})
        yield f"audio-of:{voice_id}".encode()

    monkeypatch.setattr(voice_session_service, "synthesize_speech_stream", _synth)
    return mock_settings, calls


@pytest.mark.asyncio
async def test_cached_audio_is_never_served_for_a_different_voice(standing_turn):
    """Re-pointing a preset name must not replay the previous voice's cached audio."""
    settings, calls = standing_turn
    settings.elevenlabs_voice_sarah = "FirstVoiceCaseSensitive1"
    assert await _turn(settings, voice="sarah") == [b"audio-of:FirstVoiceCaseSensitive1"]
    settings.elevenlabs_voice_sarah = "SecondVoiceCaseSensitive"
    assert await _turn(settings, voice="sarah") == [b"audio-of:SecondVoiceCaseSensitive"]
    # Same for the default voice (a blank selection) when the default changes.
    settings.elevenlabs_default_voice = "adam"
    assert await _turn(settings) == [f"audio-of:{ADAM}".encode()]
    settings.elevenlabs_default_voice = "rachel"
    assert await _turn(settings) == [f"audio-of:{RACHEL}".encode()]
    # Ids differing only in case are different voices.
    assert await _turn(settings, voice=CUSTOM) == [f"audio-of:{CUSTOM}".encode()]
    assert await _turn(settings, voice=CUSTOM.lower()) == [f"audio-of:{CUSTOM.lower()}".encode()]
    assert [c["provider_voice_id"] for c in calls] == [
        "FirstVoiceCaseSensitive1", "SecondVoiceCaseSensitive", ADAM, RACHEL, CUSTOM, CUSTOM.lower(),
    ]


@pytest.mark.asyncio
async def test_cache_is_shared_only_by_selections_of_the_same_provider_voice(standing_turn):
    settings, calls = standing_turn
    for agent, voice in [
        (None, "sarah"),
        (None, None),  # default voice is Sarah
        (None, " SARAH "),
        ({"voice_profile": {"voice_key": "sarah"}}, "adam"),
        ({"voice_profile": {"voice_id": SARAH}}, None),
    ]:
        assert await _turn(settings, agent=agent, voice=voice) == [f"audio-of:{SARAH}".encode()]
    assert len(calls) == 1
    # The one provider request addressed the exact id the cache is keyed by.
    assert calls[0]["exact_voice_id"] is True and calls[0]["voice_key"] == SARAH
    assert list(voice_session_service._PERCEIVE_TTS_CACHE) == [
        (SARAH, "eleven_flash_v2_5", "mp3_44100_128", STANDING)
    ]
    # Another voice, or another model for the same voice, is a separate entry.
    assert await _turn(settings, voice="adam") == [f"audio-of:{ADAM}".encode()]
    assert len(calls) == 2


def test_warmup_caches_under_the_exact_id_with_the_request_a_turn_would_make(
    monkeypatch, mock_settings
):
    from app.services.voice_slo import standing_spoken_drafts

    mock_settings.elevenlabs_api_key = "k"
    mock_settings.elevenlabs_voice_sarah = OVERRIDE
    calls: list[dict[str, Any]] = []

    def _synth(_s: Any, **kwargs: Any) -> Iterator[bytes]:
        calls.append(kwargs)
        yield b"warm"

    monkeypatch.setattr(voice_session_service, "_PERCEIVE_TTS_CACHE", {})
    monkeypatch.setattr(voice_session_service, "synthesize_speech_stream", _synth)
    assert voice_session_service.warm_perceive_tts_cache(mock_settings)
    # Sarah by another spelling is the same voice: nothing is synthesized twice.
    assert voice_session_service.warm_perceive_tts_cache(mock_settings, voice_key="SARAH")
    drafts = sorted(
        voice_session_service.normalize_spoken_text(d) for d in standing_spoken_drafts()
    )
    assert drafts and [c["text"] for c in calls] == drafts
    cache = voice_session_service._PERCEIVE_TTS_CACHE
    for call, spoken in zip(calls, drafts, strict=True):
        assert call == {
            "text": spoken,
            "voice_key": OVERRIDE,
            "exact_voice_id": True,
            "model_id": "eleven_flash_v2_5",
            "output_format": "mp3_44100_128",
            "expression_tier": voice_session_service.expression_tier_for_phrase(spoken),
        }
        assert cache[(OVERRIDE, "eleven_flash_v2_5", "mp3_44100_128", spoken)] == [b"warm"]
        assert ("sarah", "eleven_flash_v2_5", "mp3_44100_128", spoken) not in cache
        assert (OVERRIDE.lower(), "eleven_flash_v2_5", "mp3_44100_128", spoken) not in cache
    # Re-pointing the preset warms the new voice instead of reusing the old audio.
    mock_settings.elevenlabs_voice_sarah = "NewOverrideCaseSensitive"
    assert voice_session_service.warm_perceive_tts_cache(mock_settings)
    assert calls[-1]["voice_key"] == "NewOverrideCaseSensitive"


def test_warmup_request_matches_the_turn_request_for_todays_standing_drafts():
    """Warmed audio may be served on a turn only because both ask the provider for the same thing."""
    from app.services import tier1_voice_service as tvs
    from app.services.voice_slo import standing_spoken_drafts

    for draft in standing_spoken_drafts():
        spoken = voice_session_service.normalize_spoken_text(draft)
        tier = voice_session_service.expression_tier_for_phrase(spoken)
        assert tvs.expressive_voice_settings(tier) == tvs.expressive_voice_settings(None)


def test_peek_returns_cached_audio_only_for_the_exact_voice_id(monkeypatch):
    monkeypatch.setattr("app.services.voice_slo.EARLY_PERCEIVE_DRAFT", "One moment.")
    key_tail = ("eleven_flash_v2_5", "mp3_44100_128", "One moment.")
    monkeypatch.setattr(
        voice_session_service,
        "_PERCEIVE_TTS_CACHE",
        {(SARAH, *key_tail): [b"sarah-audio"], ("sarah", *key_tail): [b"name-keyed"]},
    )
    peek = voice_session_service.peek_cached_perceive_chunks
    assert peek(voice_id=SARAH) == [b"sarah-audio"]
    assert peek(voice_id=ADAM) == []
    assert peek(voice_id=SARAH.lower()) == []
    assert peek(voice_id=SARAH, model="eleven_v3") == []
    # A name does not identify a voice: never audio, whatever happens to be cached.
    assert peek(voice_key="sarah") == []
    assert peek() == []
    assert peek(voice_id="  ") == []
