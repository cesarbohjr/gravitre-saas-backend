from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from pydantic import BaseModel, Field

from app.connectors.constants import connector_environment_candidates, normalize_environment_name
from app.config import get_settings
from app.core.logging import get_logger
from app.rag.embedding import EmbeddingDimensionMismatchError, embed_with_failover
from app.rag.ingest import chunk_document_text, get_source, replace_chunks_and_embeddings, upsert_document
from app.rag.access import SHARED_ONLY, DocumentReader, document_reader, embedded_readable, for_an_address, only_readable
from app.rag.department import resolve_department_id_for_agent, search_limits
from app.rag.hybrid_rerank import (
    bm25_rank_rows,
    cross_encoder_enabled,
    hybrid_candidate_k,
    normalize_chunk_row,
    rerank_rows,
    rerank_score_threshold,
    rrf_merge,
)
from app.ml.learning_to_rank import get_weight_for_org
from app.ml.source_reliability import RELIABILITY_WEIGHT, apply_reliability_adjustment, fetch_source_reliability_scores
from app.rag.contextual_enrichment import build_document_synopsis
from app.rag.retrieval import REACH_EMPTY, REACH_FTS, REACH_FTS_NO_MATCH, REACH_NO_TERMS, REACH_PARTIAL, _resolve_source_ids_for_scope, fetch_bm25_corpus, search_chunks
from app.services.model_router import TaskType, get_model_router
from app.services.rag_outcome_tracking import record_retrieval_outcomes
from app.services.cache_service import get_cache_service
from app.services.latency_tracking import log_pipeline_latency
from app.services.rag_cache_helpers import EMBEDDING_TTL_SECONDS, RETRIEVAL_TTL_SECONDS, retrieval_cache_parts
from app.services.org_learning_profile_service import get_org_learning_profile_service
from app.workflows.repository import get_supabase_client
from app.core.safe_dict import safe_normalize_stored_dict
from app.core.io_pool import run_io

logger = get_logger(__name__)

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200
EMBEDDING_MODEL = "text-embedding-3-small"


class IngestionDisabledError(RuntimeError):
    """DISABLE_INGESTION is on."""


class SourceNotFoundError(LookupError):
    """The source does not belong to the caller's org (or environment)."""


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return False
    return True


class Document(BaseModel):
    source_id: str
    external_id: str | None = None
    title: str | None = None
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    environment: str = "default"


class Chunk(BaseModel):
    id: str
    content: str
    score: float
    source: str | None = None


class RAGResponse(BaseModel):
    answer: str
    chunks: list[Chunk]
    metrics: dict[str, Any]


