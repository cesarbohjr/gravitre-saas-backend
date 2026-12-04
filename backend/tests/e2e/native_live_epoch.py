"""Isolated aiortc loopback: actual RTP capture, not a production hook."""
import asyncio
import inspect
import logging
import math
import os
import struct
import time
from fractions import Fraction
from importlib.metadata import version
from pathlib import Path
from av import AudioFrame, Packet
from aiortc.codecs.opus import OpusEncoder
from dataclasses import dataclass, asdict
import hashlib
import secrets
import json
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription, MediaStreamTrack
from aiortc.rtp import RtpPacket
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from tests.e2e.rtp_provenance_ledger import Ledger

app = FastAPI()
sessions = {}
ROOT = Path(__file__).parent
DTLS_ANSWER_ROLE = os.environ.get("EPOCH_DTLS_ANSWER_ROLE", "active")
if DTLS_ANSWER_ROLE not in {"active", "passive"}:
    raise RuntimeError("invalid epoch fixture DTLS answer role")

class Source(MediaStreamTrack):
    kind = "audio"
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.pts = 0
        self.start = None
    async def recv(self):
        self.state['lifecycle'].append(dict(event='recv-enter',pts=self.pts,at=time.monotonic()))
        if self.start is None:
            await self.state['ready'].wait()
            self.start = time.monotonic()
        await asyncio.sleep(max(0, self.start + self.pts / 48000 - time.monotonic()))
        if self.state.get("pendingGeneration") is not None:
            await self.state["activation"].wait()
            # Resume the real-time source clock without emitting a catch-up burst.
            self.start = time.monotonic() - self.pts / 48000
        generation = self.state["generation"]
        pts = self.pts
        self.pts += 960
        self.state["ledger"].source(generation, pts, 960)
        self.state["source"].append(dict(generation=generation, pts=pts, count=960, sampleRate=48000, timeBase='1/48000'))
        frame = AudioFrame(format="s16", layout="mono", samples=960)
        frame.planes[0].update(struct.pack("<960h", *(int(4000*math.sin(2*math.pi*(1100 if generation==1 else 1700)*(pts+i)/48000)) for i in range(960))))
        frame.sample_rate = 48000
        frame.pts = pts
        frame.time_base = Fraction(1,48000)
        return frame

@dataclass(frozen=True)
class EpochProof:
    generation: int
    epoch: int
    index: int
    source_pts: int
    encoder_pts: int
    digest: str

class EpochSource(Source):
    def __init__(self,state):
        super().__init__(state)
        self.encoder=None
        self.epoch=0
        self.index=0
    async def recv(self):
        if self.pts >= 480*960:
            from aiortc.mediastreams import MediaStreamError
            raise MediaStreamError
        frame=await super().recv()
        g=self.state["source"][-1]["generation"]
        if g!=self.epoch:
            if g!=self.epoch+1:
                raise RuntimeError("noncontiguous generation")
            self.encoder=OpusEncoder()
            self.epoch=g
            self.index=0
        payloads,ts=self.encoder.encode(frame)
        if len(payloads)!=1 or ts!=self.index*960:
            raise RuntimeError("unexpected epoch codec contract")
        payload=payloads[0]
        proof=EpochProof(g,self.epoch,self.index,frame.pts,ts,hashlib.sha256(payload).hexdigest())
        self.state["proofs"].append(asdict(proof))
        self.index+=1
        packet=Packet(payload)
        # aiortc's native pack path must preserve this continuous source clock.
        packet.pts=frame.pts
        packet.dts=frame.pts
        packet.time_base=Fraction(1,48000)
        return packet

@app.get("/")
async def index():
    return FileResponse(ROOT / "native-rtp-identity.html")

@app.get("/identity-worker.js")
async def worker():
    return FileResponse(ROOT / "native-rtp-identity-worker.js", media_type="application/javascript")

