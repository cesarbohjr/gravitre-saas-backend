"""Indexed cleanup of retired Tier-0 generations, with independent reconciliation."""
from __future__ import annotations

from time import perf_counter
from typing import Any
from uuid import UUID

from app.services.cache_service import evict_retired_local, tier0_generation_prefix, tier0_index_key

PAGE_SIZE = 100
INDEX_BATCH = 128
RECONCILE_SCAN_STEPS = 8

_PURGE_INDEX_BATCH = """
local members = redis.call('ZRANGE', KEYS[1], 0, tonumber(ARGV[2])-1)
local deleted = 0
local rejected = 0
for _, key in ipairs(members) do
    if string.sub(key, 1, string.len(ARGV[1])) == ARGV[1] then
        deleted = deleted + redis.call('DEL', key)
    else
        rejected = rejected + 1
    end
    redis.call('ZREM', KEYS[1], key)
end
return {#members, deleted, rejected, redis.call('ZCARD', KEYS[1])}
"""


def _redis(settings):
    import redis
    return redis.Redis.from_url(settings.redis_url, decode_responses=True,
                                socket_connect_timeout=1.0, socket_timeout=1.0)


def _obligations(client, after):
    rows = client.rpc("list_memory_cache_erasure_obligations",
                      {"p_after": after, "p_limit": PAGE_SIZE}).execute().data
    if not isinstance(rows, list) or len(rows) > PAGE_SIZE:
        raise ValueError("Invalid erasure obligation page")
    return rows


def _prefixes(rows, after):
    prefixes = set()
    cursor = after
    for row in rows:
        row_id = row["id"]
        if type(row_id) is not int or row_id <= cursor:
            raise ValueError("Unordered erasure obligation page")
        cursor = row_id
        prefixes.add(tier0_generation_prefix(str(UUID(row["org_id"])), row["retired_generation"]))
    return prefixes, cursor


def sweep_cache_erasure_page(client: Any, settings: Any, after: int = 0) -> dict:
    """Bounded indexed sweep. Durable ledger replay handles late writes."""
    started = perf_counter()
    rows = _obligations(client, after)
    prefixes, cursor = _prefixes(rows, after)
    local = evict_retired_local(prefixes)
    removed = scanned = rejected = remaining = 0
    url = (getattr(settings, "redis_url", "") or "").strip()
    if prefixes and url:
        with _redis(settings) as shared:
            shared.ping()
            with shared.pipeline(transaction=False) as pipe:
                for prefix in sorted(prefixes):
                    pipe.eval(_PURGE_INDEX_BATCH, 1, tier0_index_key(prefix), prefix, INDEX_BATCH)
                results = pipe.execute()
            for examined, deleted, invalid, outstanding in results:
                scanned += examined
                removed += deleted
                rejected += invalid
                remaining += outstanding
    return {"next_cursor": cursor if len(rows) == PAGE_SIZE else 0,
            "obligations": len(rows), "local_removed": local, "redis_removed": removed,
            "shared_configured": bool(url), "scanned_keys": scanned,
            "rejected_index_members": rejected, "remaining_index_members": remaining,
            "algorithm": "generation_index",
            "duration_ms": (perf_counter() - started) * 1000,
            "certifies_physical_erasure": False}


def reconcile_cache_erasure_page(client: Any, settings: Any, after: int = 0,
                                 scan_cursor: int = 0) -> dict:
    """Bounded scan calls, replaying the same ledger page until SCAN completes.

    SCAN COUNT is a hint, not a strict bound on returned keys. Reconciliation
    does not claim erasure of opaque legacy keys or persisted snapshots.
    """
    rows = _obligations(client, after)
    prefixes, cursor = _prefixes(rows, after)
    removed = scanned = 0
    if prefixes and (getattr(settings, "redis_url", "") or "").strip():
        # Push the filter into Redis for a single retired generation. Prefixes
        # are canonical UUID/hash strings without Redis glob metacharacters.
        # For multiple generations retain the existing one-pass scan; never
        # multiply full keyspace traversals by the number of obligations.
        pattern = next(iter(prefixes)) + "*" if len(prefixes) == 1 else "gie:tier0_answer:v2:*"
        with _redis(settings) as shared:
            for _ in range(RECONCILE_SCAN_STEPS):
                scan_cursor, keys = shared.scan(cursor=scan_cursor,
                    match=pattern, count=256)
                scanned += len(keys)
                matching = [key for key in keys if key.startswith(tuple(prefixes))]
                for offset in range(0, len(matching), INDEX_BATCH):
                    removed += shared.delete(*matching[offset:offset + INDEX_BATCH])
                if scan_cursor == 0:
                    break
    else:
        scan_cursor = 0
    return {"next_cursor": after if scan_cursor else (cursor if len(rows) == PAGE_SIZE else 0),
            "scan_cursor": scan_cursor, "redis_removed": removed, "scanned_keys": scanned}
