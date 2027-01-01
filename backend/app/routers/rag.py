"""BE-10: Read-only RAG — POST /api/rag/retrieve. Auth required; org from context."""
import time
import uuid
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.dependencies import get_current_user, get_environment_context, get_org_context
from app.connectors.constants import normalize_environment_name
from app.core.db import shared_service_client
from app.billing.service import (
    apply_usage_with_overage,
    build_ai_usage_metadata,
    get_current_period,
    get_default_usage_quantity,
    get_plan_for_org,
    record_usage,
)
from app.config import Settings, get_settings
from app.core.logging import get_logger, request_id_ctx
from app.rag.access import document_reader
from app.services.unified_retrieval_service import get_unified_retrieval_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/rag", tags=["rag"])

TOP_K_DEFAULT = 10
TOP_K_MAX = 50


class RetrieveRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int = Field(default=TOP_K_DEFAULT, ge=1, le=TOP_K_MAX)
    source_id: UUID | None = None
    document_id: UUID | None = None
    min_score: float | None = Field(default=None, ge=0, le=1)
    agent_id: UUID | None = Field(default=None, description="Scope retrieval to agent department")
    department_id: UUID | None = Field(default=None, description="Explicit department scope")


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int | None = Field(default=None, alias="topK")
    min_score: float | None = Field(default=None, alias="minScore", ge=0, le=1)


class ChunkOut(BaseModel):
    id: str
    text: str
    source_id: str
    source_title: str
    document_id: str
    document_title: str | None
    chunk_index: int
    score: float


class RetrieveResponse(BaseModel):
    query_id: str
    chunks: list[ChunkOut]
    total: int
    partial: bool = False  # Some documents this person may read were not searched by their words.


@router.post("/retrieve", response_model=RetrieveResponse)
async def retrieve(
    body: RetrieveRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> RetrieveResponse:
    """Vector search over org RAG chunks. Org from auth; no org_id in body."""
    if org_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization context required for retrieval",
        )

    query_id = str(uuid.uuid4())
    start = time.perf_counter()

    retrieval = get_unified_retrieval_service()
    try:
        rows, metrics = await retrieval.retrieve_knowledge_rows(
            org_id=org_id,
            query=body.query,
            top_k=body.top_k,
            environment_name=environment_name,
            agent_id=str(body.agent_id) if body.agent_id else None,
            department_id=str(body.department_id) if body.department_id else None,
            source_id=str(body.source_id) if body.source_id else None,
            document_id=str(body.document_id) if body.document_id else None,
            min_score=body.min_score,
            scope="agent" if body.agent_id else "organization",
            user_id=_user["user_id"],
        )
    except Exception as e:
        logger.warning("rag_search_failure request_id=%s", request_id_ctx.get(), exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Retrieval temporarily unavailable",
        ) from e

    try:
        from supabase import create_client

        client = shared_service_client(settings, create_client)
        plan = get_plan_for_org(client, org_id)
        period_start, period_end = get_current_period()
        ai_meta = build_ai_usage_metadata(
            input_texts=[body.query],
            output_texts=[],
            model_name=settings.embedding_model,
            source="rag.query",
            source_id=query_id,
        )
        apply_usage_with_overage(
            client=client,
            org_id=org_id,
            environment=environment_name,
            metric_type="ai_credits",
            quantity=int(ai_meta["credits"]),
            plan=plan,
            period_start=period_start,
            period_end=period_end,
            metadata=ai_meta,
        )
        record_usage(
            client=client,
            org_id=org_id,
            environment=environment_name,
            metric_type="rag_usage",
            quantity=get_default_usage_quantity("rag_usage"),
            period_start=period_start,
            period_end=period_end,
        )
    except Exception:
        pass

    chunks_out = [
        ChunkOut(
            id=str(row["chunk_id"]),
            text=row["content"],
            source_id=str(row["source_id"]),
            source_title=row["source_title"] or "",
            document_id=str(row["document_id"]),
            document_title=row.get("document_title"),
            chunk_index=row["chunk_index"],
            score=round(float(row["score"]), 6),
        )
        for row in rows
    ]

    latency_ms = int((time.perf_counter() - start) * 1000)
    logger.info(
        "rag_retrieve request_id=%s org_id=%s latency_ms=%s result_count=%s query_id=%s",
        request_id_ctx.get(),
        org_id,
        latency_ms,
        len(chunks_out),
        query_id,
        extra={
            "request_id": request_id_ctx.get(),
            "org_id": org_id,
            "latency_ms": latency_ms,
            "result_count": len(chunks_out),
            "query_id": query_id,
        },
    )

    # Optional: write to rag_retrieval_logs (no query text)
    try:
        from supabase import create_client
        client = create_client(
            settings.supabase_url,
            settings.supabase_service_role_key,
        )
        client.table("rag_retrieval_logs").insert({
            "org_id": org_id,
            "query_id": query_id,
            "result_count": len(chunks_out),
            "latency_ms": latency_ms,
            "environment": environment_name,
        }).execute()
    except Exception:
        pass  # non-fatal; do not fail response

    return RetrieveResponse(
        query_id=query_id,
        chunks=chunks_out,
        total=len(chunks_out),
        partial=bool(metrics.get("partial")),
    )


