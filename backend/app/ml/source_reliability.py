"""v5 source reliability scoring from rag_chunk_outcomes."""
from __future__ import annotations

from typing import Any

from app.core.io_pool import run_io
from app.core.logging import get_logger

logger = get_logger(__name__)

RELIABILITY_WEIGHT = 0.15
RAG_RERANKING_ACTIVATION_MIN_SCORED_SOURCES = 3
MIN_OUTCOMES_FOR_SCORING = 10
MIN_LEARNED_WEIGHT = 0.05
MAX_LEARNED_WEIGHT = 0.35


def clip_reliability_weight(weight: float) -> float:
    """Bound learned or hand-picked reliability coefficients."""
    return max(MIN_LEARNED_WEIGHT, min(MAX_LEARNED_WEIGHT, float(weight)))


def compute_source_reliability(helpful_count: int, total_count: int) -> float | None:
    if total_count < MIN_OUTCOMES_FOR_SCORING:
        return None
    if total_count <= 0:
        return None
    return helpful_count / total_count


async def fetch_source_reliability_scores(org_id: str, client: Any) -> dict[str, float]:
    """Aggregate one resolved feedback observation per document and message.

    The feedback writer labels every retrieved chunk from the same message.
    Counting those rows independently lets chunk fan-out or replay manufacture
    confidence. Conflicting or unattributed labels are not usable evidence.
    This is a response-quality proxy, not a verified business outcome.
    """
    result = await run_io(
        client.table("rag_chunk_outcomes")
        .select("source_document_id, message_id, outcome_helpful")
        .eq("org_id", org_id)
        .not_.is_("outcome_helpful", "null")
        .order("recorded_at", desc=True)  # The database gives a limited number of rows: the newest, not any.
        .limit(1000)
        .execute
    )
    observations: dict[str, dict[str, set[bool]]] = {}
    for row in result.data or []:
        if not isinstance(row, dict):
            continue
        doc_id = str(row.get("source_document_id") or "").strip()
        message_id = str(row.get("message_id") or "").strip()
        helpful = row.get("outcome_helpful")
        if not doc_id or not message_id or type(helpful) is not bool:
            continue
        observations.setdefault(doc_id, {}).setdefault(message_id, set()).add(helpful)
    scores: dict[str, float] = {}
    for doc_id, messages in observations.items():
        # A corrected message may temporarily have conflicting chunk labels.
        # Exclude that message until its feedback is consistent again.
        outcomes = [next(iter(labels)) for labels in messages.values() if len(labels) == 1]
        reliability = compute_source_reliability(sum(1 for v in outcomes if v), len(outcomes))
        if reliability is not None:
            scores[doc_id] = reliability
    return scores


def earlier_reliability(rows: list[dict[str, Any]]) -> Any:
    """How each document was rated before a given moment.

    To learn whether a good rating predicts a helpful answer, the rating can't already include that answer: with it, ratings
    decided by a coin taught the highest weight there is."""
    rated: dict[str, dict[str, tuple[str, set[bool]]]] = {}
    for row in rows:
        doc_id, message_id, helpful = str(row.get("source_document_id") or ""), str(row.get("message_id") or ""), row.get("outcome_helpful")
        if not doc_id or not message_id or type(helpful) is not bool:
            continue
        at, labels = rated.setdefault(doc_id, {}).get(message_id, ("", set()))
        rated[doc_id][message_id] = (max(at, str(row.get("recorded_at") or "")), labels | {helpful})

    def before(doc_id: str, moment: str) -> float:
        earlier = [next(iter(labels)) for at, labels in rated.get(doc_id, {}).values() if at < moment and len(labels) == 1]
        known = compute_source_reliability(sum(earlier), len(earlier))
        return 0.5 if known is None else known

    return before


def apply_reliability_adjustment(
    rows: list[dict[str, Any]],
    reliability_scores: dict[str, float],
    weight: float,
) -> list[dict[str, Any]]:
    """
    v5 bounded additive adjustment: final_score = rerank_score + weight * reliability.
    Skipped until enough sources have reliability scores.
    """
    scored_sources = len(reliability_scores)
    if scored_sources < RAG_RERANKING_ACTIVATION_MIN_SCORED_SOURCES:
        return rows

    bounded_weight = clip_reliability_weight(weight)
    adjusted: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        rerank_score = float(item.get("score") or 0.0)
        item["rerank_score"] = rerank_score
        doc_id = str(item.get("document_id") or item.get("source_document_id") or "").strip()
        reliability = reliability_scores.get(doc_id)
        # Nobody rated it: neither good nor bad, as in training. Left at nothing, it ranked below what people disliked.
        item["final_score"] = rerank_score + bounded_weight * (0.5 if reliability is None else reliability)
        item["score"] = item["final_score"]
        adjusted.append(item)
    adjusted.sort(key=lambda item: float(item.get("final_score") or item.get("score") or 0.0), reverse=True)
    return adjusted
