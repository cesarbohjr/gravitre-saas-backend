"""Short-TTL, singleflight cache for `get_org_context` resolution results.

Perf/regression fix (2026-09-07). Root cause, confirmed live: `get_org_context`
(backend/app/auth/dependencies.py) resolves on nearly every authenticated
request via two sequential, synchronous (blocking) Supabase network
round-trips (`is_platform_admin`, `list_member_org_ids`), run directly inside
an `async def` FastAPI dependency with no `await`/`asyncio.to_thread` —
meaning each call blocks the *entire* event loop for the full round-trip
duration.

Confirmed live (2026-09-07, `.tmp_probe_turn_taking_concurrent.py` against the
deployed backend): a burst of 15 concurrent calls to
`POST /api/voice/turn-taking/event` — the real shape of Deepgram's rapid
interim-transcript stream, which the frontend fires unawaited/unserialized
(see `apps/web/hooks/use-voice-duplex-session.ts`'s WS `onmessage` handler) —
took a uniform ~2,545-2,602ms *each* (p50 2,548ms, p95 2,602ms). This is the
classic event-loop-serialization signature: the whole burst's blocking I/O
gets processed one request at a time on the single blocked event loop,
exactly matching the live user-reported 1-6s `/turn-taking/event` symptom.
Fully sequential (non-concurrent) calls from one client, by contrast,
measured ~220-300ms each (`.tmp_probe_turn_taking_latency.py`) — confirming
the bottleneck is concurrency-driven event-loop blocking, not a uniformly
slow single call.

This module adds two, independent, additive mechanisms — neither changes the
underlying authorization semantics of `get_org_context`, only how often (and
how blockingly) the real check runs:

  1. A short-TTL (`_TTL_SECONDS`) result cache keyed by
     `(user_id, requested_org_id)`, so the overwhelming majority of
     same-user, same-session calls (e.g. every turn-taking event within one
     active voice utterance, which all carry the same `x-org-id` header)
     never touch Supabase at all.
  2. Singleflight de-duplication for concurrent cache-misses on the same
     key, so a burst of N concurrent first-calls (e.g. the very first
     turn-taking event of a session, hit by several near-simultaneous
     Deepgram interim events before the cache is warm) triggers exactly ONE
     live resolution, not N redundant ones.

TTL is deliberately short — 20s, not the 45-60s used for the connector-
snapshot / voice-status caches elsewhere in this codebase — because this
cache backs a security-relevant authorization decision (org membership).
It absorbs the real call pattern (many calls per second within one active
utterance, all sharing one cache key).

The TTL is not what ends a removed member's access: every membership change
calls `forget_user_org_context` (through `invalidate_org_and_users`), so the
next request in this process reads the membership again, and access_news.py
tells every other server process. The TTL only bounds a change made straight
in the database.
"""
from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")

_TTL_SECONDS = 20
# key -> (expires_at_epoch_seconds, resolved_org_id_or_none, forbidden)
_CACHE: dict[str, tuple[float, str | None, bool]] = {}
# key -> in-flight resolution task, for singleflight de-dup of concurrent misses
_INFLIGHT: dict[str, "asyncio.Task[str | None]"] = {}
# Moves on every forget: a lookup that began before a membership change must not be cached after it.
_EPOCH = 0
# Forgetting runs on worker threads: without this, a request could take the new epoch and join a lookup from before it.
_LOCK = threading.Lock()


def _cache_key(user_id: str, requested_org_id: str) -> str:
    return f"{user_id}:{requested_org_id or ''}"


def get_cached_org_context(user_id: str, requested_org_id: str) -> tuple[str | None, bool] | None:
    """Return `(org_id, forbidden)` for a fresh cache hit, else `None` (miss/expired)."""
    from app.auth.access_news import may_use_what_is_remembered

    key = _cache_key(user_id, requested_org_id)
    row = _CACHE.get(key) if may_use_what_is_remembered() else None
    if not row:
        return None
    expires_at, org_id, forbidden = row
    if time.time() > expires_at:
        _CACHE.pop(key, None)
        return None
    return org_id, forbidden


def set_cached_org_context(
    user_id: str,
    requested_org_id: str,
    *,
    org_id: str | None,
    forbidden: bool,
    ttl_seconds: int = _TTL_SECONDS,
    epoch: int | None = None,
) -> None:
    """Remember an answer. ``epoch`` is `org_context_epoch()` from before the lookup that produced it."""
    key = _cache_key(user_id, requested_org_id)
    with _LOCK:
        if epoch is not None and epoch != _EPOCH:
            return
        _CACHE[key] = (time.time() + max(1, ttl_seconds), org_id, forbidden)


def org_context_epoch() -> int:
    with _LOCK:
        return _EPOCH


def forget_user_org_context(user_id: str) -> None:
    """A membership of this user changed: drop every remembered or in-flight answer for them.

    Called from sync routes (worker threads), so it iterates over copies.
    """
    global _EPOCH
    prefix = f"{user_id}:"
    with _LOCK:
        _EPOCH += 1
        for store in (_CACHE, _INFLIGHT):
            for key in [k for k in list(store) if k.startswith(prefix)]:
                store.pop(key, None)
    _look_again(user_id=user_id)


def forget_org_context_of_org(org_id: str) -> None:
    """This workspace was deleted: drop every answer that is it or was asked about it, whoever's it is."""
    from app.auth.access_news import tell_other_processes

    forget_org_members_here(org_id)
    tell_other_processes("org-members", org_id)


def forget_org_members_here(org_id: str) -> None:
    global _EPOCH
    suffix = f":{org_id}"
    with _LOCK:
        _EPOCH += 1
        for key in [k for k, row in list(_CACHE.items()) if row[1] == org_id or k.endswith(suffix)]:
            _CACHE.pop(key, None)
        for key in [k for k in list(_INFLIGHT) if k.endswith(suffix)]:
            _INFLIGHT.pop(key, None)
    _look_again(org_id=org_id)


def forget_everybody_here() -> None:
    global _EPOCH
    with _LOCK:
        _EPOCH += 1
        _CACHE.clear()
        _INFLIGHT.clear()
    _look_again()


def _look_again(**whose: str) -> None:
    """Open connections were let in before this. After forgetting, so they can't be let in again by what was remembered."""
    from app.services.notification_live_bus import look_again

    look_again(**whose)


def clear_org_context_cache() -> None:
    """Test-only / ops escape hatch — never called from request-serving code."""
    _CACHE.clear()
    _INFLIGHT.clear()


async def resolve_singleflight(key: str, factory: Callable[[], Awaitable[T]]) -> T:
    """Run `factory()` at most once per `key` for overlapping concurrent callers.

    Callers that arrive while a resolution for `key` is already in flight
    `await` the SAME task instead of issuing their own duplicate (blocking)
    Supabase calls. This is the fix for the thundering-herd shape of the live
    regression: N concurrent turn-taking calls sharing one fresh/expired
    cache key must resolve org membership exactly once, not N times.
    """
    existing = _INFLIGHT.get(key)
    if existing is not None and not existing.done():
        return await existing
    task: "asyncio.Task[T]" = asyncio.ensure_future(factory())
    _INFLIGHT[key] = task  # type: ignore[assignment]
    try:
        return await task
    finally:
        if _INFLIGHT.get(key) is task:  # type: ignore[comparison-overlap]
            del _INFLIGHT[key]
