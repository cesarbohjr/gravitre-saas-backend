"""Tier 0 instant-answer cache with source staleness invalidation."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.connectors.constants import normalize_environment_name
from app.core.logging import get_logger
from app.services.cache_service import get_cache_service
from app.services.query_normalization import normalize_query
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)

TIER0_TTL_SECONDS = 3600


async def capture_tier0_epoch(
    settings: Any, org_id: str, *, client: Any | None = None, user_id: str | None = None, access: str | None = None
) -> tuple[str, ...] | None:
    """Combine durable memory authority with existing source invalidation epochs.

    An instant answer is shared by the workspace. Somebody who may read a restricted document is neither given one nor
    leaves one: what they are told can come from that document. The key also changes with any source's access.

    access is that part of an epoch already captured for the same person in this turn, to look an answer up without asking
    again. Never pass it when keeping an answer: the person's access may have changed while the answer was written."""
    import asyncio
    from uuid import UUID
    from app.rag.access import document_reader
    from app.services.memory_source_liveness import epoch_parts

    def read():
        try:
            db = client if client is not None else get_supabase_client(settings)
            kept_access = access
            if kept_access is None:
                reader = document_reader(db, org_id, user_id)
                if reader.version is None or reader.readable:
                    return None
                kept_access = f"access:{reader.version}"
            token = db.rpc("read_memory_cache_generation", {"p_org_id": org_id}).execute().data
            if token != "initial-v1":
                if not isinstance(token, str):
                    return None
                token = str(UUID(token))
            if str(getattr(settings, "redis_url", "") or "").strip():
                # Preserve development's shared revocation authority. A local
                # fallback is not proof of the current shared source epoch.
                from app.services.memory_source_liveness import (
                    DOCUMENTS_EPOCH_NAMESPACE, EPOCH_NAMESPACE, RETRIEVAL_EPOCH_NAMESPACE, liveness_enabled,
                )

                cache = get_cache_service(settings)
                source = cache.get_revocation_epoch_sync(EPOCH_NAMESPACE, org_id) if liveness_enabled(settings) else ""
                retrieval = cache.get_revocation_epoch_sync(RETRIEVAL_EPOCH_NAMESPACE, org_id)
                documents = cache.get_revocation_epoch_sync(DOCUMENTS_EPOCH_NAMESPACE, org_id)
                parts = tuple(p for p in (
                    f"epoch:{source}" if source else "",
                    f"repoch:{retrieval}" if retrieval else "",
                    f"depoch:{documents}" if documents else "",
                ) if p)
            else:
                parts = epoch_parts(org_id, settings)
            return (*parts, kept_access, f"memory-db-v1:{token}")
        except Exception:
            logger.warning("tier0 durable memory authority unavailable org_id=%s", org_id)
            return None

    return await asyncio.to_thread(read)


# Confirm/decline utterances are conversation-state dependent. Caching them by
# normalized query alone poisons org-wide "yes"/"no" into unrelated threads
# (orchestration awaiting_plan_confirm never runs).
_CONFIRM_DECLINE_EXACT = frozenset(
    {
        "yes",
        "y",
        "yeah",
        "yep",
        "ok",
        "okay",
        "approve",
        "approved",
        "confirm",
        "confirmed",
        "sure",
        "no",
        "nope",
        "cancel",
        "stop",
        "run",
        "execute",
    }
)


def is_tier0_ineligible_query(query: str) -> bool:
    """True when the query must never be served/stored as a Tier-0 instant answer."""
    text = (query or "").strip()
    if not text:
        return True
    if text.lower() in _CONFIRM_DECLINE_EXACT:
        return True
    try:
        from app.services.conversational_execution_service import CONFIRM_PATTERN, DECLINE_PATTERN

        if CONFIRM_PATTERN.match(text) or DECLINE_PATTERN.match(text):
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


