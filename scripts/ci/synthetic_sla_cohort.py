"""Public, deterministic fiction. No external inputs. Never import as reviewed evidence."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

PROTOCOL = "synthetic-sla-v1"
ORG = "00000000-0000-4000-8000-000000000091"
HISTORY, HOLDOUT = 120, 80
START = datetime(2024, 1, 1, 12, tzinfo=timezone.utc)


def encoded(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def draw(i, name, limit):
    # Independent named streams. No draws depend on the number of warnings or labels.
    return int(digest([PROTOCOL, i, name])[:16], 16) % limit


def snapshot(i):
    at = START + timedelta(days=i)
    load = draw(i, "queue", 100)
    features = {
        "open_tickets": 10 + load,
        "avg_resolution_hours": round((20 + load + draw(i, "history", 35)) / 60, 3),
        "backlog_ratio": (load + draw(i, "backlog", 15)) / 120,
        "weekend_load": float(at.weekday() >= 5),
        "escalation_rate": draw(i, "escalation", 31) / 100,
    }
    deadline = at + timedelta(minutes=25 + draw(i, "budget", 101))
    return dict(synthetic=True, org_id=ORG, entity_id=f"fiction-{i:03d}",
                source_ref=f"{PROTOCOL}-{i:03d}", observed_at=at.isoformat(),
                original_deadline_at=deadline.isoformat(), features=features,
                available_at={k: (at - timedelta(minutes=5)).isoformat() for k in features})


def outcome(i):
    # Simulate later work, never reverse-engineer a feature from the target.
    row = snapshot(i)
    f = row["features"]
    elapsed = (10 + round(1.08 * (f["open_tickets"] - 10)) + 10 * f["weekend_load"]
               + draw(i, "future-work", 41) - 20 + 0.5)
    resolved = datetime.fromisoformat(row["observed_at"]) + timedelta(minutes=max(0.5, elapsed))
    return dict(synthetic=True, entity_id=row["entity_id"], source_ref=row["source_ref"],
                outcome_observed_at=resolved.isoformat(),
                expected_output=str(int(resolved > datetime.fromisoformat(row["original_deadline_at"]))))


if __name__ == "__main__":
    # Export only for offline reproduction. The benchmark does not read this joined file.
    for i in range(HISTORY + HOLDOUT):
        print(encoded(dict(synthetic=True, split="history" if i < HISTORY else "holdout",
                           snapshot=snapshot(i), outcome=outcome(i))).decode())
