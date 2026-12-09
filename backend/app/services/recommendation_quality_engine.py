"""Outcome-informed recommendation ranking and feedback loop."""
from __future__ import annotations

import hashlib
from math import isfinite
import uuid
from typing import Any
from uuid import uuid4

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.outcome_learning_service import get_outcome_learning_service
from app.services.nexus_outcome_provenance import verified_play_result, recommendation_learning_id

logger = get_logger(__name__)

MIN_QUALITY_THRESHOLD = 0.35

# Verified Play results become recommendation outcomes under "play:<key>".
PLAY_RECOMMENDATION_PREFIX = "play:"
_PLAY_RESULT_LEARNING_EVENTS = {
    "VERIFIED SUCCESS": "business_metric_improved",
    "VERIFIED FAILURE": "business_metric_declined",
}
_LEARNING_ID_NAMESPACE = uuid.UUID("6f1d3c52-8a8e-4c1b-9a51-0b7c3f7d2e10")


def outcome_learning_enabled(settings: Any) -> bool:
    return getattr(settings, "outcome_learning_handler_enabled", False) is True


def _row_play_key(row: dict[str, Any]) -> str:
    play = row.get("play") if isinstance(row.get("play"), dict) else {}
    return str(row.get("play_key") or row.get("playKey") or play.get("key") or "").strip()


def _unit_score(value: Any) -> float | None:
    """Preserve legitimate zero; malformed evidence must never boost ranking."""
    if value is None or isinstance(value, bool):
        return None
    try:
        score = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return score if isfinite(score) and 0.0 <= score <= 1.0 else None


def _observed_score(row: Any) -> float | None:
    if isinstance(row, dict) and row.get("status") == "ok":
        return _unit_score(row.get("score"))
    return None


