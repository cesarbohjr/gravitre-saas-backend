"""Tier 1 voice — provider wiring + write-confirm policy documentation."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services.tier1_voice_service import (
    CONVERSATIONAL_VOICE_SETTINGS,
    VoiceProviderError,
    normalize_elevenlabs_output_format,
    synthesize_speech,
    transcribe_audio,
    voice_status,
)


def _settings(**kwargs):
    base = dict(
        elevenlabs_api_key="",
        deepgram_api_key="",
        elevenlabs_tts_model="eleven_flash_v2_5",
        elevenlabs_default_voice="sarah",
        elevenlabs_voice_sarah="",
        elevenlabs_voice_rachel="",
        elevenlabs_voice_adam="",
        elevenlabs_voice_josh="",
        elevenlabs_voice_eric="",
        deepgram_stt_model="nova-2",
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


@pytest.mark.parametrize(
    ("raw", "expected_fmt"),
    [
        ("mpeg", "mp3_44100_128"),
        ("mp3", "mp3_44100_128"),
        ("audio/mpeg", "mp3_44100_128"),
        (None, "mp3_44100_128"),
        ("mp3_44100_128", "mp3_44100_128"),
        ("ulaw_8000", "ulaw_8000"),
        ("mulaw", "ulaw_8000"),
    ],
)
def test_normalize_elevenlabs_output_format_never_sends_bare_mpeg(raw, expected_fmt):
    fmt, accept = normalize_elevenlabs_output_format(raw)
    assert fmt == expected_fmt
    assert fmt != "mpeg"
    if expected_fmt.startswith("ulaw"):
        assert accept == "audio/basic"
    else:
        assert accept == "audio/mpeg"


def test_synthesize_stream_uses_mp3_enum_not_bare_mpeg():
    settings = _settings(elevenlabs_api_key="k")
    from app.services import tier1_voice_service as tvs

    tvs.reset_elevenlabs_http_client_for_tests()
    stream_cm = MagicMock()
    stream_resp = MagicMock(status_code=200)
    stream_resp.iter_bytes.return_value = [b"ID3chunk"]
    stream_cm.__enter__.return_value = stream_resp
    client = MagicMock()
    client.is_closed = False
    client.stream.return_value = stream_cm
    with patch.object(tvs, "_get_elevenlabs_http_client", return_value=client):
        chunks = list(tvs.synthesize_speech_stream(settings, text="Hello", output_format="mpeg"))
    assert chunks == [b"ID3chunk"]
    url = client.stream.call_args.args[1]
    assert "output_format=mp3_44100_128" in url
    assert "output_format=mpeg" not in url


def test_elevenlabs_http_client_is_reused():
    from app.services import tier1_voice_service as tvs

    tvs.reset_elevenlabs_http_client_for_tests()
    a = tvs._get_elevenlabs_http_client(5.0)
    b = tvs._get_elevenlabs_http_client(5.0)
    assert a is b
    tvs.reset_elevenlabs_http_client_for_tests()


def test_voice_status_reports_disabled_without_keys():
    status = voice_status(_settings())
    assert status["tts_enabled"] is False
    assert status["stt_enabled"] is False
    assert status["write_confirm_policy"] == "nl_yes_same_path_as_text"
    assert len(status["voices"]) == 5
    assert status["default_voice"] == "sarah"


def test_synthesize_requires_key():
    with pytest.raises(VoiceProviderError) as exc:
        synthesize_speech(_settings(), text="hello")
    assert exc.value.status_code == 503


def test_synthesize_calls_elevenlabs():
    settings = _settings(elevenlabs_api_key="k")
    from app.services import tier1_voice_service as tvs

    tvs.reset_elevenlabs_http_client_for_tests()
    fake_resp = MagicMock(status_code=200, content=b"ID3fake")
    client = MagicMock()
    client.is_closed = False
    client.post.return_value = fake_resp
    with patch.object(tvs, "_get_elevenlabs_http_client", return_value=client):
        audio, ctype, meta = tvs.synthesize_speech(settings, text="Hello world", voice_key="adam")
    assert audio == b"ID3fake"
    assert ctype == "audio/mpeg"
    assert meta["voice_key"] == "adam"
    assert meta["provider"] == "elevenlabs"


def test_transcribe_calls_deepgram():
    settings = _settings(deepgram_api_key="dg")
    payload = {
        "results": {
            "channels": [{"alternatives": [{"transcript": "create an apollo list named demo"}]}]
        }
    }
    fake_resp = MagicMock(status_code=200)
    fake_resp.json.return_value = payload
    with patch("app.services.tier1_voice_service.httpx.Client") as client_cls:
        client = client_cls.return_value.__enter__.return_value
        client.post.return_value = fake_resp
        text, meta = transcribe_audio(settings, audio_bytes=b"\x00\x01", content_type="audio/webm")
    assert text == "create an apollo list named demo"
    assert meta["provider"] == "deepgram"


def test_the_default_voice_is_talia():
    from app.services.tier1_voice_service import resolve_voice_id

    key, vid = resolve_voice_id(_settings(), None)
    assert key == "sarah"
    assert vid == "OZ0L6eISlOejga3XjDFt"


def test_write_confirm_policy_is_not_voice_bypass():
    """Spoken yes must reuse text awaiting_confirm path — never a voice-only execute."""
    status = voice_status(_settings(elevenlabs_api_key="x", deepgram_api_key="y"))
    assert status["write_confirm_policy"] == "nl_yes_same_path_as_text"
    assert "bypass" in status["write_confirm_note"].lower()


def test_conversational_voice_settings_use_natural_baseline():
    assert CONVERSATIONAL_VOICE_SETTINGS == {
        "stability": 0.5,
        "similarity_boost": 0.75,
        "style": 0.0,
        "use_speaker_boost": True,
    }


@pytest.mark.parametrize("settings,kwargs,status", [
    (_settings(), {"text": "hello"}, 503),
    (_settings(elevenlabs_api_key="k"), {"text": "  "}, 400),
])
def test_http_batch_and_stream_validation_parity(settings, kwargs, status):
    """Batch and streaming synthesis refuse the same input identically, before any provider call."""
    from app.services import tier1_voice_service as tvs

    with patch.object(tvs, "_get_elevenlabs_http_client") as client:
        with pytest.raises(VoiceProviderError) as batch:
            tvs.synthesize_speech(settings, **kwargs)
        with pytest.raises(VoiceProviderError) as stream:
            list(tvs.synthesize_speech_stream(settings, **kwargs))
    assert batch.value.status_code == stream.value.status_code == status
    assert str(batch.value) == str(stream.value)
    client.assert_not_called()


# Saved voice selections must keep resolving to the same provider voice.
def _named_voices():
    from app.services.tier1_voice_service import DEFAULT_VOICES

    return DEFAULT_VOICES


@pytest.mark.parametrize("name", sorted(_named_voices()))
def test_saved_named_voice_preserved_until_migration(name):
    from app.services.tier1_voice_service import resolve_voice_id

    key, voice_id = resolve_voice_id(_settings(), name)
    assert key == name
    assert voice_id == _named_voices()[name]["id"]


def test_custom_voice_id_is_case_sensitive_and_not_rewritten():
    from app.services.tier1_voice_service import resolve_voice_id

    custom_id = "AbC123def456GHI789"
    assert resolve_voice_id(_settings(), custom_id) == (custom_id, custom_id)


def test_existing_custom_preset_override_is_preserved():
    from app.services.tier1_voice_service import resolve_voice_id

    custom_id = "CaseSensitiveVoice123"
    assert resolve_voice_id(
        _settings(elevenlabs_voice_sarah=custom_id), "sarah"
    ) == ("sarah", custom_id)


def test_configured_default_voice_is_respected():
    from app.services.tier1_voice_service import resolve_voice_id

    assert resolve_voice_id(_settings(elevenlabs_default_voice="josh"), None) == (
        "josh", _named_voices()["josh"]["id"]
    )


@pytest.mark.parametrize("name,old,new", [("sarah", "EXAVITQu4vr4xnSDxMaL", "OZ0L6eISlOejga3XjDFt"),
                                          ("eric", "cjVigY5qzO86Huf0OWal", "l7kNoIfnJKPg7779LI2t"),
                                          ("george", "JBFqnCBsd6RMkjVDRZzb", "6WwXjDDEMyNmFG95zycZ"),
                                          ("daniel", "onwK4e9ZLuTAKqWW03F9", "fnYMz3F5gMEDGMWcH1ex"),
                                          ("bill", "pqHfZKP75CvOlQylNhV4", "FrS6cKLB1wg4WYgPa9GW"),
                                          ("matilda", "XrExE9yKIg1WjnnlVkGX", "QtY3JBOUKEB5xzrRfOKc"),
                                          ("jessica", "cgSgspJ2msm6clMCkdW9", "g7LVvkPWALzPxOQbF6OE")])
def test_a_removed_voice_speaks_with_its_replacement_however_it_was_saved(name, old, new):
    from app.services.pipecat_voice.pipeline import resolve_voice_and_tts_model
    from app.services.tier1_voice_service import _resolve_synthesis_voice, resolve_voice_id

    own = "ReplacementVoice12345"
    by_id, by_alias, by_name = {"voice_profile": {"voice_id": old}}, {"voiceProfile": {"voice_id": old}}, {"voice_profile": {"voice_key": name}}
    cases = [(_settings(), new)]
    if name in {"sarah", "eric"}:  # The owner's setting still wins, unless it names the removed voice itself.
        cases += [(_settings(**{f"elevenlabs_voice_{name}": own}), own), (_settings(**{f"elevenlabs_voice_{name}": old}), new)]
    for settings, spoken in cases:
        assert resolve_voice_id(settings, old) == (old, spoken)  # Voice over HTTP, read aloud.
        assert _resolve_synthesis_voice(settings, old, True) == (old, spoken)  # A preview of exactly that voice.
        for saved in (by_id, by_alias, by_name):
            assert resolve_voice_and_tts_model(settings, agent=saved, voice_key=None)[0] == spoken  # Live Voice.
    assert by_id == {"voice_profile": {"voice_id": old}}  # The saved choice is kept.


def test_removed_voices_are_not_offered():
    from app.services.voice_library_service import _fallback_library

    offered = {v["voice_id"]: v["name"] for v in _fallback_library()}
    from app.services.tier1_voice_service import RETIRED_VOICES

    assert len(RETIRED_VOICES) == 7 and not set(RETIRED_VOICES) & set(offered)
    assert [offered[new] for _name, new, _label in RETIRED_VOICES.values()] == ["Talia", "Eddie", "Eldrin", "Finley", "Wyatt", "Maisie", "Jade"]


def test_a_voice_that_is_not_retiring_is_never_swapped_by_id():
    from app.services.pipecat_voice.pipeline import resolve_voice_and_tts_model

    changed = _settings(elevenlabs_voice_rachel="AnotherVoice12345", elevenlabs_voice_sarah="ReplacementVoice12345")
    for saved in (_named_voices()["rachel"]["id"], "AbC123def456GHI789"):
        assert resolve_voice_and_tts_model(changed, agent={"voice_profile": {"voice_id": saved}}, voice_key=None)[0] == saved
