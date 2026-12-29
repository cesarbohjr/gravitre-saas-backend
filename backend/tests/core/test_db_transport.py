"""The database connection against a real socket server that misbehaves in the ways servers do."""
from __future__ import annotations

import socket
import ssl
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.core.db_transport import LeanTransport

OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
HANG_UP, SILENT = "hang up", "say nothing"


class Server:
    """Answers each connection's requests from ``script``: bytes to send, HANG_UP or SILENT; the last one repeats."""

    def __init__(self, *script, tls=None):
        self.script, self.asked, self.connections, self.tls = list(script), [], 0, tls
        self.open = socket.create_server(("127.0.0.1", 0))
        self.url = f"{'https' if tls else 'http'}://127.0.0.1:{self.open.getsockname()[1]}"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                line, _ = self.open.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._serve, args=(line,), daemon=True).start()

    def _serve(self, line):
        got = b""
        try:
            if self.tls:
                line = self.tls.wrap_socket(line, server_side=True)
            while True:
                while b"\r\n\r\n" not in got:
                    part = line.recv(65536)
                    if not part:
                        return
                    got += part
                head, _, got = got.partition(b"\r\n\r\n")
                size = next((int(l.split(b":")[1]) for l in head.split(b"\r\n") if l.lower().startswith(b"content-length:")), 0)
                while len(got) < size:
                    got += line.recv(65536)
                self.asked.append((head, got[:size]))
                got = got[size:]
                say = self.script.pop(0) if len(self.script) > 1 else self.script[0]
                if say == SILENT:
                    time.sleep(5)
                if isinstance(say, tuple):  # Send, then close.
                    line.sendall(say[0])
                if not isinstance(say, bytes):
                    return
                line.sendall(say)
        except OSError:
            pass
        finally:
            line.close()


@pytest.fixture
def world():
    opened = []

    def make(*script, tls=None, timeout=3.0, **pool):
        server, client = Server(*script, tls=tls), httpx.Client(transport=LeanTransport(**pool), timeout=timeout)
        opened.append((server, client))
        return server, client
    yield make
    for server, client in opened:
        client.close()
        server.open.close()


