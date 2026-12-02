"""Actual encoder/resampler timing characterization, not authorization."""
import hashlib, json, os, struct, math
from fractions import Fraction
from importlib.metadata import version
from av import AudioFrame, AudioResampler
from aiortc.codecs.opus import OpusEncoder
from tests.e2e.rtp_provenance_ledger import Ledger

def frame(rate, pts, count, origin):
    f=AudioFrame(format="s16",layout="mono",samples=count)
    f.sample_rate=rate;f.pts=pts;f.time_base=Fraction(1,rate)
    f.planes[0].update(struct.pack("<%dh"%count,*(int(3000*math.sin(2*math.pi*440*(pts-origin+i)/rate)) for i in range(count))))
    return f

def run(rate, ms, switch, origin=0):
    enc=OpusEncoder()
    shadow=AudioResampler(format="s16",layout="stereo",rate=48000,frame_size=960)
    ledger=Ledger();inputs=[];outputs=[];resampled=[];errors=[]
    count=rate*ms//1000
    for i in range(16):
        pts=origin+i*count
        g=1 if i<switch else 2
        start=Fraction(pts*48000,rate);length=Fraction(count*48000,rate)
        assert start.denominator==length.denominator==1
        ledger.source(int(g),int(start),int(length))
        inputs.append(dict(index=i,generation=g,pts=pts,samples=count,rate=rate,canonicalStart=int(start),canonicalEnd=int(start+length)))
        try:
            for f in shadow.resample(frame(rate,pts,count,origin)):
                resampled.append(dict(inputIndex=i,pts=f.pts,timeBase=str(f.time_base),samples=f.samples,rate=f.sample_rate))
            payloads,ts=enc.encode(frame(rate,pts,count,origin))
            outputs.append(dict(inputIndex=i,timestamp=ts,payloads=[dict(bytes=len(b),digest=hashlib.sha256(b).hexdigest()) for b in payloads]))
        except Exception as exc:
            errors.append(dict(inputIndex=i,error=repr(exc)));break
    tail=[]
    try:
        for f in shadow.resample(None):tail.append(dict(pts=f.pts,samples=f.samples,timeBase=str(f.time_base)))
    except Exception as exc:errors.append(dict(stage="resampler-flush",error=repr(exc)))
    # Encoder timestamps are normalized relative to the first packet. Compare
    # nominal resampled intervals only; codec lookahead/filter support is NOT
    # proven by timestamp agreement. Never authorize these candidates.
    packets=[]
    for out in outputs:
        if not out["payloads"]:continue
        for j,p in enumerate(out["payloads"]):
            idx=len(packets);r=resampled[idx] if idx<len(resampled) else None
            start=None if r is None or r["pts"] is None else Fraction(r["pts"])*Fraction(r["timeBase"])*48000
            candidate=ledger.provenance(int(start),r["samples"]) if start is not None and start.denominator==1 else None
            packets.append(dict(inputIndex=out["inputIndex"],packetIndex=j,reportedTimestamp=out["timestamp"],nominalStart=int(start) if start is not None and start.denominator==1 else None,nominalGeneration=candidate,authority=None,**p))
    return dict(rate=rate,frameMs=ms,switchIndex=switch,origin=origin,inputs=inputs,resampled=resampled,resamplerTail=tail,outputs=outputs,packets=packets,errors=errors)

def main():
    versions={k:version(k) for k in ("aiortc","av")}
    assert versions=={"aiortc":"1.17.0","av":"19.0.2"},versions
    cases=[]
    try:
        for rate in (24000,48000):
            for ms in (10,20,40):
                for switch in (5,6):
                    cases.append(run(rate,ms,switch))
        cases.append(run(48000,20,5,48000))
    finally:
        with open(os.getenv("ENCODER_OUTPUT","encoder-provenance.json"),"w") as f:
            json.dump(dict(sourceSha=os.getenv("GITHUB_SHA"),versions=versions,cases=cases,generationFeasible=False,promotionEligible=False,limitations=["shadow resampler is not the actual encoder internal resampler","nominal timestamps do not establish codec lookahead or filter support","no packet authority assigned"]),f,indent=2)
    assert len(cases)==13 and all(c["packets"] and not c["errors"] for c in cases)
if __name__=="__main__":main()
