"""Verify the actual loopback WebSocket and one-shot HTTP reference handoff."""
from contextlib import contextmanager
from base64 import b64encode
from types import SimpleNamespace

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import pytest

from tests.e2e import pipecat_voice_harness_server as harness


CAPTURE = "b" * 32
PCM = b64encode(b"\x01\x00" * 480).decode()
WS = "/api/voice/pipecat/ws?reply_reference=" + CAPTURE


def seal(client, reply_id):
    return client.post("/harness/reply-reference/" + CAPTURE + "/seal",
                       params={"cancelled_reply_id": reply_id})


@contextmanager
def trial(monkeypatch, reply_ids, *, scripted=True):
    from app.services.pipecat_voice import pipeline
    from pipecat.pipeline import runner

    monkeypatch.setattr(harness, "LIVE_MODE", False)
    monkeypatch.setattr(harness, "LIVE_FLUX", False)
    monkeypatch.setattr(harness, "_install_fakes", lambda: None)
    monkeypatch.setattr(harness, "_seed", lambda: "test-voice-conversation")
    def build(*, websocket, **_kwargs):
        return SimpleNamespace(sock=websocket), {"acoustic_observation": False}
    monkeypatch.setattr(pipeline, "build_pipecat_voice_task", build)

    class FixtureRunner:
        def __init__(self, **_kwargs):
            pass

        async def run(self, task):
            import json
            for reply_id in reply_ids:
                await task.sock.send_text(json.dumps({"type": "audio", "sample_rate": 24000,
                                                      "reply_id": reply_id, "pcm16_b64": PCM}))
            try:
                await task.sock.receive_text()
            except WebSocketDisconnect:
                return
    monkeypatch.setattr(runner, "PipelineRunner", FixtureRunner)
    with TestClient(harness.build_app(allow_scripted_reference=scripted)) as client:
        yield client


def test_pcm_seals_exact_two_replies_before_socket_shutdown(monkeypatch):
    with trial(monkeypatch, (3, 3, 4)) as client:
        with client.websocket_connect(WS) as ws:
            assert [ws.receive_json()["reply_id"] for _ in range(3)] == [3, 3, 4]
            assert seal(client, 4).status_code == 409
            res = seal(client, 3)
            assert res.status_code == 200
            ref = res.json()
            assert ref["complete"] and ref["path"] == "pcm" and ref["frames"] == 1440
            assert [x["sourceStartFrame"] for x in ref["chunks"]] == [0, 480, 960]
            assert [x["replyId"] for x in ref["chunks"]] == [3, 3, 4]
            assert seal(client, 3).status_code == 404


@pytest.mark.parametrize("reply_ids", [(), (3, 3), (3, 4, 5), (4, 3), (3, 4, 3)])
def test_incomplete_or_mismatched_reference_does_not_seal(monkeypatch, reply_ids):
    with trial(monkeypatch, reply_ids) as client:
        with client.websocket_connect(WS) as ws:
            for _ in reply_ids:
                ws.receive_json()
            assert seal(client, 3).status_code == 409


def test_closed_unsealed_reference_is_discarded(monkeypatch):
    with trial(monkeypatch, (3, 4)) as client:
        with client.websocket_connect(WS) as ws:
            ws.receive_json()
            ws.receive_json()
        assert seal(client, 3).status_code == 404


def test_ordinary_scripted_harness_rejects_capture_request(monkeypatch):
    with trial(monkeypatch, (), scripted=False) as client:
        with client.websocket_connect(WS) as ws:
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == 1008
        assert seal(client, 3).status_code == 404


@pytest.mark.parametrize("mode", ["LIVE_MODE", "LIVE_FLUX"])
def test_scripted_reference_cannot_run_with_live_provider_flags(monkeypatch, mode):
    monkeypatch.setattr(harness, "LIVE_MODE", False)
    monkeypatch.setattr(harness, "LIVE_FLUX", False)
    monkeypatch.setattr(harness, mode, True)
    with pytest.raises(ValueError, match="must be offline"):
        harness.build_app(allow_scripted_reference=True)
