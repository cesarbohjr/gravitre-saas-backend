"""When a connector may send the same request again by itself.

A read can always be repeated. A change can be repeated only if the app can't have made it: it refused the request
(429), or the request never left. After a server error, a timeout or a dropped connection the change may already be
there, so the caller hears of it once and reconciles (tool_service.write_retry_is_safe is the same rule one level up).
"""
from __future__ import annotations

import random

import httpx

_READING_POSTS = ("/search", "/search/jql", "/batch/read", "/query")
_BUSY = frozenset({500, 502, 503})


def only_reads(method: str, path: str = "") -> bool:
    return method.upper() in ("GET", "HEAD") or (method.upper() == "POST" and path.split("?")[0].rstrip("/").endswith(_READING_POSTS))


def may_send_again(method: str, path: str = "", *, status: int | None = None, error: Exception | None = None) -> bool:
    if status is not None:
        return status == 429 or (status in _BUSY and only_reads(method, path))
    return isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)) or only_reads(method, path)


def spread(seconds: float) -> float:
    """Between three quarters of the wait and all of it, so requests that failed together don't return together."""
    return seconds * random.uniform(0.75, 1.0)
