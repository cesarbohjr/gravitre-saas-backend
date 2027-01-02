"""DC-00: Admin-controlled ingestion. No crawling; no file bytes."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from supabase import Client

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.rag.contextual_enrichment import (
    build_chunk_context,
    enrichment_enabled,
    text_for_embedding,
)
from app.rag.embedding import _estimate_tokens, get_embedding, record_embedding_cost
from app.services.memory_source_liveness import documents_changed

logger = get_logger(__name__)

# Size limits
MAX_TEXT_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_CHUNKS = 500
MAX_CHUNK_BYTES = 16 * 1024  # 16 KiB

# Chunking defaults (approx tokens -> chars at 4 chars/token) — STA-171
CHUNK_MIN_CHARS = 1024   # ~256 tokens
CHUNK_MAX_CHARS = 2048   # ~512 tokens
CHUNK_OVERLAP_CHARS = 256  # ~64 tokens


@dataclass(frozen=True)
class RagChunkingParams:
    min_chars: int
    max_chars: int
    overlap_chars: int
    strategy: str


def resolve_rag_chunking_params(
    settings: Settings | None = None,
    chunking: dict[str, Any] | None = None,
) -> RagChunkingParams:
    """Resolve chunk sizing from request payload + settings (semantic default)."""
    settings = settings or get_settings()
    chunking = chunking or {}

    min_tokens = chunking.get("target_tokens_min")
    if min_tokens is None:
        min_tokens = getattr(settings, "rag_chunk_min_tokens", None) or (CHUNK_MIN_CHARS // 4)
    max_tokens = chunking.get("target_tokens_max")
    if max_tokens is None:
        max_tokens = getattr(settings, "rag_chunk_max_tokens", None) or (
            int(getattr(settings, "rag_chunk_size", CHUNK_MAX_CHARS) or CHUNK_MAX_CHARS) // 4
        )
    overlap_tokens = chunking.get("overlap_tokens")
    if overlap_tokens is None:
        overlap_tokens = getattr(settings, "rag_chunk_overlap_tokens", None) or (
            int(getattr(settings, "rag_chunk_overlap", CHUNK_OVERLAP_CHARS) or CHUNK_OVERLAP_CHARS) // 4
        )

    min_chars = max(256, min(int(min_tokens) * 4, 4096))
    max_chars = max(min_chars, min(int(max_tokens) * 4, 8192))
    overlap_chars = max(0, min(int(overlap_tokens) * 4, max_chars - 1))
    strategy = str(
        chunking.get("strategy") or getattr(settings, "rag_chunk_strategy", "semantic") or "semantic"
    ).strip().lower()
    if strategy not in {"semantic", "fixed"}:
        strategy = "semantic"
    return RagChunkingParams(
        min_chars=min_chars,
        max_chars=max_chars,
        overlap_chars=overlap_chars,
        strategy=strategy,
    )


def chunk_document_text(
    text: str,
    *,
    settings: Settings | None = None,
    chunking: dict[str, Any] | None = None,
) -> list[str]:
    """Chunk document text using org-wide semantic defaults (STA-171)."""
    params = resolve_rag_chunking_params(settings, chunking)
    return chunk_text(
        text,
        params.min_chars,
        params.max_chars,
        params.overlap_chars,
        strategy=params.strategy,
    )

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n+")


def _split_sentences(text: str) -> list[str]:
    parts = [part.strip() for part in _SENTENCE_SPLIT.split(text.strip()) if part.strip()]
    return parts or ([text.strip()] if text.strip() else [])


def _split_units(text: str, max_chars: int) -> list[str]:
    """Split text into paragraph/sentence units no larger than max_chars."""
    paragraphs = [part.strip() for part in _PARAGRAPH_SPLIT.split(text) if part.strip()]
    if not paragraphs:
        paragraphs = [text.strip()] if text.strip() else []

    units: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= max_chars:
            units.append(paragraph)
            continue
        for sentence in _split_sentences(paragraph):
            if len(sentence) <= max_chars:
                units.append(sentence)
            else:
                start = 0
                while start < len(sentence):
                    end = min(start + max_chars, len(sentence))
                    piece = sentence[start:end].strip()
                    if piece:
                        units.append(piece)
                    if end >= len(sentence):
                        break
                    start = max(start + 1, end)
    return units


def _merge_units(units: list[str], min_chars: int, max_chars: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for unit in units:
        if not current:
            current = unit
            continue
        joined = f"{current}\n\n{unit}"
        if len(joined) <= max_chars:
            current = joined
            continue
        if len(current) >= min_chars:
            chunks.append(current)
            current = unit
            continue
        spaced = f"{current} {unit}"
        if len(spaced) <= max_chars:
            current = spaced
        else:
            chunks.append(current)
            current = unit
    if current:
        chunks.append(current)
    return chunks


def _apply_overlap(chunks: list[str], overlap_chars: int, max_chars: int) -> list[str]:
    if overlap_chars <= 0 or len(chunks) < 2:
        return chunks
    overlapped = [chunks[0]]
    for chunk in chunks[1:]:
        prev = overlapped[-1]
        tail = prev[-overlap_chars:].lstrip()
        if not tail:
            overlapped.append(chunk)
            continue
        candidate = f"{tail} {chunk}".strip()
        if len(candidate) <= max_chars:
            overlapped.append(candidate)
        else:
            overlapped.append(chunk)
    return overlapped


def chunk_text_fixed(
    text: str,
    min_chars: int = CHUNK_MIN_CHARS,
    max_chars: int = CHUNK_MAX_CHARS,
    overlap_chars: int = CHUNK_OVERLAP_CHARS,
) -> list[str]:
    """Deterministic char-based chunking with overlap. No external deps."""
    text = (text or "").strip()
    if not text:
        return []
    max_chars = max(min_chars, min(max_chars, 8192))
    min_chars = max(128, min(min_chars, max_chars))
    overlap = max(0, min(overlap_chars, max_chars - 1))
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(0, end - overlap)
        if len(chunks) > MAX_CHUNKS:
            raise ValueError("Chunk count exceeds maximum")
    return chunks


def chunk_text_semantic(
    text: str,
    min_chars: int = CHUNK_MIN_CHARS,
    max_chars: int = CHUNK_MAX_CHARS,
    overlap_chars: int = CHUNK_OVERLAP_CHARS,
) -> list[str]:
    """Split on paragraph and sentence boundaries before applying size limits (STA-171)."""
    text = (text or "").strip()
    if not text:
        return []
    max_chars = max(min_chars, min(max_chars, 8192))
    min_chars = max(128, min(min_chars, max_chars))
    overlap = max(0, min(overlap_chars, max_chars - 1))

    units = _split_units(text, max_chars)
    if not units:
        return []
    if len(units) == 1 and len(units[0]) <= max_chars:
        return units

    chunks = _merge_units(units, min_chars, max_chars)
    chunks = _apply_overlap(chunks, overlap, max_chars)
    if len(chunks) > MAX_CHUNKS:
        raise ValueError("Chunk count exceeds maximum")
    return chunks


def chunk_text(
    text: str,
    min_chars: int = CHUNK_MIN_CHARS,
    max_chars: int = CHUNK_MAX_CHARS,
    overlap_chars: int = CHUNK_OVERLAP_CHARS,
    *,
    strategy: str = "semantic",
) -> list[str]:
    """Chunk text for RAG ingest. Default strategy respects paragraph/sentence boundaries."""
    normalized = (strategy or "semantic").strip().lower()
    if normalized == "fixed":
        return chunk_text_fixed(text, min_chars, max_chars, overlap_chars)
    return chunk_text_semantic(text, min_chars, max_chars, overlap_chars)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_payload_size(text: str) -> None:
    if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ValueError("Text payload exceeds maximum size")


def validate_chunks(chunks: list[str]) -> None:
    if not chunks:
        raise ValueError("Chunks array is empty")
    if len(chunks) > MAX_CHUNKS:
        raise ValueError("Chunk count exceeds maximum")
    for c in chunks:
        if not isinstance(c, str) or not c.strip():
            raise ValueError("All chunks must be non-empty strings")
        if len(c.encode("utf-8")) > MAX_CHUNK_BYTES:
            raise ValueError("Chunk exceeds maximum size")


def get_source(client: Client, org_id: str, source_id: str, environment_name: str = "default") -> dict | None:
    r = (
        client.table("rag_sources")
        .select("*")
        .eq("id", source_id)
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .limit(1)
        .execute()
    )
    if not r.data:
        return None
    return dict(r.data[0])


def list_sources(client: Client, org_id: str, environment_name: str = "default") -> list[dict]:
    r = (
        client.table("rag_sources")
        .select("id, title, type, metadata, department_id, agent_id, created_at, updated_at")
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .order("updated_at", desc=True)
        .execute()
    )
    return list(r.data or [])


def _person(created_by: str | None) -> str | None:
    """Only a person's id fits the column. What the scheduler starts has none: "system" made the database refuse the row."""
    try:
        return str(UUID(str(created_by)))
    except ValueError:
        return None


