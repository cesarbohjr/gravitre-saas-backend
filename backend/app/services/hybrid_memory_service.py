"""Parallel query over episodic, graph, glossary, and cluster memory stores."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from app.config import Settings, get_settings
from app.core.io_pool import run_io
from app.core.turn_read_memo import memo_read_async
from app.services.query_normalization import normalize_query
from app.workflows.repository import get_supabase_client

_MEMORIES_READ = 200  # The last changed or used. The best of them for the question are kept.


class HybridMemoryService:
    """
    Unified query over agent_memories, org_entity_relationships,
    org_glossary_terms, and org_query_clusters.
    Does not replace individual stores — one entry point for prompts.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _client(self) -> Any:
        return get_supabase_client(self.settings)

    async def _query_agent_memories(
        self,
        org_id: str,
        agent_id: str | None,
        query: str,
        top_k: int,
        client: Any,
    ) -> list[dict[str, Any]]:
        # Recall only live rows: superseded temporal facts (is_current=false) and
        # expired rows must not reach the prompt.
        from app.services.memory_source_liveness import (
            drop_memories_from_revoked_sources,
            liveness_enabled,
        )

        now_iso = datetime.now(timezone.utc).isoformat()
        lineage_on = liveness_enabled(self.settings)
        columns = "id, content, category, confidence, usage_count, source_class"
        if lineage_on:
            columns += ", source_connector_id"
        q = (
            client.table("agent_memories")
            .select(columns)
            .eq("org_id", org_id)
            .eq("is_active", True)
            .eq("is_current", True)
            .or_(f"expires_at.is.null,expires_at.gt.{now_iso}")
            .order("updated_at", desc=True)
            .limit(max(top_k, _MEMORIES_READ))
        )
        if agent_id:
            q = q.eq("agent_id", agent_id)
        rows = (await run_io(q.execute)).data or []
        if lineage_on:
            # Never recall a memory learned from a connector that is no longer live.
            rows = await run_io(
                drop_memories_from_revoked_sources,
                client,
                org_id,
                rows,
                settings=self.settings,
                surface="hybrid_memory",
            )
        needle = normalize_query(query).lower()
        # By the words of the question, the last changed or used first where they say nothing. Taking the first few rows made recall a matter of chance.
        from app.rag.hybrid_rerank import _lexical_rerank

        scored = await asyncio.to_thread(_lexical_rerank, query, [{**row, "score": 0.2} for row in rows], top_k=len(rows))
        for row in scored:
            if needle and needle in normalize_query(str(row.get("content") or "")).lower():
                row["score"] = 1.0
        scored.sort(key=lambda item: float(item.get("score") or 0), reverse=True)
        return scored[:top_k]

    @staticmethod
    async def _rows_once_a_turn(table: str, org_id: str, client: Any, asked: Any) -> list[dict[str, Any]]:
        """The same rows whatever the question is, and a turn asks twice before it answers."""
        async def read() -> list[dict[str, Any]]:
            return (await run_io(asked.execute)).data or []

        return await memo_read_async((f"{table}:hybrid_memory", org_id), client, read)

    async def _query_entity_relationships(
        self,
        org_id: str,
        query: str,
        client: Any,
    ) -> list[dict[str, Any]]:
        asked = (
            client.table("org_entity_relationships")
            .select("source_entity_type, source_entity_id, target_entity_type, target_entity_id, relationship_type, confidence")
            .eq("org_id", org_id)
            .limit(50)
        )
        rows = await self._rows_once_a_turn("org_entity_relationships", org_id, client, asked)
        needle = normalize_query(query).lower()
        matches = [
            row
            for row in rows
            if needle
            and needle in " ".join(
                str(row.get(key) or "")
                for key in (
                    "source_entity_type",
                    "target_entity_type",
                    "relationship_type",
                )
            ).lower()
        ]
        return matches[:10]

    async def _query_glossary_terms(
        self,
        org_id: str,
        query: str,
        client: Any,
    ) -> list[dict[str, Any]]:
        asked = (
            client.table("org_glossary_terms")
            .select("term, term_type, associated_department, status")
            .eq("org_id", org_id)
            .neq("status", "rejected")
            .limit(100)
        )
        rows = await self._rows_once_a_turn("org_glossary_terms", org_id, client, asked)
        needle = normalize_query(query).lower()
        return [row for row in rows if needle and needle in str(row.get("term") or "").lower()][:10]

    async def query_all_memory(
        self,
        org_id: str,
        agent_id: str | None,
        query: str,
        top_k: int = 5,
    ) -> dict[str, Any]:
        client = self._client()
        # The four reads are synchronous Supabase calls: each runs on the I/O
        # pool so they really overlap and none of them stalls the event loop.
        cluster_read = run_io(
            client.table("org_query_clusters")
            .select("cluster_label, representative_queries, member_query_count")
            .eq("org_id", org_id)
            .limit(top_k)
            .execute
        )
        *results, cluster_resp = await asyncio.gather(
            self._query_agent_memories(org_id, agent_id, query, top_k, client),
            self._query_entity_relationships(org_id, query, client),
            self._query_glossary_terms(org_id, query, client),
            cluster_read,
            return_exceptions=True,
        )
        if isinstance(cluster_resp, BaseException):
            raise cluster_resp
        cluster_rows = cluster_resp.data or []
        return {
            "episodic_memories": results[0] if not isinstance(results[0], Exception) else [],
            "graph_context": results[1] if not isinstance(results[1], Exception) else [],
            "vocabulary": results[2] if not isinstance(results[2], Exception) else [],
            "query_clusters": cluster_rows,
        }

    def flatten_to_ranked_candidates(self, bundle: dict[str, Any]) -> list[dict[str, Any]]:
        """Normalize hybrid memory buckets into rankable retrieval rows."""
        ranked: list[dict[str, Any]] = []
        for row in bundle.get("episodic_memories") or []:
            if not isinstance(row, dict):
                continue
            ranked.append(
                {
                    "id": f"memory:{row.get('id')}",
                    "kind": "memory",
                    "content": str(row.get("content") or "")[:500],
                    "score": float(row.get("score") or 0.2),
                    "source": "agent_memory",
                }
            )
        for index, row in enumerate(bundle.get("graph_context") or []):
            if not isinstance(row, dict):
                continue
            ranked.append(
                {
                    "id": f"graph:{index}:{row.get('relationship_type')}",
                    "kind": "graph",
                    "content": " ".join(
                        str(row.get(key) or "")
                        for key in (
                            "source_entity_type",
                            "target_entity_type",
                            "relationship_type",
                        )
                    )[:500],
                    "score": (
                        float(row["confidence"])
                        if row.get("confidence") is not None
                        else 0.35
                    ),
                    "source": "entity_graph",
                }
            )
        for row in bundle.get("vocabulary") or []:
            if not isinstance(row, dict):
                continue
            ranked.append(
                {
                    "id": f"glossary:{row.get('term')}",
                    "kind": "glossary",
                    "content": str(row.get("term") or ""),
                    "score": 0.45,
                    "source": "org_glossary",
                }
            )
        ranked.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
        return ranked

    def fuse_with_rag_sources(
        self,
        rag_sources: list[dict[str, Any]],
        hybrid_rows: list[dict[str, Any]],
        *,
        top_k: int = 12,
    ) -> list[dict[str, Any]]:
        from app.rag.hybrid_rerank import rrf_merge

        rag_ranked = [
            {
                "id": str(row.get("id") or row.get("document_id") or row.get("content", "")[:40]),
                **row,
            }
            for row in rag_sources
        ]
        hybrid_ranked = [
            {
                "id": str(row.get("id") or row.get("content", "")[:40]),
                **row,
            }
            for row in hybrid_rows
        ]
        if not hybrid_ranked:
            return rag_sources
        if not rag_ranked:
            return hybrid_rows[:top_k]
        merged = rrf_merge(rag_ranked, hybrid_ranked, top_k=top_k)
        return merged


_hybrid_memory_service: HybridMemoryService | None = None


def get_hybrid_memory_service(settings: Settings | None = None) -> HybridMemoryService:
    global _hybrid_memory_service
    if _hybrid_memory_service is None or settings is not None:
        _hybrid_memory_service = HybridMemoryService(settings)
    return _hybrid_memory_service
