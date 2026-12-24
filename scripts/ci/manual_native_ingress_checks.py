"""Hosted native QA proof with a separate synthetic witness process; no live account."""
from multiprocessing import get_context
import os
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx

from checkpoint_bridge import serve
from checkpoint_identity import ScopedReviewerReader
from nexus_qa_hosted_checkpoints import requires_pg, run_manual_native_witness

REVIEWER = "fixture.viewer.token"
OPERATOR = "fixture.operator.token"


def witness(path, session):
    deadline = monotonic() + 140
    pre, post = {}, {}
    with httpx.Client(base_url=f"http://qa/rehearsal/{session}",
                      transport=httpx.HTTPTransport(uds=path), timeout=5) as api:
        allowed = {"Authorization": "Bearer " + REVIEWER}
        denied = {"Authorization": "Bearer " + OPERATOR}
        for phase in ("pre", "post"):
            digests, records = [], {}
            for slot in ("off", "on"):
                url = f"{phase}/{slot}"
                while monotonic() < deadline:
                    try:
                        opened = api.get(url + "/originals", headers=allowed)
                        if opened.status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    sleep(.04)
                else:
                    raise AssertionError("native evidence did not arrive")
                assert api.get(url + "/originals", headers=denied).status_code == 403
                assert api.post(url + "/inspect", headers=allowed,
                                json=opened.headers["x-rehearsal-bundle"]).status_code == 204
                records[slot] = opened.json()
                digests.append(opened.headers["x-rehearsal-original"])
            app, sql = records["off"], records["on"]
            assert app["revisionId"] == sql["revision"]
            assert sql["connection"][-1] == "on"
            if phase == "pre":
                pre = sql
                assert pre["run_state"] == "pending_approval"
            else:
                post = sql
                assert post["revision"] != pre["revision"]
                assert post["connection"] == pre["connection"]
            assert api.post(phase + "/acknowledge", headers=denied, json=digests).status_code == 403
            assert api.post(phase + "/acknowledge", headers=allowed, json=digests).status_code == 204
    assert pre and post


@requires_pg
def test_manual_native_socket_with_separate_synthetic_client(monkeypatch, tmp_path):
    assert os.environ["APP_ENV"] == "test"
    assert not os.environ.get("NEXUS_TOKEN_FILE")
    reviewer, operator, custodian, workspace, session = (str(uuid4()) for _ in range(5))
    private = tmp_path / "w"
    private.mkdir(mode=0o700)
    identity_path = str(private / "id.sock")
    endpoint = str(private / "review.sock")

    def request(method, path, apikey, *, bearer):
        assert (method, path, apikey) == ("GET", "/auth/v1/user", "fake-anon")
        if bearer not in (REVIEWER, OPERATOR):
            return 401, {}
        return 200, {"id": reviewer if bearer == REVIEWER else operator,
                     "aud": "authenticated", "role": "authenticated", "is_anonymous": False}

    def rows(table, apikey, **query):
        assert apikey == "fake-admin"
        member = {"org_id": workspace, "role": "viewer"}
        if table == "organization_members":
            assert query["user_id"] == "eq." + reviewer
            return [member]
        assert table == "users" and query["auth_user_id"] == "eq." + reviewer
        return [{**member, "status": "active"}]

    for key, value in {
        "NEXUS_COMBINED": "1", "NEXUS_SUBJECT": reviewer, "NEXUS_WORKSPACE": workspace,
        "NEXUS_REVIEW_SESSION": session, "NEXUS_OPERATOR_SUBJECT": operator,
        "NEXUS_CUSTODIAN_SUBJECT": custodian, "NEXUS_SOCKET": identity_path,
        "NEXUS_WITNESS_DIRECTORY": str(private),
    }.items():
        monkeypatch.setenv(key, value)
    auth = ScopedReviewerReader(request, rows, subject=reviewer, workspace=workspace,
                                anon="fake-anon", admin="fake-admin")
    relay, thread = serve(identity_path, auth)
    client = get_context("spawn").Process(target=witness, args=(endpoint, session))
    try:
        client.start()
        run_manual_native_witness(monkeypatch)
        client.join(10)
        assert client.exitcode == 0
        assert not Path(endpoint).exists()
    finally:
        if client.pid is not None and client.is_alive():
            client.terminate()
            client.join(5)
        relay.shutdown()
        relay.server_close()
        thread.join(3)
