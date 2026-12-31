"""Provider-free regression for the December 31 preset retirement only."""
from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from app.services import tier1_voice_service as tts
from app.services import voice_library_service as library
from app.services.pipecat_voice.pipeline import resolve_voice_and_tts_model

MAPPINGS = (
    ("sarah", "EXAVITQu4vr4xnSDxMaL", "OZ0L6eISlOejga3XjDFt", "Talia"),
    ("eric", "cjVigY5qzO86Huf0OWal", "l7kNoIfnJKPg7779LI2t", "Eddie"),
    ("george", "JBFqnCBsd6RMkjVDRZzb", "6WwXjDDEMyNmFG95zycZ", "Eldrin"),
    ("daniel", "onwK4e9ZLuTAKqWW03F9", "fnYMz3F5gMEDGMWcH1ex", "Finley"),
    ("bill", "pqHfZKP75CvOlQylNhV4", "FrS6cKLB1wg4WYgPa9GW", "Wyatt"),
    ("matilda", "XrExE9yKIg1WjnnlVkGX", "QtY3JBOUKEB5xzrRfOKc", "Maisie"),
    ("jessica", "cgSgspJ2msm6clMCkdW9", "g7LVvkPWALzPxOQbF6OE", "Jade"),
)


def settings(**overrides):
    base = dict(
        elevenlabs_api_key="synthetic-key",
        elevenlabs_default_voice="sarah",
        elevenlabs_voice_sarah="",
        elevenlabs_voice_eric="",
        elevenlabs_voice_rachel="",
        elevenlabs_voice_adam="",
        elevenlabs_voice_josh="",
        elevenlabs_tts_model="eleven_flash_v2_5",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


@pytest.mark.parametrize("key,old,new,name", MAPPINGS)
def test_seven_exact_ids_names_and_agent_profiles(key, old, new, name):
    config = settings()
    original = {"voice_profile": {"voice_id": old, "tts_model": "eleven_v3"}}
    snapshot = deepcopy(original)
    assert tts.resolve_voice_id(config, old) == (old, new)
    assert tts.resolve_voice_id(config, key) == (key, new)
    assert tts.resolve_voice_id(config, new) == (new, new)
    assert resolve_voice_and_tts_model(config, agent=original, voice_key="adam") == (
        new, "eleven_flash_v2_5"
    )
    assert original == snapshot
    assert resolve_voice_and_tts_model(config, agent={"voiceProfile": {"voice_id": old}}, voice_key=None)[0] == new
    assert resolve_voice_and_tts_model(config, agent={"voice_profile": {"voice_key": key}}, voice_key=None)[0] == new
    offered = {v["voice_id"]: v for v in library._fallback_library()}
    assert old not in offered
    assert offered[new]["name"] == name


@pytest.mark.parametrize("key,old,new,name", MAPPINGS)
def test_batch_preview_and_stream_send_replacement_not_old(key, old, new, name):
    requests = []

    def respond(request):
        requests.append(request)
        assert json.loads(request.content)["model_id"] == "eleven_flash_v2_5"
        return httpx.Response(200, content=b"mocked-audio", request=request)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        _, _, meta = tts.synthesize_speech(settings(), text="Hello", voice_key=old, http_client=client)
        assert meta["voice_id"] == new
        with patch.object(tts, "_get_elevenlabs_http_client", return_value=client):
            assert b"".join(tts.synthesize_speech_stream(settings(), text="Hello", voice_key=old)) == b"mocked-audio"
    assert len(requests) == 2
    assert requests[0].url.path == f"/v1/text-to-speech/{new}"
    assert requests[1].url.path == f"/v1/text-to-speech/{new}/stream"


def test_keep_configured_default_and_unrelated_opaque_ids():
    custom = "CustomVoiceCaseSensitive"
    for key, old, _, _ in MAPPINGS[:2]:
        config = settings(**{f"elevenlabs_voice_{key}": custom})
        assert tts.resolve_voice_id(config, old) == (old, custom)
        assert tts.resolve_voice_id(config, key) == (key, custom)
        assert resolve_voice_and_tts_model(config, agent={"voice_profile": {"voice_id": old}}, voice_key=None)[0] == custom
    config = settings()
    assert tts.resolve_voice_id(config, custom) == (custom, custom)
    assert resolve_voice_and_tts_model(config, agent={"voice_profile": {"voice_id": "shortOpaque"}}, voice_key=None)[0] == "shortOpaque"
    for key, voice_id in (("rachel", "21m00Tcm4TlvDq8ikWAM"), ("adam", "pNInz6obpgDQGcFmaJgB"), ("josh", "TxGEqnHWrfWFTfGW9XjX")):
        assert tts.resolve_voice_id(config, key) == (key, voice_id)
        assert tts.resolve_voice_id(config, voice_id) == (voice_id, voice_id)
    assert tts.resolve_voice_id(config, None) == ("sarah", MAPPINGS[0][2])
    assert tts.resolve_voice_id(settings(elevenlabs_default_voice="eric"), None) == ("eric", MAPPINGS[1][2])
    assert tts.resolve_voice_id(settings(elevenlabs_voice_sarah=MAPPINGS[0][1]), None)[1] == MAPPINGS[0][2]


def test_provider_cannot_reintroduce_retiring_catalog_ids():
    all_old = {old for _, old, _, _ in MAPPINGS}
    all_new = {new for _, _, new, _ in MAPPINGS}
    raw = [{"voice_id": old, "name": "retired"} for old in all_old]
    raw += [{"voice_id": new, "name": "new"} for new in all_new]
    raw += [{"voice_id": "unrelatedProviderId", "name": "Unchanged"}]
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"voices": raw})))
    with patch.object(library.httpx, "Client", return_value=client):
        offered = [row["voice_id"] for row in library.fetch_elevenlabs_shared_voices(settings())]
    assert not all_old.intersection(offered)
    assert all_new.issubset(offered)
    assert len(offered) == len(set(offered))
    assert "unrelatedProviderId" in offered
