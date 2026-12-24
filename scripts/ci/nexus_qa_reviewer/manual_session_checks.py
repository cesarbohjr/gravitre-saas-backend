"""Provider-free tests through a real Unix socket, with no stored reviewer token."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest

from checkpoint_identity import ScopedReviewerReader
from manual_session import run_manual_session
from reviewer_access import ACCEPTANCE_ORIGIN, Binding, Denied

REVIEWER = "fake.viewer.token"
OPERATOR = "fake.operator.token"


def bind():
    return Binding("qa", ACCEPTANCE_ORIGIN, ACCEPTANCE_ORIGIN, True, *[uuid4() for _ in range(5)])


def reads_for(binding):
    def request(method, path, key, *, bearer):
        assert (method, path, key) == ("GET", "/auth/v1/user", "fixture-public")
        who = binding.reviewer if bearer == REVIEWER else binding.operator
        return 200, {"id":str(who),"aud":"authenticated","role":"authenticated","is_anonymous":False,
                     "user_metadata":{"role":"owner"}}

    def read_rows(table, key, **query):
        assert key == "fixture-admin"
        expected = {"org_id":str(binding.workspace),"role":"viewer"}
        if table == "organization_members":
            assert query == {"user_id":"eq."+str(binding.reviewer),"select":"org_id,role"}
            return [expected]
        assert table == "users"
        assert query == {"auth_user_id":"eq."+str(binding.reviewer),"select":"org_id,role,status"}
        return [{**expected,"status":"active"}]

    reader = ScopedReviewerReader(request, read_rows, subject=str(binding.reviewer),
                                  workspace=str(binding.workspace), anon="fixture-public",
                                  admin="fixture-admin")

    class Reads:
        membership = reader.membership

        @staticmethod
        def transport(req):
            assert req.method == "GET"
            assert str(req.url) == ACCEPTANCE_ORIGIN + "/auth/v1/user"
            return httpx.Response(200, json=reader.identity(req.headers["authorization"][7:]))

    return Reads()


def test_two_checkpoints_cross_same_private_socket(tmp_path):
    tmp_path.chmod(0o700)
    binding = bind()
    path = tmp_path / "review.sock"

    def produce(exchange):
        for phase in ("pre","post"):
            for arm in ("off","on"):
                raw = b'{"source":"one-native-session"}'
                digest = sha256(raw).hexdigest()
                exchange.offer_screened_and_wait(session=binding.session, phase=phase,
                    arm=arm, raw_digest=digest, payload=raw)
            exchange.await_verified(phase, [digest,digest])
        return "verified"

    with ThreadPoolExecutor() as pool:
        result = pool.submit(run_manual_session, binding=binding, auth_reads=reads_for(binding),
                              directory=tmp_path, produce=produce, timeout=8)
        headers={"Authorization":"Bearer "+REVIEWER}
        operator={"Authorization":"Bearer "+OPERATOR}
        with httpx.Client(base_url="http://qa/rehearsal/"+str(binding.session),
                          transport=httpx.HTTPTransport(uds=str(path)), timeout=1) as client:
            for phase in ("pre","post"):
                digests=[]
                for arm in ("off","on"):
                    deadline=monotonic()+1.5
                    while monotonic()<deadline:
                        try:
                            got=client.get(f"{phase}/{arm}/originals",headers=headers)
                            if got.status_code==200:
                                break
                        except httpx.ConnectError:
                            pass
                        sleep(.02)
                    else:
                        pytest.fail("reviewer never saw original")
                    assert got.json()=={"source":"one-native-session"}
                    assert client.get(f"{phase}/{arm}/originals",headers=operator).status_code==403
                    assert client.post(f"{phase}/{arm}/inspect",headers=headers,
                        json=got.headers["x-rehearsal-bundle"]).status_code==204
                    digests.append(got.headers["x-rehearsal-original"])
                assert client.post(f"{phase}/acknowledge",headers=operator,json=digests).status_code==403
                assert client.post(f"{phase}/acknowledge",headers=headers,json=digests).status_code==204
            assert result.result(timeout=2)=="verified"
    assert not path.exists()


def test_empty_producer_cannot_report_success(tmp_path):
    tmp_path.chmod(0o700)
    binding=bind()
    with pytest.raises(Denied, match="both reviewer checkpoints"):
        run_manual_session(binding=binding,auth_reads=reads_for(binding),directory=tmp_path,
                           produce=lambda exchange:"not a pass")
    assert not (tmp_path/"review.sock").exists()


def test_refuses_shared_witness_directory(tmp_path):
    tmp_path.chmod(0o755)
    binding=bind()
    with pytest.raises(ValueError, match="private witness directory"):
        run_manual_session(binding=binding,auth_reads=reads_for(binding),directory=tmp_path,
                           produce=lambda exchange:pytest.fail("must not run"))
