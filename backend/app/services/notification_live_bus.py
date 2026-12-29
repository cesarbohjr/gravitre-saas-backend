"""Tells a person's open devices that their notifications changed, whichever server process saved the change.

What is said names the notification and what happened to it, and nothing of its content. Each device then reads the saved
record, where access is checked, so all of them show the same and nothing is lost by missing a message.
"""
from __future__ import annotations

import asyncio
import json
import logging
import signal
import threading
import weakref
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

logger = logging.getLogger(__name__)
STOPPING: dict[str, Any] = {}  # Put in a queue to end its connection.
LOOK_AGAIN: dict[str, Any] = {}  # Whether its person may still listen must be asked again.
_stopping = threading.Event()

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
    if _stopping.is_set():  # Let in just after the server was told to stop.
        queue.put_nowait(STOPPING)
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


def tell(org_id: str, user_id: str, notification_id: str | None, change: str, event_type: str | None = None) -> None:
    """``change`` is new, read, archived or deleted; no id means all of them. Call it after the change is saved. Never raises."""
    said = {"id": notification_id, "change": change, "type": event_type}
    try:
        publish(org_id, user_id, said)
        from app.auth.access_news import tell_other_processes

        message = json.dumps([str(org_id), str(user_id), said])
        here = _running_loop()
        if here is None:
            tell_other_processes("bell", message)
        else:  # Redis may be slow to answer, and other people's requests share this loop.
            here.run_in_executor(None, tell_other_processes, "bell", message)
    except Exception as exc:  # noqa: BLE001 - it is saved; devices also ask from time to time
        logger.warning("notification change not told: %s", type(exc).__name__)


def heard(message: str) -> None:
    """From another server process."""
    org_id, user_id, said = json.loads(message)
    publish(org_id, user_id, said)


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


def look_again(user_id: str | None = None, org_id: str | None = None) -> None:
    """Who may enter changed for this person, this workspace or, with neither, possibly anyone."""
    for (org, user), buckets in list(_subscribers.items()):
        if user_id in (None, user) and org_id in (None, org):
            for queue in list(buckets):
                home = _home.get(queue)
                if home is not None and not home.is_closed():
                    home.call_soon_threadsafe(_put, queue, LOOK_AGAIN, (org, user))


def let_go_of_everyone() -> None:
    """The server is stopping. An open connection would keep it waiting; devices connect again by themselves."""
    for buckets in list(_subscribers.values()):
        for queue in list(buckets):
            home = _home.get(queue)
            if home is not None and not home.is_closed():
                home.call_soon_threadsafe(_put, queue, STOPPING, ("", ""))


@contextmanager
def let_go_when_told_to_stop() -> Iterator[None]:
    """The web server waits for open connections before it runs any shutdown step, so this goes by its stop signal."""
    before = {}

    def stopping(number: int, frame: Any) -> None:
        _stopping.set()
        let_go_of_everyone()
        if callable(before[number]):
            before[number](number, frame)

    if threading.current_thread() is threading.main_thread():
        for number in (signal.SIGTERM, signal.SIGINT):
            if callable(signal.getsignal(number)):  # Without the web server's own handler the default is to end at once.
                before[number] = signal.signal(number, stopping)
    try:
        yield
    finally:
        _stopping.clear()
        for number, handler in before.items():
            if signal.getsignal(number) is stopping:
                signal.signal(number, handler)


def reset_subscribers_for_tests() -> None:
    _subscribers.clear()