def create_source(
    client: Client,
    org_id: str,
    title: str,
    type_: str,
    metadata: dict | None,
    created_by: str,
    environment_name: str = "default",
    department_id: str | None = None,
    agent_id: str | None = None,
    access: str | None = None,
    readers: list[str] | None = None,
) -> dict:
    row = {
        **({"access": access} if access else {}),
        **({"readers": readers} if readers else {}),
        "org_id": org_id,
        "title": title,
        "type": type_,
        "metadata": metadata or {},
        "created_by": _person(created_by),
        "environment": environment_name,
    }
    if department_id:
        row["department_id"] = department_id
    if agent_id:
        row["agent_id"] = agent_id
    r = client.table("rag_sources").insert(row).execute()
    if not r.data:
        raise RuntimeError("rag_sources insert returned no row")
    return dict(r.data[0])


def update_source(
    client: Client,
    org_id: str,
    source_id: str,
    payload: dict[str, Any],
    environment_name: str = "default",
) -> dict | None:
    if not payload:
        return get_source(client, org_id, source_id, environment_name=environment_name)
    r = (
        client.table("rag_sources")
        .update(payload)
        .eq("id", source_id)
        .eq("org_id", org_id)
        .eq("environment", environment_name)
        .execute()
    )
    if not r.data:
        return None
    return dict(r.data[0])


