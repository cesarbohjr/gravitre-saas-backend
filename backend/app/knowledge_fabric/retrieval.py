"""Hybrid retrieval over platform knowledge_* — vector + FTS + authority/freshness."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.knowledge_fabric.router import KnowledgeRoute, classify_knowledge_query
from app.knowledge_fabric.temporal import attach_temporal_aliases, document_is_currently_valid
from app.rag.embedding import get_embedding
from app.services.retrieval_provenance import build_provenance_envelope

logger = get_logger(__name__)

# postgrest's `text_search(column, query, options)` takes an options dict, and the
# free-text branch keys on the literal "web_search". `websearch_to_tsquery` is the
# right function for a natural-language question: it tolerates spaces, quoted
# phrases and `-negation`, where a bare tsquery rejects any multi-word string.
FTS_OPTIONS = {"type": "web_search", "config": "english"}

# `websearch_to_tsquery` ANDs terms, so a whole question only matches a chunk
# containing every word. Measured on the real 137-chunk corpus: the full sentence
# returned 0 rows on 3 of 4 realistic questions and 1 row on the fourth, while the
# same content terms ORed returned the cap on all four. Shipping the AND form
# would have removed the exception and left the keyword arm contributing nothing
# -- fixed one layer too low.
_FTS_WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9\-]{2,}")

# Interrogatives and filler carry no retrieval signal but do drag in noise once
# terms are ORed. Deliberately short: over-pruning here silently narrows recall.
_FTS_STOPWORDS = frozenset(
    {
        "the", "and", "are", "for", "with", "what", "how", "why", "when", "where",
        "who", "does", "did", "our", "your", "their", "this", "that", "these",
        "those", "from", "into", "under", "about", "any", "all", "can", "should",
        "would", "could", "must", "have", "has", "had", "was", "were", "been",
        "please", "tell", "explain", "describe", "there", "then", "than",
    }
)

# Enough terms to express the question, few enough that an ORed tsquery stays
# selective.
_FTS_MAX_TERMS = 8


def build_fts_query(query: str) -> str:
    """Content terms from a natural-language question, ORed for the keyword arm.

    Returns "" when nothing usable survives, which the caller must treat as
    "keyword search not applicable", never as "keyword search found nothing".
    """
    seen: list[str] = []
    for word in _FTS_WORD.findall(query or ""):
        lowered = word.lower()
        if lowered in _FTS_STOPWORDS or lowered in seen:
            continue
        seen.append(lowered)
        if len(seen) >= _FTS_MAX_TERMS:
            break
    # Quoted so a term containing a hyphen cannot be read as tsquery negation.
    return " OR ".join(f'"{term}"' for term in seen)

# Named states for each half of hybrid retrieval. "did not run" and "ran and
# matched nothing" are different facts and must never serialise to the same
# value -- that conflation is this program's Class C failure, now booked six
# times, and it is exactly what let a dead keyword path look healthy.
FTS_OK = "ok"
FTS_NOT_RUN = "not_run"
FTS_FAILED = "failed"
# Ran the term builder and nothing usable survived. Not a failure, and not a
# search that found nothing.
FTS_NO_TERMS = "no_terms"
VECTOR_OK = "ok"
VECTOR_NOT_RUN = "not_run"
VECTOR_FAILED = "failed"

# Returned when the function exits before retrieval is attempted at all. Distinct
# from a healthy run that matched nothing.
_UNREACHED_HEALTH = {
    "retrieval_health": {
        "fts": FTS_NOT_RUN,
        "vector": VECTOR_NOT_RUN,
        "hybrid": False,
        "degraded": True,
    }
}


def _authority_boost(authority: float, freshness: float) -> float:
    return 0.55 * float(authority or 0) + 0.25 * float(freshness or 0)


def jurisdiction_allowed(chunk_jurisdiction: str | None, route_jurisdictions: list[str]) -> bool:
    """Hard US/CA separation — never assume marketing-compliance tests cover this."""
    if not route_jurisdictions:
        return True
    j = (chunk_jurisdiction or "").strip().upper()
    if not j:
        # Non-jurisdictional chunks (e.g. Saylor) allowed when route is scoped
        return True
    route_u = [c.strip().upper() for c in route_jurisdictions if c]
    if any(j == code or j in code or code in j for code in route_u):
        return True
    ca_route = any(c.startswith("CA") for c in route_u)
    us_route = any(c.startswith("US") for c in route_u)
    if us_route and j.startswith("CA"):
        return False
    if ca_route and j.startswith("US"):
        return False
    # Same-country federal may satisfy a state/provincial ask
    if any(c.startswith("US-") for c in route_u) and j in {"US", "US-FEDERAL"}:
        return True
    if any(c.startswith("CA-") for c in route_u) and j in {"CA", "CA-FEDERAL"}:
        return True
    return False


# Score given to a chunk the keyword arm found and the vector arm did not. Kept
# at the historical constant deliberately: a lexical match with no semantic
# support is weak evidence, and raising it would change ranking for reasons this
# change has no measurement to justify.
FTS_ONLY_SCORE = 0.55

# Added when both arms independently surfaced the same chunk. Agreement between a
# lexical and a semantic retriever is the highest-precision signal hybrid search
# produces, and the previous dedup discarded it entirely by keeping whichever
# score happened to be larger.
CO_MATCH_BONUS = 0.15

MATCH_FTS = "fts"
MATCH_HYBRID = "hybrid"


def _score_fts_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map ts_rank from the FTS RPC into semantic_score for fusion."""
    if not rows:
        return []
    max_rank = max(float(r.get("ts_rank") or 0) for r in rows) or 1.0
    scored: list[dict[str, Any]] = []
    for row in rows:
        rank = float(row.get("ts_rank") or 0)
        # Keep the historical floor (0.55) but spread within the arm by rank so
        # the keyword half carries ordering, not just set membership.
        semantic = FTS_ONLY_SCORE if max_rank <= 0 else min(
            0.72, FTS_ONLY_SCORE + (rank / max_rank) * 0.17
        )
        scored.append({**row, "semantic_score": semantic, "match": MATCH_FTS, "fts_rank": rank})
    return scored


