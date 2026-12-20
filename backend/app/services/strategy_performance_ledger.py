"""Empirical strategy performance ledger (meta-learning v1 / contextual bandit v1)."""
from __future__ import annotations

import asyncio
import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.config import Settings, get_settings
from app.core.io_pool import run_io
from app.core.logging import get_logger
from app.ml.model_catalog import GRAVITRE_ML_CATALOG
from app.ml.base import ModelStatus
from app.services.learning_strategy_keys import (
    VERIFIED_PLAY_RESULT_SOURCE,
    build_model_strategy_key,
    is_cluster_segment,
    parse_base_segment_key_from_segment,
    parse_cluster_id_from_segment,
)
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

MIN_SAMPLES_FOR_PREFERENCE = 20
MIN_WIN_RATE_DELTA = 0.05
MIN_SAMPLES_FOR_UCB = 5

PROVIDER_STRATEGY_KEYS = ("provider:openai", "provider:anthropic", "provider:google")
_PLAY_LEARNING_POLICY = "verified-play-ranking/v1"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ucb_score(wins: int, losses: int, total_trials: int) -> float:
    decided = wins + losses
    if decided <= 0:
        return 0.0
    exploitation = wins / decided
    exploration = math.sqrt(2 * math.log(max(total_trials, 1)) / decided)
    return exploitation + exploration


# Bound the complete cohort, independently of PostgREST's per-response cap.
VERIFIED_COHORT_LIMIT = 5000
VERIFIED_COHORT_PAGE_SIZE = 250


def _receipted_rows(rows: list[dict[str, Any]], provenance: str, environment: str | None = None,
                     environment_id: str | None = None) -> list[dict[str, Any]]:
    """One attributable decision per receipt/metric, not one per replayed event ID.

    A receipt reused across opposing results or different strategies is
    ambiguous. Exclude it instead of letting transport order choose the winner.
    Likewise an event ID cannot independently vouch for multiple receipts.
    The caller reads one metric cohort at a time.
    """
    from collections import defaultdict

    by_receipt = defaultdict(list)
    result_receipts = defaultdict(set)
    for row in rows:
        if not isinstance(row, dict):
            continue
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        result_id = str(meta.get("verified_result_id") or "")
        receipt = str(meta.get("governed_receipt_id") or "")
        if meta.get("learning_source") != provenance or not receipt or not result_id:
            continue
        if environment is not None and meta.get("measurement_environment") != environment:
            continue
        if environment_id is not None and meta.get("measurement_environment_id") != environment_id:
            continue
        by_receipt[receipt].append(row)
        result_receipts[result_id].add(receipt)

    kept = []
    for group in by_receipt.values():
        identities = {(row.get("strategy_key"), row.get("outcome_polarity")) for row in group}
        if len(identities) != 1 or any(
            len(result_receipts[str(row["metadata"]["verified_result_id"])]) != 1 for row in group
        ):
            continue
        kept.append(min(group, key=lambda row: str(row["metadata"]["verified_result_id"])))
    return kept


