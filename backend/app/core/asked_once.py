"""Within one page read, the same question to the database is asked once.

A Goal page asked for its goal and plan four times and for its environment five times, one after another. Each repeat adds a
trip to the database, and in a busy moment every trip takes longer. Only for a read that says so, only in its own thread,
and only until it changes something. ``asked_again`` is for a check whose point is to notice what changed meanwhile.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

class _Answers(dict):
    closed = False


_ANSWERS: ContextVar[_Answers | None] = ContextVar("database_answers", default=None)


@contextmanager
def asked_once() -> Iterator[None]:
    known = _Answers()
    mine = _ANSWERS.set(known)
    try:
        yield
    finally:
        known.closed = True  # Something started inside may outlive the read; it asks for itself from here.
        known.clear()
        _ANSWERS.reset(mine)


@contextmanager
def asked_again() -> Iterator[None]:
    mine = _ANSWERS.set(None)
    try:
        yield
    finally:
        _ANSWERS.reset(mine)


def answers() -> dict[tuple, Any] | None:
    known = _ANSWERS.get()
    return None if known is None or known.closed else known