def list_documents(
    client: Client,
    org_id: str,
    source_id: str,
    environment_name: str = "default",
) -> list[dict]:
    r = (
        client.table("rag_documents")
        .select("id, title, external_id, metadata, updated_at")
        .eq("org_id", org_id)
        .eq("source_id", source_id)
        .eq("is_active", True)
        .eq("environment", environment_name)
        .order("updated_at", desc=True)
        .execute()
    )
    return list(r.data or [])


def get_document(
    client: Client,
    org_id: str,
    doc_id: str,
    environment_name: str = "default",
) -> dict | None:
    r = (
        client.table("rag_documents")
        .select("id, title, external_id, metadata, updated_at, source_id")
        .eq("org_id", org_id)
        .eq("id", doc_id)
        .eq("environment", environment_name)
        .limit(1)
        .execute()
    )
    if not r.data:
        return None
    return dict(r.data[0])


def get_document_chunks(
    client: Client,
    org_id: str,
    doc_id: str,
    limit: int = 100,
    environment_name: str = "default",
) -> list[dict]:
    r = (
        client.table("rag_chunks")
        .select("id, chunk_index, content, created_at")
        .eq("org_id", org_id)
        .eq("document_id", doc_id)
        .eq("environment", environment_name)
        .order("chunk_index")
        .limit(limit)
        .execute()
    )
    return list(r.data or [])


def upsert_document(
    client: Client,
    org_id: str,
    source_id: str,
    external_id: str | None,
    title: str | None,
    metadata: dict | None,
    is_active: bool | None = None,
    environment_name: str = "default",
) -> dict:
    row = {
        "org_id": org_id,
        "source_id": source_id,
        "external_id": external_id,
        "title": title,
        "metadata": metadata or {},
        "environment": environment_name,
    }
    if is_active is not None:
        row["is_active"] = is_active
    elif external_id:
        # Create new inactive version; activate after full ingest
        row["is_active"] = False
    else:
        row["is_active"] = True
    r = client.table("rag_documents").insert(row).execute()
    if not r.data:
        raise RuntimeError("rag_documents insert returned no row")
    return dict(r.data[0])


