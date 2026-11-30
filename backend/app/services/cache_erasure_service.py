"""Repeatable tenant/generation-scoped erasure of active Tier-0 cache payloads.

Obligations are durable tombstones, not completion receipts. Every API replica
replays the ledger, so a failed sweep, late write or restored snapshot is retried.
Legacy opaque keys cannot be targeted by this service; no global flush.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from app.services.cache_service import evict_retired_local, tier0_generation_prefix

PAGE_SIZE = 100


def sweep_cache_erasure_page(client: Any, settings: Any, after: int = 0) -> dict:
    """One bounded ledger page. Cursor advances only after successful local/shared sweep."""
    from time import perf_counter
    started = perf_counter()
    rows = client.rpc("list_memory_cache_erasure_obligations",
                      {"p_after": after, "p_limit": PAGE_SIZE}).execute().data
    if not isinstance(rows, list) or len(rows) > PAGE_SIZE:
        raise ValueError("Invalid erasure obligation page")
    prefixes = set()
    cursor = after
    for row in rows:
        row_id = row["id"]
        if type(row_id) is not int or row_id <= cursor:
            raise ValueError("Unordered erasure obligation page")
        cursor = row_id
        org = str(UUID(row["org_id"]))
        prefixes.add(tier0_generation_prefix(org, row["retired_generation"]))
    local = evict_retired_local(prefixes)
    removed = 0
    scanned = 0
    url = (getattr(settings, "redis_url", "") or "").strip()
    if prefixes and url:
        # Dedicated connection: retry even when the shared client cached an
        # initial connection failure. Never use the cache's silent local fallback.
        import redis
        with redis.Redis.from_url(url, decode_responses=True,
                                 socket_connect_timeout=1.0, socket_timeout=1.0) as shared:
            shared.ping()
            for key in shared.scan_iter(match="gie:tier0_answer:v2:*", count=100):
                scanned += 1
                if key.startswith(tuple(prefixes)):
                    removed += shared.delete(key)
    return {"next_cursor": cursor if len(rows) == PAGE_SIZE else 0,
            "obligations": len(rows), "local_removed": local, "redis_removed": removed,
            "shared_configured": bool(url), "scanned_keys": scanned,
            "duration_ms": (perf_counter() - started) * 1000,
            "certifies_physical_erasure": False}
