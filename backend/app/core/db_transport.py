"""The connection every database, auth and storage call goes through: HTTP/1.1 with a small pool, and little else.

A chat makes 126 to 195 of these calls and all of the API's Python shares one processor core. With httpx's own transport
the calls took over half of the API's processor time in a burst, and each one gave up its turn to other threads several
times. This sends a request in one piece and lets httptools (C, the parser uvicorn uses) read the answer.

What it keeps from httpx's transport: the same errors, timeouts, limits and certificate checks, connecting again but never
sending a change twice, and noticing a connection the server closed while it was idle.
"""
from __future__ import annotations

import select
import socket
import ssl
import threading
import time

import httptools
import httpx


class _Answer:
    def __init__(self, head_only: bool) -> None:
        self.head_only, self.headers, self.body = head_only, [], []
        self.begun = self.head_done = self.complete = self.more = False
        self.parser = httptools.HttpResponseParser(self)

    def on_message_begin(self) -> None:
        self.begun, self.more = True, self.complete

    def on_header(self, name: bytes, value: bytes) -> None:
        if not self.head_done:  # Later ones are trailers, or a second answer's.
            self.headers.append((name, value))

    def on_headers_complete(self) -> None:
        if not self.complete and self.parser.get_status_code() >= 200:
            self.head_done, self.complete = True, self.head_only

    def on_body(self, part: bytes) -> None:
        if not self.complete:
            self.body.append(part)

    def on_message_complete(self) -> None:
        if self.parser.get_status_code() >= 200:
            self.complete = True
        else:  # "Continue" and the like come before the real answer.
            self.headers.clear()

    def can_go_on(self) -> bool:
        """The answer ended where it said it would, and the server means to keep the connection."""
        says = b",".join(value for name, value in self.headers if name.lower() == b"connection").lower()
        return self.complete and not self.more and self.parser.get_http_version() == "1.1" and b"close" not in says


class _Dropped(Exception):
    """The server closed a pooled connection before saying anything."""


