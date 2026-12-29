"""One-time OAuth state consumption (callback replay protection), across every API process."""
from __future__ import annotations

import threading
import time

from app.core.logging import get_logger

logger = get_logger(__name__)

_lock = threading.Lock()
_used_jtis: dict[str, float] = {}
_DEFAULT_TTL_SEC = 900


def _prune(now: float) -> None:
    expired = [jti for jti, exp in _used_jtis.items() if exp <= now]
    for jti in expired:
        _used_jtis.pop(jti, None)


def _used_elsewhere(jti: str, ttl_seconds: int) -> bool:
    """Take it in Redis, which every process shares. Without Redis only this process's own memory below knows."""
    from app.config import get_settings
    from app.core.redis_client import get_sync_redis

    try:
        shared = get_sync_redis(get_settings())
        return shared is not None and not shared.set(f"oauth:state-used:{jti}", "1", nx=True, ex=max(1, int(ttl_seconds)))
    except Exception as exc:  # noqa: BLE001 - as without Redis; the provider's own code is single use as well
        logger.warning("oauth_state_not_shared error=%s", type(exc).__name__)
        return False


def consume_oauth_state_jti(jti: str, *, ttl_seconds: int = _DEFAULT_TTL_SEC) -> None:
    """Mark a state jti as used; raises ValueError if replayed."""
    if not jti:
        raise ValueError("OAuth state missing jti")
    now = time.time()
    if _used_elsewhere(jti, ttl_seconds):
        raise ValueError("OAuth state already used")
    with _lock:
        _prune(now)
        if jti in _used_jtis:
            raise ValueError("OAuth state already used")
        _used_jtis[jti] = now + ttl_seconds


def reset_oauth_state_store_for_tests() -> None:
    with _lock:
        _used_jtis.clear()
