from dataclasses import replace

import httpx
import pytest

from acceptance_auth import AcceptanceIdentity, CurrentMembership
from reviewer_access import ACCEPTANCE_ISSUER, Denied
from test_reviewer_access import binding, ident

record = CurrentMembership(binding.workspace, binding.reviewer, True, "viewer", False)
valid = dict(id=str(binding.reviewer), aud="authenticated", role="authenticated", is_anonymous=False,
             user_metadata={"role":"owner"})

def identity(response, read):
    def get(request):
        assert str(request.url) == ACCEPTANCE_ISSUER+"/user"
        assert request.method == "GET"
        assert request.headers["authorization"] == "Bearer a.b.c"
        return response
    return AcceptanceIdentity(binding, "sb_publishable_fixture", read, transport=httpx.MockTransport(get))

def test_guard_gets_current_role_from_server_not_claim():
    rows = iter([record,replace(record,active=False)])
    auth = identity(httpx.Response(200,json=valid),lambda w,s:next(rows))
    try:
        assert auth.actor("a.b.c").workspace_role == "viewer"
        with pytest.raises(Denied):
            auth.actor("a.b.c")
    finally:
        auth.close()

@pytest.mark.parametrize("result", [
    httpx.Response(302,headers={"Location":"https://production.example/auth/v1/user"}),
    httpx.Response(401), httpx.Response(503), httpx.Response(200,text="bad"),
    httpx.Response(200,json={**valid,"is_anonymous":True}),
    httpx.Response(200,json={**valid,"id":str(ident(6))}),
    httpx.Response(200,json={**valid,"aud":"other"}),
])
def test_auth_refusal_does_not_read_membership(result):
    reads=[]
    auth=identity(result,lambda *x:reads.append(x) or record)
    try:
        with pytest.raises(Denied):
            auth.actor("a.b.c")
        assert not reads
    finally:
        auth.close()

@pytest.mark.parametrize("row",[None, replace(record,role="admin"),replace(record,privileged=True),
                               replace(record,subject=ident(6)),replace(record,workspace=ident(6))])
def test_wrong_membership_refused(row):
    auth=identity(httpx.Response(200,json=valid),lambda *x:row)
    try:
        with pytest.raises(Denied):
            auth.actor("a.b.c")
    finally:
        auth.close()

def test_production_and_service_keys_refused():
    for bind,key in [(replace(binding,database_origin="https://production.example"),"sb_publishable_fixture"),
                     (binding,"sb_secret_fixture")]:
        with pytest.raises(Denied):
            AcceptanceIdentity(bind,key,lambda *x:record)
