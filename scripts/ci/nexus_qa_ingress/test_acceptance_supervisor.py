from pathlib import Path
from uuid import uuid4
import subprocess

import httpx
import pytest

import nexus_qa_acceptance_review_supervisor as supervisor


def fixture():
    return {**{key:str(uuid4()) for key in ("session","reviewer","operator","custodian")},
            "workspace":supervisor.WORKSPACE,"not_after":1250}


def test_reservation_requires_known_workspace_active_window_and_distinct_principals():
    data = fixture()
    assert supervisor.reservation(data,now=1000)==data
    for changes in ({"not_after":1010},{"not_after":2500},{"workspace":str(uuid4())},
                    {"operator":data["reviewer"]},{"provider_token":"not accepted"}):
        with pytest.raises(ValueError):
            supervisor.reservation({**data,**changes},now=1000)


def test_oidc_request_only_goes_to_github_and_preserves_existing_query():
    def see(req):
        assert req.url.host=="pipelines.actions.githubusercontent.com"
        assert req.url.params["audience"]=="gravitre-nexus-acceptance-witness"
        assert req.url.params["original"]=="1"
        return httpx.Response(200,json={"value":"fake.test.token"})
    with httpx.Client(transport=httpx.MockTransport(see),trust_env=False) as client:
        env={"ACTIONS_ID_TOKEN_REQUEST_URL":"https://pipelines.actions.githubusercontent.com/token?original=1",
             "ACTIONS_ID_TOKEN_REQUEST_TOKEN":"fixture"}
        assert supervisor.oidc(client,env)=="fake.test.token"
        with pytest.raises(ValueError):
            supervisor.oidc(client,{**env,"ACTIONS_ID_TOKEN_REQUEST_URL":"https://other.example/token"})


def test_loss_of_relay_cannot_grade_native_result(monkeypatch):
    class Runner:
        def __init__(self,value): self.value=value
        def poll(self): return self.value
    monkeypatch.setattr(subprocess,"check_output",lambda *a,**k:b'<testsuite><testcase name="test_manual_native_witness"/></testsuite>')
    future=supervisor.time.monotonic()+2
    supervisor.joint_result(Runner(0),Runner(None),Path("/tmp/pinned.xml"),deadline=future)
    with pytest.raises(RuntimeError,match="relay closed"):
        supervisor.joint_result(Runner(0),Runner(1),Path("/tmp/pinned.xml"),deadline=future)
