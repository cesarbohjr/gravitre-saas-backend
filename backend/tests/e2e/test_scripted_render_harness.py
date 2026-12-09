"""The startup probe is explicit and cannot select live provider mode."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.e2e import pipecat_voice_harness_server as harness


@pytest.mark.parametrize("live", ["LIVE_MODE", "LIVE_FLUX"])
def test_scripted_render_refuses_live_provider(monkeypatch, live):
    monkeypatch.setattr(harness, live, True)
    with pytest.raises(ValueError, match="must be offline"):
        harness.build_app(scripted_render_smoke=True)


def test_normal_scripted_harness_does_not_enable_native_smoke(monkeypatch):
    monkeypatch.setattr(harness, "LIVE_MODE", False)
    monkeypatch.setattr(harness, "LIVE_FLUX", False)
    monkeypatch.setattr(harness, "_install_fakes", lambda: None)
    client = TestClient(harness.build_app())
    assert client.get("/health").json() == {"ok": "true", "mode": "synthetic", "stt": "scripted_flux"}
    with client.websocket_connect("/api/voice/pipecat/ws?playback=native") as ws:
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_json()
        assert error.value.code == 1008
    assert TestClient(harness.build_app(scripted_render_smoke=True)).get("/health").json() == {
        "ok": "true", "mode": "synthetic", "stt": "scripted_flux", "scripted_render_smoke": "true",
    }
