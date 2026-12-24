from hashlib import sha256
from uuid import uuid4
import json
import httpx
import pytest

from review_sandbox import review
from witness_relay import relay_origin


def run_review(answers, *, corrupt=False):
    session = uuid4()
    origin = relay_origin(session, f"https://nexus-qa-{session.hex}-0123456789abcdef.up.railway.app")
    raw = b'{"synthetic": true}'
    calls = []
    def see(req):
        assert req.url.host == origin.removeprefix("https://")
        assert req.headers["Authorization"] == "Bearer dummy.qa.token"
        path = req.url.path.split(str(session))[-1]
        calls.append((path,req.content))
        if req.method == "GET":
            return httpx.Response(200, content=raw, headers={
                "x-rehearsal-original": ("a" if "/off/" in path else "b")*64,
                "x-rehearsal-bundle": "f"*64 if corrupt else sha256(raw).hexdigest(),
            })
        assert req.headers["Content-Type"] == "application/json"
        if path.endswith("/inspect"):
            assert json.loads(req.content) == sha256(raw).hexdigest()
        elif path.endswith("/acknowledge"):
            assert json.loads(req.content) == ["a"*64, "b"*64]
        return httpx.Response(204)
    with httpx.Client(transport=httpx.MockTransport(see), trust_env=False) as client:
        yes = review(client, session, origin, "dummy.qa.token",
                     confirm=lambda _: next(answers), show=lambda _: None)
    return yes, calls


def test_review_reads_app_then_sql_and_requires_explicit_phase_ack():
    yes, calls = run_review(iter(("INSPECTED","INSPECTED","ACK PRE","INSPECTED","INSPECTED","ACK POST")))
    assert yes
    assert [x[0] for x in calls] == [
        f"/{phase}/{path}" for phase in ("pre","post")
        for path in ("off/originals","off/inspect","on/originals","on/inspect","acknowledge")
    ]
    assert calls[4][1] == (f'["{"a"*64}","{"b"*64}"]').encode()


def test_nonconfirmation_refuses_without_reading_second_original():
    yes, calls = run_review(iter(("",)))
    assert not yes
    assert calls == [("/pre/off/originals", b""), ("/pre/refuse", b"null")]


def test_invalid_bundle_is_never_inspected():
    with pytest.raises(ValueError, match="digest"):
        run_review(iter(()), corrupt=True)