class PassageOut(BaseModel):
    text: str
    document_title: str | None
    source_title: str | None
    source_id: str
    position: int  # Which passage of the document this is, from 1.
    passages: int


@router.get("/passages/{passage_id}", response_model=PassageOut)
def passage(
    passage_id: UUID,
    user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PassageOut:
    """The passage an answer came from, for someone who may read its document now. An answer can outlive either."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required for retrieval")
    gone = HTTPException(status.HTTP_404_NOT_FOUND, "This passage has changed or been removed since, or you can't open its document.")
    try:
        from supabase import create_client

        client = shared_service_client(settings, create_client)
        reader = document_reader(client, org_id, user["user_id"])
        places = ["production", "default"] if normalize_environment_name(environment_name) in {"production", "default"} else [environment_name]
        found = (
            client.table("rag_chunks")
            .select("content, chunk_index, document_id, rag_documents!inner(title, is_active, environment), rag_sources!inner(id, title, access, deleted_at, environment)")
            .eq("org_id", org_id).eq("id", str(passage_id)).in_("environment", places).limit(1).execute().data or []
        )
        row = found[0] if found else {}
        document, source = row.get("rag_documents") or {}, row.get("rag_sources") or {}
        if not (document.get("is_active") is True and source and source.get("deleted_at") is None and reader.may_read(source)
                and document.get("environment") in places and source.get("environment") in places):
            raise gone
        counted = client.table("rag_chunks").select("id", count="exact").eq("org_id", org_id).eq("document_id", str(row["document_id"])).limit(1).execute()
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("rag_passage_failure request_id=%s error=%s", request_id_ctx.get(), type(exc).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The passage couldn't be opened. Try again.") from exc
    return PassageOut(text=row["content"], document_title=document.get("title"), source_title=source.get("title"), source_id=str(source["id"]),
                      position=int(row["chunk_index"]) + 1, passages=max(int(counted.count or 0), int(row["chunk_index"]) + 1))


@router.post("/query")
async def query_alias(
    body: QueryRequest,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Alias for /api/rag/retrieve with spec response shape."""
    req = RetrieveRequest(
        query=body.query,
        top_k=body.top_k or TOP_K_DEFAULT,
        min_score=body.min_score,
    )
    res = await retrieve(req, _user, org_id, environment_name, settings)
    return {
        "results": [
            {
                "score": chunk.score,
                "sourceId": chunk.source_id,
                "documentId": chunk.document_id,
                "chunkText": chunk.text,
                "chunkIndex": chunk.chunk_index,
                "metadata": {},
            }
            for chunk in res.chunks
        ]
    }
