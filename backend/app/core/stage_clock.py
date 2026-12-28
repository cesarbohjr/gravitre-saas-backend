"""How much of one request was spent waiting for something else, such as the database.

``request_tracing`` starts a clock for each request, and the shared database client adds to it. Calls that overlap are
counted once, so a stage can never add up to more than the request took. Work handed to a thread with the request's
context is counted; work that outlives the request, or runs without its context, isn't.
"""
from __future__ import annotations

import contextvars
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager


class StageClock:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: dict[str, tuple[int, float]] = {}
        self._spent: dict[str, float] = {}
        self._calls: dict[str, int] = {}

    def enter(self, name: str) -> None:
        with self._lock:
            under_way, since = self._open.get(name, (0, 0.0))
            self._open[name] = (under_way + 1, since if under_way else time.perf_counter())
            self._calls[name] = self._calls.get(name, 0) + 1

    def leave(self, name: str) -> None:
        with self._lock:
            under_way, since = self._open[name]
            self._open[name] = (under_way - 1, since)
            if under_way == 1:
                self._spent[name] = self._spent.get(name, 0.0) + time.perf_counter() - since

    def told(self) -> dict[str, float | int]:
        with self._lock:
            return {key: value for name in self._calls for key, value in (
                (f"{name}_ms", round(self._spent.get(name, 0.0) * 1000, 1)), (f"{name}_calls", self._calls[name]))}

    def __str__(self) -> str:
        return "".join(f" {name}={self._spent.get(name, 0.0) * 1000:.1f}ms/{calls}" for name, calls in sorted(self._calls.items()))


_clock: contextvars.ContextVar[StageClock | None] = contextvars.ContextVar("stage_clock", default=None)


def start_clock() -> StageClock:
    clock = StageClock()
    _clock.set(clock)
    return clock


@contextmanager
def stage(name: str) -> Iterator[None]:
    clock = _clock.get()
    if clock is None:
        yield
        return
    clock.enter(name)
    try:
        yield
    finally:
        clock.leave(name)
