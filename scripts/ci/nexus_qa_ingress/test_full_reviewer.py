import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import sleep
from uuid import uuid4
import httpx
import pytest
from starlette.testclient import TestClient
from acceptance_auth import AcceptanceIdentity
from checkpoint_bridge import CheckpointReads
from checkpoint_identity import ScopedReviewerReader
from connected_view import create_connected_view
from review_exchange import ReviewExchange
from reviewer_access import ACCEPTANCE_ORIGIN, Binding
from review_sandbox import review
from witness_relay import Pin, create_app
from witness_relay_worker import native_response

def test_full_reviewer_route_waits_for_screened_original(tmp_path):
    session, viewer, operator, custodian, workspace = [uuid4() for _ in range(5)]
    pin = Pin(session, "123", "a"*40, "456")
    origin = f"https://nexus-qa-{session.hex}-0123456789abcdef.up.railway.app"
    binding = Binding("qa", ACCEPTANCE_ORIGIN, ACCEPTANCE_ORIGIN, True, viewer, operator, custodian, workspace, session)
    token = "fake.reviewer.token"
    def auth_request(method, path, key, *, bearer):
        assert (method, path, key) == ("GET","/auth/v1/user","fixture-anon")
        return (200, dict(id=str(viewer),aud="authenticated",role="authenticated",is_anonymous=False)) if bearer == token else (401,{})
    def members(table, key, **_):
        assert key == "fixture-admin"
        row = dict(org_id=str(workspace),role="viewer")
        return [row if table=="organization_members" else {**row,"status":"active"}]
    reader = ScopedReviewerReader(auth_request,members,subject=str(viewer),workspace=str(workspace),anon="fixture-anon",admin="fixture-admin")
    class LocalReads(CheckpointReads):
        def read(self, request):
            from dataclasses import asdict
            from uuid import UUID
            from reviewer_access import Denied
            try:
                if "bearer" in request:
                    return reader.identity(request["bearer"])
                row=reader.membership(UUID(request["workspace"]),UUID(request["subject"]))
                return {**asdict(row), "workspace":str(row.workspace),"subject":str(row.subject)} if row else None
            except Denied:
                return None
    reads = LocalReads(None)
    identity = AcceptanceIdentity(binding,"sb_publishable_fixture",reads.membership,transport=httpx.MockTransport(reads.transport))
    exchange = ReviewExchange(session,viewer,30)
    delayed = Event()
    seen = []
    def produce():
        assert delayed.wait(5)
        sleep(3.25) # exceeds one server-side wait, but not the reviewer read budget
        for phase in ("pre","post"):
            for arm,raw_digest in zip(("off","on"),("a"*64,"b"*64)):
                exchange.offer_screened_and_wait(session=session,phase=phase,arm=arm,raw_digest=raw_digest,
                                                payload=('{"synthetic":"'+phase+'-'+arm+'"}').encode())
            exchange.await_verified(phase,("a"*64,"b"*64))
        exchange.require_complete()
    async def dispatch(packet):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_connected_view(identity,exchange)),base_url="http://native") as native:
            return await native_response(native,session,packet)
    try:
        with TestClient(create_app(pin,lambda t:t=="fake.runner.token"),base_url=origin) as api, ThreadPoolExecutor() as pool:
            producer = pool.submit(produce)
            with api.websocket_connect(f"/internal/witness/{session}",headers={"Authorization":"Bearer fake.runner.token"}) as ws:
                def forward():
                    while True:
                        packet=ws.receive_json()
                        if packet["bearer"] == token and packet["action"] == "originals":
                            delayed.set()
                        response=asyncio.run(dispatch(packet))
                        seen.append((packet["method"],packet["phase"],packet["arm"],packet["action"],response["status"]))
                        ws.send_json(response)
                        if (packet["phase"]=="post" and packet["action"]=="acknowledge") or (response["status"]==403 and packet["bearer"]==token):
                            break
                worker=pool.submit(forward)
                try:
                    assert api.get(f"/rehearsal/{session}/pre/off/originals",headers={"Authorization":"Bearer fake.wrong.token"}).status_code==403
                    answers=iter(("INSPECTED","INSPECTED","ACK PRE","INSPECTED","INSPECTED","ACK POST"))
                    assert review(api,session,origin,token,confirm=lambda _:next(answers),show=lambda _:None)
                    producer.result(3)
                    worker.result(3)
                    assert seen[:2]==[("GET","pre","off","originals",403),("GET","pre","off","originals",425)]
                    assert [x for x in seen if x[0]=="POST"]==[
                        ("POST",phase,arm,action,204) for phase in ("pre","post")
                        for arm,action in (("off","inspect"),("on","inspect"),(None,"acknowledge"))]
                finally:
                    exchange.close()
    finally:
        identity.close()
