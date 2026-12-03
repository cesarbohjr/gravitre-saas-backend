"""Isolated aiortc loopback: actual RTP capture, not a production hook."""
import asyncio
import inspect
import logging
import math
import struct
import time
from fractions import Fraction
from importlib.metadata import version
from pathlib import Path
from av import AudioFrame
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription, MediaStreamTrack
from aiortc.rtp import RtpPacket
from fastapi import FastAPI
from fastapi.responses import FileResponse
from tests.e2e.rtp_provenance_ledger import Ledger

logging.getLogger('aiortc.rtcrtpsender').setLevel(logging.DEBUG)
app = FastAPI()
sessions = {}
ROOT = Path(__file__).parent

class Source(MediaStreamTrack):
    kind = "audio"
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.pts = 0
        self.start = None
    async def recv(self):
        if self.start is None:
            self.state["sourceStarted"] = True
            self.start = time.monotonic()
        await asyncio.sleep(max(0, self.start + self.pts / 48000 - time.monotonic()))
        generation = self.state["generation"]
        pts = self.pts
        self.pts += 960
        self.state["ledger"].source(generation, pts, 960)
        self.state["source"].append(dict(generation=generation, pts=pts, count=960, sampleRate=48000, timeBase='1/48000'))
        frame = AudioFrame(format="s16", layout="mono", samples=960)
        frame.planes[0].update(struct.pack("<960h", *(int(4000*math.sin(2*math.pi*440*(pts+i)/48000)) for i in range(960))))
        frame.sample_rate = 48000
        frame.pts = pts
        frame.time_base = Fraction(1,48000)
        return frame

@app.get("/")
async def index():
    return FileResponse(ROOT / "native-rtp-identity.html")

@app.get("/identity-worker.js")
async def worker():
    return FileResponse(ROOT / "native-rtp-identity-worker.js", media_type="application/javascript")

@app.post("/offer")
async def offer(body: dict):
    return await prepare_peer(body, server_offer=False)


@app.post("/server-offer")
async def server_offer(body: dict):
    return await prepare_peer(body, server_offer=True)


async def prepare_peer(body: dict, *, server_offer: bool):
    # One trial at a time. Keep diagnostics bounded and dispose previous sessions.
    for old in list(sessions.values()):
        await old["pc"].close()
    sessions.clear()
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    state = dict(pc=pc, generation=1, ledger=Ledger(), source=[], encoded=[], packets=[], cuts=[], errors=[], states=[])
    token = body["session"]
    sessions[token] = state
    @pc.on('connectionstatechange')
    async def state_change():
        state['states'].append(dict(connection=pc.connectionState, ice=pc.iceConnectionState, signaling=pc.signalingState, at=time.monotonic()))
    source = Source(state)
    state["sourceStarted"] = False
    sender = (pc.addTransceiver(source, direction="sendonly").sender
              if server_offer else pc.addTrack(source))
    # Observe the real private encoder boundary. Unsupported SDK versions fail
    # explicitly rather than silently substituting a guessed packet mapping.
    original_next = getattr(sender, "_next_encoded_frame", None)
    original_send = getattr(sender.transport, "_send_rtp", None)
    if not callable(original_next) or not callable(original_send):
        await pc.close()
        raise RuntimeError("unsupported aiortc instrumentation contract")
    pending = []
    async def next_encoded(codec):
        try:
            encoded = await original_next(codec)
        except Exception as exc:
            state['errors'].append('encoder: '+repr(exc))
            raise
        if encoded is not None:
            # aiortc's encoded timestamp is encoder-relative, not a source PTS
            # proof. Record candidate interval but never certify it here.
            entry = dict(timestamp=encoded.timestamp, payloads=[], candidateGeneration=None)
            for payload in encoded.payloads:
                import hashlib
                digest = hashlib.sha256(payload).hexdigest()
                entry["payloads"].append(digest)
                pending.append((digest, encoded.timestamp))
            state["encoded"].append(entry)
            if len(pending)>512:
                state["errors"].append("pending encoder ledger overflow")
                del pending[:-512]
        return encoded
    async def send_rtp(data):
        import hashlib
        try:
            if len(data)>=12 and not 192 <= data[1] <= 223:
                packet = RtpPacket.parse(data)
                digest = hashlib.sha256(packet.payload).hexdigest()
                matches = [(i,p) for i,p in enumerate(pending) if p[0]==digest]
                candidate = None
                if len(matches)==1:
                    i, (_, candidate) = matches[0]
                    pending.pop(i)
                # Unknown provenance is explicit; never bind active generation
                # at packet emission. Payload match alone proves transport identity.
                row = state["ledger"].packet(packet.ssrc, packet.timestamp, packet.sequence_number, packet.payload, None)
                state["packets"].append(dict(row, encoderTimestamp=candidate, encoderMatchCount=len(matches)))
        except Exception as exc:
            state["errors"].append(repr(exc))
        return await original_send(data)
    sender._next_encoded_frame = next_encoded
    sender.transport._send_rtp = send_rtp
    if server_offer:
        await pc.setLocalDescription(await pc.createOffer())
    else:
        await pc.setRemoteDescription(RTCSessionDescription(sdp=body["sdp"],type=body["type"]))
        await pc.setLocalDescription(await pc.createAnswer())
    return dict(sdp=pc.localDescription.sdp,type=pc.localDescription.type)

@app.post("/answer/{token}")
async def browser_answer(token: str, body: dict):
    pc = sessions[token]["pc"]
    await pc.setRemoteDescription(RTCSessionDescription(sdp=body["sdp"], type="answer"))
    transceivers = [{"direction": t.currentDirection, "kind": t.kind,
                     "senderTrack": t.sender.track is not None}
                    for t in pc.getTransceivers()]
    sessions[token]["transceivers"] = transceivers
    if not any(t["kind"] == "audio" and t["direction"] in {"sendonly", "sendrecv"}
               and t["senderTrack"] for t in transceivers):
        from fastapi import HTTPException
        raise HTTPException(422, "No negotiated outbound audio sender")
    return {"accepted": True}


@app.post("/cut/{token}")
async def cut(token: str):
    state=sessions[token]
    state["cuts"].append(dict(retired=state["generation"], nextSourcePts=state["source"][-1]["pts"]+960 if state["source"] else 0))
    state["generation"]+=1
    return dict(generation=state["generation"])

@app.get("/evidence/{token}")
async def evidence(token: str):
    state=sessions[token]
    return dict(sourceStarted=state["sourceStarted"], transceivers=state.get("transceivers"),
                versions={k:version(k) for k in ("pipecat-ai","aiortc","av")}, **{k:state[k] for k in ("source","encoded","packets","cuts","errors","states")})
