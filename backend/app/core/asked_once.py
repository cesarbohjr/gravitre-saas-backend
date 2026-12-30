"""Within one page read, the same question to the database is asked once.

A Goal page asked for its goal and plan four times and for its environment five times, one after another. Each repeat adds a
trip to the database, and in a busy moment every trip takes longer. Only for a read that says so, only in its own thread,
and only until it changes something. ``asked_again`` is for a check whose point is to notice what changed meanwhile.

Inside one, ``asked_together`` is true, also within ``asked_again``: related questions may then be put as one, so a page that
waits its turn for every answer waits fewer times. The rules applied to the answers are the same either way.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from supabase import Client

class _Answers(dict):
    closed = False


_ANSWERS: ContextVar[_Answers | None] = ContextVar("database_answers", default=None)
_PAGE: ContextVar[_Answers | None] = ContextVar("page_read", default=None)


@contextmanager
def asked_once() -> Iterator[None]:
    known = _Answers()
    mine, page = _ANSWERS.set(known), _PAGE.set(known)
    try:
        yield
    finally:
        known.closed = True  # Something started inside may outlive the read; it asks for itself from here.
        known.clear()
        _ANSWERS.reset(mine)
        _PAGE.reset(page)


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


def asked_together(client: Any) -> bool:
    """``client`` must be the REST database client: only its server joins one table's rows to another's."""
    page = _PAGE.get()
    return page is not None and not page.closed and isinstance(client, Client)