class LeanTransport(httpx.BaseTransport):
    def __init__(self, *, max_connections: int = 100, max_idle: int = 100, keepalive_expiry: float = 30.0, retries: int = 2) -> None:
        self._idle: list[tuple[float, tuple, socket.socket]] = []
        self._lock, self._room = threading.Lock(), threading.BoundedSemaphore(max_connections)
        self._max_idle, self._expiry, self._retries = max_idle, keepalive_expiry, retries
        self._tls: ssl.SSLContext | None = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        limits = request.extensions.get("timeout") or {}
        body = request.read()
        if "transfer-encoding" in request.headers:  # A body of unknown length is known by now.
            del request.headers["transfer-encoding"]
            request.headers["content-length"] = str(len(body))
        head = b"".join([request.method.encode("ascii"), b" ", request.url.raw_path, b" HTTP/1.1\r\n",
                         *[b"%s: %s\r\n" % pair for pair in request.headers.raw], b"\r\n"])
        lines = len(request.headers.raw) + 2
        if head.count(b"\n") != lines or head.count(b"\r") != lines or b"\0" in head:
            raise httpx.LocalProtocolError("Illegal header value", request=request)
        if not self._room.acquire(timeout=limits.get("pool")):
            raise httpx.PoolTimeout("No free connection", request=request)
        try:
            only_reads = request.method in ("GET", "HEAD")
            where = (request.url.scheme, request.url.raw_host.decode("ascii"), request.url.port)
            line = self._pooled(where)
            if line is not None:
                try:
                    return self._ask(line, where, request, head, body, limits, pooled=True)
                except _Dropped as gone:
                    if not only_reads:  # It may have arrived; whoever asked decides, as before.
                        raise httpx.RemoteProtocolError("Server disconnected without sending a response.", request=request) from gone
            return self._ask(self._connect(where, request, limits), where, request, head, body, limits, pooled=False)
        finally:
            self._room.release()

    def _pooled(self, where: tuple) -> socket.socket | None:
        while True:
            with self._lock:
                spot = next((n for n in range(len(self._idle) - 1, -1, -1) if self._idle[n][1] == where), None)
                if spot is None:
                    return None
                since, _where, line = self._idle.pop(spot)
            # Asked every time: an answer nobody requested would otherwise be taken for the next caller's, and so on for each.
            if time.monotonic() - since < self._expiry and not _has_something(line):
                return line
            line.close()  # Too old, closed by the server, or out of step.

    def _connect(self, where: tuple, request: httpx.Request, limits: dict) -> socket.socket:
        scheme, host, port = where
        for attempt in range(self._retries + 1):
            line = None
            try:
                line = socket.create_connection((host.strip("[]"), port or (443 if scheme == "https" else 80)), timeout=limits.get("connect"))
                line.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                if scheme == "https":
                    if self._tls is None:
                        self._tls = httpx.create_ssl_context()
                    line = self._tls.wrap_socket(line, server_hostname=host)
                return line
            except OSError as exc:  # Also a refused certificate, a name that isn't known and a timeout.
                if line is not None:
                    line.close()
                if attempt == self._retries:
                    kind = httpx.ConnectTimeout if isinstance(exc, TimeoutError) else httpx.ConnectError
                    raise kind(str(exc), request=request) from exc
                time.sleep(0.5 * attempt)
        raise AssertionError("unreachable")

    def _ask(self, line: socket.socket, where: tuple, request: httpx.Request, head: bytes, body: bytes, limits: dict, *, pooled: bool) -> httpx.Response:
        keep, refused = False, None
        try:
            try:
                line.settimeout(limits.get("write"))
                if len(body) <= 65536:
                    line.sendall(head + body)
                else:
                    line.sendall(head)
                    line.sendall(body)
            except TimeoutError as exc:
                raise httpx.WriteTimeout(str(exc), request=request) from exc
            except OSError as exc:  # The server may have refused it halfway and said why.
                refused = _Dropped() if pooled else httpx.WriteError(str(exc), request=request)
            answer = _Answer(request.method == "HEAD")
            try:
                line.settimeout(limits.get("read"))
                while not answer.complete:
                    part = line.recv(65536)
                    if not part:
                        if not answer.begun:
                            if refused:
                                raise refused
                            if pooled:
                                raise _Dropped
                            raise httpx.RemoteProtocolError("Server disconnected without sending a response.", request=request)
                        if self._ends_when_closed(answer):
                            break
                        raise httpx.RemoteProtocolError("peer closed connection without sending complete message body", request=request)
                    answer.parser.feed_data(part)
                keep = refused is None and answer.can_go_on()
            except TimeoutError as exc:
                raise httpx.ReadTimeout(str(exc) or "The read operation timed out", request=request) from exc
            except OSError as exc:
                if refused and not answer.begun:
                    raise refused from exc
                if pooled and not answer.begun:
                    raise _Dropped from exc
                raise httpx.ReadError(str(exc), request=request) from exc
            except httptools.HttpParserError as exc:
                raise httpx.RemoteProtocolError(str(exc), request=request) from exc
            return httpx.Response(answer.parser.get_status_code(), headers=answer.headers, stream=httpx.ByteStream(b"".join(answer.body)),
                                  extensions={"http_version": b"HTTP/1.1"})
        finally:
            if keep:
                self._put_back(where, line)
            else:  # Also when the caller was interrupted: what is left on this connection belongs to nobody.
                line.close()

    @staticmethod
    def _ends_when_closed(answer: _Answer) -> bool:
        said = {name.lower() for name, _value in answer.headers}
        return answer.head_done and not said & {b"content-length", b"transfer-encoding"}

    def _put_back(self, where: tuple, line: socket.socket) -> None:
        with self._lock:
            if len(self._idle) < self._max_idle:
                self._idle.append((time.monotonic(), where, line))
                return
        line.close()

    def close(self) -> None:
        with self._lock:
            lines, self._idle = self._idle, []
        for _since, _where, line in lines:
            line.close()


def _has_something(line: socket.socket) -> bool:
    if isinstance(line, ssl.SSLSocket) and line.pending():
        return True
    if not hasattr(select, "poll"):  # Windows
        return bool(select.select([line], [], [], 0)[0])
    poll = select.poll()
    poll.register(line, select.POLLIN)
    return bool(poll.poll(0))