def replace_chunks_and_embeddings(
    client: Client,
    settings: Settings,
    org_id: str,
    source_id: str,
    document_id: str,
    chunks: list[str],
    environment_name: str = "default",
    heartbeat_cb: Callable[[], None] | None = None,
    title: str = "",
    synopsis: str = "",
) -> int:
    """Replace chunks for a document and insert embeddings. Returns chunk_count.

    When contextual enrichment is on, each chunk is embedded together with a
    short generated context that situates it in its document, and that context is
    persisted alongside the chunk. `content` is never modified: it stays the only
    text ever displayed or cited, so a generated synopsis can never be shown to a
    user as something their document said.

    `synopsis` is produced by one async model call per document and passed in,
    because this function is synchronous and called from a synchronous worker.
    An empty synopsis is not a failure -- the deterministic part of the context
    (title, position, neighbouring passages) is the majority of the benefit and
    still applies.
    """
    if not settings.openai_api_key:
        raise ValueError("OPENAI_API_KEY required for embeddings")

    enrich = enrichment_enabled(settings)
    contexts: list[str] = []
    if enrich:
        contexts = [
            build_chunk_context(
                chunk_index=i, chunks=chunks, title=title, synopsis=synopsis
            )
            for i in range(len(chunks))
        ]

    from app.services.ingested_content_guard import scan_ingested_text

    rows = []
    for i, content in enumerate(chunks):
        row = {
            "org_id": org_id,
            "document_id": document_id,
            "source_id": source_id,
            "content": content,
            "chunk_index": i,
            "environment": environment_name,
        }
        if enrich:
            row["context_prefix"] = contexts[i]
        injection_flag = scan_ingested_text(content)
        # Kept (the document is the customer's), but marked so retrieval can exclude it.
        # Every row carries the key: a bulk insert needs the same keys in each object.
        row["metadata"] = {"injection_flag": injection_flag} if injection_flag else None
        rows.append(row)
    if not rows:
        return 0
    r = client.table("rag_chunks").insert(rows).execute()
    if not r.data:
        raise RuntimeError("rag_chunks insert returned no rows")
    chunk_ids = [c["id"] for c in r.data]
    if heartbeat_cb:
        heartbeat_cb()
    embedded_texts: list[str] = []
    for idx, (chunk_id, content) in enumerate(zip(chunk_ids, chunks)):
        embed_text = (
            text_for_embedding(content=content, context=contexts[idx])
            if enrich
            else content
        )
        embedded_texts.append(embed_text)
        # org_id intentionally not passed here: cost is recorded once per document
        # below (aggregate) to avoid one model_calls insert per chunk.
        embedding = get_embedding(embed_text, settings)
        client.table("rag_embeddings").insert({
            "chunk_id": chunk_id,
            "org_id": org_id,
            "embedding": embedding,
            "model_version": settings.embedding_model,
            "environment": environment_name,
        }).execute()
        if heartbeat_cb and idx > 0 and (idx % 10 == 0):
            heartbeat_cb()
    if enrich:
        logger.info(
            "rag_ingest_enriched document_id=%s chunks=%s synopsis=%s",
            document_id,
            len(chunks),
            "yes" if synopsis else "deterministic_only",
        )
    # Aggregate embedding cost for the whole document in a single ai-spend row.
    # Counted over what was actually SENT: enrichment adds tokens, and billing a
    # customer for the bare chunk while embedding the enriched one would
    # under-report real spend.
    total_tokens = sum(_estimate_tokens(c) for c in embedded_texts)
    record_embedding_cost(settings, org_id, "openai", settings.embedding_model, total_tokens)
    return len(chunks)


def activate_document_version(
    client: Client,
    org_id: str,
    source_id: str,
    external_id: str,
    new_doc_id: str,
) -> None:
    """Atomically activate new version and archive previous versions."""
    client.rpc(
        "activate_rag_document_version",
        {
            "p_org_id": org_id,
            "p_new_doc_id": new_doc_id,
            "p_source_id": source_id,
            "p_external_id": external_id,
        },
    ).execute()
    documents_changed(org_id)


def activate_document(client: Client, org_id: str, doc_id: str) -> None:
    """Activate a document that was ingested in the background."""
    client.table("rag_documents").update({
        "is_active": True,
        "archived_at": None,
    }).eq("id", doc_id).eq("org_id", org_id).execute()
    documents_changed(org_id)


def cleanup_document_version(client: Client, org_id: str, doc_id: str) -> None:
    """Remove a failed staged document and its chunks (CASCADE)."""
    client.table("rag_documents").delete().eq("id", doc_id).eq("org_id", org_id).execute()
    documents_changed(org_id)  # It may have been findable for a moment.


def create_ingest_job(
    client: Client,
    org_id: str,
    source_id: str,
    external_id: str | None,
    created_by: str,
    request_payload: dict | None = None,
    environment_name: str = "default",
) -> dict:
    row = {
        "org_id": org_id,
        "source_id": source_id,
        "external_id": external_id,
        "status": "queued",
        "created_by": _person(created_by),
        "request_payload": request_payload or {},
        "environment": environment_name,
    }
    r = client.table("rag_ingest_jobs").insert(row).execute()
    if not r.data:
        raise RuntimeError("rag_ingest_jobs insert returned no row")
    return dict(r.data[0])


def finalize_ingest_job(
    client: Client,
    job_id: str,
    status: str,
    document_id: str | None,
    chunk_count: int,
    model: str,
    dimension: int,
    error_code: str | None = None,
    clear_payload: bool = False,
) -> None:
    payload = {
        "status": status,
        "document_id": document_id,
        "chunk_count": chunk_count,
        "model": model,
        "dimension": dimension,
        "error_code": error_code,
        "completed_at": _now_iso(),
        "worker_id": None,
        "heartbeat_at": None,
    }
    if clear_payload:
        payload["request_payload"] = None
    payload["updated_at"] = _now_iso()
    client.table("rag_ingest_jobs").update(payload).eq("id", job_id).execute()


def get_ingest_job(
    client: Client,
    org_id: str,
    job_id: str,
    environment_name: str = "default",
) -> dict | None:
    r = (
        client.table("rag_ingest_jobs")
        .select("*")
        .eq("org_id", org_id)
        .eq("id", job_id)
        .eq("environment", environment_name)
        .limit(1)
        .execute()
    )
    if not r.data:
        return None
    return dict(r.data[0])
