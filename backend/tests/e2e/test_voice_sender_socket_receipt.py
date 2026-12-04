"""Run the actual scripted Voice WebSocket in a separate, bounded process."""
from __future__ import annotations

import base64
import os
import subprocess
import sys


def test_scripted_socket_emits_media_and_sender_receipt() -> None:
    env = dict(os.environ, VOICE_HARNESS_SENDER_PROBE="1", HF_HUB_OFFLINE="1",
               SUPABASE_URL="https://test.supabase.co", SUPABASE_ANON_KEY="anon-test",
               SUPABASE_SERVICE_ROLE_KEY="service-role-test", SUPABASE_JWT_SECRET="jwt-secret-test",
               OPENAI_API_KEY="sk-test-openai")
    subprocess.run([sys.executable, "-m", "tests.e2e.test_voice_sender_socket_receipt"],
                   env=env, check=True, timeout=30)


if __name__ == "__main__":
    # TestClient is in process; any DNS or network connect would be an
    # unexpected external dependency. Deny it before harness imports.
    def block_outbound(event: str, _args: tuple) -> None:
        if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname"}:
            raise OSError("synthetic receipt test does not allow outbound networking")

    sys.addaudithook(block_outbound)
    from starlette.testclient import TestClient

    from tests.e2e.pipecat_voice_harness_server import build_app

    packet = {"type": "audio", "pcm16_b64": base64.b64encode(b"\x08\x00" * 320).decode(),
              "sample_rate": 16000, "num_channels": 1}
    with TestClient(build_app()) as client:
        with client.websocket_connect("/api/voice/pipecat/ws") as socket:
            for _ in range(45):
                socket.send_json(packet)
            received_replies = set()
            done = False
            for _ in range(256):
                event = socket.receive_json()
                if event.get("type") == "audio":
                    received_replies.add(event["reply_id"])
                done |= event.get("type") == "assistant_turn.complete"
                if received_replies and done:
                    break
            assert received_replies and done
            receipt = client.get("/harness/state").json()["sender_probe"]
            assert not receipt["truncated"]
            observed = {row["event"] for row in receipt["events"]}
            assert {"source_pcm_ready", "asgi_audio_send_started", "asgi_audio_send_returned"} <= observed
            acknowledged = {row["send_id"] for row in receipt["events"] if row["event"] == "asgi_audio_send_returned"}
            stamped = {row["reply_id"] for row in receipt["events"]
                       if row["event"] == "asgi_audio_send_started" and row["send_id"] in acknowledged}
            assert received_replies <= stamped
