"""Synthetic support-volume v1. This module has no application or model imports.

D is the first UTC date at fixture creation. Train through D-1, then ask for
D..D+6. Every day from D-28, two service queues each receive 10+i tickets
and a third channel receives 0..2 extra arrivals. Count distinct tickets by
creation date. One trajectory, one score, no tuning or imputing abstentions.
"""
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import mean


def arrivals(origin, days):
    for i in days:
        day = origin + timedelta(days=i-28)
        extra = hashlib.sha256(f"support-v1/{i}".encode()).digest()[0] % 3
        for queue, count in (("east", 10+i), ("west", 10+i), ("other", extra)):
            for j in range(count):
                yield {"ticket": f"{queue}-{i}-{j}", "created": f"{day}T12:{j:02}:00Z"}


def save(path, data):
    with path.open("x") as out:
        json.dump(data, out, sort_keys=True, indent=2)


def prepare(root):
    origin = datetime.now(UTC).date()
    dates = [(origin + timedelta(days=i)).isoformat() for i in range(7)]
    save(root / "history.json", dict(origin=str(origin), dates=dates, events=list(arrivals(origin, range(28)))))


def score(root):
    # Generate future arrivals before reading either sealed response.
    history = json.loads((root / "history.json").read_bytes())
    days = history["dates"]
    origin = date.fromisoformat(history["origin"])
    future = list(arrivals(origin, range(28, 35)))
    save(root / "future.json", future)
    events = history["events"] + future
    assert len({r["ticket"] for r in events}) == len(events)
    counts = Counter(r["created"][:10] for r in events)
    assert len(counts) == 35 and sorted(counts)[-7:] == days
    baseline = counts[str(origin - timedelta(days=1))]
    actual = [counts[d] for d in days]
    result = dict(dates=days, actual=actual, persistence=baseline, synthetic=True)
    responses = json.loads((root / "sealed.json").read_bytes())
    assert set(responses) == {"approved", "missing", "revoked", "unrelated", "capacity_revoked"}
    for key, arm in responses.items():
        assert arm["origin"] == history["origin"]
        response = arm["response"]
        sources = [s for s in response["sources"] if s.get("type") == "prediction"]
        if key != "approved":
            assert not sources and not arm["capacity_calls"]
            result[key] = {"coverage": 0, "mae": None}
            continue
        [source] = sources
        forecast = source["data"]["predictions"]["capacity_forecaster"]["prediction"]
        values = forecast["forecast_values"]
        assert forecast["forecast_dates"] == days
        assert len(values) == 7 and all(type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in values)
        mae = mean(abs(x-y) for x, y in zip(values, actual, strict=True))
        naive = mean(abs(x-baseline) for x in actual)
        result[key] = dict(coverage=7, values=values, mae=mae, persistence_mae=naive,
                           beats_persistence=mae < naive)
    save(root / "score.json", result)
    print(json.dumps(result, sort_keys=True))
    assert result["approved"]["beats_persistence"], "Retain the failed comparison"


if __name__ == "__main__":
    {"prepare": prepare, "score": score}[sys.argv[1]](Path(sys.argv[2]))