class RAGService:
    def __init__(self):
        self.settings = get_settings()
        self.model_router = get_model_router()

    async def ingest_document(self, org_id: str, document: Document) -> list[Chunk]:
        """Index ``document`` synchronously into ``org_id``.

        Raises IngestionDisabledError under DISABLE_INGESTION, and SourceNotFoundError
        unless ``source_id`` is a source of this org in ``document.environment`` (the
        service-role client bypasses RLS, so the org check has to be explicit).
        """
        if getattr(self.settings, "disable_ingestion", False) is True:
            raise IngestionDisabledError("Ingestion is disabled")
        if not _is_uuid(document.source_id):
            # A malformed id cannot name a source of this org; answer like any other miss.
            raise SourceNotFoundError("Source not found")
        client = get_supabase_client(self.settings)
        if not get_source(client, org_id, document.source_id, environment_name=document.environment):
            raise SourceNotFoundError("Source not found")
        doc = upsert_document(
            client=client,
            org_id=org_id,
            source_id=document.source_id,
            external_id=document.external_id,
            title=document.title,
            metadata=document.metadata,
            environment_name=document.environment,
        )
        chunks = chunk_document_text(document.content, settings=self.settings)
        # Already inside an event loop here, so this is a plain await; the
        # synchronous worker path uses asyncio.run for the same call.
        synopsis, _state = await build_document_synopsis(
            text=document.content,
            title=document.title or "",
            settings=self.settings,
            org_id=org_id,
        )
        replace_chunks_and_embeddings(
            client=client,
            settings=self.settings,
            org_id=org_id,
            source_id=document.source_id,
            document_id=str(doc["id"]),
            chunks=chunks,
            environment_name=document.environment,
            title=document.title or "",
            synopsis=synopsis,
        )
        return [Chunk(id=f"{doc['id']}:{i}", content=value, score=1.0, source=document.title) for i, value in enumerate(chunks)]

    async def retrieve_hybrid_rows(
        self,
        org_id: str,
        query: str,
        scope: str = "organization",
        top_k: int = 8,
        filters: dict | None = None,
        agent_id: str | None = None,
        message_id: str | None = None,
        user_id: str | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Hybrid retrieval rows with BE-10 metadata preserved for API/workflow callers.

        user_id is the person who will see the result. Without one, shared documents only."""
        retrieval_started = time.monotonic()
        filters = dict(filters or {})
        if agent_id and not filters.get("agent_id"):
            filters["agent_id"] = agent_id
        environment = filters["environment"] = normalize_environment_name(filters.get("environment"))
        top_k = top_k or self.settings.rag_top_k or 8
        client = get_supabase_client(self.settings)
        reader = await run_io(document_reader, client, org_id, user_id)
        cache = get_cache_service(self.settings)
        from app.services.memory_source_liveness import epoch_parts

        # epoch_parts is empty unless a source of the org was revoked (lineage on).
        cache_parts = retrieval_cache_parts(org_id, query, scope, top_k, filters) + epoch_parts(
            org_id, self.settings
        ) + reader.cache_parts
        # A permission or artifact change can change the final ordering before TTL expiry.
        profile = get_org_learning_profile_service(self.settings)
        stamp = await profile.current_private_outcome_opt_in(org_id)
        learned_weight = await get_weight_for_org(org_id, self.settings, client) if stamp else RELIABILITY_WEIGHT
        neutral_parts = cache_parts + ("private_outcomes", "off", "reliability_weight", str(RELIABILITY_WEIGHT))
        cache_parts = (
            cache_parts + ("private_outcomes", stamp, "reliability_weight", str(learned_weight))
            if stamp else neutral_parts
        )
        cached_payload = cache.get_sync("retrieval", *cache_parts) if reader.version else None
        if isinstance(cached_payload, dict) and cached_payload.get("rows") is not None:
            await cache.record_hit("retrieval")
            # Hit accounting yields. Never deliver an earlier enrollment's ordering.
            if stamp and stamp != await profile.current_private_outcome_opt_in(org_id):
                stamp, learned_weight, cache_parts = None, RELIABILITY_WEIGHT, neutral_parts
                cached_payload = None
        if isinstance(cached_payload, dict) and cached_payload.get("rows") is not None:
            cached_metrics = safe_normalize_stored_dict(cached_payload, key='metrics')
            cached_metrics["cache_hit"] = True
            if message_id:
                asyncio.create_task(
                    log_pipeline_latency(
                        self.settings,
                        org_id=org_id,
                        stage_name="retrieval",
                        duration_ms=0,
                        message_id=message_id,
                        cache_hit=True,
                        client=client,
                    )
                )
            return list(cached_payload["rows"]), cached_metrics
        await cache.record_miss("retrieval")
        department_id = filters.get("department_id")
        resolved_agent_id = filters.get("agent_id")
        if scope == "department" or scope == "agent":
            resolved_dept, resolved_agent = await run_io(
                resolve_department_id_for_agent,
                client,
                org_id,
                str(resolved_agent_id) if resolved_agent_id else None,
            )
            department_id = department_id or resolved_dept
            resolved_agent_id = resolved_agent_id or resolved_agent
        elif resolved_agent_id and not department_id:
            department_id, resolved_agent_id = await run_io(
                resolve_department_id_for_agent, client, org_id, str(resolved_agent_id)
            )
        embedding_method = "none"
        embedding_model = str(getattr(self.settings, "embedding_model", None) or EMBEDDING_MODEL)
        cached_embedding = cache.get_sync("embedding", embedding_model, org_id, query)
        try:
            if isinstance(cached_embedding, dict) and cached_embedding.get("vector"):
                query_embedding = cached_embedding["vector"]
                embedding_method = str(cached_embedding.get("method") or "openai")
                await cache.record_hit("embedding")
            else:
                await cache.record_miss("embedding")
                query_embedding, embedding_method = await run_io(
                    embed_with_failover, query, self.settings, org_id=org_id
                )
                cache.set_sync(
                    "embedding",
                    {"vector": query_embedding, "method": embedding_method},
                    EMBEDDING_TTL_SECONDS,
                    embedding_model,
                    org_id,
                    query,
                )
            logger.info("rag embedding org_id=%s method=%s", org_id, embedding_method)
        except EmbeddingDimensionMismatchError as exc:
            logger.warning("rag dimension mismatch org_id=%s error=%s", org_id, str(exc))
            keyword_rows, keyword_reach = await run_io(
                self._keyword_search, org_id, query, top_k=top_k, environment=environment,
                source_id=filters.get("source_id"), document_id=filters.get("document_id"),
                department_id=str(department_id) if department_id else None,
                agent_id=str(resolved_agent_id) if resolved_agent_id else None,
                reader=reader,
            )
            rows = [normalize_chunk_row(row) for row in keyword_rows[:top_k]]
            return rows, {
                "top_k": top_k,
                "semantic_candidates": 0,
                "keyword_candidates": len(keyword_rows),
                "keyword_reach": keyword_reach,
                "partial": keyword_reach == REACH_PARTIAL,
                "reranked": len(rows),
                "embedding_method": "keyword_fallback_dimension_mismatch",
                "fallback": "voyage_dimension_mismatch",
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("rag embedding unavailable org_id=%s error=%s", org_id, str(exc))
            return [], {
                "top_k": top_k,
                "semantic_candidates": 0,
                "keyword_candidates": 0,
                "reranked": 0,
                "embedding_method": "keyword_fallback",
                "fallback": "embedding_unavailable",
            }

        candidate_k = hybrid_candidate_k(self.settings)
        merge_k = candidate_k * 2
        # The vector search and the keyword corpus read are independent blocking
        # reads; run them together off the event loop.
        semantic_rows, (bm25_corpus, keyword_reach) = await asyncio.gather(
            run_io(
                search_chunks,
                settings=self.settings,
                org_id=org_id,
                query_embedding=query_embedding,
                top_k=candidate_k,
                source_id=(filters or {}).get("source_id"),
                document_id=(filters or {}).get("document_id"),
                environment_name=environment,
                department_id=str(department_id) if department_id else None,
                agent_id=str(resolved_agent_id) if resolved_agent_id else None,
                reader=reader,
            ),
            run_io(
                fetch_bm25_corpus,
                self.settings,
                org_id,
                # Previously omitted, which is the whole defect: the corpus fetch was
                # query-blind, so BM25 ranked an arbitrary slice bounded only by row
                # order. With the terms passed through, Postgres selects candidates
                # on the keyword index and the corpus-size ceiling disappears.
                query_text=query,
                environment_name=environment,
                source_id=(filters or {}).get("source_id"),
                document_id=(filters or {}).get("document_id"),
                department_id=str(department_id) if department_id else None,
                agent_id=str(resolved_agent_id) if resolved_agent_id else None,
                reader=reader,
            ),
        )
        semantic_rows = [normalize_chunk_row(row) for row in semantic_rows]
        keyword_rows = bm25_rank_rows(query, bm25_corpus, top_k=candidate_k)
        merged = rrf_merge(semantic_rows, keyword_rows, top_k=merge_k)
        retrieval_ms = int((time.monotonic() - retrieval_started) * 1000)
        disable_rerank = bool((filters or {}).get("disable_rerank"))
        rerank_started = time.monotonic()
        rerank_row_ids = tuple(str(r.get("id") or "") for r in merged[: merge_k])
        rerank_cache_parts = (org_id, query, rerank_row_ids)
        cached_rerank = cache.get_sync("rerank", *rerank_cache_parts)
        if isinstance(cached_rerank, list) and cached_rerank:
            reranked = [normalize_chunk_row(row) for row in cached_rerank[:top_k]]
            rerank_method = "cached"
        elif disable_rerank:
            await cache.record_hit("rerank")
            reranked = merged[:top_k]
            rerank_method = "disabled"
        else:
            reranked, rerank_method = rerank_rows(
                query,
                merged,
                top_k=top_k,
                settings=self.settings,
            )
            cache.set_sync(
                "rerank",
                reranked,
                300,
                *rerank_cache_parts,
            )
        rerank_ms = int((time.monotonic() - rerank_started) * 1000)
        # The retrieval may have outlived consent while the embedding was running.
        reliability_scores = {}
        if stamp and stamp == await profile.current_private_outcome_opt_in(org_id):
            reliability_scores = await fetch_source_reliability_scores(org_id, client)
        if stamp and stamp != await profile.current_private_outcome_opt_in(org_id):
            reliability_scores, learned_weight, cache_parts = {}, RELIABILITY_WEIGHT, neutral_parts
        reranked = apply_reliability_adjustment(reranked, reliability_scores, learned_weight)
        retrieval_latency_ms = int((time.monotonic() - retrieval_started) * 1000)
        if message_id:
            asyncio.create_task(
                log_pipeline_latency(
                    self.settings,
                    org_id=org_id,
                    stage_name="retrieval",
                    duration_ms=retrieval_ms,
                    message_id=message_id,
                    client=client,
                )
            )
            asyncio.create_task(
                log_pipeline_latency(
                    self.settings,
                    org_id=org_id,
                    stage_name="rerank",
                    duration_ms=rerank_ms,
                    message_id=message_id,
                    client=client,
                )
            )
        if message_id and reranked:
            asyncio.create_task(
                record_retrieval_outcomes(
                    self.settings,
                    org_id=org_id,
                    message_id=message_id,
                    rows=reranked,
                    retrieval_latency_ms=retrieval_latency_ms,
                    reliability_scores=reliability_scores,
                    client=client,
                )
            )
        logger.info(
            "rag_rerank org_id=%s method=%s candidates=%s cross_encoder_enabled=%s reliability_sources=%s",
            org_id,
            rerank_method,
            len(merged),
            cross_encoder_enabled(self.settings),
            len(reliability_scores),
        )
        metrics = {
            "top_k": top_k,
            "semantic_candidates": len(semantic_rows),
            "keyword_candidates": len(keyword_rows),
            # How much of the corpus the keyword arm actually got to rank.
            # `keyword_candidates` alone cannot tell "ranked the whole scope"
            # from "ranked an arbitrary 500-row sample of it", and those are
            # different enough that reporting them identically is the mistake
            # this field exists to stop.
            "keyword_reach": keyword_reach,
            # Some documents this person may read were not searched by their words.
            "partial": keyword_reach == REACH_PARTIAL,
            "reranked": len(reranked),
            "embedding_method": embedding_method,
            "hybrid_candidate_k": candidate_k,
            "rerank_method": rerank_method,
            "cross_encoder_enabled": cross_encoder_enabled(self.settings),
            "rerank_threshold": rerank_score_threshold(self.settings),
            "reliability_sources_scored": len(reliability_scores),
            "reliability_weight": learned_weight,
            "retrieval_latency_ms": retrieval_latency_ms,
        }
        if reader.version:
            cache.set_sync(
                "retrieval",
                {"rows": reranked, "metrics": metrics},
                RETRIEVAL_TTL_SECONDS,
                *cache_parts,
            )
        return reranked, metrics

    async def retrieve_chunks(
        self,
        org_id: str,
        query: str,
        scope: str = "organization",
        top_k: int = 8,
        filters: dict | None = None,
        include_sources: bool = True,
        agent_id: str | None = None,
        message_id: str | None = None,
        user_id: str | None = None,
    ) -> tuple[list[Chunk], dict[str, Any]]:
        """Hybrid retrieval without LLM answer synthesis (for agent/orchestrator context)."""
        from app.services.pipecat_voice.voice_turn_usage import note_retrieval_call

        note_retrieval_call()
        rows, metrics = await self.retrieve_hybrid_rows(
            org_id,
            query,
            scope=scope,
            top_k=top_k,
            filters=filters,
            agent_id=agent_id,
            message_id=message_id,
            user_id=user_id,
        )
        chunks = [
            Chunk(
                id=str(row.get("id") or row.get("chunk_id") or ""),
                content=str(row.get("content") or ""),
                score=float(row.get("score") or 0.0),
                source=str(row.get("title") or row.get("source_title") or "")
                if include_sources
                else None,
            )
            for row in rows
        ]
        return chunks, metrics

    async def query(
        self,
        org_id: str,
        query: str,
        scope: str = "organization",
        top_k: int = 8,
        filters: dict | None = None,
        include_sources: bool = True,
        agent_id: str | None = None,
        message_id: str | None = None,
        user_id: str | None = None,
    ) -> RAGResponse:
        chunks, metrics = await self.retrieve_chunks(
            org_id,
            query,
            scope=scope,
            top_k=top_k,
            filters=filters,
            include_sources=include_sources,
            agent_id=agent_id,
            message_id=message_id,
            user_id=user_id,
        )
        if metrics.get("fallback") == "voyage_dimension_mismatch":
            return RAGResponse(
                answer="Semantic search degraded to keyword matching due to embedding dimension mismatch.",
                chunks=chunks,
                metrics=metrics,
            )
        if metrics.get("fallback") == "embedding_unavailable":
            return RAGResponse(
                answer="RAG is temporarily unavailable because embeddings are not configured.",
                chunks=chunks,
                metrics=metrics,
            )

        context_snippets = [snippet.content.strip() for snippet in chunks if snippet.content.strip()]
        context_snippets = [snippet for snippet in context_snippets if snippet]
        if context_snippets:
            context_block = "\n\n".join(
                f"[{idx}] {snippet}" for idx, snippet in enumerate(context_snippets, start=1)
            )
        else:
            context_block = "(no context retrieved)"
        prompt = (
            "Answer the question using ONLY the provided context. "
            "If the context is insufficient, say so explicitly.\n\n"
            f"Question:\n{query}\n\n"
            f"Context:\n{context_block}"
        )
        try:
            answer_resp = await self.model_router.complete(
                task_type=TaskType.RAG_ANSWERING,
                prompt=prompt,
                system_prompt=(
                    "Answer only from the provided context and cite factual points "
                    "from it. Never fabricate sources or facts. If the context is "
                    "empty or insufficient to answer, say so explicitly and do not "
                    "guess."
                ),
                org_id=org_id,
            )
            answer_text = answer_resp.content
        except Exception as exc:  # noqa: BLE001
            logger.warning("rag answer fallback org_id=%s error=%s", org_id, str(exc))
            answer_text = "I could not generate a model answer right now. Retrieved context is returned for review."
        return RAGResponse(answer=answer_text, chunks=chunks, metrics=metrics)

    def _keyword_search(
        self, org_id: str, query: str, top_k: int, environment: str, *, source_id: str | None = None,
        document_id: str | None = None, department_id: str | None = None, agent_id: str | None = None,
        reader: DocumentReader = SHARED_ONLY,
    ) -> tuple[list[dict[str, Any]], str]:
        """Legacy ilike keyword fallback when embeddings are unavailable, limited like the other two searches. With its REACH_* state."""
        client = get_supabase_client(self.settings)
        terms = [t for t in query.split() if len(t) > 2][:5]
        if not terms:
            return [], REACH_NO_TERMS
        department_id, agent_id = search_limits(department_id, agent_id)
        allowed = _resolve_source_ids_for_scope(client, org_id, environment, department_id=department_id, agent_id=agent_id)
        if allowed is not None and not allowed:
            return [], REACH_EMPTY
        named, partial = for_an_address(client, org_id, reader, source_id=source_id, document_id=document_id, among=allowed)
        or_filters = ",".join(f"content.ilike.%{term}%" for term in terms)
        search = (
            client.table("rag_chunks")
            # Inner join so chunks of archived document versions are excluded, as
            # rag_search does with d.is_active IS TRUE.
            .select("id,content,document_id,source_id,chunk_index,created_at,rag_documents!inner(is_active),rag_sources!inner(deleted_at,access)")
            .eq("org_id", org_id)
            .in_("environment", connector_environment_candidates(environment))
            .eq("rag_documents.is_active", True)
            .is_("rag_sources.deleted_at", "null")
            .or_(or_filters)
        )
        if source_id:
            search = search.eq("source_id", source_id)
        if document_id:
            search = search.eq("document_id", document_id)
        if allowed is not None:
            search = search.in_("source_id", allowed)
        found = embedded_readable(only_readable(search, named, embedded=True).limit(top_k).execute().data or [], reader)
        doc_ids = sorted({str(row.get("document_id")) for row in found if row.get("document_id")})
        title_map: dict[str, str] = {}
        if doc_ids:
            doc_resp = (
                client.table("rag_documents")
                .select("id,title")
                .eq("org_id", org_id)
                .in_("id", doc_ids)
                .limit(len(doc_ids))
                .execute()
            )
            title_map = {str(doc["id"]): str(doc.get("title") or "") for doc in (doc_resp.data or [])}
        rows = []
        for row in found:
            document_id = row.get("document_id")
            rows.append(
                {
                    "id": row.get("id"),
                    "chunk_id": row.get("id"),
                    "content": row.get("content"),
                    "score": 0.4,
                    "title": title_map.get(str(document_id), ""),
                    "document_id": document_id,
                    "source_id": row.get("source_id"),
                    "document_title": title_map.get(str(document_id), ""),
                    "chunk_index": row.get("chunk_index") or 0,
                }
            )
        return rows, REACH_PARTIAL if partial else REACH_FTS if rows else REACH_FTS_NO_MATCH

    def _rrf_merge(self, semantic_rows: list[dict], keyword_rows: list[dict], top_k: int) -> list[dict]:
        return rrf_merge(semantic_rows, keyword_rows, top_k=top_k)

    def _rerank(self, query: str, rows: list[dict], top_k: int) -> list[dict]:
        reranked, _method = rerank_rows(query, rows, top_k=top_k, settings=self.settings)
        return reranked


_rag_service_singleton: RAGService | None = None


def get_rag_service() -> RAGService:
    global _rag_service_singleton
    if _rag_service_singleton is None:
        _rag_service_singleton = RAGService()
    return _rag_service_singleton
