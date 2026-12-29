"""The short database call asks the same thing, and answers the same, as the httpx call it replaces."""
from __future__ import annotations

import gzip

import httpx
import postgrest
import pytest
from supabase import create_client

from app.core import db_request
from app.core.db import shared_http_options
from tests.core.test_db_transport import OK, Server

KEY = "eyJhbGciOiJIUzI1NiJ9.e30.aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ROWS = b"HTTP/1.1 200 OK\r\nContent-Range: 0-1/42\r\nContent-Length: 10\r\n\r\n[{\"a\": 1}]"
ODD = "a b+c%2C&=?#/\\\"'*(),.:;<>[]{}|~`^é日\U0001f600\u2028\t"


@pytest.fixture
def world():
    opened = []

    def make(*script):
        server = Server(*script)
        client = create_client(server.url, KEY, options=shared_http_options())
        opened.append((server, client))
        return server, client
    yield make
    for server, client in opened:
        client.postgrest.session.close()
        server.open.close()


def through_httpx(monkeypatch):
    monkeypatch.setattr(db_request, "_address", lambda _url: None)


CALLS = {
    "read": lambda c: c.table("runs").select("id, org_id, steps(name)", count="exact").eq("org_id", "x").in_("status", ["a,b", "c"]).order("at", desc=True).limit(5).execute(),
    "read odd text": lambda c: c.table("runs").select("*").eq("name", ODD).ilike("title", f"%{ODD}%").or_("a.eq.1,b.is.null").execute(),
    "read everything": lambda c: c.table("runs").select("*").execute(),
    "count only": lambda c: c.table("runs").select("*", count="exact", head=True).execute(),
    "one row": lambda c: c.table("runs").select("*").eq("id", 1).maybe_single().execute(),
    "page": lambda c: c.table("runs").select("*").range(10, 19).execute(),
    "insert": lambda c: c.table("runs").insert([{"name": ODD}, {"name": None}]).execute(),
    "upsert": lambda c: c.table("runs").upsert({"id": 1}, on_conflict="id,org").execute(),
    "update": lambda c: c.table("runs").update({"name": ODD}).eq("id", ODD).execute(),
    "delete": lambda c: c.table("runs").delete().eq("id", 1).execute(),
    "function": lambda c: c.rpc("claim", {"who": ODD}).execute(),
    "function that reads": lambda c: c.rpc("claim", {"who": "a b"}, get=True).execute(),
    "other schema": lambda c: c.schema("audit").table("odd name").select("*").execute(),
}


@pytest.mark.parametrize("call", CALLS)
def test_the_same_bytes_are_sent_and_the_same_answer_comes_back(world, monkeypatch, call):
    answer = b"HTTP/1.1 200 OK\r\nContent-Range: */42\r\n\r\n" if call == "count only" else ROWS
    server, client = world(answer)
    short_calls = []
    ask = db_request._Ask
    monkeypatch.setattr(db_request, "_Ask", lambda *a: short_calls.append(a) or ask(*a))
    short = CALLS[call](client)
    assert len(short_calls) == 1, "went through httpx"
    through_httpx(monkeypatch)
    full = CALLS[call](client)
    assert len(short_calls) == 1
    (head, body), (full_head, full_body) = server.asked
    lines, full_lines = head.split(b"\r\n"), full_head.split(b"\r\n")
    assert lines[0] == full_lines[0]
    assert sorted((n.lower(), v) for n, v in (x.split(b": ", 1) for x in lines[1:])) == sorted((n.lower(), v) for n, v in (x.split(b": ", 1) for x in full_lines[1:]))
    assert (body, short.data, short.count) == (full_body, full.data, full.count)


def test_a_body_of_nothing_still_says_so():
    given = httpx.Headers({"a": "1"})
    for method in ("POST", "PUT", "PATCH", "DELETE", "GET"):
        for body in (b"", b"[]"):
            full = httpx.Client().build_request(method, "http://db.test:8000/x", content=body or None, headers=given)
            short = db_request._all_headers(httpx.Client().headers, given, b"db.test:8000", body, method)
            assert sorted(short.multi_items()) == sorted(full.headers.multi_items()), (method, body)


def test_a_header_of_the_call_replaces_the_usual_one():
    usual, given = httpx.Headers({"Accept": "*/*", "X-Usual": "1"}), httpx.Headers([("accept", "text/csv"), ("X-Two", "1"), ("X-Two", "2")])
    assert db_request._all_headers(usual, given, b"h", b"", "GET").multi_items() == [
        ("host", "h"), ("x-usual", "1"), ("accept", "text/csv"), ("x-two", "1"), ("x-two", "2")]


@pytest.mark.parametrize("url", ["http://a.test/x?already=1", "http://a.test/x?", "http://me:pw@a.test/x", "/x", "http://a.test/x#part", "ftp://a.test/x"])
def test_an_unusual_address_is_left_to_httpx(url):
    assert db_request._address(url) is None


def test_a_refused_call_is_the_same_error(world, monkeypatch):
    said = b'{"message":"no","code":"42501","hint":null,"details":null}'
    _server, client = world(b"HTTP/1.1 403 Forbidden\r\nContent-Length: %d\r\n\r\n%s" % (len(said), said))
    with pytest.raises(postgrest.APIError) as short:
        CALLS["insert"](client)
    through_httpx(monkeypatch)
    with pytest.raises(postgrest.APIError) as full:
        CALLS["insert"](client)
    assert short.value.json() == full.value.json() and short.value.code == "42501"


def test_an_address_too_long_for_httpx_is_still_refused_before_it_is_sent(world):
    server, client = world(ROWS)
    with pytest.raises(httpx.InvalidURL):
        client.table("runs").update({"a": 1}).in_("id", ["x" * 36] * 2000).execute()
    assert server.asked == []


def test_an_error_names_the_request_and_a_change_is_not_sent_again(world):
    server, client = world((b"",))
    with pytest.raises(httpx.RemoteProtocolError) as gone:
        CALLS["update"](client)
    assert isinstance(gone.value.request, httpx.Request) and gone.value.request.method == "PATCH" and len(server.asked) == 1


def test_a_read_is_tried_again_as_before(world):
    server, client = world((b"",), ROWS)
    assert CALLS["read everything"](client).data == [{"a": 1}] and len(server.asked) == 2


def test_a_compressed_answer_is_read(world):
    packed = gzip.compress(b'[{"a": 1}]')
    _server, client = world(b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: %d\r\n\r\n%s" % (len(packed), packed))
    assert CALLS["read everything"](client).data == [{"a": 1}]


def test_a_redirect_is_followed(world):
    _server, client = world(b"HTTP/1.1 307 Temporary Redirect\r\nLocation: /elsewhere\r\nContent-Length: 0\r\n\r\n", ROWS)
    assert CALLS["function"](client).data == [{"a": 1}]
    assert [head.split(b" ")[1] for head, _ in _server.asked] == [b"/rest/v1/rpc/claim", b"/elsewhere"]
    assert _server.asked[0][1] == _server.asked[1][1]


def test_what_listens_to_httpx_still_hears_every_call(world, monkeypatch):
    from sentry_sdk.integrations import httpx as sentry

    _server, client = world(ROWS)
    monkeypatch.setattr(httpx.Client, "send", httpx.Client.send)  # Put back afterwards.
    CALLS["read"](client)
    sentry._install_httpx_client()
    monkeypatch.setattr(db_request, "_Ask", None)  # The short way would fail now.
    assert CALLS["read"](client).data == [{"a": 1}]


def test_a_closed_client_says_so(world):
    _server, client = world(OK)
    client.postgrest.session.close()
    with pytest.raises(RuntimeError, match="closed"):
        CALLS["read"](client)


WITH_SENTRY = '''
import json, os, sys, time
sys.path.insert(0, os.getcwd())
import httpx, sentry_sdk
from sentry_sdk.transport import Transport
from supabase import create_client
from app.core import db_request
from app.core.db import shared_http_options
from app.observability import apm
from tests.core.test_db_request import CALLS, KEY, ROWS
from tests.core.test_db_transport import Server

sent = []
class Kept(Transport):
    def capture_envelope(self, envelope):
        sent.extend(i.payload.json for i in envelope.items if i.type in ("event", "transaction"))

real_init = sentry_sdk.init
sentry_sdk.init = lambda **given: real_init(transport=Kept, **given)
os.environ.update(SENTRY_DSN="http://public@127.0.0.1:9/1", SENTRY_TRACES_SAMPLE_RATE="1")
apm.init_sentry("test")
short = []
whole = db_request._Ask
db_request._Ask = lambda *a: short.append(a[0]) or whole(*a)
refused = b"HTTP/1.1 400 Bad Request\\r\\nContent-Length: 2\\r\\n\\r\\n{}"
client = create_client(Server(ROWS, ROWS, refused).url, KEY, options=shared_http_options())
with sentry_sdk.start_transaction(name="page"):
    CALLS["read odd text"](client)
    CALLS["insert"](client)
    try:
        CALLS["read"](client)
    except Exception:
        pass
sentry_sdk.capture_message("something went wrong")
gone = create_client("http://127.0.0.1:9", KEY, options=shared_http_options())
with sentry_sdk.start_transaction(name="page without a database"):
    try:
        CALLS["read"](gone)
        failed = None
    except httpx.ConnectError as exc:
        failed = exc.request.method
sentry_sdk.flush()
print(json.dumps({"short": short, "failed": failed, "sent": sent}))
'''


def test_sentry_hears_every_call_the_short_way_too():
    """In a process of its own: once Sentry has wrapped httpx, it stays wrapped."""
    import json
    import subprocess
    import sys

    done = subprocess.run([sys.executable, "-c", WITH_SENTRY], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    out = json.loads(done.stdout.splitlines()[-1])
    assert out["short"][:3] == ["GET", "POST", "GET"] and out["failed"] == "GET"
    tries = len(out["short"]) - 3  # The database client asks again by itself when it can't connect.
    pages = {x["transaction"]: [(s["op"], s["description"], s.get("status")) for s in x["spans"]] for x in out["sent"] if x.get("type") == "transaction"}
    assert pages["page"] == [("http.client", "GET /rest/v1/runs", "ok"), ("http.client", "POST /rest/v1/runs", "ok"),
                             ("http.client", "GET /rest/v1/runs", "invalid_argument")]
    assert pages["page without a database"] == [("http.client", "GET /rest/v1/runs", "internal_error")] * tries
    event = next(x for x in out["sent"] if x.get("message") == "something went wrong")
    crumbs = [(c["data"]["http.method"], c["data"]["http.response.status_code"], c["level"]) for c in event["breadcrumbs"]["values"] if c["category"] == "httplib"]
    assert crumbs == [("GET", 200, "info"), ("POST", 200, "info"), ("GET", 400, "warning")]
    assert "eq." not in json.dumps(out["sent"]), "a query's filters can hold a person's address"
