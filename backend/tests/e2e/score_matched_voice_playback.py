"""Score matched, live-stack browser playback evidence. No vendor calls."""
import argparse
import json
import math
import re
from pathlib import Path

LIMIT_MS = 300
ARMS = ("native-webrtc", "gravitre-pcm")
PINS = ("sourceSha", "fixtureDigest", "deepgramModel", "elevenlabsModel",
        "elevenlabsVoice", "pipecatVersion", "browserBuild", "networkProfile",
        "trigger", "measurement")


def score(*docs):
    if len(docs) != 2 or {d.get("path") for d in docs} != set(ARMS):
        raise ValueError("need exactly one native WebRTC and one Gravitre PCM arm")
    a, b = docs
    if (not all(isinstance(a.get(k), str) and a[k] and a[k] == b.get(k) for k in PINS)
            or not re.fullmatch(r"[0-9a-f]{40}", a["sourceSha"])
            or not re.fullmatch(r"[0-9a-f]{64}", a["fixtureDigest"])
            or a["measurement"] != "same-clock-interrupt-to-last-old-rendered-sample"
            or any(d.get("providerMode") != "live-deepgram-elevenlabs"
                   or d.get("buffering") != "fixed" for d in docs)):
        raise ValueError("provider, buffering, fixture, timing or source mismatch")
    results = {}
    cohorts = []
    for d in docs:
        seen = set()
        values = []
        failures = []
        for t in d["trials"]:
            repeat = t.get("repeat")
            if type(repeat) is not int or repeat < 1 or repeat in seen:
                raise ValueError("invalid or duplicate paired repeat")
            seen.add(repeat)
            ms = t.get("interruptResidualMs")
            if (type(ms) not in (float, int) or not math.isfinite(ms) or ms < 0
                    or t.get("oldReplyAudiblyStarted") is not True or t.get("error")):
                raise ValueError(f"missing valid acoustic measurement in {d['path']} repeat {repeat}")
            values.append(ms)
            if ms > LIMIT_MS:
                failures.append(repeat)
        if len(seen) < 20:
            raise ValueError("need at least 20 paired repeats")
        cohorts.append(seen)
        values.sort()
        results[d["path"]] = dict(trials=len(values), p50Ms=values[math.ceil(.5*len(values))-1],
                                  p95Ms=values[math.ceil(.95*len(values))-1], maxMs=values[-1],
                                  failedRepeats=sorted(failures), passed=not failures)
    if cohorts[0] != cohorts[1]:
        raise ValueError("unmatched repeat IDs")
    return dict(sourceSha=a["sourceSha"], limitMs=LIMIT_MS, arms=results,
                scope="browser-rendered interruption only", promotionEligible=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arms", type=Path, nargs=2)
    args = parser.parse_args()
    try:
        result = score(*(json.loads(p.read_text()) for p in args.arms))
    except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
        print(json.dumps({"status": "NOT RUN", "reason": str(exc), "promotionEligible": False}))
        return 2
    print(json.dumps(result, indent=2))
    return 0 if all(a["passed"] for a in result["arms"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
