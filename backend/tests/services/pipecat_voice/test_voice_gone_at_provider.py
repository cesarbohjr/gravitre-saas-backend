"""A saved voice the provider no longer has: the default voice speaks, and the saved choice stays."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from websockets.asyncio.server import serve

from app.services import tier1_voice_service as voices
from app.services.pipecat_voice.tts_factory import build_live_tts_service

GONE, NOT_FOUND = "GoneVoiceGoneVoice01", {"detail": {"status": "voice_not_found", "message": "A voice with the voice_id was not found."}}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(voices, "_MISSING_VOICES", {})


@pytest.fixture
def settings(mock_settings):
    mock_settings.elevenlabs_api_key = "k"
    mock_settings.elevenlabs_default_voice = "sarah"
    for name in ("sarah", "rachel", "adam", "josh", "eric"):
        setattr(mock_settings, f"elevenlabs_voice_{name}", "")
    return mock_settings


def _provider(monkeypatch, answer):
    asked = []

    def far_side(request):
        asked.append(request.url.path.split("/")[3])
        return answer(asked[-1])

    client = httpx.Client(transport=httpx.MockTransport(far_side))
    monkeypatch.setattr(voices, "_get_elevenlabs_http_client", lambda _t: client)
    return asked


@pytest.mark.parametrize("streamed", [False, True])
def test_the_default_voice_speaks_once_and_the_next_words_go_straight_to_it(settings, monkeypatch, streamed):
    default = voices.resolve_voice_id(settings, None)[1]
    asked = _provider(monkeypatch, lambda v: httpx.Response(404, json=NOT_FOUND) if v == GONE else httpx.Response(200, content=b"sound"))

    def say():
        if streamed:
            return b"".join(voices.synthesize_speech_stream(settings, text="hi", voice_key=GONE, exact_voice_id=True))
        return voices.synthesize_speech(settings, text="hi", voice_key=GONE, exact_voice_id=True)[0]

    assert say() == b"sound" and asked == [GONE, default]
    assert say() == b"sound" and asked == [GONE, default, default]
    voices._MISSING_VOICES[GONE] -= voices._MISSING_FOR_S  # Later it's tried again, in case it is back.
    assert voices.current_voice_id(settings, GONE) == GONE


@pytest.mark.parametrize("known", [False, True])
def test_a_preview_never_plays_another_voice(settings, monkeypatch, known):
    if known:
        voices._MISSING_VOICES[GONE] = voices.time.monotonic() + 60
    asked = _provider(monkeypatch, lambda _v: httpx.Response(404, json=NOT_FOUND))
    with pytest.raises(voices.VoiceProviderError, match="isn't available any more") as gone:
        voices.synthesize_speech(settings, text="hi", voice_key=GONE, exact_voice_id=True, this_voice_only=True)
    assert asked == [GONE] and gone.value.status_code == 404


@pytest.mark.parametrize("old,own,says", [("JBFqnCBsd6RMkjVDRZzb", "", "Eldrin"), ("EXAVITQu4vr4xnSDxMaL", "", "Talia"),
                                          ("EXAVITQu4vr4xnSDxMaL", "OwnersOwnVoice12345", "another voice"), ("6WwXjDDEMyNmFG95zycZ", "", None)])
def test_a_preview_of_a_retired_voice_says_whose_voice_is_heard(settings, monkeypatch, old, own, says):
    settings.elevenlabs_voice_sarah = own
    asked = _provider(monkeypatch, lambda _v: httpx.Response(200, content=b"sound"))
    meta = voices.synthesize_speech(settings, text="hi", voice_key=old, exact_voice_id=True, this_voice_only=True)[2]
    assert meta["replaced_by"] == says and asked == [meta["voice_id"]] and (says is None) == (asked == [old])


@pytest.mark.parametrize("status,body", [(401, {"detail": "bad key"}), (402, {"detail": "quota"}), (500, {}), (404, {"detail": {"status": "model_not_found"}})])
def test_any_other_failure_is_still_a_failure_in_the_chosen_voice(settings, monkeypatch, status, body):
    asked = _provider(monkeypatch, lambda _v: httpx.Response(status, json=body))
    with pytest.raises(voices.VoiceProviderError):
        list(voices.synthesize_speech_stream(settings, text="hi", voice_key=GONE, exact_voice_id=True))
    assert asked == [GONE] and voices.current_voice_id(settings, GONE) == GONE


def test_a_missing_default_voice_fails_once_and_never_loops(settings, monkeypatch):
    asked = _provider(monkeypatch, lambda _v: httpx.Response(404, json=NOT_FOUND))
    with pytest.raises(voices.VoiceProviderError):
        list(voices.synthesize_speech_stream(settings, text="hi", voice_key=GONE, exact_voice_id=True))
    assert len(asked) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["message", "close"])
async def test_the_live_connection_comes_back_with_the_default_voice(settings, how):
    default, asked, back = voices.resolve_voice_id(settings, None)[1], [], asyncio.Event()

    async def provider(socket):
        asked.append(socket.request.path.split("/")[3])
        if asked[-1] != GONE:
            back.set()
            await socket.wait_closed()
        elif how == "message":
            await socket.send(json.dumps({"message": "It does not exist.", "error": "voice_id_does_not_exist", "code": 1008}))
            await socket.wait_closed()
        else:
            await socket.close(1008, f"A voice with voice_id {GONE} does not exist.")

    async with serve(provider, "127.0.0.1", 0) as server:
        tts = build_live_tts_service(api_key="k", voice_id=GONE, model="eleven_flash_v2_5", sample_rate=24000, app_settings=settings)
        tts._url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        await tts._connect_websocket()

        async def report(*_a, **_k):
            return None

        reading = asyncio.create_task(tts._receive_task_handler(report))
        await asyncio.wait_for(back.wait(), 10)
        assert asked == [GONE, default] and tts._settings.voice == default
        tts._disconnecting = True
        await tts._disconnect_websocket()
        reading.cancel()