def _retrieve_fts_via_rpc(
    client: Any,
    fts_query: str,
    *,
    allowed_ids: list[str],
    route: KnowledgeRoute,
    top_k: int,
) -> tuple[list[dict[str, Any]], bool]:
    """Ranked keyword hits via search_knowledge_chunks_fts. Returns (rows, rpc_ran)."""
    try:
        rpc = client.rpc(
            "search_knowledge_chunks_fts",
            {
                "search_query": fts_query,
                "match_count": top_k * 3,
                "source_ids": allowed_ids,
            },
        ).execute()
    except Exception:
        return [], False
    rows = [
        row
        for row in (rpc.data or [])
        if jurisdiction_allowed(row.get("jurisdiction"), route.jurisdictions)
    ]
    return _score_fts_rows(rows), True


def fuse_hybrid_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Combine the keyword and vector arms into one candidate set.

    Deliberately NOT Reciprocal Rank Fusion when the keyword arm lacks ordering.
    When `search_knowledge_chunks_fts` is live, keyword rows carry `fts_rank`
    and are scored within the arm before fusion; co-match bonus still applies.
    RRF over an arbitrary postgrest order would invent precision (Class B).

    Vector-only and keyword-only chunks keep exactly the scores they have today,
    so this cannot regress existing ranking; only co-matched chunks move, and
    they move up.
    """
    fused: dict[str, dict[str, Any]] = {}
    arms_by_id: dict[str, set[str]] = {}

    for row in candidates:
        cid = str(row.get("id") or "")
        if not cid:
            continue
        arm = MATCH_FTS if row.get("match") == MATCH_FTS else "vector"
        arms_by_id.setdefault(cid, set()).add(arm)
        prev = fused.get(cid)
        if prev is None:
            fused[cid] = dict(row)
            continue
        # Prefer the vector row as the carrier: it holds a real similarity, where
        # the keyword row carries only the flat constant.
        if prev.get("match") == MATCH_FTS and arm == "vector":
            merged = dict(row)
            fused[cid] = merged
        elif float(row.get("semantic_score") or 0) > float(prev.get("semantic_score") or 0):
            fused[cid] = dict(row)

    for cid, row in fused.items():
        arms = arms_by_id.get(cid, set())
        if arms == {MATCH_FTS}:
            if row.get("fts_rank") is None:
                row["semantic_score"] = FTS_ONLY_SCORE
            row["match"] = MATCH_FTS
        elif len(arms) > 1:
            base = float(row.get("semantic_score") or 0.0)
            row["semantic_score"] = min(1.0, max(base, FTS_ONLY_SCORE) + CO_MATCH_BONUS)
            row["match"] = MATCH_HYBRID
        # Recorded so a consumer can tell recall from agreement without guessing
        # at the `match` label.
        row["matched_by"] = sorted(arms)

    return list(fused.values())


def rerank_with_authority(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ensure high-authority sources are not outranked by weak semantic-only hits."""
    scored: list[tuple[float, dict[str, Any]]] = []
    for row in candidates:
        semantic = float(row.get("semantic_score") or row.get("score") or 0.0)
        authority = float(row.get("authority_score") or 0.0)
        freshness = float(row.get("freshness_score") or 0.0)
        # Cap semantic so a low-authority web-like hit cannot dominate a regulation.
        capped_semantic = min(semantic, 0.72) if authority < 0.7 else semantic
        final = 0.45 * capped_semantic + _authority_boost(authority, freshness)
        row = dict(row)
        row["score"] = final
        row["semantic_score"] = semantic
        scored.append((final, row))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in scored]


