from unittest import TestCase, main
from unittest.mock import Mock
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from time import monotonic, sleep
import httpx
from starlette.testclient import TestClient
from acceptance_auth import AcceptanceIdentity
from connected_view import create_connected_view
from review_exchange import ReviewExchange
from reviewer_access import ACCEPTANCE_ORIGIN, Binding
from checkpoint_identity import ReservedIdentityReader, Denied

SUB, ORG = uuid4(), uuid4()
VIEW = {"org_id": str(ORG), "role": "viewer"}
USER = {"id": str(SUB), "role": "authenticated", "aud": "authenticated", "is_anonymous": False}
TOK = "synthetic.account.token"

class IdentityTests(TestCase):
    def setUp(self):
        self.req = Mock(return_value=(200, {**USER, "email": "private@example.test"}))
        self.rest = Mock(side_effect=lambda t, *_, **__: [VIEW] if t=="organization_members" else [{**VIEW, "status":"active"}])
        self.reader = ReservedIdentityReader(self.req, self.rest, subject=str(SUB), workspace=str(ORG),
                                             bearer=TOK, anon="fixture-anon", admin="fixture-admin")
    def test_only_pinned_read_and_screened_output(self):
        self.assertEqual(USER, self.reader.identity(TOK))
        self.req.assert_called_once_with("GET", "/auth/v1/user", "fixture-anon", bearer=TOK)
    def test_wrong_bearer_causes_no_request(self):
        with self.assertRaises(Denied): self.reader.identity("synthetic.operator.token")
        self.req.assert_not_called()
    def test_wrong_identity_and_anonymous_denied(self):
        for change in ({"id":str(uuid4())}, {"is_anonymous":True}):
            self.req.return_value=(200,{**USER, **change})
            with self.assertRaises(Denied): self.reader.identity(TOK)
    def test_scope_and_role_read_fresh(self):
        self.assertIsNone(self.reader.membership(ORG, uuid4()))
        self.rest.assert_not_called()
        self.assertEqual("viewer", self.reader.membership(ORG,SUB).role)
        self.rest.side_effect = [[VIEW], [{**VIEW,"status":"disabled"}], [VIEW, {**VIEW,"role":"owner"}], [{**VIEW,"status":"active"}]]
        self.assertIsNone(self.reader.membership(ORG,SUB))
        self.assertIsNone(self.reader.membership(ORG,SUB))
    def test_connected_checkpoint_denies_revoked_viewer_and_accepts_only_once(self):
        sid = uuid4()
        binding = Binding("qa", ACCEPTANCE_ORIGIN, ACCEPTANCE_ORIGIN, True, SUB,
                          uuid4(), uuid4(), ORG, sid)
        def relay(req):
            try:
                return httpx.Response(200, json=self.reader.identity(req.headers["Authorization"][7:]))
            except Denied:
                return httpx.Response(403)
        auth = AcceptanceIdentity(binding, "sb_publishable_fixture", self.reader.membership,
                                  transport=httpx.MockTransport(relay))
        exchange = ReviewExchange(sid, SUB, 10)
        self.addCleanup(auth.close)
        with TestClient(create_connected_view(auth, exchange)) as api, ThreadPoolExecutor(1) as pool:
            try:
                for phase in ("pre", "post"):
                    received = []
                    url = f"/rehearsal/{sid}/{phase}"
                    for slot in ("off", "on"):
                        data = f'{{"phase":"{phase}","slot":"{slot}"}}'.encode()
                        digest = sha256(data).hexdigest()
                        pub = pool.submit(exchange.offer_screened_and_wait, session=sid,
                                          phase=phase, arm=slot, raw_digest=digest, payload=data)
                        original = f"{url}/{slot}/originals"
                        headers = {"Authorization": "Bearer " + TOK}
                        deadline = monotonic() + 2
                        while monotonic() < deadline:
                            resp = api.get(original, headers=headers)
                            if resp.status_code == 200:
                                break
                            sleep(.01)
                        self.assertEqual(resp.status_code, 200)
                        self.assertEqual(resp.content, data)
                        self.assertEqual(403, api.get(original, headers={
                            "Authorization":"Bearer wrong.operator.token"}).status_code)
                        self.assertEqual(204, api.post(f"{url}/{slot}/inspect", headers=headers,
                                                   json=resp.headers["x-rehearsal-bundle"]).status_code)
                        pub.result(timeout=2)
                        received.append(digest)
                    ack = url + "/acknowledge"
                    self.rest.side_effect = [[VIEW], [{**VIEW,"status":"disabled"}]]
                    self.assertEqual(403, api.post(ack, json=received, headers=headers).status_code)
                    self.rest.side_effect = lambda t, *_, **__: [VIEW] if t=="organization_members" else [{**VIEW, "status":"active"}]
                    self.assertEqual(204, api.post(ack, json=received, headers=headers).status_code)
                    self.assertEqual(403, api.post(ack, json=received, headers=headers).status_code)
            finally:
                exchange.close()

    def test_fail_closed_on_upstream_break(self):
        self.req.side_effect=RuntimeError("private information")
        self.rest.side_effect=RuntimeError("private information")
        self.assertIsNone(self.reader.membership(ORG,SUB))
        with self.assertRaisesRegex(Denied, "^reserved identity refused$"): self.reader.identity(TOK)

if __name__ == "__main__":
    main()
