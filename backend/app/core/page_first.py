"""While someone waits for a page, a typed chat turn holds the next thing it hands to a thread back for a moment.

One API process runs one thread's Python at a time. A chat turn asks the database 130 to 200 things, many side by side, and
between each of a page's own calls the page had to wait its turn behind them. A person notices that on a page; in an answer
that takes seconds, they don't.

It is held back *before* it gets a thread, so nothing that waits keeps a thread, a connection or a lock that a page may need.
What a chat gives up is bounded: ``MOST_S`` for one piece of work and ``TURN_S`` for a whole turn, so steady page traffic or
one slow page can't starve it. Voice doesn't take part; what a typed chat itself starts does, within the same turn's limit.
Nothing is skipped or answered from memory. Like the lock it works around, it covers one process.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from typing import Any

MOST_S, TURN_S = 0.05, 0.15


class ChatTurn:
    """How long this turn has given way. Pieces held back side by side cost the turn that time once."""

    def __init__(self) -> None:
        self.given_s, self.held, self.since = 0.0, 0, 0.0
        self.loop = asyncio.get_running_loop()

    def left(self, now: float) -> float:
        return TURN_S - self.given_s - (now - self.since if self.held else 0.0)


class _Pages:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.lock, self.open, self.held = threading.Lock(), 0, {}

    def opened(self) -> None:
        with self.lock:
            self.open += 1

    def answered(self) -> None:
        with self.lock:
            self.open -= 1
            ready = [] if self.open else list(self.held)
        self._let_go(ready)

    def hold(self, turn: ChatTurn, start: Callable[[], None]) -> tuple[object, float] | None:
        """The piece, and for how long at most. None: no page is open, or this turn has given enough."""
        with self.lock:
            now = time.monotonic()
            left = turn.left(now)
            if not self.open or left <= 0:
                return None
            if not turn.held:
                turn.since = now
            turn.held += 1
            piece = object()
            self.held[piece] = (turn, start)
            return piece, min(MOST_S, left)

    def let_go(self, piece: object) -> None:
        """Its time is up. What the same turn handed over before it goes first."""
        with self.lock:
            turn = self.held.get(piece, (None,))[0]
            ready = [p for p, (whose, _) in self.held.items() if whose is turn] if turn else []
        self._let_go(ready[:ready.index(piece) + 1] if piece in ready else [])

    def let_go_of_all(self, turn: ChatTurn) -> None:
        """The next piece won't be held back, so what the turn handed over before it goes first."""
        with self.lock:
            ready = [p for p, (whose, _) in self.held.items() if whose is turn] if turn.held else []
        self._let_go(ready)

    def _let_go(self, pieces: list[object]) -> None:
        for piece in pieces:
            with self.lock:
                turn, start = self.held.pop(piece, (None, None))
                if turn is None:  # Someone else let it go: each starts once.
                    continue
                turn.held -= 1
                if not turn.held:
                    turn.given_s += time.monotonic() - turn.since
            start()


_pages = _Pages()
_turn: ContextVar[ChatTurn | None] = ContextVar("chat_turn_that_gives_way", default=None)

if hasattr(os, "register_at_fork"):  # A forked process has none of its parent's requests, and may have copied a held lock.
    os.register_at_fork(after_in_child=_pages.reset)


def this_is_a_typed_chat() -> None:
    """From here on, for this request and whatever it starts."""
    _turn.set(ChatTurn())


def gave_way_ms() -> int | None:
    """For the turn's timing log. None where nothing gives way, such as Voice."""
    turn = _turn.get()
    return None if turn is None else round(turn.given_s * 1000)


class PagesFirstPool(ThreadPoolExecutor):
    """A thread pool where a typed chat's work, handed over from an event loop, gives way to open pages before it is queued."""

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future:
        turn = _turn.get() if _pages.open else None
        if turn is None:
            return super().submit(fn, *args, **kwargs)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not turn.loop:  # A second loop often has a thread, or the first loop itself, waiting for it. Never hold that up.
            return super().submit(fn, *args, **kwargs)
        promised: Future = Future()

        def run() -> None:
            if not promised.set_running_or_notify_cancel():
                return
            try:
                promised.set_result(fn(*args, **kwargs))
            except BaseException as exc:  # noqa: BLE001 - what a pool does: whoever waits for it gets it.
                promised.set_exception(exc)

        def start() -> None:
            try:
                super(PagesFirstPool, self).submit(run)
            except RuntimeError as closed:  # The pool shut down meanwhile.
                if promised.set_running_or_notify_cancel():
                    promised.set_exception(closed)

        held = _pages.hold(turn, start)
        if held is None:
            _pages.let_go_of_all(turn)
            return super().submit(fn, *args, **kwargs)
        piece, most = held
        loop.call_later(most, _pages.let_go, piece)  # If it has started by then, this does nothing.
        return promised


class PagesFirstMiddleware:
    """Counts a page read from its arrival until its answer begins; a stream is a page only until then."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["method"] != "GET" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        waiting = True
        _pages.opened()

        def done() -> None:
            nonlocal waiting
            if waiting:
                waiting = False
                _pages.answered()

        async def sent(message: Any) -> None:
            if message["type"] == "http.response.start":
                done()
            await send(message)

        try:
            await self.app(scope, receive, sent)
        finally:
            done()