async def get_tier0_answer(
    settings: Any,
    *,
    org_id: str,
    environment_name: str,
    query: str,
    client: Any | None = None,
    user_id: str | None = None,
    source_epoch: tuple[str, ...] | None = None,
) -> dict[str, Any] | None:
    """source_epoch is the one this turn captured for the same person: its access is used, the rest is read again."""
    if is_tier0_ineligible_query(query):
        return None
    normalized = normalize_query(query)
    if not normalized:
        return None
    cache = get_cache_service(settings)
    access = next((p for p in source_epoch or () if p.startswith("access:")), None)
    read_epoch = await capture_tier0_epoch(settings, org_id, client=client, user_id=user_id, access=access)
    if read_epoch is None:
        return None
    cached = await cache.get("tier0_answer", org_id, normalize_environment_name(environment_name), normalized, *read_epoch)
    if not isinstance(cached, dict):
        return None
    if await is_cache_entry_stale(settings, cached, org_id, client=client):
        return None
    await cache.record_hit("tier0_answer")
    access = access or next((p for p in read_epoch if p.startswith("access:")), None)
    if read_epoch != await capture_tier0_epoch(settings, org_id, client=client, user_id=user_id, access=access):
        return None
    return cached


def may_be_said_again(tool_results: list[dict[str, Any]] | None) -> bool:
    """Not after a tool ran: "Posted" would be said again without posting, and a connection may be gone by then. A search of the
    workspace's documents is fine; a kept answer is checked against its documents."""
    return all(isinstance(r, dict) and r.get("name") == "knowledge_base" for r in tool_results or [])


async def set_tier0_answer(
    settings: Any,
    *,
    org_id: str,
    environment_name: str,
    query: str,
    answer: str,
    source_document_ids: list[str],
    confidence: dict[str, Any] | None = None,
    answer_explanation: str | None = None,
    ttl_seconds: int = TIER0_TTL_SECONDS,
    source_epoch: tuple[str, ...] | None = None,
    client: Any | None = None,
    user_id: str | None = None,
) -> None:
    if is_tier0_ineligible_query(query):
        return
    normalized = normalize_query(query)
    if not normalized or not (answer or "").strip():
        return
    write_epoch = source_epoch if source_epoch is not None else await capture_tier0_epoch(settings, org_id, client=client, user_id=user_id)
    if write_epoch is None:
        return
    cache = get_cache_service(settings)
    fingerprint = await _source_fingerprint(settings, org_id, source_document_ids)
    if source_document_ids and not fingerprint:
        return
    if write_epoch != await capture_tier0_epoch(settings, org_id, client=client, user_id=user_id):
        return
    payload = {
        "answer": answer.strip(),
        "cached_at": datetime.now(timezone.utc).isoformat(),
        "source_document_ids": source_document_ids,
        "source_fingerprint": fingerprint,
        "confidence": confidence or {},
        "answer_explanation": answer_explanation or "",
    }
    # A concurrent mutation during the write leaves this entry under the old
    # key; it must never be moved into a newer epoch after generating the answer.
    await cache.set("tier0_answer", payload, ttl_seconds, org_id, normalize_environment_name(environment_name), normalized, *write_epoch)


async def is_cache_entry_stale(
    settings: Any,
    cached_entry: dict[str, Any],
    org_id: str,
    *,
    client: Any | None = None,
) -> bool:
    doc_ids = [str(value) for value in (cached_entry.get("source_document_ids") or []) if value]
    if not doc_ids:
        return False
    db = client or get_supabase_client(settings)
    try:
        rows = (
            db.table("rag_documents")
            .select("id, updated_at")
            .eq("org_id", org_id)
            .in_("id", doc_ids)
            .execute()
            .data
            or []
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("tier0 staleness check unavailable org_id=%s error=%s", org_id, type(exc).__name__)
        return True
    if {str(row.get("id")) for row in rows} != set(doc_ids):
        return True
    current_fp = _fingerprint_from_rows(rows)
    cached_fp = str(cached_entry.get("source_fingerprint") or "")
    return not cached_fp or current_fp != cached_fp


async def _source_fingerprint(settings: Any, org_id: str, document_ids: list[str]) -> str:
    if not document_ids:
        return ""
    db = get_supabase_client(settings)
    try:
        rows = (
            db.table("rag_documents")
            .select("id, updated_at")
            .eq("org_id", org_id)
            .in_("id", document_ids)
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001
        return ""
    if {str(row.get("id")) for row in rows} != {str(value) for value in document_ids}:
        return ""
    return _fingerprint_from_rows(rows)


def _fingerprint_from_rows(rows: list[dict[str, Any]]) -> str:
    parts = [
        f"{row.get('id')}:{row.get('updated_at') or ''}"
        for row in sorted(rows, key=lambda item: str(item.get("id") or ""))
    ]
    return "|".join(parts)
