"""Observe actual aiortc Opus internals; no production authority."""
import json, os, hashlib, time, traceback
from fractions import Fraction
from importlib.metadata import version
from aiortc.codecs.opus import OpusEncoder
from av import CodecContext, Packet
from tests.e2e.encoder_provenance_experiment import frame

def digest(b):return hashlib.sha256(bytes(b)).hexdigest()
def frame_row(f):
    return dict(pts=f.pts,timeBase=str(f.time_base),samples=f.samples,rate=f.sample_rate)
class ResamplerProbe:
    def __init__(self, inner, events):self.inner=inner;self.events=events
    def resample(self, f):
        result=self.inner.resample(f)
        self.events.append(dict(stage="resample",input=frame_row(f) if f is not None else None,output=[frame_row(x) for x in result]))
        return result
    def __getattr__(self,n):return getattr(self.inner,n)
class CodecProbe:
    def __init__(self,inner,events):self.inner=inner;self.events=events
    def encode(self,f):
        packets=self.inner.encode(f)
        self.events.append(dict(stage="codec",input=frame_row(f) if f is not None else None,packets=[dict(pts=p.pts,dts=p.dts,duration=p.duration,timeBase=str(p.time_base),digest=digest(p)) for p in packets]))
        return packets
    def __getattr__(self,n):return getattr(self.inner,n)
def instrument(events):
    e=OpusEncoder()
    if not hasattr(e,"resampler") or not hasattr(e,"codec"):
        raise RuntimeError("unsupported encoder internals: "+repr(vars(e).keys()))
    e.resampler=ResamplerProbe(e.resampler,events)
    e.codec=CodecProbe(e.codec,events)
    return e
def run(rate,ms,switch,reset,prior_variant):
    events=[];inputs=[];outputs=[];decoded=[];errors=[];epoch=1
    try:
        encoder=instrument(events);decoder=CodecContext.create("opus","r")
        count=rate*ms//1000
        for i in range(16):
            g=1 if i<switch else 2
            if i==switch and reset:
                epoch+=1;encoder=instrument(events);decoder=CodecContext.create("opus","r")
            f=frame(rate,i*count,count,0)
            if g==1 and prior_variant:
                # Change only retired-generation PCM; replacement bytes identical.
                f.planes[0].update(bytes(count*2))
            inputs.append(dict(index=i,generation=g,epoch=epoch,**frame_row(f)))
            before=len(events);t=time.perf_counter_ns()
            payloads,ts=encoder.encode(f)
            for event in events[before:]:event.update(inputIndex=i,epoch=epoch)
            outputs.append(dict(index=i,generationAtInput=g,epoch=epoch,timestamp=ts,encodeMs=(time.perf_counter_ns()-t)/1e6,payloads=[digest(p) for p in payloads]))
            for p in payloads:
                for d in decoder.decode(Packet(p)):
                    decoded.append(dict(index=i,epoch=epoch,samples=d.samples,rate=d.sample_rate,digest=digest(d.to_ndarray().tobytes())))
    except Exception as e:errors.append(dict(error=repr(e),traceback=traceback.format_exc()))
    return dict(rate=rate,frameMs=ms,switch=switch,reset=reset,priorVariant=prior_variant,inputs=inputs,events=events,outputs=outputs,decoded=decoded,errors=errors)
def main():
    versions={k:version(k) for k in ("aiortc","av","numpy")};assert versions=={"aiortc":"1.17.0","av":"19.0.2","numpy":"2.5.5"}
    cases=[]
    try:
        for rate in (24000,48000):
            for ms in (10,20,40):
                for reset in (False,True):
                    pair=[run(rate,ms,5,reset,v) for v in (False,True)]
                    a,b=pair
                    def replacement(c):return [p for o in c["outputs"] if o["index"]>=5 for p in o["payloads"]]
                    def replacement_decoded(c):return [d["digest"] for d in c["decoded"] if d["index"]>=5]
                    cases.append(dict(rate=rate,frameMs=ms,reset=reset,variants=pair,replacementPayloadCounts=[len(replacement(a)),len(replacement(b))],replacementDecodedCounts=[len(replacement_decoded(a)),len(replacement_decoded(b))],replacementPayloadEqual=bool(replacement(a)) and replacement(a)==replacement(b),replacementDecodedEqual=bool(replacement_decoded(a)) and replacement_decoded(a)==replacement_decoded(b)))
    finally:
        with open(os.getenv("ENCODER_OUTPUT","encoder-internals.json"),"w") as f:json.dump(dict(sourceSha=os.getenv("GITHUB_SHA"),versions=versions,cases=cases,generationFeasible=False,promotionEligible=False,scope="counterfactual retired-input influence; equality is not universal independence proof"),f,indent=2)
    assert len(cases)==12 and all(not v["errors"] and len(v["inputs"])==16 and len(v["outputs"])==16 and v["decoded"] and v["events"] for c in cases for v in c["variants"])
    assert all(min(c["replacementPayloadCounts"])>0 and min(c["replacementDecodedCounts"])>0 for c in cases)
    assert all(c["replacementPayloadEqual"] and c["replacementDecodedEqual"] for c in cases if c["reset"])
if __name__=="__main__":main()
