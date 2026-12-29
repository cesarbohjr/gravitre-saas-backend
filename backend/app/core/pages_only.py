"""An API process that answers page reads and nothing else, beside the ordinary one. Off unless GRAVITRE_SERVES=pages.

It is the same app: the same routes, sign-in, access checks and database. It answers only the reads listed here and says 421
to everything else, runs no background job, and its database connection refuses to change anything, whatever a read tries.
Which requests are sent to it is decided in front of it. With the setting gone, there is one kind of process, as before.
"""
from __future__ import annotations

import os
import re
from contextvars import ContextVar
from functools import lru_cache
from typing import Any

from fastapi.responses import JSONResponse

from app.core.logging import get_logger

logger = get_logger(__name__)

# Each answers from saved records. Added one by one: some other GETs save something (opening billing, or the list of workspaces).
PAGES = re.compile(r"/api/(?:goals|runs|approvals|goals/objectives/[^/]+/progress|notifications(?:/unread-count|/stream)?)")
_refused: ContextVar[list[str] | None] = ContextVar("pages_only_refused", default=None)  # What the request being answered was refused.
ELSEWHERE = {"detail": "This server only answers page reads", "code": "ask_the_main_server"}


@lru_cache(maxsize=8)
def _means_pages(said: str) -> bool:
    if said in {"", "everything"}:
        return False
    if said == "pages":
        return True
    raise ValueError(f"GRAVITRE_SERVES must be everything or pages, not {said!r}")  # A misspelt "pages" would run every job twice.


def pages_only() -> bool:
    return _means_pages(os.environ.get("GRAVITRE_SERVES", "").strip().lower())


class ChangeRefused(RuntimeError):
    """A read tried to change something. The ordinary server can do that."""


def refuse_a_change(method: str, path: str) -> None:
    """Asked before anything is sent to the database, sign-in or file storage. A database function counts as a change."""
    if method not in ("GET", "HEAD") and pages_only():
        logger.warning("pages_only refused a change: %s %s", method, path.split("?")[0])
        if (refused := _refused.get()) is not None:
            refused.append(method)
        raise ChangeRefused("This process doesn't change anything")


async def change_refused_handler(_request: Any, _exc: ChangeRefused) -> JSONResponse:
    return JSONResponse(ELSEWHERE, status_code=421)


class PagesOnlyMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan" or not pages_only() or (
                scope["type"] == "http" and scope["method"] == "GET" and (scope["path"] == "/health" or PAGES.fullmatch(scope["path"]))):
            return await self.app(scope, receive, send if scope["type"] == "lifespan" or not pages_only() else self._whole(scope, receive, send))
        if scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 1008})
        await JSONResponse(ELSEWHERE, status_code=421)(scope, receive, send)

    @staticmethod
    def _whole(scope: Any, receive: Any, send: Any) -> Any:
        """A read may go on without what it was refused and answer with a part missing. That answer isn't sent."""
        refused: list[str] = []
        _refused.set(refused)
        instead = False

        async def checked(message: Any) -> None:
            nonlocal instead
            if message["type"] == "http.response.start" and refused:
                instead = True
                await JSONResponse(ELSEWHERE, status_code=421)(scope, receive, send)
            if not instead:
                await send(message)
        return checked
