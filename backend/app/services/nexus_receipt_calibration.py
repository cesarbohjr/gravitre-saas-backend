"""Dark Decision Genome calibration over original, eligible synthetic receipts."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from math import sqrt
from typing import Any
from uuid import UUID

from app.core.io_pool import run_io
from app.services.nexus_scoped_llm_reader import CapturedScopedLLMControl, LLMReadScope

TIERS = frozenset({"llm:fast", "llm:standard", "llm:reasoning"})
_MIN_SUPPORT = 20
_MIN_GAP = 0.05
# Conservative diagnostic bounds for at most two contenders. Observational
# cohorts are not randomized; intervals aren't a causal or production claim.
_Z = 2.24


@dataclass(frozen=True, slots=True)
class ShadowReceiptCohort:
    """Server-owned replay cohort. No route constructs it from user input."""
    cutoff: datetime
    decision_at: datetime
    train: tuple[str, ...]
    holdout: tuple[str, ...]
    control: CapturedScopedLLMControl | None = None


@dataclass(frozen=True, slots=True)
class ReceiptTierChoice:
    strategy_key: str
    reason: str
    observations: int = 0
    evidence_sha256: str | None = None


def _ids(values: tuple[str, ...]) -> bool:
    if not isinstance(values, tuple) or not 1 <= len(values) <= 200:
        return False
    try:
        return all(isinstance(x, str) and str(UUID(x)) == x and UUID(x).int != 0
                   for x in values) and len(set(values)) == len(values)
    except (ValueError, TypeError):
        return False


def _clock(value: Any) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def _interval(wins: int, losses: int) -> tuple[float, float]:
    n = wins + losses
    p, z2 = wins / n, _Z * _Z
    return ((p + z2 / (2 * n) - _Z * sqrt(p * (1 - p) / n + z2 / (4 * n * n))) / (1 + z2 / n),
            (p + z2 / (2 * n) + _Z * sqrt(p * (1 - p) / n + z2 / (4 * n * n))) / (1 + z2 / n))


def _pick(counts: Any, default: str, total: int) -> ReceiptTierChoice:
    if not isinstance(counts, list) or len(counts) != len(TIERS):
        return ReceiptTierChoice(default, "ineligible_cohort")
    rows = {}
    for row in counts:
        if not isinstance(row, dict) or set(row) != {"strategy_key", "wins", "losses"}:
            return ReceiptTierChoice(default, "ineligible_cohort")
        key, w, n = row["strategy_key"], row["wins"], row["losses"]
        if (not isinstance(key, str) or key not in TIERS or key in rows
                or any(type(c) is not int or not 0 <= c <= total for c in (w, n))):
            return ReceiptTierChoice(default, "ineligible_cohort")
        rows[key] = (w, n)
    if sum(sum(pair) for pair in rows.values()) != total:
        return ReceiptTierChoice(default, "ineligible_cohort")
    if sum(rows[default]) < _MIN_SUPPORT:
        return ReceiptTierChoice(default, "insufficient_baseline_support", total)
    bounds = {key: _interval(*pair) for key, pair in rows.items() if sum(pair) >= _MIN_SUPPORT}
    if len(bounds) == 1:
        return ReceiptTierChoice(default, "insufficient_challenger_support", total)
    # Refuse when two supported options cannot be distinguished. Do not
    # turn lexical key ordering or uncertain exploration into learned advice.
    winners = [key for key, interval in bounds.items() if key != default and all(
        interval[0] > other[1] + _MIN_GAP for rival, other in bounds.items() if key != rival
    )]
    if len(winners) != 1:
        return ReceiptTierChoice(default, "uncertain_gain", total)
    return ReceiptTierChoice(winners[0], "qualified_shadow_preference", total)


async def read_receipt_calibrated_choice(
    client: Any, scope: LLMReadScope, cohort: ShadowReceiptCohort, *,
    org_id: str, segment_key: str, default: str,
) -> ReceiptTierChoice:
    if (not isinstance(cohort, ShadowReceiptCohort) or not isinstance(scope, LLMReadScope)
            or scope.environment != "synthetic" or default not in TIERS
            or not _ids((org_id, scope.environment_id)) or not _ids(cohort.train) or not _ids(cohort.holdout)
            or not set(cohort.train).isdisjoint(cohort.holdout)
            or not _clock(cohort.cutoff) or not _clock(cohort.decision_at) or cohort.cutoff >= cohort.decision_at
            or not all(isinstance(key, str) and key == key.strip() and 0 < len(key) <= 128
                       for key in (scope.policy_version, segment_key))):
        return ReceiptTierChoice(default, "ineligible_cohort")
    try:
        identity = {"org_id": org_id, "environment_id": scope.environment_id,
                    "policy_version": scope.policy_version, "segment_key": segment_key}
        rows = await run_io(lambda: client.rpc("read_nexus_shadow_receipt_cohort", {
            **{f"p_{key}": value for key, value in identity.items()},
            "p_environment": "synthetic", "p_cutoff": cohort.cutoff.astimezone(UTC).isoformat(),
            "p_train": sorted(cohort.train), "p_holdout": sorted(cohort.holdout),
        }).execute().data)
        if (not isinstance(rows, dict) or set(rows) != set(identity) | {"eligible_count", "counts", "receipt_observations_sha256"}
                or any(rows.get(key) != val for key, val in identity.items())
                or type(rows["receipt_observations_sha256"]) is not str
                or re.fullmatch(r"[0-9a-f]{64}", rows["receipt_observations_sha256"]) is None
                or type(rows["eligible_count"]) is not int or rows["eligible_count"] != len(cohort.train)):
            return ReceiptTierChoice(default, "ineligible_cohort")
        picked = _pick(rows["counts"], default, len(cohort.train))
        if not picked.observations:
            return picked
        # The common cohort pin binds the tier comparison and its evidence.
        # Per-case decision clocks are pinned by the signed case manifest.
        frozen = {
            "domain": "gravitre.nexus-receipt-calibration.v3", **identity,
            "cutoff": cohort.cutoff.astimezone(UTC).isoformat(),
            "baseline_strategy_key": default,
            "selected_strategy_key": picked.strategy_key,
            "selection_reason": picked.reason,
            "train": sorted(cohort.train), "holdout": sorted(cohort.holdout),
            "receipt_observations_sha256": rows["receipt_observations_sha256"],
            "counts": sorted(rows["counts"], key=lambda row: row["strategy_key"]),
        }
        return replace(picked, evidence_sha256=sha256(json.dumps(
            frozen, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode()).hexdigest())
    except Exception:
        return ReceiptTierChoice(default, "evidence_unavailable")