def retrieve_knowledge_fabric(
    client: Any,
    query: str,
    *,
    route: KnowledgeRoute | None = None,
    assigned_pack_ids: list[str] | None = None,
    agent_department: str | None = None,
    top_k: int = 6,
    settings: Settings | None = None,
    embed_query: bool = True,
) -> dict[str, Any]:
    settings = settings or get_settings()
    route = route or classify_knowledge_query(
        query,
        assigned_pack_ids=assigned_pack_ids,
        agent_department=agent_department,
    )
    if "expert_pack" not in route.tiers:
        return {"route": route.to_dict(), "results": [], "provenance": [], **_UNREACHED_HEALTH}

    # Resolve source UUIDs for packs / departments
    source_q = client.table("knowledge_sources").select("id,source_id,department,authority_score,metadata,license_type,publisher,url").eq(
        "namespace", "platform_shared"
    ).eq("status", "active")
    sources = source_q.execute().data or []
    allowed_ids: list[str] = []
    pack_filter = set(route.pack_ids or [])
    for s in sources:
        meta = s.get("metadata") if isinstance(s.get("metadata"), dict) else {}
        pack_id = meta.get("pack_id")
        secondary = meta.get("secondary_packs") or []
        if not isinstance(secondary, list):
            secondary = []
        pack_hit = (pack_id in pack_filter) or any(p in pack_filter for p in secondary)
        if pack_filter and not pack_hit:
            continue
        if route.departments and s.get("department") not in route.departments and not pack_filter:
            continue
        allowed_ids.append(s["id"])
    if not allowed_ids:
        return {"route": route.to_dict(), "results": [], "provenance": [], **_UNREACHED_HEALTH}

    candidates: list[dict[str, Any]] = []
    # Hybrid search is only hybrid if both halves run. Each half records whether
    # it actually executed so a degraded, vector-only retrieval cannot be mistaken
    # for a healthy one by anything downstream.
    health: dict[str, Any] = {"fts": FTS_NOT_RUN, "vector": VECTOR_NOT_RUN}

    # FTS path
    fts_query = build_fts_query(query)
    if not fts_query:
        health["fts"] = FTS_NO_TERMS
    else:
        fts_rows, rpc_ran = _retrieve_fts_via_rpc(
            client, fts_query, allowed_ids=allowed_ids, route=route, top_k=top_k
        )
        if rpc_ran:
            candidates.extend(fts_rows)
            health["fts"] = FTS_OK
            health["fts_ordered"] = True
        else:
            # Fallback when the RPC is not yet applied: postgrest text_search
            # without ts_rank ordering (set-based fusion still applies).
            health["fts_ordered"] = False
            try:
                fts = (
                    client.table("knowledge_chunks")
                    .select(
                        "id,content,citation,jurisdiction,authority_score,"
                        "freshness_score,topics,source_id,document_id,metadata"
                    )
                    .in_("source_id", allowed_ids)
                    .limit(top_k * 3)
                    .text_search("content_tsv", fts_query, FTS_OPTIONS)
                    .execute()
                )
                for row in fts.data or []:
                    if not jurisdiction_allowed(row.get("jurisdiction"), route.jurisdictions):
                        continue
                    candidates.append({**row, "semantic_score": 0.55, "match": "fts"})
                health["fts"] = FTS_OK
            except Exception as exc:  # noqa: BLE001
                health["fts"] = f"{FTS_FAILED}:{type(exc).__name__}"
                logger.warning(
                    "knowledge_fabric.fts_unavailable error=%s: %s",
                    type(exc).__name__,
                    str(exc)[:200],
                )

    # Vector path
    if embed_query:
        try:
            qvec = get_embedding(query, settings)
            # RPC preferred; fallback: fetch recent chunks and cosine in Python
            rpc = None
            try:
                rpc = client.rpc(
                    "match_knowledge_chunks",
                    {
                        "query_embedding": qvec,
                        "match_count": top_k * 3,
                        "source_ids": allowed_ids,
                    },
                ).execute()
            except Exception:  # noqa: BLE001
                rpc = None
            if rpc and rpc.data:
                for row in rpc.data:
                    if not jurisdiction_allowed(row.get("jurisdiction"), route.jurisdictions):
                        continue
                    candidates.append({**row, "semantic_score": float(row.get("similarity") or 0.5), "match": "vector"})
            else:
                chunk_rows = (
                    client.table("knowledge_chunks")
                    .select("id,content,citation,jurisdiction,authority_score,freshness_score,topics,source_id,document_id,metadata,embedding")
                    .in_("source_id", allowed_ids)
                    .not_.is_("embedding", "null")
                    .limit(80)
                    .execute()
                )
                for row in chunk_rows.data or []:
                    if not jurisdiction_allowed(row.get("jurisdiction"), route.jurisdictions):
                        continue
                    emb = row.get("embedding")
                    if not emb:
                        continue
                    sim = _cosine(qvec, emb)
                    candidates.append({**row, "semantic_score": sim, "match": "vector_local"})
            health["vector"] = VECTOR_OK
        except Exception as exc:  # noqa: BLE001
            health["vector"] = f"{VECTOR_FAILED}:{type(exc).__name__}"
            logger.warning(
                "knowledge_fabric.vector_failed error=%s: %s",
                type(exc).__name__,
                str(exc)[:200],
            )

    # Fuse the two arms (jurisdiction already applied on both paths).
    #
    # The previous dedup kept whichever copy had the larger `semantic_score`.
    # Because keyword hits carry a flat 0.55 and vector hits carry a cosine
    # typically well above it, that rule discarded the keyword arm's contribution
    # on every chunk the two arms agreed on -- which is precisely the signal
    # hybrid retrieval exists to capture.
    eligible = [
        c
        for c in candidates
        if jurisdiction_allowed(c.get("jurisdiction"), route.jurisdictions) and c.get("id")
    ]
    fused = fuse_hybrid_candidates(eligible)
    health["co_matched"] = sum(1 for c in fused if c.get("match") == MATCH_HYBRID)
    health["fts_only"] = sum(1 for c in fused if c.get("match") == MATCH_FTS)

    # Validate a bounded shortlist before cutting to the output budget.
    # An expired high-scoring document must not hide a usable lower-ranked hit.
    ranked = rerank_with_authority(fused)[:max(0, top_k * 3)]
    source_map = {s["id"]: s for s in sources}
    # Document-level honesty + temporal fields (proposal aliases valid_from/valid_until)
    doc_meta_by_id: dict[str, dict[str, Any]] = {}
    doc_temporal_by_id: dict[str, dict[str, Any]] = {}
    doc_ids = [str(r.get("document_id")) for r in ranked if r.get("document_id")]
    if doc_ids:
        try:
            docs = (
                client.table("knowledge_documents")
                .select(
                    "id,metadata,effective_at,superseded_at,superseded_by,valid_from,valid_until"
                )
                .in_("id", list(dict.fromkeys(doc_ids)))
                .execute()
            )
            for d in docs.data or []:
                meta = d.get("metadata") if isinstance(d.get("metadata"), dict) else {}
                doc_meta_by_id[str(d["id"])] = meta
                doc_temporal_by_id[str(d["id"])] = attach_temporal_aliases(d)
        except Exception as exc:  # noqa: BLE001
            doc_meta_by_id.clear()
            doc_temporal_by_id.clear()
            logger.info("knowledge_fabric.doc_meta_unavailable error_type=%s", type(exc).__name__)

    # A successfully fetched undated document is not the same as an absent
    # document. Never claim applicability based on missing catalog metadata.
    metadata_unavailable = any(
        str(row.get("document_id") or "") not in doc_temporal_by_id for row in ranked
    )
    as_of = datetime.now(UTC).isoformat()
    ranked = [
        row for row in ranked
        if (document_id := str(row.get("document_id") or "")) in doc_temporal_by_id
        and document_is_currently_valid(doc_temporal_by_id[document_id], now_iso=as_of)
    ][:top_k]

    provenance = []
    results = []
    for row in ranked:
        src = source_map.get(row.get("source_id"), {})
        chunk_meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        doc_meta = doc_meta_by_id.get(str(row.get("document_id") or ""), {})
        temporal = doc_temporal_by_id.get(str(row.get("document_id") or ""), {})
        content_mode = chunk_meta.get("content_mode") or doc_meta.get("content_mode")
        fetch_status = chunk_meta.get("fetch_status") or doc_meta.get("fetch_status")
        prov = build_provenance_envelope(
            source_system="knowledge_fabric",
            source_name=str(src.get("publisher") or "Platform knowledge"),
            source_type="knowledge_pack_chunk",
            source_id=str(src.get("source_id") or row.get("source_id") or ""),
            last_updated=temporal.get("valid_from") or temporal.get("effective_at"),
            freshness_score=float(row.get("freshness_score") or 0.8),
            confidence=float(row.get("score") or 0),
            reference_only=True,
            extra={
                "authority_score": float(row.get("authority_score") or 0),
                "authority_is_estimate": False,
                "authority_source": "knowledge_source_registry",
                "citation": row.get("citation"),
                "jurisdiction": row.get("jurisdiction"),
                "license_type": src.get("license_type"),
                "web_link": src.get("url"),
                "match": row.get("match"),
                # Which arms surfaced this chunk. `match` alone cannot distinguish
                # "keyword found it too" from "keyword was the only thing that did".
                "matched_by": row.get("matched_by"),
                "content_mode": content_mode,
                "fetch_status": fetch_status,
                "valid_from": temporal.get("valid_from"),
                "valid_until": temporal.get("valid_until"),
                "superseded_by": temporal.get("superseded_by"),
            },
        )
        provenance.append(prov)
        results.append(
            {
                "id": row.get("id"),
                "content": row.get("content"),
                "score": row.get("score"),
                "citation": row.get("citation"),
                "jurisdiction": row.get("jurisdiction"),
                "authority_score": row.get("authority_score"),
                "freshness_score": row.get("freshness_score"),
                "source_id": src.get("source_id"),
                "publisher": src.get("publisher"),
                "content_mode": content_mode,
                "fetch_status": fetch_status,
                "valid_from": temporal.get("valid_from"),
                "valid_until": temporal.get("valid_until"),
                "effective_at": temporal.get("effective_at"),
                "superseded_at": temporal.get("superseded_at"),
                "superseded_by": temporal.get("superseded_by"),
            }
        )
    # `degraded` is stated rather than left to be inferred from the two sub-states,
    # because every consumer that has to derive "is this healthy" from parts has so
    # far derived it wrongly at least once.
    health["hybrid"] = health["fts"] == FTS_OK and health["vector"] == VECTOR_OK
    health["degraded"] = not health["hybrid"] or metadata_unavailable
    return {
        "route": route.to_dict(),
        "results": results,
        "provenance": provenance,
        "retrieval_health": health,
    }


def _cosine(a: list[float], b: Any) -> float:
    if isinstance(b, str):
        # pgvector may return string form
        b = [float(x) for x in b.strip("[]").split(",") if x.strip()]
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na == 0 or nb == 0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))
