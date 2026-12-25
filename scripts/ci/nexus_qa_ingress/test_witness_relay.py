import asyncio
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from witness_relay import Pin, REPO, REF, WORKFLOW, create_app
from witness_relay_worker import native_response

OIDC = {"Authorization":"Bearer fake.workflow.token"}
REVIEW = {"Authorization":"Bearer fake.reviewer.token"}


@pytest.fixture
def pin():
    return Pin(uuid4(),"123","a"*40,"456")


def test_pin_requires_exact_claims(pin):
    claims = {"repository":REPO,"repository_id":"123","ref":REF,"workflow_ref":WORKFLOW,
              "workflow_sha":"a"*40,"sha":"a"*40,"run_id":"456","run_attempt":"1",
              "runner_environment":"github-hosted","environment":"acceptance",
              "event_name":"push","iat":1000,"exp":1250}
    assert pin.claims(claims)
    for key in claims:
        assert not pin.claims({**claims,key:None}), key
    assert not pin.claims({**claims,"exp":2000})


def test_relay_keeps_original_bytes_and_no_other_headers(pin):
    app=create_app(pin,lambda t:t=="fake.workflow.token",request_timeout=.7)
    base=f"/rehearsal/{pin.session}"
    with TestClient(app) as api, ThreadPoolExecutor() as pool:
        assert api.get(f"{base}/pre/off/originals",headers=REVIEW).status_code==503
        with pytest.raises(WebSocketDisconnect):
            with api.websocket_connect(f"/internal/witness/{pin.session}",headers=REVIEW):
                pytest.fail("reviewer cannot join as runner")
        with api.websocket_connect(f"/internal/witness/{pin.session}",headers=OIDC) as ws:
            assert api.get(f"{base}/pre/off/originals?url=https://example.net",headers=REVIEW).status_code==404
            assert api.get(f"{base}/pre/off/originals").status_code==403
            assert api.post(f"{base}/pre/off/originals",headers=REVIEW).status_code==404
            assert api.post(f"{base}/pre/acknowledge",headers=REVIEW,json=["bad"]).status_code==400
            future=pool.submit(api.get,f"{base}/pre/off/originals",headers=REVIEW)
            sent=ws.receive_json()
            assert (sent["method"],sent["phase"],sent["arm"],sent["action"])==("GET","pre","off","originals")
            ws.send_json({"id":sent["id"],"status":200,"body":'{"revision":"x"}',
                          "original":"a"*64,"bundle":sha256(b'{"revision":"x"}').hexdigest(),"location":"https://invalid.test"})
            result=future.result(timeout=2)
            assert result.content==b'{"revision":"x"}' and "location" not in result.headers
            assert result.headers["X-Rehearsal-Original"]=="a"*64
            refused=pool.submit(api.post,f"{base}/pre/refuse",headers={
                **REVIEW,"Content-Type":"application/json"},content="null")
            pending=ws.receive_json()
            assert pending["action"]=="refuse"
            ws.send_json({"id":pending["id"],"status":204})
            assert refused.result(timeout=2).status_code==204
        with pytest.raises(WebSocketDisconnect):
            with api.websocket_connect(f"/internal/witness/{pin.session}",headers=OIDC):
                pytest.fail("session cannot reconnect")


def test_mismatched_relay_reply_cannot_release_request(pin):
    with TestClient(create_app(pin,lambda t:True,request_timeout=.7)) as api, ThreadPoolExecutor() as pool:
        with api.websocket_connect(f"/internal/witness/{pin.session}",headers=OIDC) as ws:
            task=pool.submit(api.post,f"/rehearsal/{pin.session}/post/acknowledge",
                             headers=REVIEW,json=["a"*64,"b"*64])
            ws.receive_json()
            ws.send_json({"id":str(uuid4()),"status":204})
            assert task.result(timeout=2).status_code==503


def test_worker_cannot_forward_arbitrary_routes_and_keeps_null_body(pin):
    def handler(request):
        assert str(request.url)==f"http://native/rehearsal/{pin.session}/pre/refuse"
        assert request.content==b"null"
        assert request.headers.get_list("authorization")==["Bearer fake.reviewer.token"]
        return httpx.Response(204)

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler),base_url="http://native") as http:
            packet={"id":str(uuid4()),"method":"POST","phase":"pre","arm":None,"action":"refuse",
                    "bearer":"fake.reviewer.token","payload":None}
            result=await native_response(http,pin.session,packet)
            assert result=={"id":packet["id"],"status":204}
            with pytest.raises(ValueError):
                await native_response(http,pin.session,{**packet,"phase":"../admin"})
            with pytest.raises(ValueError):
                await native_response(http,pin.session,{**packet,"url":"http://other"})
    asyncio.run(check())


def test_boot_fails_outside_qa(monkeypatch):
    from witness_relay import railway_app
    monkeypatch.delenv("GRAVITRE_QA_REVIEW_RELAY",raising=False)
    with pytest.raises(RuntimeError,match="disabled"):
        railway_app()


def test_timeout_retires_route_without_retry(pin):
    with TestClient(create_app(pin,lambda t:True,request_timeout=.08)) as api, ThreadPoolExecutor() as pool:
        with api.websocket_connect(f"/internal/witness/{pin.session}",headers=OIDC) as ws:
            path=f"/rehearsal/{pin.session}/pre/acknowledge"
            task=pool.submit(api.post,path,headers=REVIEW,json=["a"*64,"b"*64])
            ws.receive_json()
            assert task.result(timeout=2).status_code in {503,504}
            assert api.post(path,headers=REVIEW,json=["a"*64,"b"*64]).status_code==503


def test_sandbox_launcher_refuses_wrong_origin_run_and_deadline(pin):
    from launch_sandbox_relay import sandbox_app
    from witness_relay import QA_ORIGIN
    host = f"https://nexus-qa-{pin.session.hex}-0123456789abcdef.up.railway.app"
    args = dict(session=str(pin.session), origin=host, repo_id="1", sha="a"*40, run="2",
                expires=200, now=100)
    with TestClient(sandbox_app(**args)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready/"+str(pin.session)).text == "2:"+"a"*40
        assert client.get("/ready/"+str(uuid4())).status_code == 404
    for edits in ({"origin":QA_ORIGIN}, {"origin":"https://other-0123456789abcdef.up.railway.app"},
                  {"expires":100}, {"expires":1001}, {"run":"not_a_run"}):
        with pytest.raises(ValueError):
            sandbox_app(**{**args, **edits})


def test_operator_join_marker_is_private_and_requires_accepted_workload(pin, tmp_path):
    from launch_sandbox_relay import join_marker

    marker = tmp_path / "authenticated-worker-accepted"
    value = pin.run_id + ":" + pin.sha
    app = create_app(
        pin, lambda token: token == "fake.workflow.token", worker_join=join_marker(marker, value)
    )
    with TestClient(app) as api:
        assert api.get(f"/ready/{pin.session}").text == value
        assert not marker.exists()
        with pytest.raises(WebSocketDisconnect):
            with api.websocket_connect(f"/internal/witness/{pin.session}", headers=REVIEW):
                pytest.fail("wrong identity joined")
        assert not marker.exists()
        with api.websocket_connect(f"/internal/witness/{pin.session}", headers=OIDC):
            assert api.get(f"/ready/{pin.session}").status_code == 404
            assert api.get("/authenticated-worker-accepted").status_code == 404
            assert marker.read_text() == value + "\n"
        assert not marker.exists()