@app.post("/offer")
async def offer(body: dict):
    # One trial at a time. Keep diagnostics bounded and dispose previous sessions.
    for old in list(sessions.values()):
        await old["pc"].close()
        if "logHandler" in old:
            logging.getLogger("aiortc.rtcrtpsender").removeHandler(old["logHandler"])
    sessions.clear()
    # Both peers are on this runner. External discovery is not part of this
    # provider-free fixture and can negotiate an unusable candidate.
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    state = dict(pc=pc, generation=1, ledger=Ledger(), source=[], encoded=[], packets=[], cuts=[], errors=[], states=[], lifecycle=[], negotiation=[], mode=body.get('mode','full'), sdkLogs=[], hookSignatures={})
    token = body["session"]
    if not isinstance(token,str) or len(token)!=32 or any(c not in '0123456789abcdef' for c in token):
        await pc.close()
        raise ValueError('invalid session')
    state['capability']=secrets.token_hex(32)
    state['proofResponseBytes']=0
    state['proofMode']=body.get('proofMode','poll')
    if state['proofMode'] not in ('poll','push'):
        raise HTTPException(400,'invalid proof mode')
    state['pushBytes']=0
    state['pushMessages']=0
    state['pushQueue']=[]
    state['channel']=None
    state['ready']=asyncio.Event()
    state['readiness']=[]
    state['pendingGeneration']=None
    state['activation']=asyncio.Event()
    state['activation'].set()
    state['activationEvents']=[]
    def push(message):
        wire=json.dumps(message,separators=(',',':'))
        ch=state['channel']
        if ch is None or ch.readyState!='open':
            if len(state['pushQueue'])>=32:
                state['errors'].append('proof startup queue overflow')
                return
            state['pushQueue'].append(wire)
            return
        if ch.bufferedAmount+len(wire)>16384:
            state['errors'].append('proof channel buffer overflow')
            return
        ch.send(wire)
        state['pushBytes']+=len(wire.encode())
        state['pushMessages']+=1
    @pc.on('datachannel')
    def on_channel(ch):
        if state['proofMode']!='push' or ch.label!='epoch-proof' or state['channel'] is not None:
            ch.close();return
        state['channel']=ch
        def drain():
            for wire in state['pushQueue']:
                if ch.bufferedAmount+len(wire)>16384:
                    state['errors'].append('proof channel startup overflow');break
                ch.send(wire);state['pushBytes']+=len(wire.encode());state['pushMessages']+=1
            state['pushQueue'].clear()
        @ch.on('message')
        def ready_message(raw):
            try:
                message=json.loads(raw)
                if isinstance(message,list) and len(message)==4 and message[:3]==['activate',token,state['capability']]:
                    activate_generation(state,message[3])
                    return
                if message != ['ready',token,state['capability']] or ch.readyState!='open' or state['ready'].is_set():
                    raise ValueError('invalid readiness')
                ch.send(json.dumps(['ready-ack',token],separators=(',',':')))
                state['readiness'].append(dict(mode='push',at=time.monotonic(),sourceCount=len(state['source'])))
                state['ready'].set()
            except Exception as exc:
                state['errors'].append('readiness: '+repr(exc))
    sessions[token] = state
    @pc.on('connectionstatechange')
    async def state_change():
        state['states'].append(dict(connection=pc.connectionState, ice=pc.iceConnectionState, signaling=pc.signalingState, at=time.monotonic()))
    state['proofs']=[]
    state['rtpOrigin']=None
    source = EpochSource(state)
    sender = pc.addTrack(source)
    state['sender'] = sender
    state['freeze'] = None
    mode=state['mode']
    if mode != 'full':
        await pc.close()
        raise ValueError('invalid mode')
    def snapshot(phase):
        state['negotiation'].append(dict(phase=phase,transceivers=[dict(mid=t.mid,direction=t.direction,currentDirection=t.currentDirection,trackId=t.sender.track.id if t.sender.track else None,sourceAttached=t.sender.track is source) for t in pc.getTransceivers()]))
    snapshot('before-remote')
    if mode != 'baseline':
        for name in ('send','_run_rtp','_next_encoded_frame'):
            original=getattr(sender,name,None)
            if not callable(original):
                raise RuntimeError('missing sender method '+name)
            def wrap(name,original):
                async def observed(*args,**kwargs):
                    state['lifecycle'].append(dict(event=name+'-enter',at=time.monotonic()))
                    try:
                        return await original(*args,**kwargs)
                    except BaseException as exc:
                        state['lifecycle'].append(dict(event=name+'-exception',error=repr(exc),at=time.monotonic()))
                        raise
                    finally:
                        state['lifecycle'].append(dict(event=name+'-exit',at=time.monotonic()))
                return observed
            setattr(sender,name,wrap(name,original))
    # Observe the real private encoder boundary. Unsupported SDK versions fail
    # explicitly rather than silently substituting a guessed packet mapping.
    original_next = getattr(sender, "_next_encoded_frame", None)
    original_send = getattr(sender.transport, "_send_rtp", None)
    if not callable(original_next) or not callable(original_send):
        await pc.close()
        raise RuntimeError("unsupported aiortc instrumentation contract")
    state['hookSignatures'] = {name: str(inspect.signature(method)) for name,method in [('next', original_next), ('sendRtp', original_send)]}
    # aiortc may consume an exception inside its RTP task. Retain its warning/traceback.
    logger = logging.getLogger('aiortc.rtcrtpsender')
    class Capture(logging.Handler):
        def emit(self, record):
            if len(state['sdkLogs']) < 100:
                state['sdkLogs'].append(self.format(record))
    handler = Capture(level=logging.WARNING)
    logger.addHandler(handler)
    state['logHandler'] = handler
    pending = []
    async def next_encoded(*args, **kwargs):
        state['lifecycle'].append(dict(event='encoder-hook-enter',argsCount=len(args),keywordNames=sorted(kwargs),at=time.monotonic()))
        try:
            encoded = await original_next(*args, **kwargs)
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
    async def send_rtp(*args, **kwargs):
        try:
            bound = inspect.signature(original_send).bind(*args, **kwargs)
            data = next(iter(bound.arguments.values()))
        except Exception as exc:
            state['errors'].append('RTP hook argument binding: '+repr(exc))
            return await original_send(*args, **kwargs)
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
                # The first packet establishes a stream-specific origin only when
                # exactly one immutable source proof is pending.
                proof_index=len(state["packets"])
                proof=state["proofs"][proof_index] if proof_index<len(state["proofs"]) else None
                if proof is None or proof["digest"]!=digest or candidate!=proof["source_pts"]:
                    raise RuntimeError("source/encoder/RTP provenance mismatch")
                offset=(packet.timestamp-proof["source_pts"]) & 0xffffffff
                if state["rtpOrigin"] is None:
                    state["rtpOrigin"]=offset
                if offset!=state["rtpOrigin"]:
                    raise RuntimeError("RTP origin discontinuity")
                row = state["ledger"].packet(packet.ssrc, packet.timestamp, packet.sequence_number, packet.payload, proof["generation"])
                state["packets"].append(dict(row, encoderTimestamp=candidate, encoderMatchCount=len(matches),provenance=proof))
                if state['proofMode']=='push':
                    push([token,packet.ssrc,packet.timestamp,packet.sequence_number,proof['generation'],proof['index'],proof['source_pts'],digest])
        except Exception as exc:
            state["errors"].append(repr(exc))
        return await original_send(*args, **kwargs)
    if mode in ('encoder-only','full'):
        sender._next_encoded_frame = next_encoded
    if mode in ('rtp-only','full'):
        sender.transport._send_rtp = send_rtp
    await pc.setRemoteDescription(RTCSessionDescription(sdp=body["sdp"],type=body["type"]))
    snapshot('after-remote')
    answer = await pc.createAnswer()
    if DTLS_ANSWER_ROLE == "passive":
        # Set the role before aiortc starts DTLS so its transport and the
        # browser receive the same negotiation. The Chromium offer is actpass.
        if "a=setup:active\r\n" not in answer.sdp:
            raise RuntimeError("expected an active audio answer before applying the role experiment")
        answer = RTCSessionDescription(
            sdp=answer.sdp.replace("a=setup:active\r\n", "a=setup:passive\r\n"),
            type=answer.type,
        )
    await pc.setLocalDescription(answer)
    snapshot('after-local')
    state['offerSdp']=body['sdp']
    state['answerSdp']=pc.localDescription.sdp
    return dict(sdp=pc.localDescription.sdp,type=pc.localDescription.type,capability=state['capability'])

