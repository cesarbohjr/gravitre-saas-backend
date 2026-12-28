"""In-process pub/sub for live notification bell push (SSE subscribers per org/user)."""
from __future__ import annotations

import asyncio
import logging
import weakref
from collections import defaultdict
from typing import Any

logger = logging.getLogger(__name__)

# A queue must be filled on the loop that reads it, or its reader isn't woken.
_home: weakref.WeakKeyDictionary[asyncio.Queue[dict[str, Any]], asyncio.AbstractEventLoop] = weakref.WeakKeyDictionary()
_subscribers: dict[tuple[str, str], list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def subscribe(org_id: str, user_id: str, *, maxsize: int = 64) -> asyncio.Queue[dict[str, Any]]:
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=maxsize)
    key = (str(org_id), str(user_id))
    loop = _running_loop()
    if loop is not None:
        _home[queue] = loop
    _subscribers[key].append(queue)
    logger.debug("notification live bus subscribe org_id=%s user_id=%s", org_id, user_id)
    return queue


def unsubscribe(org_id: str, user_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
    key = (str(org_id), str(user_id))
    buckets = _subscribers.get(key)
    if not buckets:
        return
    try:
        buckets.remove(queue)
    except ValueError:
        return
    if not buckets:
        _subscribers.pop(key, None)
    logger.debug("notification live bus unsubscribe org_id=%s user_id=%s", org_id, user_id)


def publish(org_id: str, user_id: str, payload: dict[str, Any]) -> int:
    key = (str(org_id), str(user_id))
    delivered = 0
    here = _running_loop()
    for queue in list(_subscribers.get(key, [])):
        home = _home.get(queue)
        if home is not None and home is not here and not home.is_closed():
            home.call_soon_threadsafe(_put, queue, payload, key)
            delivered += 1
        else:
            delivered += _put(queue, payload, key)
    return delivered


def _put(queue: asyncio.Queue[dict[str, Any]], payload: dict[str, Any], key: tuple[str, str]) -> int:
    """Add to one subscriber's queue, dropping its oldest item if it is full. Returns how many were added."""
    try:
        queue.put_nowait(payload)
        return 1
    except asyncio.QueueFull:
        logger.debug("notification live bus queue full org_id=%s user_id=%s — dropping oldest", *key)
    try:
        queue.get_nowait()
        queue.put_nowait(payload)
        return 1
    except (asyncio.QueueEmpty, asyncio.QueueFull):
        return 0


def reset_subscribers_for_tests() -> None:
    _subscribers.clear()
