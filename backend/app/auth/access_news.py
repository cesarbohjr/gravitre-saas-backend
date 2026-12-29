"""Tells every other server process when somebody's access, a workspace or a person's notifications changed.

Each process remembers who may enter which workspace for some seconds (org_context_cache.py), and forgets it at once when
it makes the change itself. This carries the same news to the other processes through Redis. A process that
hasn't heard from Redis for ``SILENT_S`` stops using what it remembers and asks the database, until it is back in touch
and has forgotten everything. Without REDIS_URL there must be only one process, as before; nothing here runs then.
"""
from __future__ import annotations

import threading
import time
from uuid import uuid4

import redis

from app.core.logging import get_logger

logger = get_logger(__name__)

STREAM, KEEP = "gravitre:access-news", 10_000
BELLS = "gravitre:bell-news"  # Its own stream: there are many more of these, and they must not push an access change out.
SILENT_S = 2.0
_WAIT_MS = 500
_ME = uuid4().hex

_listener: "_Listener | None" = None


def _forget(what: str, one: str) -> None:
    from app.auth import org_context_cache
    from app.core import org_state_cache

    if what == "user":
        org_state_cache.forget_user_here(one)
    elif what == "org":
        org_state_cache.forget_org_here(one)
    elif what == "org-members":
        org_context_cache.forget_org_members_here(one)
    elif what == "bell":  # Nothing to forget: their open devices may be connected here.
        from app.services.notification_live_bus import heard

        try:
            heard(one)
        except Exception as exc:  # noqa: BLE001 - one bad message about a bell must not cost touch over access
            logger.warning("bell news not understood: %s", type(exc).__name__)


def _forget_everything() -> None:
    from app.auth import org_context_cache
    from app.core import org_state_cache

    org_context_cache.forget_everybody_here()
    org_state_cache.clear_org_state_caches()


class _Listener:
    def __init__(self, url: str) -> None:
        self.url, self.heard_at, self.stopped = url, float("-inf"), threading.Event()
        self.out = redis.from_url(url, decode_responses=True, socket_connect_timeout=0.5, socket_timeout=0.5)
        self.thread = threading.Thread(target=self._run, name="access-news", daemon=True)

    def _run(self) -> None:
        in_touch = True
        while not self.stopped.is_set():
            try:
                with redis.from_url(self.url, decode_responses=True, socket_connect_timeout=1, socket_timeout=_WAIT_MS / 1000 + 1) as line:
                    last = {}
                    for stream in (STREAM, BELLS):
                        latest = line.xrevrange(stream, count=1)
                        last[stream] = latest[0][0] if latest else "0-0"
                    _forget_everything()  # After noting the place, so nothing said from here on is missed.
                    if not in_touch:
                        logger.info("access_news back in touch")
                    in_touch, self.heard_at = True, time.monotonic()
                    while not self.stopped.is_set():
                        for stream, news in line.xread(last, count=500, block=_WAIT_MS) or []:
                            for last[stream], said in news:
                                if said.get("by") != _ME:
                                    _forget(str(said.get("what")), str(said.get("id")))
                        self.heard_at = time.monotonic()
            except Exception as exc:  # noqa: BLE001 - Redis is away or restarting; meanwhile nothing remembered is used
                if in_touch:
                    logger.warning("access_news lost touch, asking the database each time: %s", type(exc).__name__)
                in_touch = False
                self.stopped.wait(0.5)


def tell_other_processes(what: str, one: str) -> None:
    """Said after the change is saved and before its request is answered. Never raises."""
    if _listener is None:
        return
    try:
        _listener.out.xadd(BELLS if what == "bell" else STREAM, {"by": _ME, "what": what, "id": one}, maxlen=KEEP, approximate=True)
    except Exception as exc:  # noqa: BLE001 - the others lose touch too, or wait out their own few seconds
        logger.warning("access_news not sent what=%s id=%s error=%s", what, one, type(exc).__name__)


def may_use_what_is_remembered() -> bool:
    return _listener is None or time.monotonic() - _listener.heard_at < SILENT_S


def start_access_news(redis_url: str | None) -> None:
    global _listener
    url = (redis_url or "").strip()
    if url and _listener is None:
        _listener = _Listener(url)
        _listener.thread.start()


def stop_access_news() -> None:
    global _listener
    if _listener is not None:
        _listener.stopped.set()
        _listener = None
