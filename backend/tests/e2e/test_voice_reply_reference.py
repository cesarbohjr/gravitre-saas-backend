"""Provider-free reply-reference retrieval over the actual harness routes."""

import base64
import json
import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

@pytest.fixture
def offline_harness(monkeypatch):
    # The CLI harness sets fixture defaults on import. Defer that import
    # until the fixture runs and keep those defaults out of other suites.
    for key, value in {
        "APP_ENV": "dev",
        "SUPABASE_URL": "http://127.0.0.1:1",
        "SUPABASE_ANON_KEY": "fixture",
        "SUPABASE_SERVICE_ROLE_KEY": "fixture",
        "SUPABASE_JWT_SECRET": "fixture",
        "OPENAI_API_KEY": "sk-test-openai",
        "VOICE_DEEP_ACK_SECONDS": "0",
    }.items():
        monkeypatch.setenv(key, os.environ.get(key) or value)

    from tests.e2e import pipecat_voice_harness_server as harness
    from app.services.pipecat_voice import pipeline
    from pipecat.pipeline import runner

    monkeypatch.setattr(harness, "LIVE_MODE", False)
    monkeypatch.setattr(harness, "LIVE_FLUX", False)
    monkeypatch.setattr(harness, "_install_fakes", lambda: None)
    monkeypatch.setattr(harness, "_seed", lambda: "fixture-only")
    monkeypatch.setattr(
        pipeline, "build_pipecat_voice_task",
        lambda *, websocket, **_: (websocket, {"acoustic_observation": False}),
    )
    monkeypatch.setattr(runner, "PipelineRunner", lambda **_: SimpleNamespace(run=emit))
    app = harness.build_app(allow_scripted_reference=True)
    with TestClient(app) as client:
        yield client


async def emit(socket):
    clip = base64.b64encode(b"\x01\0" * 240).decode()
    count = int(socket.query_params.get("fixture_reply_count", 2))
    for index in range(count):
        await socket.send_text(json.dumps({
            "type": "audio", "sample_rate": 24_000,
            "reply_id": 3 + index, "pcm16_b64": clip,
        }))
    # Normal handler return; wait for server-side cleanup before issuing HTTP.


def open_capture(client, capture_id, count=2):
    with client.websocket_connect(
        f"/api/voice/pipecat/ws?reply_reference={capture_id}&fixture_reply_count={count}",
    ) as socket:
        assert [socket.receive_json()["reply_id"] for _ in range(count)] == list(range(3, 3 + count))


def seal(client, capture_id, cancelled=3):
    return client.post(
        f"/harness/reply-reference/{capture_id}/seal",
        params={"cancelled_reply_id": cancelled},
    )


def test_exact_pcm_reference_survives_socket_close_once(offline_harness):
    key = "a" * 32
    open_capture(offline_harness, key)
    assert seal(offline_harness, "b" * 32).status_code == 404
    assert seal(offline_harness, key, 4).status_code == 409
    result = seal(offline_harness, key)
    assert result.status_code == 200
    evidence = result.json()
    assert evidence["complete"] and evidence["captureId"] == key
    assert evidence["path"] == "pcm" and evidence["frames"] == 480
    assert [c["replyId"] for c in evidence["chunks"]] == [3, 4]
    assert [c["sourceStartFrame"] for c in evidence["chunks"]] == [0, 240]
    assert seal(offline_harness, key).status_code == 404


@pytest.mark.parametrize("count", (1, 3))
def test_closed_capture_with_incomplete_or_ambiguous_source_is_not_retained(offline_harness, count):
    key = "c" * 32
    open_capture(offline_harness, key, count)
    assert seal(offline_harness, key).status_code == 404


def test_closed_reference_expires_without_retrieval(offline_harness, monkeypatch):
    from tests.e2e import pipecat_voice_harness_server as harness

    monkeypatch.setattr(harness, "CLOSED_REFERENCE_GRACE_SECONDS", 0)
    key = "d" * 32
    open_capture(offline_harness, key)
    assert seal(offline_harness, key).status_code == 404
    # The same slot/id is available after expiry, not just hidden at the route.
    open_capture(offline_harness, key)
