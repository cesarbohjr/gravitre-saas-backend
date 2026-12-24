"""Provider-free TCP checks: only the separate reviewer drives both phases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import socket
from uuid import uuid4

import httpx
import pytest

from acceptance_auth import AcceptanceIdentity, CurrentMembership
from manual_witness import serve_manual_witness
from review_exchange import ReviewExchange
from reviewer_access import ACCEPTANCE_ORIGIN, Binding, Denied


@contextmanager
def live():
    reviewer, operator, custodian, workspace, session = [uuid4() for _ in range(5)]
    exchange = ReviewExchange(session, reviewer, 10)
    state = {"active": True}

    def auth(req):
        ids = {"Bearer test.reviewer.token": reviewer, "Bearer test.operator.token": operator}
        return httpx.Response(200, json={"id": str(ids.get(req.headers["Authorization"])),
            "role": "authenticated", "aud": "authenticated", "is_anonymous": False})

    identity = AcceptanceIdentity(
        Binding("qa", ACCEPTANCE_ORIGIN, ACCEPTANCE_ORIGIN, True,
                reviewer, operator, custodian, workspace, session), "sb_publishable_fixture",
        lambda w, s: CurrentMembership(w, s, state["active"], "viewer", False),
        transport=httpx.MockTransport(auth),
    )
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            with serve_manual_witness(identity, exchange, sock):
                base = f"http://127.0.0.1:{sock.getsockname()[1]}/rehearsal/{session}"
                with httpx.Client(base_url=base, trust_env=False, timeout=2) as client:
                    yield client, exchange, session, state
    finally:
        identity.close()


REVIEWER = {"Authorization": "Bearer test.reviewer.token"}
OPERATOR = {"Authorization": "Bearer test.operator.token"}


def test_only_remote_reviewer_can_advance_ordered_phases():
    with live() as (client, exchange, session, _), ThreadPoolExecutor() as pool:
        for phase in ("pre", "post"):
            assert client.post(f"{phase}/acknowledge", headers=REVIEWER, json=[]).status_code == 403
            ordered = []
            for arm in ("off", "on"):
                data = f'{{"phase":"{phase}","arm":"{arm}"}}'.encode()
                raw = sha256(data).hexdigest()
                ordered.append(raw)
                pending = pool.submit(exchange.offer_screened_and_wait, session=session,
                    phase=phase, arm=arm, raw_digest=raw, payload=data)
                url = f"{phase}/{arm}"
                assert client.get(f"{url}/originals", headers=OPERATOR).status_code == 403
                got = client.get(f"{url}/originals", headers=REVIEWER)
                assert got.content == data and got.headers["X-Rehearsal-Original"] == raw
                assert not pending.done(), "reading a frame must not record inspection"
                assert client.post(f"{url}/inspect", headers=REVIEWER,
                    json=got.headers["X-Rehearsal-Bundle"]).status_code == 204
                assert pending.result(timeout=1).payload == data
            advance = pool.submit(exchange.await_verified, phase, ordered)
            assert client.post(f"{phase}/acknowledge", headers=OPERATOR, json=ordered).status_code == 403
            assert client.post(f"{phase}/acknowledge", headers=REVIEWER, json=ordered[::-1]).status_code == 403
            assert not advance.done(), "only an explicit valid acknowledgment releases the runner"
            assert client.post(f"{phase}/acknowledge", headers=REVIEWER, json=ordered).status_code == 204
            assert advance.result(timeout=1) is None


@pytest.mark.parametrize("phase", ["pre", "post"])
def test_refusal_cancels_without_approval(phase):
    with live() as (client, exchange, session, state), ThreadPoolExecutor() as pool:
        if phase == "post":
            for arm in ("off", "on"):
                pending = pool.submit(exchange.offer_screened_and_wait, session=session,
                    phase="pre", arm=arm, raw_digest="a"*64, payload=b"{}")
                original = client.get(f"pre/{arm}/originals", headers=REVIEWER)
                assert client.post(f"pre/{arm}/inspect", headers=REVIEWER,
                    json=original.headers["X-Rehearsal-Bundle"]).status_code == 204
                pending.result(timeout=1)
            assert client.post("pre/acknowledge", headers=REVIEWER, json=["a"*64]*2).status_code == 204
        waiting = pool.submit(exchange.await_verified, phase, ["a"*64]*2)
        path = f"{phase}/refuse"
        for headers in ({}, OPERATOR):
            assert client.post(path, headers={**headers, "Content-Type": "application/json"}, content="null").status_code == 403
        state["active"] = False
        assert client.post(path, headers={**REVIEWER, "Content-Type": "application/json"},
            content="null").status_code == 403
        state["active"] = True
        assert not waiting.done()
        assert client.post(path, headers={**REVIEWER, "Content-Type": "application/json"},
            content="null").status_code == 204
        with pytest.raises(Denied):
            waiting.result(timeout=1)
        assert client.post(f"{phase}/acknowledge", headers=REVIEWER, json=["a"*64]*2).status_code == 403


def test_non_loopback_bind_is_refused():
    with socket.socket() as sock:
        sock.bind(("0.0.0.0", 0))
        with pytest.raises(ValueError, match="loopback listener required"):
            with serve_manual_witness(None, None, sock):
                pytest.fail("unexpected public listener")


def test_disconnected_ingress_cancels_wait():
    with ThreadPoolExecutor() as pool:
        with live() as (_, exchange, __, ___):
            pending = pool.submit(exchange.await_verified, "pre", ["a"*64]*2)
        with pytest.raises(Denied):
            pending.result(timeout=1)
