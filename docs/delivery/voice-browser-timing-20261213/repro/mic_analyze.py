import json, re, sys, datetime as dt
def pct(v,p):
    v=sorted(v); k=(len(v)-1)*p; f=int(k); c=min(f+1,len(v)-1); return v[f]+(v[c]-v[f])*(k-f)
def ep(s): return dt.datetime.strptime(s,"%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=dt.timezone.utc).timestamp()*1000
out={}
for sha in sys.argv[1:]:
    rows=json.load(open(f"mic-{sha}.json"))
    log=open(f"mic-{sha}.log").read().splitlines()
    stops=[ep(m.group(1)) for l in log if "User stopped speaking" in l for m in [re.search(r"(2026-\d\d-\d\d \d\d:\d\d:\d\d\.\d+)",l)] if m]
    tts=[ep(m.group(1)) for l in log if "Generating TTS [Acme" in l for m in [re.search(r"(2026-\d\d-\d\d \d\d:\d\d:\d\d\.\d+)",l)] if m]
    assert len(stops)>=len(rows) and len(tts)>=len(rows), (len(stops),len(tts),len(rows))
    # pair each trial with the last stop / first tts before its first transport audio
    res={k:[] for k in ["eot_to_tts","tts_to_browser","browser_to_playback","playback_to_audible","eot_to_audible"]}
    for r in rows:
        a=r["firstTransportAudioEpoch"]; s=max(x for x in stops if x<=a); t=min(x for x in tts if x>=s)
        res["eot_to_tts"].append(t-s); res["tts_to_browser"].append(a-t)
        res["browser_to_playback"].append(r["playbackStartedEpoch"]-a); res["playback_to_audible"].append(r["firstAudibleEpoch"]-r["playbackStartedEpoch"])
        res["eot_to_audible"].append(r["firstAudibleEpoch"]-s)
    out[sha]={k:{"p50":round(pct(v,.5),1),"p95":round(pct(v,.95),1),"max":round(max(v),1),"n":len(v)} for k,v in res.items()}
    print(sha); [print(f"  {k:22} p50={d['p50']:7.1f} p95={d['p95']:7.1f} max={d['max']:7.1f} n={d['n']}") for k,d in out[sha].items()]
json.dump(out,open("mic-summary.json","w"),indent=2)
