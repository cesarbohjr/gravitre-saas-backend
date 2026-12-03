"""Offline import and spoken WAV preflight for the isolated matched Voice job."""
import argparse
import asyncio
from importlib.metadata import version
import json
from pathlib import Path
import wave


def check_wav(path: Path) -> None:
    with wave.open(str(path), "rb") as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 16000)
        assert audio.getnframes() >= 16000
        assert any(audio.readframes(audio.getnframes()))


async def check_native() -> None:
    # Match the exact imports used by open_native_playback. No sockets are bound
    # and no ICE gathering or provider requests are started in this preflight.
    from av import AudioFrame
    from aiortc import MediaStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription

    frame = AudioFrame(format="s16", layout="mono", samples=480)
    frame.planes[0].update(bytes(960))
    assert frame.samples == 480 and MediaStreamTrack is not None and RTCSessionDescription is not None
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    await pc.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("fixtures", type=Path)
    args = parser.parse_args()
    for name in ("old.wav", "next.wav"):
        check_wav(args.fixtures / name)
    assert version("pipecat-ai") == "1.12.0"
    asyncio.run(check_native())
    print(json.dumps({"pipecat": version("pipecat-ai"), "av": version("av"),
                      "aiortc": version("aiortc"), "spoken_fixtures": 2}))


if __name__ == "__main__":
    main()
