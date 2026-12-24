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


def test_early_setup_failure_closes_bridge_and_cleans_private_paths(monkeypatch, tmp_path):
    from types import SimpleNamespace

    data = fixture()
    calls = []
    root = tmp_path
    env = {
        "GITHUB_REF": "refs/heads/development", "GITHUB_EVENT_NAME": "push",
        "GITHUB_RUN_ATTEMPT": "1", "RUNNER_ENVIRONMENT": "github-hosted",
        "GITHUB_REPOSITORY": "cesarbohjr/gravitre-saas-backend", "GITHUB_RUN_ID": "123",
        "GITHUB_SHA": "a" * 40, "E2E_SUPABASE_URL": supervisor.ORIGIN,
        "E2E_SUPABASE_ANON_KEY": "fixture-anon", "E2E_SUPABASE_SERVICE_ROLE_KEY": "fixture-admin",
        "NEXUS_NATIVE_PYTHON": supervisor.sys.executable,
    }

    class NoNetworkClient:
        def __init__(self, **kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    class LocalFixture:
        def __init__(self, **kwargs):
            pass
        def __enter__(self):
            return str(root)
        def __exit__(self, *args):
            pass

    def record(*args, **kwargs):
        cmd = args[0]
        calls.append(cmd)
        if cmd[:3] == ["sudo", "chgrp", "nexuscheck"] and cmd[-1].endswith("identity.sock"):
            raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(supervisor.time, "time", lambda: 1000)
    monkeypatch.setattr(supervisor.httpx, "Client", NoNetworkClient)
    monkeypatch.setattr(supervisor.tempfile, "TemporaryDirectory", LocalFixture)
    monkeypatch.setattr(supervisor.pwd, "getpwnam", lambda _: SimpleNamespace(pw_dir=str(root)))
    monkeypatch.setattr(supervisor, "ready", lambda *a: None)
    monkeypatch.setattr(supervisor, "oidc", lambda *a: "fixture-token")
    monkeypatch.setattr(supervisor, "rest", lambda *a, **k: [{
        "id": supervisor.WORKSPACE, "settings": {"nexus_reviewer_dummy": {"tag": supervisor.FIXTURE}},
    }])
    monkeypatch.setattr(supervisor, "ScopedReviewerReader",
                        lambda *a, **k: SimpleNamespace(membership=lambda *a: True))
    monkeypatch.setattr(supervisor, "serve", lambda *a: (
        SimpleNamespace(shutdown=lambda: calls.append("shutdown"), server_close=lambda: calls.append("close")),
        SimpleNamespace(join=lambda _: calls.append("join")),
    ))
    monkeypatch.setattr(supervisor.subprocess, "run", record)
    monkeypatch.setattr(supervisor.subprocess, "Popen", lambda *a, **k: pytest.fail("worker started"))

    with pytest.raises(subprocess.CalledProcessError):
        supervisor.run(env, data)
    assert calls[-5:] == [
        "shutdown", "close", "join",
        ["sudo", "-u", "nexuscheck", "--", "rm", "-f", "--",
         str(root / "qa" / "case.xml"), str(root / "qa" / "review.sock")],
        ["sudo", "rmdir", "--", str(root / "qa")],
    ]


def test_reservation_and_readiness_bind_to_one_named_sandbox():
    data = fixture()
    host = "https://nexus-qa-" + data["session"].replace("-", "") + "-0123456789abcdef.up.railway.app"
    data["relay_origin"] = host
    assert supervisor.reservation(data, now=1000) == data
    for suspect in (host + "/", host + ":443", host + "@example.test", host + "?x=1",
                    host.replace("https:", "http:"), "https://other-0123456789abcdef.up.railway.app", None):
        with pytest.raises(ValueError):
            supervisor.reservation({**data, "relay_origin": suspect}, now=1000)
    env = {"GITHUB_RUN_ID": "100", "GITHUB_SHA": "a" * 40}
    def see(req):
        assert str(req.url) == host + "/ready/" + data["session"]
        assert "authorization" not in req.headers
        return httpx.Response(200, text="100:" + "a" * 40)
    with httpx.Client(transport=httpx.MockTransport(see), follow_redirects=False) as client:
        supervisor.ready(client, {**data, "not_after": int(supervisor.time.time())+600}, env)


def test_automation_requires_exact_consumed_dummy_signup_reservation(capsys):
    supervisor.stage("relay-ready")
    assert capsys.readouterr().out == "NEXUS_QA_STAGE:relay-ready\n"
    with pytest.raises(ValueError):
        supervisor.stage("token or original must never be logged")
    assert capsys.readouterr().out == ""
    data = fixture()
    session = data["session"].replace("-", "")
    data.update(relay_origin=f"https://nexus-qa-{session}-0123456789abcdef.up.railway.app", dummy_trigger_sha256="b"*64)
    assert supervisor.reservation(data, now=1000) == data
    subject=data["reviewer"]
    env={"GITHUB_RUN_ID":"7","GITHUB_SHA":"a"*40}
    prev={"tag":supervisor.FIXTURE}
    marker={"tag":"nexus-viewer-dummy-"+subject, "armed":False, "auth_id":subject,
            "email":"nexus-viewer-"+subject+"@example.test","trigger_sha256":"b"*64,
            "run_id":"7","head_sha":"a"*40,"expires_epoch":1120}
    def org(m):
        return {"id":supervisor.WORKSPACE,"settings":{
            "nexus_reviewer_dummy":m,"nexus_reviewer_dummy_previous":prev,
        }}
    assert supervisor.scoped_marker(org(marker),data,env,dummy=True,now=1000)
    assert not supervisor.scoped_marker(org(marker),data,env,dummy=False,now=1000)
    for change in ({"armed":True},{"expires_epoch":999},{"run_id":"8"},{"head_sha":"c"*40},
                   {"auth_id":str(uuid4())},{"trigger_sha256":"d"*64}):
        assert not supervisor.scoped_marker(org({**marker,**change}),data,env,dummy=True,now=1000)
    with pytest.raises(ValueError):
        supervisor.reservation({**data, "relay_origin":"https://eco001-fastapi-qa.up.railway.app"}, now=1000)
