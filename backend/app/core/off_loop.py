"""Blocking request work, off the API's one event loop but still in turn.

An ``async def`` handler that calls the database directly holds the loop until the reply comes, so every other
request in the process waits with it. Starting a run and deciding an approval did that, for 0.2 to 0.3 seconds each:
one busy workspace made everyone's page reads more than ten times slower while the process sat mostly idle.

Holding the loop also meant those handlers never overlapped and couldn't be stopped halfway, and some rely on it: a
rejection closes a run that an approval may just have started, the extra-cost check reads a total before it adds to
it, and a closed browser tab must not leave a run that was created but never linked to its Goal. ``turn`` keeps the
first, per key instead of for everyone, and ``to_the_end`` keeps the second. Like before, turns cover one API process.
"""
from __future__ import annotations

import asyncio
import contextvars
import functools
import os
import threading
import weakref
from collections.abc import Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any, TypeVar

from fastapi import HTTPException

from app.core.logging import get_logger

logger = get_logger(__name__)

T = TypeVar("T")

_pool: ThreadPoolExecutor | None = None
_pool_lock = threading.Lock()
_request_loop: contextvars.ContextVar[asyncio.AbstractEventLoop | None] = contextvars.ContextVar("request_loop", default=None)
# A lock lives only while someone holds or awaits it. asyncio locks belong to one loop, so the loop is part of the key.
_turns: weakref.WeakValueDictionary[tuple[int, str], asyncio.Lock] = weakref.WeakValueDictionary()
_per_key: weakref.WeakSet[PerKey] = weakref.WeakSet()
_kept: dict[asyncio.Task[Any], asyncio.AbstractEventLoop] = {}


def _start_afresh() -> None:
    """A forked process has none of its parent's threads, and may have copied a lock while one of them held it."""
    global _pool, _pool_lock
    _pool, _pool_lock = None, threading.Lock()
    _kept.clear()
    _turns.clear()
    for locks in list(_per_key):
        locks.reset()


if hasattr(os, "register_at_fork"):  # Windows has no fork.
    os.register_at_fork(after_in_child=_start_afresh)


def _workers() -> ThreadPoolExecutor:
    """Threads of its own, so a flood of these can't use up the ones that serve page reads."""
    global _pool
    with _pool_lock:
        if _pool is None:
            raw = (os.environ.get("RUN_REQUEST_THREADS") or "").strip()
            size = int(raw) if raw.isdigit() and int(raw) > 0 else 32
            _pool = ThreadPoolExecutor(size, thread_name_prefix="gravitre-run-request")
        return _pool


async def off_loop(work: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
    """Run short blocking ``work`` on a worker thread, in the caller's context.

    A thread can't be stopped halfway, so work that commits something belongs inside ``to_the_end``.
    """
    loop = asyncio.get_running_loop()
    context = contextvars.copy_context()
    context.run(_request_loop.set, loop)
    return await loop.run_in_executor(_workers(), partial(context.run, work, *args, **kwargs))


def turn(key: str) -> asyncio.Lock:
    """``async with turn(key)``: one at a time for the same key, first come first served."""
    slot = (id(asyncio.get_running_loop()), key)
    lock = _turns.get(slot)
    if lock is None:
        lock = _turns[slot] = asyncio.Lock()
    return lock


def _finished(task: asyncio.Task[Any]) -> None:
    _kept.pop(task, None)


def _nobody_left(task: asyncio.Task[Any], name: str) -> None:
    """Its caller has gone, so this is the only place an unexpected failure would be seen."""
    error = None if task.cancelled() else task.exception()
    if error is not None and not isinstance(error, HTTPException):
        logger.warning("kept_work_failed_after_caller_left handler=%s error=%s", name, type(error).__name__)


def to_the_end(handler: Callable[..., Coroutine[Any, Any, T]]) -> Callable[..., Coroutine[Any, Any, T]]:
    """Let ``handler`` finish even if whoever awaits it is cancelled, such as by a closed tab or a voice barge-in.

    The caller is let go at once; the work, and any ``turn`` it holds, goes on until it is done.
    """
    @functools.wraps(handler)
    async def kept(*args: Any, **kwargs: Any) -> T:
        task = asyncio.ensure_future(handler(*args, **kwargs))
        _kept[task] = asyncio.get_running_loop()
        task.add_done_callback(_finished)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            task.add_done_callback(partial(_nobody_left, name=handler.__name__))
            raise
    return kept


async def finish_kept_work(seconds: float = 10) -> None:
    """At shutdown: let work whose caller has gone finish, for a short while."""
    loop = asyncio.get_running_loop()
    left = [task for task, home in list(_kept.items()) if home is loop]
    if left:
        _, unfinished = await asyncio.wait(left, timeout=seconds)
        if unfinished:
            logger.warning("shutdown_left_work_unfinished count=%s", len(unfinished))


class PerKey:
    """Thread locks by key, for work that any loop or thread may do. Two keys may share one; never nest one set's."""

    def __init__(self) -> None:
        self.reset()
        _per_key.add(self)

    def reset(self) -> None:
        self._locks = [threading.Lock() for _ in range(64)]

    def __call__(self, key: str | None) -> threading.Lock:
        return self._locks[hash(key) % len(self._locks)]


def on_request_loop(coro: Coroutine[Any, Any, T]) -> T:
    """From inside ``off_loop`` work: await ``coro`` on the request's own loop, where its clients and queues live."""
    loop = _request_loop.get()
    if loop is None:
        coro.close()
        raise RuntimeError("on_request_loop is only for work started by off_loop")
    return asyncio.run_coroutine_threadsafe(coro, loop).result()