class RecommendationQualityEngine:
    """Closes the loop between recommendation generation and historical outcomes."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._outcomes = get_outcome_learning_service(self.settings)

    async def rank_recommendations(
        self,
        recommendations: list[dict[str, Any]],
        *,
        org_id: str,
        department: str | None = None,
    ) -> list[dict[str, Any]]:
        dept_summary = (
            await self._outcomes.get_department_outcome_summary(org_id, department)
            if department
            else {"status": "insufficient_data"}
        )
        observed_department = _observed_score(dept_summary)
        dept_score = 0.5 if observed_department is None else observed_department

        ranked: list[tuple[float, dict[str, Any]]] = []
        for row in recommendations:
            raw_conf = row.get("confidence")
            if raw_conf is None:
                raw_conf = row.get("score")
            base = 0.5 if raw_conf is None else _unit_score(raw_conf)
            if base is None:
                continue
            rec_id = str(row.get("id") or row.get("recommendation_id") or "")
            historical = await self._historical_success_rate(org_id, rec_id, row)
            quality = round(min(1.0, 0.55 * base + 0.25 * historical + 0.2 * dept_score), 4)
            enriched = dict(row)
            enriched["quality_score"] = quality
            enriched["historical_success_rate"] = historical
            enriched["department_outcome_score"] = observed_department
            if quality >= MIN_QUALITY_THRESHOLD:
                ranked.append((quality, enriched))
        ranked.sort(key=lambda item: item[0], reverse=True)
        return [row for _, row in ranked]

    async def filter_actionable(
        self,
        recommendations: list[dict[str, Any]],
        *,
        org_id: str,
        department: str | None = None,
    ) -> list[dict[str, Any]]:
        ranked = await self.rank_recommendations(recommendations, org_id=org_id, department=department)
        return ranked[:5]

    async def record_recommendation_created(
        self,
        *,
        org_id: str,
        recommendation_id: str,
        department: str | None = None,
        task_type: str | None = None,
        confidence_score: float | None = None,
        strategy_key: str | None = None,
    ) -> None:
        from app.services.speculative_execution import run_or_defer

        # Deferred inside a speculative (unconfirmed) voice run until adoption.
        await run_or_defer(
            "recommendation.created",
            lambda: self._record_recommendation_created(
                org_id=org_id,
                recommendation_id=recommendation_id,
                department=department,
                task_type=task_type,
                confidence_score=confidence_score,
                strategy_key=strategy_key,
            ),
        )

    async def _record_recommendation_created(
        self,
        *,
        org_id: str,
        recommendation_id: str,
        department: str | None,
        task_type: str | None,
        confidence_score: float | None,
        strategy_key: str | None,
    ) -> None:
        await self._outcomes.record_recommendation_outcome(
            org_id,
            recommendation_id,
            "recommendation_created",
            department=department,
            task_type=task_type,
            confidence_score=confidence_score,
            strategy_key=strategy_key,
        )

    async def record_recommendation_feedback(
        self,
        *,
        org_id: str,
        recommendation_id: str,
        accepted: bool,
        department: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        _ = metadata
        await self._outcomes.record_recommendation_outcome(
            org_id,
            recommendation_id,
            "recommendation_approved" if accepted else "recommendation_rejected",
            department=department,
        )

    async def learn_from_run_outcome(
        self,
        client: Any,
        *,
        org_id: str,
        run_id: str,
        play_key: str | None,
        department: str | None,
    ) -> dict[str, int]:
        """Feed the verified Play results of one finished run into recommendation learning.

        Only VERIFIED SUCCESS / VERIFIED FAILURE count. ACTIONED (the write
        happened), PENDING and INCONCLUSIVE results are not evidence that the
        recommendation worked, so they are skipped. Each Play result is learned
        once: the learning row id is derived from the Play result id, so a
        replayed event finds it and records nothing. Read and write errors
        propagate so the caller can retry.
        """
        from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT

        rows = (
            client.table("intelligence_outcome_events")
            .select("*")
            .eq("org_id", org_id)
            .eq("workflow_run_id", run_id)
            .eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT)
            .limit(200)
            .execute()
            .data
            or []
        )
        counts = {"recorded": 0, "already_recorded": 0, "not_verified": 0}
        for row in rows:
            meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            event = _PLAY_RESULT_LEARNING_EVENTS.get(str(meta.get("verification_state") or ""))
            key = str(meta.get("play_key") or "").strip()
            if (event is None or not key or (play_key and play_key != key)
                    or row.get("workflow_run_id") != run_id or not verified_play_result(row, org_id, event)):
                counts["not_verified"] += 1
                continue
            learning_id = recommendation_learning_id(str(row["id"]))
            existing = (
                client.table("intelligence_outcome_events")
                .select("id")
                .eq("org_id", org_id)
                .eq("id", learning_id)
                .limit(1)
                .execute()
                .data
                or []
            )
            if existing:
                counts["already_recorded"] += 1
                continue
            await self._outcomes.record_recommendation_outcome(
                org_id,
                f"{PLAY_RECOMMENDATION_PREFIX}{key}",
                event,
                department=department,
                task_type="play_business_result",
                before_value=row.get("before_value"),
                after_value=row.get("after_value"),
                measured_at=row.get("measured_at"),
                metadata={"source_play_result_id": str(row["id"]), "workflow_run_id": run_id},
                outcome_id=learning_id,
                client=client,
                strict=True,
            )
            counts["recorded"] += 1
        return counts

    def stable_recommendation_id(self, org_id: str, action: str, source: str) -> str:
        digest = hashlib.sha256(f"{org_id}:{action}:{source}".encode()).hexdigest()[:24]
        return f"rec_{digest}"

    async def enrich_decision_recommendations(
        self,
        org_id: str,
        recommendations: list[dict[str, Any]],
        *,
        department: str | None = None,
    ) -> list[dict[str, Any]]:
        enriched: list[dict[str, Any]] = []
        for row in recommendations:
            action = str(row.get("action") or row.get("title") or "")
            rec_id = str(row.get("id") or self.stable_recommendation_id(org_id, action, "decision"))
            payload = dict(row)
            payload["id"] = rec_id
            enriched.append(payload)
            raw_conf = row.get("confidence")
            await self.record_recommendation_created(
                org_id=org_id,
                recommendation_id=rec_id,
                department=department,
                confidence_score=_unit_score(raw_conf),
            )
        return await self.rank_recommendations(enriched, org_id=org_id, department=department)

    async def filter_advisor_actions(
        self,
        org_id: str,
        actions: list[dict[str, Any]],
        *,
        department: str | None = None,
    ) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        for row in actions:
            action = str(row.get("action") or row.get("title") or "")
            if not action.strip():
                continue
            rec_id = str(row.get("id") or self.stable_recommendation_id(org_id, action, str(row.get("source") or "advisor")))
            payload = dict(row)
            payload["id"] = rec_id
            payload["action"] = action
            normalized.append(payload)
        ranked = await self.rank_recommendations(normalized, org_id=org_id, department=department)
        return [
            {
                **row,
                "action": row.get("action") or row.get("title"),
                "reason": row.get("reason") or row.get("summary"),
                "impact": row.get("estimated_impact") or row.get("impact"),
                "confidence": row.get("quality_score") or row.get("confidence"),
            }
            for row in ranked
        ]

    async def rank_specialist_candidates(
        self,
        org_id: str,
        candidates: list[dict[str, Any]],
        *,
        department: str | None = None,
    ) -> list[dict[str, Any]]:
        """Rank department/persona candidates using historical outcome quality."""
        scored: list[tuple[float, dict[str, Any]]] = []
        dept_summary = (
            await self._outcomes.get_department_outcome_summary(org_id, department)
            if department
            else {"status": "insufficient_data"}
        )
        observed_department = _observed_score(dept_summary)
        dept_score = 0.5 if observed_department is None else observed_department
        for row in candidates:
            persona_key = str(row.get("persona_key") or row.get("department") or "")
            historical = 0.5
            if persona_key:
                result = await self._outcomes.calculate_outcome_score(
                    org_id,
                    "persona",
                    persona_key,
                    since_days=90,
                )
                observed = _observed_score(result)
                if observed is not None:
                    historical = observed
            raw_base = row.get("score")
            if raw_base is None:
                raw_base = row.get("confidence")
            base = 0.55 if raw_base is None else _unit_score(raw_base)
            if base is None:
                continue
            quality = round(min(1.0, 0.5 * base + 0.3 * historical + 0.2 * dept_score), 4)
            enriched = dict(row)
            enriched["quality_score"] = quality
            enriched["historical_success_rate"] = historical
            scored.append((quality, enriched))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [row for _, row in scored]

    def should_suppress(
        self,
        suppression_keys: list[str],
        recommendation_id: str,
        *,
        action_text: str | None = None,
    ) -> bool:
        if recommendation_id and f"rejected_{hashlib.sha256(recommendation_id.encode()).hexdigest()[:16]}" in suppression_keys:
            return True
        if action_text:
            fingerprint = hashlib.sha256(action_text.strip().lower().encode()).hexdigest()[:16]
            return f"rejected_{fingerprint}" in suppression_keys
        return False

    async def _historical_success_rate(
        self,
        org_id: str,
        recommendation_id: str,
        row: dict[str, Any],
    ) -> float:
        if recommendation_id:
            result = await self._outcomes.calculate_outcome_score(
                org_id,
                "recommendation",
                recommendation_id,
                since_days=90,
            )
            observed = _observed_score(result)
            if observed is not None:
                return observed
        play_key = _row_play_key(row)
        if play_key and outcome_learning_enabled(self.settings):
            result = await self._outcomes.calculate_outcome_score(
                org_id, "recommendation", f"{PLAY_RECOMMENDATION_PREFIX}{play_key}", since_days=90
            )
            observed = _observed_score(result)
            if observed is not None:
                return observed
        source = str(row.get("source") or row.get("suggestion_type") or row.get("suggestionType") or "")
        if source:
            result = await self._outcomes.calculate_outcome_score(org_id, "recommendation_type", source, since_days=90)
            observed = _observed_score(result)
            if observed is not None:
                return observed
        return 0.5


_engine: RecommendationQualityEngine | None = None


def get_recommendation_quality_engine(settings: Settings | None = None) -> RecommendationQualityEngine:
    global _engine
    if _engine is None or settings is not None:
        _engine = RecommendationQualityEngine(settings)
    return _engine