@pytest.mark.parametrize("method, answer, text", [
    ("GET", OK, "ok"), ("POST", OK, "ok"),
    ("GET", b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n", "abcde"),
    ("DELETE", b"HTTP/1.1 204 No Content\r\n\r\n", ""),
    ("HEAD", b"HTTP/1.1 206 Partial Content\r\nContent-Range: 0-0/7\r\n\r\n", ""),
    ("HEAD", b"HTTP/1.1 200 OK\r\nContent-Length: 700\r\n\r\n", ""),
    ("POST", b"HTTP/1.1 100 Continue\r\nX-Early: 1\r\n\r\n" + OK, "ok"),
])
def test_one_connection_serves_call_after_call(world, method, answer, text):
    server, client = world(answer)
    for _ in range(5):
        got = client.request(method, server.url + "/rest/v1/a?b=c", json={"n": 1} if method == "POST" else None)
        assert got.text == text and "x-early" not in got.headers
    assert (server.connections, len(server.asked)) == (1, 5)
    assert server.asked[0][0].startswith(f"{method} /rest/v1/a?b=c HTTP/1.1\r\n".encode())


@pytest.mark.parametrize("answer", [
    b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok",
    b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\nok",
    OK + b"HTTP/1.1 200 OK\r\nX-Someone-Else: 1\r\nContent-Length: 6\r\n\r\nsecret",
])
def test_a_connection_that_is_over_or_out_of_step_is_not_used_again(world, answer):
    server, client = world(answer)
    for _ in range(3):
        got = client.get(server.url)
        assert got.text == "ok" and "x-someone-else" not in got.headers
    assert server.connections == 3


def test_an_answer_that_ends_with_the_connection_is_whole(world):
    server, client = world((b"HTTP/1.1 200 OK\r\n\r\neverything",))
    assert client.get(server.url).text == "everything"


@pytest.mark.parametrize("first", [HANG_UP, SILENT, (b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nhalf",), b"nonsense\r\n\r\n"])
@pytest.mark.parametrize("used_before", [False, True])
def test_a_change_is_never_sent_twice(world, first, used_before):
    server, client = world(*([OK] if used_before else []), first, OK, timeout=0.5)
    if used_before:
        client.get(server.url)
    with pytest.raises(httpx.TransportError) as failed:
        client.post(server.url, json={"charge": 1})
    assert isinstance(failed.value, httpx.ReadTimeout) == (first == SILENT)
    assert sum(body != b"" for _head, body in server.asked) == 1
    assert client.get(server.url).text == "ok"  # And the next call is not hurt by it.


def test_a_read_is_asked_again_when_the_kept_connection_was_closed(world):
    server, client = world(OK, HANG_UP, OK)
    assert [client.get(server.url).text for _ in range(2)] == ["ok", "ok"]
    assert (server.connections, len(server.asked)) == (2, 3)


def test_a_change_notices_a_kept_connection_that_closed_while_idle(world):
    server, client = world((OK,), OK)
    client.get(server.url)
    time.sleep(0.1)
    assert client.post(server.url, json={}).text == "ok"
    assert (server.connections, len(server.asked)) == (2, 2)


def test_an_answer_nobody_asked_for_is_never_given_to_the_next_caller():
    class Stray(Server):
        def _serve(self, line):
            got, first = b"", True
            while part := line.recv(65536):
                got += part
                while b"\r\n\r\n" in got:
                    head, _, got = got.partition(b"\r\n\r\n")
                    said = head.split(b" ")[1]
                    answer = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(said), said)
                    line.sendall(answer)
                    if first and self.connections == 1:
                        time.sleep(0.02)
                        line.sendall(answer)
                    first = False
    server = Stray(OK)
    with httpx.Client(transport=LeanTransport(), timeout=5) as client:
        for n in range(20):
            assert client.get(f"{server.url}/ws{n}").text == f"/ws{n}"
            time.sleep(0.05)
    assert server.connections == 2
    server.open.close()


@pytest.mark.parametrize("used_before", [False, True])
def test_a_refusal_sent_before_the_whole_body_arrived_is_heard(used_before):
    class Strict(Server):
        def _serve(self, line):
            if used_before:
                line.recv(65536)
                line.sendall(OK)
            line.recv(65536)
            line.sendall(b"HTTP/1.1 413 Too Large\r\nContent-Length: 3\r\nConnection: close\r\n\r\nbig")
            line.shutdown(socket.SHUT_RD)
            line.shutdown(socket.SHUT_WR)
            time.sleep(1)
            line.close()
    server = Strict(OK)
    with httpx.Client(transport=LeanTransport(), timeout=5) as client:
        if used_before:
            client.get(server.url)
        got = client.post(server.url, content=b"x" * 20_000_000)
        assert (got.status_code, got.text) == (413, "big")
    assert server.connections == 1
    server.open.close()


def test_trailers_are_not_headers(world):
    server, client = world(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\nContent-Encoding: gzip\r\n\r\n")
    got = client.get(server.url)
    assert got.text == "ok" and "content-encoding" not in got.headers


def test_big_bodies_and_bodies_of_unknown_length_arrive_whole(world):
    server, client = world(OK)
    client.post(server.url, content=b"x" * 3_000_000)
    client.post(server.url, content=iter([b"in ", b"parts"]))
    assert [len(server.asked[0][1]), server.asked[1][1]] == [3_000_000, b"in parts"]
    assert b"transfer-encoding" not in server.asked[1][0].lower()


def test_many_threads_never_get_each_others_answers():
    class Echo(Server):
        def _serve(self, line):
            got = b""
            while part := line.recv(65536):
                got += part
                while b"\r\n\r\n" in got:
                    head, _, got = got.partition(b"\r\n\r\n")
                    said = head.split(b" ")[1]
                    line.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(said), said))
    server = Echo(OK)
    with httpx.Client(transport=LeanTransport(max_connections=8), timeout=5) as client, ThreadPoolExecutor(32) as pool:
        assert all(pool.map(lambda n: client.get(f"{server.url}/{n}").text == f"/{n}", range(3000)))
    assert server.connections <= 8
    server.open.close()


def test_errors_are_the_ones_callers_know(world):
    server, client = world(SILENT, max_connections=1, timeout=httpx.Timeout(1.0, pool=0.1))
    waiting = threading.Thread(target=lambda: pytest.raises(httpx.ReadTimeout, client.get, server.url))
    waiting.start()
    time.sleep(0.2)
    with pytest.raises(httpx.PoolTimeout):
        client.get(server.url)
    waiting.join()
    with socket.create_server(("127.0.0.1", 0)) as gone:
        port = gone.getsockname()[1]
    with httpx.Client(transport=LeanTransport(retries=0)) as other:
        with pytest.raises(httpx.ConnectError):
            other.get(f"http://127.0.0.1:{port}")
        for bad in (b"a\r\nX-Injected: 1", b"a\nb", b"a\0b"):
            with pytest.raises(httpx.LocalProtocolError):
                other.get(server.url, headers=[(b"apikey", bad)])


def test_a_certificate_nobody_vouches_for_is_refused_and_a_known_one_accepted(world, tmp_path):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=x", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", tmp_path / "k", "-out", tmp_path / "c"], check=True, capture_output=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(tmp_path / "c", tmp_path / "k")
    server, client = world(OK, tls=tls, retries=0)
    with pytest.raises(httpx.ConnectError):
        client.get(server.url)
    assert server.asked == []
    client._transport._tls = ssl.create_default_context(cafile=tmp_path / "c")
    before = server.connections
    assert [client.get(server.url).text for _ in range(3)] == ["ok"] * 3
    assert server.connections == before + 1
