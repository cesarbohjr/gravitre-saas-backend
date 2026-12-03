"""Negotiate the real matched harness peer with no external ICE servers."""
import asyncio
import base64
import json
from array import array
from importlib.util import find_spec
from math import pi, sin

import pytest

from tests.e2e.pipecat_voice_harness_server import open_native_playback


@pytest.mark.skipif(find_spec("aiortc") is None, reason="isolated Voice native reference requirements")
def test_native_offer_answer_and_decoded_audio_without_external_ice(monkeypatch):
    from aiortc import RTCConfiguration, RTCIceGatherer, RTCPeerConnection, RTCSessionDescription
    import aioice.ice

    def no_default_servers():
        pytest.fail("matched native transport tried to use the default ICE servers")

    monkeypatch.setattr(RTCIceGatherer, "getDefaultIceServers", staticmethod(no_default_servers))
    # Keep fixture traffic on loopback rather than enumerate host interfaces.
    monkeypatch.setattr(aioice.ice, "get_host_addresses", lambda **_kwargs: ["127.0.0.1"])

    def assert_host_candidates(sdp):
        lines = [line for line in sdp.splitlines() if line.startswith("a=candidate:")]
        assert lines and all(" typ host" in line and " 127.0.0.1 " in line for line in lines)

    async def negotiate():
        peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        peer.addTransceiver("audio", direction="recvonly")
        rx = asyncio.get_running_loop().create_future()

        @peer.on("track")
        def received(track):
            if not rx.done():
                rx.set_result(track)

        await peer.setLocalDescription(await peer.createOffer())
        assert_host_candidates(peer.localDescription.sdp)

        class FixtureSocket:
            async def receive_json(self):
                return {"type": "native.offer", "sdp": peer.localDescription.sdp}

            async def send_json(self, reply):
                assert reply["type"] == "native.answer"
                assert_host_candidates(reply["sdp"])
                await peer.setRemoteDescription(RTCSessionDescription(sdp=reply["sdp"], type="answer"))

        source = {"complete": False, "frames": 0, "chunks": []}
        server = None
        try:
            server, ws = await open_native_playback(FixtureSocket(), source)
            track = await rx
            samples = array("h", (int(5000 * sin(2 * pi * 700 * i / 24000)) for i in range(480))).tobytes()
            await ws.send_text(json.dumps({"type": "audio", "sample_rate": 24000, "reply_id": 7,
                                           "pcm16_b64": base64.b64encode(samples * 10).decode()}))
            async def receive_signal():
                for _ in range(75):
                    frame = await track.recv()
                    if abs(frame.to_ndarray()).max() > 20:
                        return frame
                pytest.fail("native receive track emitted no decoded fixture signal")
            frame = await asyncio.wait_for(receive_signal(), 6)
            assert frame.sample_rate == 48000
            assert source["frames"] == 4800 and source["chunks"][0]["replyId"] == 7
        finally:
            await peer.close()
            if server is not None:
                await server.close()

    asyncio.run(asyncio.wait_for(negotiate(), 12))