def authorized(token, capability):
    state=sessions.get(token)
    if state is None or not capability or not secrets.compare_digest(capability,state["capability"]):
        raise HTTPException(403,"invalid diagnostic capability")
    return state

@app.post("/ready/{token}")
async def ready(token: str, x_capability: str=Header(default="")):
    state=authorized(token,x_capability)
    if state["proofMode"]!="poll" or state["ready"].is_set():
        raise HTTPException(409,"invalid readiness")
    state["readiness"].append(dict(mode="poll",at=time.monotonic(),sourceCount=len(state["source"])))
    state["ready"].set()
    return dict(session=token,ready=True)

@app.get("/live-proofs/{token}")
async def live_proofs(token: str, after: int=0, x_capability: str=Header(default="")):
    state=authorized(token,x_capability)
    if after<0 or after>len(state["packets"]):
        raise HTTPException(409,"invalid cursor")
    end=min(after+32,len(state["packets"]))
    response=JSONResponse(dict(session=token,after=after,next=end,packets=state["packets"][after:end],generation=state["generation"]))
    state["proofResponseBytes"]+=len(response.body)
    return response

@app.get("/live-module/{name}")
async def module(name: str):
    if name not in ("live-epoch-receiver.mjs","live-loss-schedule.mjs","reference-authority-gate.js","live-authority-credit-gate.js","reference-measurement-worklet.js"):
        raise HTTPException(404)
    return FileResponse(ROOT / name,media_type="application/javascript")

