from concurrent.futures import ThreadPoolExecutor
from time import monotonic,sleep
import httpx
from starlette.testclient import TestClient
from acceptance_auth import AcceptanceIdentity
from connected_view import create_connected_view
from review_exchange import ReviewExchange
from test_acceptance_auth import binding, record, valid

def test_http_reviewer_exchanges_both_pauses_with_same_supervisor():
    auth=AcceptanceIdentity(binding,"sb_publishable_fixture",lambda *_:record,
        transport=httpx.MockTransport(lambda _:httpx.Response(200,json=valid)))
    x=ReviewExchange(binding.session,binding.reviewer,10)
    headers={"Authorization":"Bearer a.b.c"}
    hashes=["a"*64,"b"*64]
    try:
        with TestClient(create_connected_view(auth,x)) as api,ThreadPoolExecutor() as pool:
            for phase in ("pre","post"):
                prefix=f"/rehearsal/{binding.session}/{phase}"
                url=prefix + "/acknowledge"
                assert api.post(url,headers=headers,json=hashes).status_code==403
                for arm,digest in zip(("off","on"),hashes):
                    endpoint=prefix+"/"+arm
                    payload=('{ "arm": "'+arm+'" }').encode()
                    task=pool.submit(x.offer_screened_and_wait,session=binding.session,phase=phase,arm=arm,
                                     raw_digest=digest,payload=payload)
                    end=monotonic()+1
                    while monotonic()<end:
                        reply=api.get(endpoint+"/originals",headers=headers)
                        if reply.status_code==200: break
                        sleep(.002)
                    assert reply.status_code==200 and reply.content==payload
                    assert reply.headers["x-rehearsal-original"]==digest
                    assert not task.done()
                    assert api.post(endpoint+"/inspect",headers=headers,json="0"*64).status_code==403
                    assert api.post(endpoint+"/inspect",headers=headers,json=reply.headers["x-rehearsal-bundle"]).status_code==204
                    assert task.result(1).payload==payload
                assert api.post(url,headers=headers,json=hashes[::-1]).status_code==403
                assert api.post(url,headers=headers,json=hashes).status_code==204
                x.await_verified(phase,hashes)
                assert api.post(url,headers=headers,json=hashes).status_code==403
    finally:
        x.close()
        auth.close()
