"""Read-only, exact-scope planner candidate. No ingress or production caller."""
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
from typing import Any

from app.core.io_pool import run_io
from app.services.strategy_performance_ledger import (
    MIN_SAMPLES_FOR_PREFERENCE, MIN_SAMPLES_FOR_UCB, MIN_WIN_RATE_DELTA, _ucb_score,
)

_TIERS = frozenset({"llm:fast", "llm:standard", "llm:reasoning"})


@dataclass(frozen=True, slots=True)
class LLMReadScope:
    """Construct only from canonical server-owned environment and policy."""

    environment_id: str
    environment: str
    policy_version: str


async def read_scoped_llm_choice(
    client: Any, scope: LLMReadScope, *, org_id: str, segment_key: str, default_key: str,
) -> str:
    """No old profile, rank, provider, cluster, or environment fallback."""
    if default_key not in _TIERS or not all(
        isinstance(v, str) and v and v == v.strip()
        for v in (org_id, scope.environment_id, scope.environment, scope.policy_version, segment_key)
    ):
        return default_key
    try:
        rows = await run_io(lambda: client.rpc("read_nexus_scoped_llm_state", {
            "p_org_id": org_id, "p_environment_id": scope.environment_id,
            "p_environment": scope.environment, "p_consumer": "model-selector",
            "p_policy_version": scope.policy_version, "p_segment_key": segment_key,
        }).execute().data)
    except Exception:
        return default_key
    return choose_scoped_llm(rows, default_key)


_COLUMNS = ("strategy_key", "wins", "losses", "weight")


def _normalize_rows(rows: Any) -> tuple[tuple[str, int, int, float], ...] | None:
    if not isinstance(rows, list) or len(rows) > len(_TIERS):
        return None
    normalized = {}
    for row in rows:
        if not isinstance(row, dict) or row.keys() != set(_COLUMNS):
            return None
        key, wins, losses, weight = (row[k] for k in _COLUMNS)
        if (
            not isinstance(key, str) or key not in _TIERS or key in normalized
            or type(wins) is not int or type(losses) is not int or not 0 <= wins <= 5000
            or not 0 <= losses <= 5000 or wins + losses > 5000
            or type(weight) not in (int, float) or not 0.5 <= weight <= 2
        ):
            return None
        normalized[key] = (key, wins, losses, float(weight))
    return tuple(normalized[key] for key in sorted(normalized))


@dataclass(frozen=True, slots=True)
class CapturedScopedLLMControl:
    """Synthetic-only current-Nexus state captured before the held-out period."""

    org_id: str
    scope: LLMReadScope
    segment_key: str
    captured_at: datetime
    rows: tuple[tuple[str, int, int, float], ...]

    def eligible(self, org_id: str, scope: LLMReadScope, segment_key: str, cutoff: datetime) -> bool:
        if (type(self.rows) is not tuple or any(type(row) is not tuple or len(row) != len(_COLUMNS)
                                                for row in self.rows)):
            return False
        return (
            self.org_id == org_id and self.scope == scope and scope.environment == "synthetic"
            and self.segment_key == segment_key and isinstance(self.captured_at, datetime)
            and self.captured_at.utcoffset() is not None and isinstance(cutoff, datetime)
            and cutoff.utcoffset() is not None and self.captured_at <= cutoff
            and _normalize_rows(self.as_rows()) == self.rows
        )

    def as_rows(self) -> list[dict[str, Any]]:
        return [dict(zip(_COLUMNS, row, strict=True)) for row in self.rows]

    def fingerprint(self) -> str:
        identity = ("gravitre.nexus.scoped-control.v1", self.org_id, self.scope.environment_id,
                    self.scope.environment, self.scope.policy_version, self.segment_key,
                    self.captured_at.astimezone(UTC).isoformat(), self.rows)
        return sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()


async def capture_scoped_llm_control(
    client: Any, scope: LLMReadScope, *, org_id: str, segment_key: str,
) -> CapturedScopedLLMControl | None:
    """Capture once, before the cutoff; never backdate a read of mutable state."""
    if scope.environment != "synthetic":
        return None
    try:
        identity = {"org_id": org_id, "environment_id": scope.environment_id,
                    "policy_version": scope.policy_version, "segment_key": segment_key}
        result = await run_io(lambda: client.rpc("capture_nexus_scoped_llm_control", {
            **{f"p_{k}": v for k, v in identity.items()},
        }).execute().data)
        if (not isinstance(result, dict) or set(result) != set(identity) | {"captured_at", "rows"}
                or any(result[k] != v for k, v in identity.items())):
            return None
        captured = datetime.fromisoformat(result["captured_at"])
        rows = _normalize_rows(result["rows"])
        if rows is None or captured.utcoffset() is None:
            return None
        return CapturedScopedLLMControl(org_id, scope, segment_key, captured, rows)
    except Exception:
        return None


def choose_scoped_llm(rows: Any, default_key: str) -> str:
    """Run the same policy over live scoped rows or a preregistered snapshot."""
    normalized = _normalize_rows(rows)
    if normalized is None or default_key not in _TIERS:
        return default_key
    scores: dict[str, tuple[int, float, float]] = {}
    for key, wins, losses, weight in normalized:
        decided = wins + losses
        if decided:
            scores[key] = (decided, round(wins / decided, 4),
                           round(round(_ucb_score(wins, losses, decided), 4) * weight, 4))

    # Require enough exact evidence on the default too before comparison.
    baseline = scores.get(default_key)
    if baseline is None or baseline[0] < MIN_SAMPLES_FOR_UCB:
        return default_key
    by_rate = sorted(scores, key=lambda key: (-scores[key][1], -scores[key][0], key))
    for key in by_rate:
        n, rate, _ = scores[key]
        if key != default_key and n >= MIN_SAMPLES_FOR_PREFERENCE and rate >= baseline[1] + MIN_WIN_RATE_DELTA:
            return key
    eligible = [key for key in scores if scores[key][0] >= MIN_SAMPLES_FOR_UCB]
    best = min(eligible, key=lambda key: (-scores[key][2], key))
    return best if scores[best][2] > baseline[2] else default_key