def activate_generation(state,generation):
    if type(generation) is not int or state["pendingGeneration"] != generation or generation != state["generation"]+1:
        raise HTTPException(409,"invalid pending generation")
    state["generation"]=generation
    state["pendingGeneration"]=None
    state["activationEvents"].append(dict(generation=generation,at=time.monotonic(),sourceCount=len(state["source"]),packetCount=len(state["packets"])))
    state["activation"].set()

@app.post("/cut/{token}")
async def cut(token: str, defer: bool=False, x_capability: str=Header(default="")):
    state=authorized(token,x_capability)
    if state["pendingGeneration"] is not None or state["freeze"] is not None:
        raise HTTPException(409,"generation transition unavailable")
    state["cuts"].append(dict(retired=state["generation"], nextSourcePts=state["source"][-1]["pts"]+960 if state["source"] else 0))
    if defer:
        state["activation"].clear()
        state["pendingGeneration"]=state["generation"]+1
        return dict(generation=state["pendingGeneration"],deferred=True)
    state["generation"]+=1
    return dict(generation=state["generation"])

@app.post("/activate/{token}/{generation}")
async def activate(token: str,generation: int,x_capability: str=Header(default="")):
    state=authorized(token,x_capability)
    activate_generation(state,generation)
    return dict(generation=generation,activated=True)

@app.post("/freeze/{token}")
async def freeze(token: str, x_capability: str=Header(default="")):
    state = authorized(token,x_capability)
    if state["freeze"] is not None:
        return state["freeze"]
    before = dict(source=len(state["source"]), encoded=len(state["encoded"]), packets=len(state["packets"]))
    await asyncio.wait_for(state["sender"].stop(), timeout=5)
    after = dict(source=len(state["source"]), encoded=len(state["encoded"]), packets=len(state["packets"]))
    state["freeze"] = dict(before=before, after=after, monotonic=time.monotonic(), senderStopped=True)
    return state["freeze"]

@app.get("/evidence/{token}")
async def evidence(token: str, x_capability: str=Header(default="")):
    state=authorized(token,x_capability)
    return dict(versions={k:version(k) for k in ("pipecat-ai","aiortc","av")}, **{k:state[k] for k in ("source","encoded","packets","cuts","errors","states","lifecycle","negotiation","mode","offerSdp","answerSdp","sdkLogs","hookSignatures","freeze","proofs","rtpOrigin","proofResponseBytes","proofMode","pushBytes","pushMessages","readiness","activationEvents") if k in state}, senderStats=[dict(type=s.type,id=s.id,packetsSent=getattr(s,"packetsSent",None),bytesSent=getattr(s,"bytesSent",None)) for s in (await state["pc"].getStats()).values()])