def _available_rows(rows: list[dict[str, Any]], at: datetime) -> list[dict[str, Any]]:
    """Votes that had actually been delivered by the decision instant.

    ``created_at`` is the measurement time (kept for attribution and already bounded by the
    read). A vote delivered late records ``metadata.delivered_at``; it was not observable to
    a plan decided before that instant, so a replay of that decision must not see it. Rows
    written before the field existed fall back to ``created_at``. An unreadable delivery
    instant proves nothing and is excluded.
    """
    kept = []
    for row in rows:
        meta = row.get("metadata") if isinstance(row, dict) and isinstance(row.get("metadata"), dict) else {}
        if "delivered_at" in meta:
            try:
                delivered = datetime.fromisoformat(str(meta["delivered_at"]).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            if delivered.utcoffset() is None or delivered > at:
                continue
        kept.append(row)
    return kept


def _summarize_strategy(strategy_key: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    wins = sum(1 for r in rows if r.get("outcome_polarity") == "win")
    losses = sum(1 for r in rows if r.get("outcome_polarity") == "loss")
    decided = wins + losses
    latencies = [int(r["latency_ms"]) for r in rows if r.get("latency_ms") is not None]
    ucb = _ucb_score(wins, losses, max(len(rows), 1))
    candidates = sorted({candidate["id"] for row in rows
        if row.get("outcome_polarity") in ("win", "loss")
        and isinstance((candidate := (row.get("metadata") or {}).get("learning_candidate")), dict)
        and candidate.get("policy") == _PLAY_LEARNING_POLICY and candidate.get("state") == "shadow"
        and isinstance(candidate.get("id"), str) and candidate["id"]})
    return {
        **({"learning_candidate_ids": candidates} if candidates else {}),
        "strategy_key": strategy_key, "sample_size": len(rows), "decided_samples": decided,
        "wins": wins, "losses": losses,
        "win_rate": round(wins / decided, 4) if decided else None,
        "ucb_score": round(ucb, 4) if decided else None,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
    }


class StrategyPerformanceLedger:
    """
    Records strategy outcomes for routing preferences.
    v1: empirical win-rate ranking (not neural RL — see outcome_attribution_service).
    """

    TABLE = "strategy_performance_records"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _client(self) -> Any:
        return get_supabase_client(self.settings)

    async def record(
        self,
        org_id: str,
        strategy_key: str,
        outcome_polarity: str,
        *,
        strategy_family: str = "route",
        segment_key: str = "default",
        latency_ms: int | None = None,
        approval_required: bool | None = None,
        approval_granted: bool | None = None,
        metadata: dict[str, Any] | None = None,
        record_id: str | None = None,
    ) -> None:
        if outcome_polarity not in {"win", "loss", "neutral"}:
            outcome_polarity = "neutral"
        row = {
            "id": record_id or str(uuid4()),
            "org_id": org_id,
            "strategy_key": strategy_key,
            "strategy_family": strategy_family,
            "segment_key": segment_key,
            "outcome_polarity": outcome_polarity,
            "latency_ms": latency_ms,
            "approval_required": approval_required,
            "approval_granted": approval_granted,
            "metadata": metadata or {},
            "created_at": _now().isoformat(),
        }
        try:
            self._client().table(self.TABLE).insert(row).execute()
        except Exception as exc:  # noqa: BLE001
            logger.debug("strategy_ledger_insert_skipped org=%s key=%s error=%s", org_id, strategy_key, exc)

    async def record_from_signal(
        self,
        org_id: str,
        strategy_key: str | None,
        polarity: str,
        *,
        segment_key: str = "default",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not strategy_key:
            return
        if polarity == "positive":
            outcome = "win"
        elif polarity == "negative":
            outcome = "loss"
        else:
            outcome = "neutral"
        metadata = dict(metadata or {})
        candidate = self._shadow_play_candidate(org_id, strategy_key, segment_key, outcome, metadata)
        if candidate:
            metadata["learning_candidate"] = {"id": candidate, "policy": _PLAY_LEARNING_POLICY, "state": "shadow"}
        await self.record(
            org_id,
            strategy_key,
            outcome,
            segment_key=segment_key,
            metadata=metadata,
            **({"record_id": candidate} if candidate else {}),
        )

    def _shadow_play_candidate(self, org_id: str, strategy_key: str, segment_key: str,
                               outcome: str, metadata: dict[str, Any]) -> str | None:
        """One reviewable Play evidence candidate per scoped verified receipt."""
        if (metadata.get("learning_source") != VERIFIED_PLAY_RESULT_SOURCE or outcome == "neutral"
                or not strategy_key.startswith("play:") or not segment_key.startswith("objective:")):
            return None
        workspace, environment, receipt, result = (metadata.get(k) for k in (
            "measurement_environment_id", "measurement_environment", "governed_receipt_id", "verified_result_id",
        ))
        if not all(isinstance(value, str) and value for value in (workspace, environment, receipt, result)):
            return None
        if (environment != "staging" or not getattr(self.settings, "objective_verified_reuse_qualification_enabled", False)
                or workspace != getattr(self.settings, "objective_verified_reuse_qualification_environment_id", None)):
            return None
        from app.services.objective_execution_scope import active_environment_id
        from app.services.objective_qualification_scope import allows_verified_reuse

        if not allows_verified_reuse(self._client(), org_id, environment, self.settings, active_environment=active_environment_id):
            return None
        identity = json.dumps([_PLAY_LEARNING_POLICY, org_id, workspace, segment_key, receipt], separators=(",", ":"))
        return str(uuid5(NAMESPACE_URL, identity))

    async def get_strategy_stats(
        self,
        org_id: str,
        strategy_key: str,
        *,
        segment_key: str | None = None,
        since_days: int = 30,
        provenance: str | None = None,
        environment: str | None = None,
        environment_id: str | None = None,
    ) -> dict[str, Any]:
        if provenance:
            rows = await self._rank_verified_cohort(org_id, [strategy_key], segment_key=segment_key or "",
                                                    provenance=provenance, environment=environment,
                                                    environment_id=environment_id, since_days=since_days)
            return rows[0] if rows else {**_summarize_strategy(strategy_key, []), "evidence_unavailable": True}
        since = (datetime.now(timezone.utc) - timedelta(days=since_days)).isoformat()

        def _read() -> list[dict[str, Any]]:
            if provenance == VERIFIED_PLAY_RESULT_SOURCE and (not environment or not environment_id):
                return []
            query = (
                self._client()
                .table(self.TABLE)
                .select("outcome_polarity, latency_ms, metadata")
                .eq("org_id", org_id)
                .eq("strategy_key", strategy_key)
                .gte("created_at", since)
            )
            if segment_key:
                query = query.eq("segment_key", segment_key)
            # Apply the verified-result scope before the bounded read. Unrelated
            # workspace or feedback rows must not fill the response page and
            # hide eligible outcomes. Keep receipt validation after the read.
            if provenance:
                query = query.eq("metadata->>learning_source", provenance)
                if environment is not None:
                    query = query.eq("metadata->>measurement_environment", environment)
                if environment_id is not None:
                    query = query.eq("metadata->>measurement_environment_id", environment_id)
            else:
                source = "metadata->>learning_source"
                query = query.or_(f"{source}.is.null,{source}.neq.{VERIFIED_PLAY_RESULT_SOURCE}")
            return query.limit(5000).execute().data or []

        try:
            # Sync Supabase read: off the event loop (it was the most frequent
            # blocking call on a spoken turn, several per model selection).
            rows = await run_io(_read)
        except Exception:  # noqa: BLE001
            rows = []
        return _summarize_strategy(strategy_key, rows)

    async def _rank_verified_cohort(
        self, org_id: str, candidate_keys: list[str], *, segment_key: str,
        provenance: str, environment: str | None, environment_id: str | None, since_days: int = 30,
        decision_at: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Load a single scoped cohort so cross-Play receipt conflicts cannot count twice."""
        if not environment or not environment_id or not segment_key.startswith("objective:"):
            return []
        # Pin both ends once for every page. Future-dated evidence is not yet
        # observable at decision time, even if its receipt otherwise qualifies.
        # A scheduled plan consumes exactly the evidence visible at its own
        # trusted server-side decision instant. This is not a client/API clock
        # or permission to admit evidence after that instant.
        at = decision_at if decision_at is not None else _now()
        if not isinstance(at, datetime) or at.utcoffset() is None:
            return []
        at = at.astimezone(timezone.utc)
        since = (at - timedelta(days=since_days)).isoformat()
        until = at.isoformat()

        def votes():
            return (self._client().table(self.TABLE)
                    .select("id,strategy_key,outcome_polarity,latency_ms,created_at,metadata", count="exact")
                    .eq("org_id", org_id).eq("segment_key", segment_key)
                    .eq("metadata->>learning_source", provenance)
                    .eq("metadata->>measurement_environment", environment)
                    .eq("metadata->>measurement_environment_id", environment_id)
                    .gte("created_at", since).lte("created_at", until))

        def complete(build):
            rows = []
            cursor = None
            total = None
            while True:
                query = build().order("id")
                if cursor is not None:
                    query = query.gt("id", cursor)
                response = query.limit(VERIFIED_COHORT_PAGE_SIZE).execute()
                page, remaining = response.data, getattr(response, "count", None)
                if (not isinstance(page, list) or type(remaining) is not int or remaining < len(page)
                        or len(page) > VERIFIED_COHORT_PAGE_SIZE):
                    return None
                if total is None:
                    total = remaining
                    if total > VERIFIED_COHORT_LIMIT:
                        return None
                # An observed cohort mutation, a truncated response, or a
                # non-advancing keyset cursor cannot prove the full ranking.
                if len(rows) + remaining != total:
                    return None
                ids = [str(row.get("id") or "") if isinstance(row, dict) else "" for row in page]
                if (any(not key for key in ids) or ids != sorted(set(ids))
                        or (cursor is not None and ids and ids[0] <= cursor)):
                    return None
                rows.extend(page)
                if len(rows) == total:
                    return rows
                if not ids:
                    return None
                cursor = ids[-1]

        def read():
            rows = complete(votes)
            if not rows or provenance != VERIFIED_PLAY_RESULT_SOURCE:
                return rows
            # Check the durable erasures *after* the vote snapshot. An already
            # admitted worker may have committed its vote after the deletes.
            from app.services.verified_play_learning import (
                ERASURE_EVENT, EVENT_TABLE, filter_erased_votes,
            )

            def markers():
                return (self._client().table(EVENT_TABLE)
                        .select("id,org_id,outcome_event,metadata", count="exact")
                        .eq("org_id", org_id).eq("outcome_event", ERASURE_EVENT))

            erased = complete(markers)
            return None if erased is None else filter_erased_votes(org_id, rows, erased)

        try:
            rows = await run_io(read)
            if rows is None:
                return []  # incomplete evidence is unknown, not zero wins
            rows = _receipted_rows(_available_rows(rows, at), provenance, environment, environment_id)
            return [_summarize_strategy(key, [r for r in rows if r.get("strategy_key") == key])
                    for key in dict.fromkeys(candidate_keys)]
        except Exception:  # noqa: BLE001
            logger.warning("verified_strategy_cohort_unavailable org=%s segment=%s", org_id, segment_key)
            return []

    async def rank_strategies(
        self,
        org_id: str,
        candidate_keys: list[str],
        *,
        segment_key: str = "default",
        provenance: str | None = None,
        environment: str | None = None,
        environment_id: str | None = None,
        decision_at: datetime | None = None,
    ) -> list[dict[str, Any]]:
        if provenance:
            ranked = await self._rank_verified_cohort(
                org_id, candidate_keys, segment_key=segment_key, provenance=provenance,
                environment=environment, environment_id=environment_id, decision_at=decision_at)
            return sorted(ranked, key=lambda item: (item["win_rate"] is not None,
                          item["win_rate"] or 0.0, item["sample_size"]), reverse=True)
        # Independent reads: run them together instead of one round trip each.
        ranked: list[dict[str, Any]] = list(
            await asyncio.gather(
                *(self.get_strategy_stats(org_id, key, segment_key=segment_key, provenance=provenance,
                                          environment=environment, environment_id=environment_id)
                  for key in candidate_keys)
            )
        )
        ranked.sort(
            key=lambda item: (
                item.get("win_rate") is not None,
                item.get("win_rate") or 0.0,
                item.get("sample_size") or 0,
            ),
            reverse=True,
        )
        return ranked

    async def choose_preferred_strategy(
        self,
        org_id: str,
        default_key: str,
        candidate_keys: list[str],
        *,
        segment_key: str = "default",
        fallback_segment_key: str | None = None,
    ) -> dict[str, Any]:
        """
        Contextual bandit v3: cluster-segment UCB when segment_key is cluster:*.
        Falls back to bandit v2 (base dept:task segment) when cluster pool is under-gated.
        """
        if is_cluster_segment(segment_key):
            base_segment = fallback_segment_key or parse_base_segment_key_from_segment(segment_key)
            v3_result = await self._choose_for_segment(
                org_id,
                default_key,
                candidate_keys,
                segment_key,
                bandit_version="v3",
            )
            if v3_result["reason"] != "default_insufficient_evidence":
                v3_result["segment_key_used"] = segment_key
                return v3_result
            v2_result = await self._choose_for_segment(
                org_id,
                default_key,
                candidate_keys,
                base_segment,
                bandit_version="v2",
            )
            v2_result["fallback_from_segment"] = segment_key
            return v2_result

        return await self._choose_for_segment(
            org_id,
            default_key,
            candidate_keys,
            segment_key,
            bandit_version="v2",
        )

    async def _choose_for_segment(
        self,
        org_id: str,
        default_key: str,
        candidate_keys: list[str],
        segment_key: str,
        *,
        bandit_version: str = "v2",
    ) -> dict[str, Any]:
        """
        Tabular UCB1 for one segment pool — v2 base segment or v3 cluster segment.
        Not neural RL — tabular ledger only.
        """
        from app.services.org_learning_profile_service import get_org_learning_profile_service

        keys = list(dict.fromkeys([default_key, *candidate_keys]))
        ranked, profile = await asyncio.gather(
            self.rank_strategies(org_id, keys, segment_key=segment_key),
            get_org_learning_profile_service(self.settings).load_profile(org_id),
        )
        segment_weights = (
            (profile.get("segments") or {}).get(segment_key, {}).get("strategy_weights") or {}
        )
        default_stats = next((item for item in ranked if item["strategy_key"] == default_key), None)
        default_rate = (default_stats or {}).get("win_rate") or 0.0
        for item in ranked:
            weight = float(segment_weights.get(item["strategy_key"]) or 1.0)
            if item.get("ucb_score") is not None:
                item["weighted_ucb_score"] = round(float(item["ucb_score"]) * weight, 4)
        for item in ranked:
            if item["strategy_key"] == default_key:
                continue
            decided = int(item.get("decided_samples") or 0)
            win_rate = item.get("win_rate")
            if decided >= MIN_SAMPLES_FOR_PREFERENCE and win_rate is not None:
                if win_rate >= default_rate + MIN_WIN_RATE_DELTA:
                    return {
                        "selected_key": item["strategy_key"],
                        "reason": "ledger_win_rate",
                        "bandit_version": bandit_version,
                        "stats": item,
                        "default_stats": default_stats,
                        "segment_key": segment_key,
                    }
        ucb_candidates = [
            item
            for item in ranked
            if int(item.get("decided_samples") or 0) >= MIN_SAMPLES_FOR_UCB
            and item.get("weighted_ucb_score") is not None
        ]
        if ucb_candidates:
            best_ucb = max(ucb_candidates, key=lambda row: float(row.get("weighted_ucb_score") or 0))
            if best_ucb["strategy_key"] != default_key and float(best_ucb.get("weighted_ucb_score") or 0) > float(
                (default_stats or {}).get("weighted_ucb_score") or (default_stats or {}).get("ucb_score") or 0
            ):
                ucb_reason = "ledger_ucb_v3" if bandit_version == "v3" else "ledger_ucb_v2"
                return {
                    "selected_key": best_ucb["strategy_key"],
                    "reason": ucb_reason,
                    "bandit_version": bandit_version,
                    "stats": best_ucb,
                    "default_stats": default_stats,
                    "segment_key": segment_key,
                }
        return {
            "selected_key": default_key,
            "reason": "default_insufficient_evidence",
            "bandit_version": bandit_version,
            "stats": default_stats,
            "segment_key": segment_key,
        }

    async def load_model_outcome_scores(self, org_id: str) -> dict[str, float | None]:
        scores: dict[str, float | None] = {}
        for name, meta in GRAVITRE_ML_CATALOG.items():
            if meta.get("status") != ModelStatus.TRAINED:
                scores[name] = None
                continue
            stats = await self.get_strategy_stats(org_id, build_model_strategy_key(name))
            decided = int(stats.get("decided_samples") or 0)
            scores[name] = stats.get("win_rate") if decided >= 5 else None
        return scores

    async def load_admin_summary(self, org_id: str) -> dict[str, Any]:
        since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        try:
            rows = (
                self._client()
                .table(self.TABLE)
                .select("strategy_key, outcome_polarity, segment_key")
                .eq("org_id", org_id)
                .gte("created_at", since)
                .limit(5000)
                .execute()
                .data
                or []
            )
        except Exception:  # noqa: BLE001
            rows = []
        by_key: dict[str, dict[str, int]] = {}
        by_cluster_segment: dict[str, dict[str, dict[str, int]]] = {}
        for row in rows:
            key = str(row.get("strategy_key") or "unknown")
            seg = str(row.get("segment_key") or "default")
            bucket = by_key.setdefault(key, {"win": 0, "loss": 0, "neutral": 0})
            pol = str(row.get("outcome_polarity") or "neutral")
            bucket[pol] = bucket.get(pol, 0) + 1
            if is_cluster_segment(seg):
                cluster_id = parse_cluster_id_from_segment(seg) or "unknown"
                cluster_bucket = by_cluster_segment.setdefault(cluster_id, {})
                seg_bucket = cluster_bucket.setdefault(key, {"win": 0, "loss": 0, "neutral": 0})
                seg_bucket[pol] = seg_bucket.get(pol, 0) + 1
        top = sorted(
            (
                {
                    "strategy_key": key,
                    **counts,
                    "win_rate": round(counts["win"] / max(counts["win"] + counts["loss"], 1), 4),
                    "ucb_score": round(
                        _ucb_score(counts["win"], counts["loss"], len(rows)),
                        4,
                    )
                    if counts["win"] + counts["loss"] > 0
                    else None,
                }
                for key, counts in by_key.items()
            ),
            key=lambda item: (
                item.get("ucb_score") is not None,
                item.get("ucb_score") or 0.0,
                item["win"] + item["loss"],
            ),
            reverse=True,
        )[:15]
        cluster_segments: list[dict[str, Any]] = []
        for cluster_id, strategies in by_cluster_segment.items():
            decided_total = sum(
                counts["win"] + counts["loss"]
                for counts in strategies.values()
            )
            if decided_total <= 0:
                continue
            top_arm = max(
                strategies.items(),
                key=lambda item: _ucb_score(item[1]["win"], item[1]["loss"], decided_total),
            )
            arm_key, arm_counts = top_arm
            cluster_segments.append(
                {
                    "cluster_id": cluster_id,
                    "segment_prefix": f"cluster:{cluster_id}",
                    "decided_samples": arm_counts["win"] + arm_counts["loss"],
                    "top_strategy_key": arm_key,
                    "ucb_score": round(
                        _ucb_score(arm_counts["win"], arm_counts["loss"], decided_total),
                        4,
                    ),
                }
            )
        cluster_segments.sort(key=lambda item: item.get("ucb_score") or 0.0, reverse=True)
        return {
            "record_count": len(rows),
            "top_strategies": top,
            "cluster_segments": cluster_segments[:10],
            "bandit_version": "v3",
            "bandit_v2_fallback": True,
            "policy_type": "tabular_ucb_cluster_segment",
        }


_ledger: StrategyPerformanceLedger | None = None


def get_strategy_performance_ledger(settings: Settings | None = None) -> StrategyPerformanceLedger:
    global _ledger
    # Cached service instances must follow the current settings identity.
    # In particular a process can initialize before scoped qualification is
    # configured; an implicit later caller must not write a non-shadow
    # learning row using that earlier profile (the append-only delivery
    # receipt cannot safely be upgraded on replay).
    current = settings if settings is not None else get_settings()
    if _ledger is None or settings is not None or _ledger.settings is not current:
        _ledger = StrategyPerformanceLedger(current)
    return _ledger

