"""UnifiedRetrievalService — single internal+org retrieval path for intelligence runs."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.core.io_pool import run_io
from app.services.context_stage_metrics import measure as measure_context_stage
from app.core.logging import get_logger
from app.services.org_context_service import get_org_context_service
from app.services.agent_memory_service import build_task_retrieval_context, format_retrieval_prompt_section
from app.services.rag_service import RAGService, RAGResponse, get_rag_service

logger = get_logger(__name__)


class RetrievalScopes(BaseModel):
    """Which retrieval sources to include in a bundle."""

    knowledge: bool = True
    org_context: bool = True
    agent_memory: bool = True


class UnifiedRetrievalBundle(BaseModel):
    """Normalized retrieval output for AgentIntelligence / orchestrator."""

    rag_sources: list[dict[str, Any]] = Field(default_factory=list)
    rag_section: str = ""
    org_context: dict[str, Any] = Field(default_factory=dict)
    memory_context: dict[str, Any] = Field(default_factory=dict)
    memory_section: str = ""
    sources: list[dict[str, Any]] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    graph_context: dict[str, Any] = Field(default_factory=dict)
    retrieval_plan: dict[str, Any] = Field(default_factory=dict)
    retrieval_effectiveness: dict[str, Any] = Field(default_factory=dict)
    research_cascade: dict[str, Any] = Field(default_factory=dict)


class UnifiedRetrievalService:
    """Consolidates RAG chunks, org snapshot, and agent memory for agent tasks."""

    def __init__(self, settings: Settings | None = None, rag_service: RAGService | None = None) -> None:
        self.settings = settings or get_settings()
        self.rag_service = rag_service or get_rag_service()

    async def retrieve(
        self,
        *,
        org_id: str,
        query: str,
        client: Any,
        agent: dict[str, Any],
        parameters: dict[str, Any] | None = None,
        environment_name: str = "default",
        scopes: RetrievalScopes | None = None,
        user_id: str | None = None,
        message_id: str | None = None,
        reranking_enabled: bool | None = None,
        shared_documents_only: bool = False,
    ) -> UnifiedRetrievalBundle:
        """user_id is the person who will see the result; it decides which documents are searched (app.rag.access).

        shared_documents_only is for work whose result the whole workspace can open, whoever started it."""
        documents_for = None if shared_documents_only else user_id
        active_scopes = scopes or RetrievalScopes()
        params = parameters or {}
        agent = agent or {}
        agent_id = str(agent.get("id") or "")
        classification = params.get("classification") if isinstance(params.get("classification"), dict) else {}
        assignments = params.get("knowledge_assignments") or []
        strict_mode = bool(params.get("strict_assignment_mode"))

        from app.services.domain_retrieval_policy import build_retrieval_plan, should_fetch_graph
        from app.services.learning_strategy_keys import parse_segment_key
        from app.services.adaptive_learning_service import get_adaptive_learning_service

        retrieval_plan = build_retrieval_plan(
            classification,
            assignments,
            settings=self.settings,
            strict_assignment_mode=strict_mode,
        )
        if getattr(self.settings, "domain_adaptive_learning_enabled", False) or await get_adaptive_learning_service(
            self.settings
        ).is_enabled_for_org(org_id):
            segment_key = parse_segment_key(classification)
            retrieval_plan = await get_adaptive_learning_service(self.settings).apply_to_retrieval_plan(
                retrieval_plan,
                org_id,
                segment_key,
                assignments,
                client=client,
            )
            from app.services.meta_learning_service import get_meta_learning_service

            meta = get_meta_learning_service(self.settings)
            if await meta.is_enabled_for_org(org_id):
                retrieval_plan = await meta.apply_to_retrieval_plan(
                    retrieval_plan,
                    org_id,
                    segment_key,
                    default_retrieval_key=f"retrieval:{retrieval_plan.policy_version if retrieval_plan.active else 'legacy'}",
                )

        # These two are synchronous, blocking Supabase calls. `retrieve` is the
        # slowest member of the caller's asyncio.gather, so running them on the
        # event loop meant that gather never actually ran in parallel — and on a
        # voice server it stalled audio frames for every live session. It also
        # made concurrent context assembly impossible: overlapping it with the
        # unified-turn LIVE pass starved LIVE's stream until it hit its 20s
        # timeout and failed the turn.
        org_context: dict[str, Any] = {}
        if active_scopes.org_context:
            org_context = await measure_context_stage("org_context", run_io(
                get_org_context_service().get_snapshot,
                client,
                org_id,
                environment_name=environment_name,
                depth=str(params.get("org_context_depth") or "standard"),
                user_id=user_id,
            ))

        memory_context: dict[str, Any] = {}
        memory_section = ""
        if active_scopes.agent_memory:
            memory_context = await measure_context_stage("agent_memory", run_io(
                build_task_retrieval_context,
                self.settings,
                client,
                org_id=org_id,
                agent=agent,
                task=query,
                parameters=params,
                user_id=documents_for,
                environment_name=environment_name,
            ))
            memory_section = format_retrieval_prompt_section(memory_context)

        rag_sources: list[dict[str, Any]] = []
        rag_section = ""
        metrics: dict[str, Any] = {}
        if active_scopes.knowledge:
            try:
                from app.services.connected_vendor_knowledge_filter import (
                    bias_retrieval_query_for_connected_crm,
                    filter_competing_crm_knowledge_hits,
                )

                connected_for_crm = []
                if isinstance(org_context, dict):
                    connected_for_crm = list(org_context.get("connectedIntegrations") or [])
                if not connected_for_crm:
                    connected_for_crm = list(params.get("connected_integrations") or [])
                retrieval_query = bias_retrieval_query_for_connected_crm(
                    query, connected_for_crm
                )
                top_k = int(params.get("rag_top_k") or self.settings.rag_top_k or 8)
                filters: dict[str, Any] = {"environment": environment_name}
                if reranking_enabled is False:
                    filters["disable_rerank"] = True
                if params.get("changed_since"):
                    filters["changed_since"] = params["changed_since"]
                if params.get("asked"):
                    filters["asked"] = params["asked"]
                if params.get("search_page"):
                    filters["one_per_document"] = True
                rows, metrics = await measure_context_stage("rag_retrieval", self.rag_service.retrieve_hybrid_rows(
                    org_id,
                    retrieval_query,
                    scope="agent",
                    top_k=top_k,
                    agent_id=agent_id or None,
                    message_id=message_id,
                    filters=filters,
                    user_id=documents_for,
                ))
                rag_sources = [
                    {
                        "id": str(row.get("id") or row.get("chunk_id") or ""),
                        "document_id": row.get("document_id"),
                        # The search page looks for the phrase in the whole passage, links to the source, and leaves out what is far off.
                        **({"source_id": row.get("source_id"), "similarity": row.get("similarity")} if params.get("search_page") else {}),
                        "content": str(row.get("content") or "")[:20_000 if params.get("search_page") else 500],
                        "score": float(row.get("score") or 0.0),
                        "source": str(row.get("title") or row.get("source_title") or row.get("source") or ""),
                        "title": row.get("title") or row.get("source_title"),
                        "url": row.get("url") or row.get("web_link"),
                        "metadata": row.get("metadata") if isinstance(row.get("metadata"), dict) else {},
                    }
                    for row in rows
                ]
                assignments = params.get("knowledge_assignments") or []
                if assignments:
                    from app.services.agent_knowledge_assignment_service import (
                        get_agent_knowledge_assignment_service,
                    )

                    assignment_svc = get_agent_knowledge_assignment_service()
                    rag_sources, missing = assignment_svc.filter_rag_sources(
                        rag_sources,
                        assignments,
                        plan=retrieval_plan,
                    )
                    metrics = dict(metrics or {})
                    metrics["assignment_scoped"] = True
                    metrics["assignment_match_count"] = len(
                        [row for row in rag_sources if row.get("match_tier") != "unassigned"]
                    )
                    if missing:
                        metrics["missing_assignments"] = missing
                elif retrieval_plan.active:
                    from app.services.domain_retrieval_policy import apply_source_score
                    from app.services.retrieval_provenance import build_from_rag_row

                    boosted = []
                    for source in rag_sources:
                        updated = dict(source)
                        tier = "unassigned"
                        updated["match_tier"] = tier
                        updated["score"] = apply_source_score(
                            float(updated.get("score") or 0.0),
                            updated,
                            retrieval_plan,
                            match_tier=tier,
                        )
                        updated["provenance"] = build_from_rag_row(updated, plan=retrieval_plan, match_tier=tier)
                        boosted.append(updated)
                    rag_sources = sorted(boosted, key=lambda row: float(row.get("score") or 0.0), reverse=True)
                metrics = dict(metrics or {})
                metrics["retrieval_policy"] = retrieval_plan.policy_version if retrieval_plan.active else "legacy"
                before_crm = len(rag_sources)
                if not params.get("search_page"):  # For an answer one CRM is meant. A search shows what it found.
                    rag_sources = filter_competing_crm_knowledge_hits(
                        rag_sources,
                        connected_integrations=connected_for_crm,
                        query=query,
                    )
                if len(rag_sources) != before_crm:
                    metrics["competing_crm_hits_dropped"] = before_crm - len(rag_sources)
                if rag_sources:
                    from app.services.agent_security_gateway import fence_external_content

                    raw_kb = (
                        "<knowledge_base>\n"
                        + json.dumps(
                            [
                                {
                                    "source": source.get("source"),
                                    "content": source.get("content", "")[:1200],
                                    "score": source.get("score"),
                                }
                                for source in rag_sources
                            ],
                            default=str,
                        )[:12000]
                        + "\n</knowledge_base>\n"
                    )
                    rag_section = fence_external_content(
                        raw_kb, kind="knowledge", source_id="unified_retrieval"
                    ).fenced_block
            except (PermissionError, HTTPException):
                # Authorization denial is not an optional-source outage.
                raise
            except Exception as exc:  # noqa: BLE001
                # The kind of error only: a database error can quote what it was given.
                logger.warning("unified_retrieval_knowledge_skipped org_id=%s error=%s code=%s", org_id, type(exc).__name__, getattr(exc, "code", None))
                metrics = {"fallback": "knowledge_unavailable", "error": str(exc)}

        sources: list[dict[str, Any]] = []
        for item in rag_sources:
            sources.append({"kind": "knowledge", **item})
        for key in ("memories", "patterns", "facts"):
            for row in memory_context.get(key) or []:
                if isinstance(row, dict):
                    from app.services.retrieval_provenance import build_from_memory_row

                    enriched = dict(row)
                    enriched["provenance"] = build_from_memory_row(enriched, plan=retrieval_plan)
                    sources.append({"kind": "memory", "category": key, **enriched})

        from app.services.retrieval_provenance import summarize_retrieval_effectiveness
        from app.services.research_manager import (
            authority_rank_sources,
            build_cascade_plan,
            compress_evidence_section,
            is_confidence_sufficient,
            research_manager_metadata,
            should_fetch_graph_layer,
        )

        post_rag_effectiveness = summarize_retrieval_effectiveness(
            sources,
            plan=retrieval_plan,
            classification=classification,
        )
        confidence_sufficient = is_confidence_sufficient(
            retrieval_effectiveness=post_rag_effectiveness,
            rag_sources=rag_sources,
            memory_context=memory_context,
        )
        cascade_plan = build_cascade_plan(
            research_scope=str(params.get("research_scope") or "").strip() or None,
            settings=self.settings,
            knowledge_assignments=assignments if isinstance(assignments, list) else [],
            confidence_sufficient=confidence_sufficient,
            stopped_at="internal_rag" if confidence_sufficient else None,
            query=query,
        )

        graph_context: dict[str, Any] = {}
        graph_allowed = should_fetch_graph(classification, retrieval_plan)
        fetch_graph = should_fetch_graph_layer(
            classification=classification,
            plan_active=retrieval_plan.active,
            requires_graph=bool((classification or {}).get("requires_graph")),
            graph_weight=float(getattr(retrieval_plan, "graph_weight", 0) or 0),
            confidence_sufficient=confidence_sufficient or not graph_allowed,
        )
        if fetch_graph and graph_allowed:
            try:
                from app.services.knowledge_graph_service import get_knowledge_graph_service
                from app.services.retrieval_provenance import build_from_graph_context

                graph_context = await get_knowledge_graph_service().answer_business_question(org_id, query)
                if isinstance(graph_context, dict) and graph_context:
                    graph_context["provenance"] = build_from_graph_context(graph_context, plan=retrieval_plan)
                    sources.append({"kind": "graph", **graph_context})
                    post_rag_effectiveness = summarize_retrieval_effectiveness(
                        sources,
                        plan=retrieval_plan,
                        classification=classification,
                    )
                    confidence_sufficient = is_confidence_sufficient(
                        retrieval_effectiveness=post_rag_effectiveness,
                        rag_sources=rag_sources,
                        memory_context=memory_context,
                        graph_context=graph_context,
                    )
                    if confidence_sufficient:
                        cascade_plan = build_cascade_plan(
                            research_scope=str(params.get("research_scope") or "").strip() or None,
                            settings=self.settings,
                            knowledge_assignments=assignments if isinstance(assignments, list) else [],
                            confidence_sufficient=True,
                            stopped_at="knowledge_graph",
                            query=query,
                        )
            except (PermissionError, HTTPException):
                # Authorization denial is not an optional-source outage.
                raise
            except Exception as exc:  # noqa: BLE001
                logger.debug("unified_retrieval_graph_skipped org_id=%s error=%s", org_id, exc)

        hybrid_fused = False
        # Memories aren't searched by date, so a search with one leaves them out.
        if active_scopes.knowledge and not confidence_sufficient and not params.get("changed_since") and not params.get("asked"):
            try:
                from app.services.hybrid_memory_service import get_hybrid_memory_service

                hybrid_bundle = await get_hybrid_memory_service(self.settings).query_all_memory(
                    org_id,
                    agent_id or None,
                    query,
                    top_k=int(params.get("rag_top_k") or self.settings.rag_top_k or 8),
                )
                hybrid_rows = get_hybrid_memory_service(self.settings).flatten_to_ranked_candidates(hybrid_bundle)
                if hybrid_rows:
                    rag_sources = get_hybrid_memory_service(self.settings).fuse_with_rag_sources(
                        rag_sources,
                        hybrid_rows,
                        top_k=int(params.get("rag_top_k") or self.settings.rag_top_k or 8),
                    )
                    for row in hybrid_rows[:5]:
                        sources.append({"kind": row.get("kind") or "hybrid_memory", **row})
                    metrics = dict(metrics or {})
                    metrics["hybrid_memory_fusion"] = True
                    metrics["hybrid_memory_candidates"] = len(hybrid_rows)
                    hybrid_fused = True
            except (PermissionError, HTTPException):
                # Authorization denial is not an optional-source outage.
                raise
            except Exception as exc:  # noqa: BLE001
                logger.debug("unified_retrieval_hybrid_fusion_skipped org_id=%s error=%s", org_id, exc)

        if hybrid_fused and rag_sources:
            rag_section = (
                "<knowledge_base>\n"
                + json.dumps(
                    [
                        {
                            "source": source.get("source"),
                            "content": source.get("content", "")[:1200],
                            "score": source.get("score"),
                            "kind": source.get("kind"),
                        }
                        for source in rag_sources
                    ],
                    default=str,
                )[:12000]
                + "\n</knowledge_base>\n"
            )

        from app.services.adaptive_research_cascade import (
            assess_internal_retrieval_thinness,
            attach_internet_research_to_cascade,
            evaluate_research_cascade,
            format_internet_research_section,
            normalize_internet_results,
            should_run_internet_research,
            should_run_intelligence_packs_stage,
        )
        from app.services.pack_aware_source_selection import (
            attach_intelligence_packs_to_cascade,
            format_intelligence_pack_sources_section,
            retrieve_pack_sources,
        )

        internet_payload: dict[str, Any] | None = None
        pack_payload: dict[str, Any] | None = None
        research_scope = str(params.get("research_scope") or "").strip() or None

        if (
            not cascade_plan.skip_external
            and should_run_intelligence_packs_stage(
                research_scope,
                settings=self.settings,
                knowledge_assignments=assignments if isinstance(assignments, list) else [],
            )
        ):
            try:
                pack_payload = await retrieve_pack_sources(
                    client=client,
                    org_id=org_id,
                    query=query,
                    knowledge_assignments=assignments if isinstance(assignments, list) else [],
                )
                pack_rows = pack_payload.get("rows") or []
                if pack_rows:
                    rag_sources = [*rag_sources, *pack_rows]
                    for row in pack_rows:
                        sources.append({"kind": "intelligence_pack", **row})
                    pack_section = format_intelligence_pack_sources_section(pack_rows)
                    if pack_section:
                        rag_section = (
                            f"{rag_section}\n{pack_section}".strip()
                            if rag_section
                            else pack_section
                        )
                    metrics = dict(metrics or {})
                    metrics["intelligence_pack_sources"] = True
                    metrics["intelligence_pack_result_count"] = len(pack_rows)
            except (PermissionError, HTTPException):
                # Authorization denial is not an optional-source outage.
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("unified_retrieval_pack_sources_skipped org_id=%s error=%s", org_id, exc)
                pack_payload = {"rows": [], "pack_ids": [], "error": str(exc)}

        if not cascade_plan.skip_external:
            internal_thin = assess_internal_retrieval_thinness(
                retrieval_effectiveness=post_rag_effectiveness,
                rag_sources=rag_sources,
                memory_context=memory_context,
                graph_context=graph_context,
            )
            if should_run_internet_research(
                research_scope,
                settings=self.settings,
                internal_thin=internal_thin,
                query=query,
            ):
                try:
                    from app.services.internet_research_query import prepare_internet_research_query
                    from app.services.web_research import search_web

                    governed_query = prepare_internet_research_query(query).query
                    internet_payload = await search_web(
                        governed_query,
                        settings=self.settings,
                        max_results=int(params.get("internet_max_results") or 5),
                        org_id=org_id,
                        client=client,
                    )
                    internet_rows = normalize_internet_results(
                        internet_payload, query=governed_query
                    )
                    if internet_rows:
                        rag_sources = [*rag_sources, *internet_rows]
                        for row in internet_rows:
                            sources.append({"kind": "internet", **row})
                        internet_section = format_internet_research_section(
                            internet_payload, query=governed_query
                        )
                        if internet_section:
                            rag_section = (
                                f"{rag_section}\n{internet_section}".strip()
                                if rag_section
                                else internet_section
                            )
                        metrics = dict(metrics or {})
                        metrics["internet_research"] = True
                        metrics["internet_result_count"] = len(internet_rows)
                except (PermissionError, HTTPException):
                    # Authorization denial is not an optional-source outage.
                    raise
                except Exception as exc:  # noqa: BLE001
                    logger.warning("unified_retrieval_internet_skipped org_id=%s error=%s", org_id, exc)
                    internet_payload = {"results": [], "sources": [], "totalResults": 0, "error": str(exc)}

        sources = authority_rank_sources(sources)
        if not params.get("search_page"):  # Two documents that begin alike are still two documents to someone who searches.
            rag_sources = authority_rank_sources(rag_sources)
        retrieval_effectiveness = summarize_retrieval_effectiveness(
            sources,
            plan=retrieval_plan,
            classification=classification,
        )
        pack_internet_tail = ""
        for marker in ("<intelligence_pack_sources>", "<internet_research>"):
            if marker in rag_section:
                pack_internet_tail = rag_section[rag_section.index(marker) :]
                break
        knowledge_rows = [
            row
            for row in rag_sources
            if str(row.get("kind") or "knowledge") not in {"internet", "intelligence_pack"}
        ]
        if knowledge_rows:
            rag_section = compress_evidence_section(knowledge_rows) + pack_internet_tail

        research_cascade = evaluate_research_cascade(
            retrieval_effectiveness=retrieval_effectiveness,
            rag_sources=rag_sources,
            memory_context=memory_context,
            graph_context=graph_context,
            research_scope=research_scope,
            settings=self.settings,
            query=query,
        )
        if internet_payload is not None:
            research_cascade = attach_internet_research_to_cascade(
                research_cascade,
                payload=internet_payload,
                ran=True,
            )
        if pack_payload is not None:
            research_cascade = attach_intelligence_packs_to_cascade(
                research_cascade,
                payload=pack_payload,
                ran=True,
            )

        from app.services.adaptive_research_cascade import enrich_research_cascade

        research_cascade = enrich_research_cascade(
            research_cascade,
            retrieval_effectiveness=retrieval_effectiveness,
            sources=sources,
        )
        research_cascade.update(
            research_manager_metadata(
                plan=cascade_plan,
                research_scope=research_scope,
            )
        )

        return UnifiedRetrievalBundle(
            rag_sources=rag_sources,
            rag_section=rag_section,
            org_context=org_context,
            memory_context=memory_context,
            memory_section=memory_section,
            sources=sources,
            metrics=metrics,
            graph_context=graph_context,
            retrieval_plan=retrieval_plan.to_params(),
            retrieval_effectiveness=retrieval_effectiveness,
            research_cascade=research_cascade,
        )

    async def retrieve_knowledge_rows(
        self,
        *,
        org_id: str,
        query: str,
        top_k: int = 10,
        environment_name: str = "default",
        agent_id: str | None = None,
        department_id: str | None = None,
        source_id: str | None = None,
        document_id: str | None = None,
        min_score: float | None = None,
        scope: str = "organization",
        user_id: str | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Knowledge-only hybrid retrieval with BE-10 row shape for HTTP/workflow callers."""
        filters: dict[str, Any] = {"environment": environment_name}
        if source_id:
            filters["source_id"] = source_id
        if document_id:
            filters["document_id"] = document_id
        if department_id:
            filters["department_id"] = department_id
        active_scope = scope
        if agent_id and active_scope == "organization":
            active_scope = "agent"
        rows, metrics = await self.rag_service.retrieve_hybrid_rows(
            org_id,
            query,
            scope=active_scope,
            top_k=top_k,
            filters=filters,
            agent_id=agent_id,
            user_id=user_id,
        )
        mapped = [hybrid_row_to_be10_row(row) for row in rows]
        if min_score is not None:
            mapped = [row for row in mapped if float(row.get("score") or 0.0) >= min_score]
        return mapped, metrics

    async def query_knowledge(
        self,
        *,
        org_id: str,
        query: str,
        scope: str = "organization",
        top_k: int = 8,
        filters: dict[str, Any] | None = None,
        include_sources: bool = True,
        agent_id: str | None = None,
        user_id: str | None = None,
    ) -> RAGResponse:
        """RAG-enhanced query (retrieval + answer synthesis) via canonical service path."""
        return await self.rag_service.query(
            org_id=org_id,
            query=query,
            scope=scope,
            top_k=top_k,
            filters=filters,
            include_sources=include_sources,
            agent_id=agent_id,
            user_id=user_id,
        )


