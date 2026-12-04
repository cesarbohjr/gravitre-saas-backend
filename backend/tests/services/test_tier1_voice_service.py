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


def test_resolve_voice_id_defaults_to_sarah():
    from app.services.tier1_voice_service import resolve_voice_id

    key, vid = resolve_voice_id(_settings(), None)
    assert key == "sarah"
    assert vid == "EXAVITQu4vr4xnSDxMaL"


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


@pytest.mark.parametrize("voice_key,exact_voice_id", [("adam", False), ("EXAVITQu4vr4xnSDxMaL", True)])
@pytest.mark.parametrize("model", ["eleven_flash_v2_5", "eleven_turbo_v2", "eleven_turbo_v2_5"])
def test_http_batch_and_stream_request_parity(voice_key, exact_voice_id, model):
    from app.services import tier1_voice_service as tvs

    settings = _settings(elevenlabs_api_key=" key ")
    client = MagicMock()
    client.post.return_value = MagicMock(status_code=200, content=b"ID3audio", headers={"request-id": "fixture"})
    stream = client.stream.return_value.__enter__.return_value
    stream.status_code = 200
    stream.iter_bytes.return_value = [b"ID3", b"", b"audio"]
    kwargs = dict(text="  " + "x" * 5001 + "  ", voice_key=voice_key, exact_voice_id=exact_voice_id,
                  model_id=model, expression_tier="deep")
    with patch.object(tvs, "_get_elevenlabs_http_client", return_value=client):
        audio, content_type, metadata = tvs.synthesize_speech(settings, **kwargs)
        chunks = list(tvs.synthesize_speech_stream(settings, output_format="mpeg", **kwargs))
    batch = client.post.call_args
    streamed = client.stream.call_args
    assert streamed.args == ("POST", batch.args[0].replace("?output_format=", "/stream?output_format="))
    assert batch.kwargs["headers"] == streamed.kwargs["headers"] == {
        "xi-api-key": "key", "Accept": "audio/mpeg", "Content-Type": "application/json",
    }
    assert streamed.kwargs["json"] == {**batch.kwargs["json"], "optimize_streaming_latency": 3}
    assert batch.kwargs["json"]["text"] == "x" * 5000
    assert batch.kwargs["json"]["model_id"] == "eleven_flash_v2_5"
    assert batch.kwargs["json"]["voice_settings"] == tvs.expressive_voice_settings("deep")
    assert audio == b"ID3audio" and content_type == "audio/mpeg"
    assert metadata["request_id"] == "fixture" and metadata["model"] == "eleven_flash_v2_5"
    assert b"".join(chunks) == audio
    stream.iter_bytes.assert_called_once_with(chunk_size=2048)


@pytest.mark.parametrize("settings,kwargs,status", [
    (_settings(), {"text": "hello"}, 503),
    (_settings(elevenlabs_api_key="k"), {"text": "  "}, 400),
    (_settings(elevenlabs_api_key="k"), {"text": "hello", "exact_voice_id": True}, 400),
])
def test_http_batch_and_stream_validation_parity(settings, kwargs, status):
    from app.services import tier1_voice_service as tvs

    with patch.object(tvs, "_get_elevenlabs_http_client") as client:
        with pytest.raises(VoiceProviderError) as batch:
            tvs.synthesize_speech(settings, **kwargs)
        with pytest.raises(VoiceProviderError) as stream:
            list(tvs.synthesize_speech_stream(settings, **kwargs))
    assert batch.value.status_code == stream.value.status_code == status
    assert str(batch.value) == str(stream.value)
    client.assert_not_called()
