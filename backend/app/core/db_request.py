"""One database call without httpx's work around it: the same request to the same connection, and the same answer.

httpx reads the address twice, copies the headers four times and wraps the answer in three streams for every call. That was
about 15% of the API's processor time while a hundred people used it, and everybody's Python shares one core. This does what
the database client (postgrest) needs of it. Anything else it is asked for still goes through httpx, and so does everything
while something listens to httpx's calls. Sentry listens too, but is told of these calls directly (``listened_by``).
"""
from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from functools import lru_cache
from typing import Any

import httpx

from app.core.asked_once import answers


class _Address:
    __slots__ = ("scheme", "host", "raw_host", "port", "raw_path")

    def __init__(self, whole: httpx.URL, query: str) -> None:
        self.scheme, self.host, self.raw_host, self.port = whole.scheme, whole.host, whole.raw_host, whole.port
        self.raw_path = whole.raw_path + b"?" + query.encode("ascii") if query else whole.raw_path


class _Ask:
    """What the connection, and then postgrest, read of an httpx.Request."""

    __slots__ = ("method", "url", "headers", "extensions", "_body")

    def __init__(self, method: str, url: _Address, headers: httpx.Headers, body: bytes, timeout: dict) -> None:
        self.method, self.url, self.headers, self._body, self.extensions = method, url, headers, body, {"timeout": timeout}

    def read(self) -> bytes:
        return self._body


@lru_cache(maxsize=1024)
def _address(url: str) -> tuple[httpx.URL, bytes] | None:
    """The parsed address and its Host header; None for one that httpx should make sense of."""
    whole = httpx.URL(url)
    plain = whole.scheme in ("http", "https") and whole.host and not whole.userinfo and "?" not in url and not whole.fragment
    return (whole, whole.netloc) if plain else None


def _all_headers(usual: httpx.Headers, given: httpx.Headers, host: bytes, body: bytes, method: str) -> httpx.Headers:
    mine = given.raw
    names = {name.lower() for name, _value in mine}
    out = [] if b"host" in names else [(b"Host", host)]
    out += [pair for pair in usual.raw if pair[0].lower() not in names]
    out += mine
    if b"content-length" not in names and b"transfer-encoding" not in names and (body or method in ("POST", "PUT", "PATCH")):
        out.append((b"Content-Length", b"%d" % len(body)))
    return httpx.Headers(out)


_listener: tuple[Any, Callable[[str, str], AbstractContextManager[Callable[[int], None]]]] | None = None


def listened_by(send: Any, record: Callable[[str, str], AbstractContextManager[Callable[[int], None]]]) -> None:
    """``send`` is httpx.Client.send as a monitoring tool has wrapped it. ``record`` tells that tool of a call that skips it.

    Entered with the method and path of each call, it gives a function to call with the answer's status.
    """
    global _listener
    _listener = (send, record)


LONGEST = 60_000  # httpx refuses an address or query over 65,536 characters before sending it. Near that, it decides.


class DatabaseHttp(httpx.Client):
    """Only for the shared database client: the short way knows no event hooks, mounts, cookies or client-level sign-in."""

    def request(self, method: str, url: Any, *, headers: Any = None, params: Any = None, **other: Any) -> httpx.Response:
        known = answers()
        if known is None:
            return self._request(method, url, headers=headers, params=params, **other)
        if method.upper() != "GET" or "/rpc/" in str(url) or type(headers) is not httpx.Headers or any(v is not None for v in other.values()):
            known.clear()  # It may change something: what was read before it no longer counts.
            return self._request(method, url, headers=headers, params=params, **other)
        question = (str(url), str(params or ""), tuple(headers.raw))
        answer = known.get(question)
        if answer is None:
            answer = self._request(method, url, headers=headers, params=params, **other)
            if answer.status_code == 200:
                known[question] = answer
        return answer

    def _request(self, method: str, url: Any, *, content: Any = None, params: Any = None, headers: Any = None, auth: Any = None, **other: Any) -> httpx.Response:
        def in_full() -> httpx.Request:
            return self.build_request(method, url, content=content, params=params, headers=headers)

        send, where, query, listener = httpx.Client.send, None, "", _listener
        known_listener = listener is not None and send is listener[0]
        if (not other and auth is None and self.auth is None and not self.is_closed and type(url) is str and type(headers) is httpx.Headers
                and (params is None or type(params) is httpx.QueryParams) and (content is None or type(content) is bytes)
                and not self.params and (known_listener or (send.__module__ == "httpx._client" and not hasattr(send, "__wrapped__")))):
            query = str(params) if params else ""
            where = _address(url) if len(url) + len(query) < LONGEST else None
        if where is None:
            return super().request(method, url, content=content, params=params, headers=headers, auth=auth, **other)
        method, body = method.upper(), content or b""
        ask = _Ask(method, _Address(where[0], query), _all_headers(self.headers, headers, where[1], body, method), body, self.timeout.as_dict())
        try:
            if known_listener:
                with listener[1](method, where[0].path) as answered:
                    answer = self._transport.handle_request(ask)
                    answered(answer.status_code)
            else:
                answer = self._transport.handle_request(ask)
        except httpx.RequestError as exc:
            exc.request = in_full()
            raise
        answer.request = ask  # postgrest reads its headers.
        if answer.status_code >= 300:  # Rare, and whoever handles it may ask what was requested.
            answer.request = in_full()
            if answer.has_redirect_location:
                return self.send(self._build_redirect_request(answer.request, answer), auth=None)
        if not answer.is_closed:
            if "content-encoding" in answer.headers:
                answer.read()
            else:
                answer._content = b"".join(answer.stream)
                answer.is_closed = answer.is_stream_consumed = True
        return answer