def hybrid_row_to_be10_row(row: dict[str, Any]) -> dict[str, Any]:
    """Map hybrid retrieval rows to BE-10 / workflow chunk dict shape."""
    chunk_id = str(row.get("chunk_id") or row.get("id") or "")
    source_title = str(row.get("source_title") or row.get("title") or "")
    return {
        "chunk_id": chunk_id,
        "content": str(row.get("content") or ""),
        "source_id": str(row.get("source_id") or ""),
        "source_title": source_title,
        "document_id": str(row.get("document_id") or ""),
        "document_title": row.get("document_title"),
        "chunk_index": int(row.get("chunk_index") or 0),
        "score": float(row.get("score") or 0.0),
    }


def be10_rows_to_workflow_chunks(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Map BE-10 rows to workflow rag_retrieve output chunk entries."""
    return [
        {
            "id": str(row["chunk_id"]),
            "text": row["content"],
            "source_id": str(row["source_id"]),
            "source_title": row.get("source_title") or "",
            "document_id": str(row["document_id"]),
            "document_title": row.get("document_title"),
            "chunk_index": row["chunk_index"],
            "score": round(float(row["score"]), 6),
        }
        for row in rows
    ]


_unified_retrieval_singleton: UnifiedRetrievalService | None = None


def get_unified_retrieval_service() -> UnifiedRetrievalService:
    global _unified_retrieval_singleton
    if _unified_retrieval_singleton is None:
        _unified_retrieval_singleton = UnifiedRetrievalService()
    return _unified_retrieval_singleton
