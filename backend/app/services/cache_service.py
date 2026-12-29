"""Single cache layer for the Gravitre Intelligence Engine (embeddings, retrieval, Tier 0).

Uses REDIS_URL when configured (same redis-py stack as queue/circuit breaker).
Falls back to in-process TTL memory when Redis is unavailable.
"""
from __future__ import annotations

import hashlib
import json
import time
from threading import RLock
from typing import Any

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.redis_client import get_redis_client

logger = get_logger(__name__)

_MEMORY: dict[str, tuple[float, str]] = {}
_MEMORY_LOCK = RLock()
_MEMORY_STATS: dict[str, dict[str, int]] = {}


def _digest(*parts: str) -> str:
    raw = ":".join(str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def tier0_generation_prefix(org_id: str, generation: str) -> str:
    """Tenant identity and durable generation, never raw user content."""
    from uuid import UUID
    if generation != 'initial-v1':
        generation = str(UUID(generation))
    tenant_id = str(org_id)
    try:
        tenant_id = str(UUID(tenant_id))
    except ValueError:
        pass  # synthetic/local-only identifiers; real RPC requires uuid
    tenant = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()
    return f'gie:tier0_answer:v2:{tenant}:{generation}:'


def tier0_index_key(prefix: str) -> str:
    return "gie:tier0_index:v1:" + prefix.removeprefix("gie:tier0_answer:v2:")


_REGISTER_TIER0 = """
local ttl = tonumber(ARGV[1])
local clock = redis.call('TIME')
local now = tonumber(clock[1]) + tonumber(clock[2]) / 1000000
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now)
redis.call('ZADD', KEYS[2], now + ttl, KEYS[1])
local current = redis.call('TTL', KEYS[2])
if current < ttl + 60 then redis.call('EXPIRE', KEYS[2], ttl + 60) end
redis.call('SETEX', KEYS[1], ttl, ARGV[2])
return 1
"""


def register_tier0_payload(redis_client: Any, key: str, payload: str, ttl: int) -> None:
    """Atomic standalone Redis registration; index errors never bypass registration."""
    prefix = key.rsplit(":", 1)[0] + ":"
    if not prefix.startswith("gie:tier0_answer:v2:"):
        raise ValueError("Invalid scoped Tier-0 key")
    redis_client.eval(_REGISTER_TIER0, 2, key, tier0_index_key(prefix), max(1, int(ttl)), payload)


def evict_retired_local(prefixes: set[str]) -> int:
    with _MEMORY_LOCK:
        keys = [key for key in _MEMORY if key.startswith(tuple(prefixes))] if prefixes else []
        for key in keys:
            _MEMORY.pop(key, None)
        return len(keys)


class CacheService:
    """Org-scoped cache with namespace isolation."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @property
    def _redis(self) -> Any | None:
        """Asked for each time: this object lives as long as the process, and Redis may come back."""
        return get_redis_client(self.settings)

    def _key(self, namespace: str, *parts: str) -> str:
        if namespace == "tier0_answer" and len(parts) >= 3 and parts[-1].startswith("memory-db-v1:"):
            generation = parts[-1].split(":", 1)[1]
            return tier0_generation_prefix(parts[0], generation) + _digest(*parts)
        return f"gie:{namespace}:{_digest(*parts)}"

    def _record(self, namespace: str, *, hit: bool) -> None:
        bucket = _MEMORY_STATS.setdefault(namespace, {"hit": 0, "miss": 0})
        bucket["hit" if hit else "miss"] += 1
        if self._redis:
            try:
                field = "hit" if hit else "miss"
                self._redis.hincrby(f"gie:stats:{namespace}", field, 1)
            except Exception:  # noqa: BLE001
                pass

    async def record_hit(self, namespace: str) -> None:
        self._record(namespace, hit=True)

    async def record_miss(self, namespace: str) -> None:
        self._record(namespace, hit=False)

    async def record_event(self, namespace: str, field: str = "count", amount: int = 1) -> None:
        bucket = _MEMORY_STATS.setdefault(namespace, {"hit": 0, "miss": 0})
        bucket[field] = int(bucket.get(field) or 0) + amount
        if self._redis:
            try:
                self._redis.hincrby(f"gie:stats:{namespace}", field, amount)
            except Exception:  # noqa: BLE001
                pass

    def get_sync(self, namespace: str, *parts: str) -> Any | None:
        key = self._key(namespace, *parts)
        if self._redis:
            try:
                raw = self._redis.get(key)
                if raw:
                    self._record(namespace, hit=True)
                    return json.loads(raw)
                self._record(namespace, hit=False)
            except Exception as exc:  # noqa: BLE001
                logger.debug("cache redis get failed namespace=%s error=%s", namespace, exc)
        now = time.time()
        with _MEMORY_LOCK:
            entry = _MEMORY.get(key)
            if entry and entry[0] <= now:
                _MEMORY.pop(key, None)
                entry = None
        if entry:
            self._record(namespace, hit=True)
            return json.loads(entry[1])
        self._record(namespace, hit=False)
        return None

    def get_revocation_epoch_sync(self, namespace: str, org_id: str) -> str:
        """Read the configured shared authority, never its local fallback."""
        if not str(getattr(self.settings, "redis_url", "") or "").strip():
            value = self.get_sync(namespace, org_id)
        else:
            if self._redis is None:
                raise ConnectionError("Shared revocation storage unavailable")
            raw = self._redis.get(self._key(namespace, org_id))
            value = json.loads(raw) if raw is not None else None
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError("Invalid revocation epoch")
        return value

    def set_sync(self, namespace: str, value: Any, ttl_seconds: int, *parts: str) -> None:
        key = self._key(namespace, *parts)
        payload = json.dumps(value, default=str)
        if self._redis:
            try:
                if key.startswith("gie:tier0_answer:v2:"):
                    register_tier0_payload(self._redis, key, payload, ttl_seconds)
                else:
                    self._redis.setex(key, max(1, int(ttl_seconds)), payload)
                return
            except Exception as exc:  # noqa: BLE001
                logger.debug("cache redis set failed namespace=%s error=%s", namespace, exc)
        with _MEMORY_LOCK:
            _MEMORY[key] = (time.time() + max(1, ttl_seconds), payload)

    async def get(self, namespace: str, *parts: str) -> Any | None:
        return self.get_sync(namespace, *parts)

    async def set(self, namespace: str, value: Any, ttl_seconds: int, *parts: str) -> None:
        self.set_sync(namespace, value, ttl_seconds, *parts)

    def stats(self, namespace: str) -> dict[str, int]:
        if self._redis:
            try:
                raw = self._redis.hgetall(f"gie:stats:{namespace}") or {}
                if raw:
                    return {str(key): int(value) for key, value in raw.items()}
            except Exception:  # noqa: BLE001
                pass
        return {str(k): int(v) for k, v in _MEMORY_STATS.get(namespace, {"hit": 0, "miss": 0}).items()}


_cache: CacheService | None = None


def get_cache_service(settings: Settings | None = None) -> CacheService:
    global _cache
    if settings is not None:
        return CacheService(settings)
    if _cache is None:
        _cache = CacheService()
    return _cache
