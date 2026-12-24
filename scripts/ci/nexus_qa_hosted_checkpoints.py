"""One synthetic access preflight, not the blinded two-Play comparison."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, UTC
from hashlib import sha256
import json
import os
import subprocess
from time import monotonic, sleep
from uuid import UUID, uuid4
from pathlib import Path
from checkpoint_bridge import CheckpointReads

import httpx
import jwt
import psycopg
from starlette.testclient import TestClient

from app.routers import goals
from tests.db import test_installed_sla_rescue_pg as installed
from tests.db.pg_harness import requires_pg
from tests.db.test_installed_sla_rescue_pg import pack_definition  # registered fixture
from tests.db.test_nexus_signed_goal_decision_proof_pg import FreshserviceTriggerProbe
from acceptance_auth import AcceptanceIdentity, CurrentMembership
from connected_view import create_connected_view
from review_exchange import ReviewExchange
from manual_session import run_manual_session
from reviewer_access import ACCEPTANCE_ORIGIN, Binding

class NativeProbe(FreshserviceTriggerProbe):
    bound = True

    def __init__(self):
        super().__init__(True)
        self.sid, self.reviewer, self.operator = (uuid4() for _ in range(3))
        self.workspace = uuid4()
        self.real = os.environ.get("NEXUS_COMBINED") == "1"
        if self.real:
            self.reviewer = UUID(os.environ["NEXUS_SUBJECT"])
            self.workspace = UUID(os.environ["NEXUS_WORKSPACE"])
        self.post_payload = None

    def install(self, app, db):
        super().install(app, db)
        self.application = TestClient(app)
        self.observer = psycopg.connect(db.info.dsn, autocommit=True)
        self.observer.execute("SET default_transaction_read_only = on")
        self.pin = self.identity()

    def identity(self):
        return self.observer.execute("""
            SELECT pg_backend_pid(), pg_postmaster_start_time()::text, current_database(),
                   current_setting('transaction_read_only')
        """).fetchone()

    def auth(self):
        settings = self.application.app.dependency_overrides[goals.get_settings]()
        now = int(datetime.now(UTC).timestamp())
        token = jwt.encode({"sub":installed.REQUESTER,"aud":settings.jwt_audience,
                            "iss":settings.jwt_issuer,"iat":now,"exp":now+300},
                           settings.supabase_jwt_secret,algorithm="HS256")
        return {"Authorization":"Bearer "+token,"x-org-id":installed.ORG,"x-environment":installed.ENVIRONMENT}

    def frames(self, run):
        identity=self.identity()
        assert identity==self.pin and identity[-1]=="on"
        url=f"/api/goals/objectives/{self.goal}/progress"
        assert self.application.get(url).status_code == 401
        response=self.application.get(url,headers=self.auth())
        assert response.status_code==200
        data=response.json()
        plan, = self.observer.execute("""
            SELECT gp.id::text FROM goal_plans gp
            WHERE gp.goal_id=%s AND gp.org_id=%s AND gp.id=%s
        """,(self.goal,installed.ORG,data["revisionId"])).fetchall()
        state, = self.observer.execute("SELECT status FROM workflow_runs WHERE id=%s AND org_id=%s",
                                        (run,installed.ORG)).fetchall()
        assert data["objectiveId"]==self.goal and data["revisionId"]==plan[0]
        assert response.headers["content-type"].startswith("application/json")
        summary=json.dumps({"revision":plan[0],"run_state":state[0],"connection":identity},
                           sort_keys=True,separators=(",",":")).encode()
        return response.content,summary

    def pending(self, db, run, goal, revision, snapshot):
        super().pending(db,run,goal,revision,snapshot)
        frames=self.frames(run)
        assert json.loads(frames[1])["run_state"]=="pending_approval"
        assert json.loads(frames[0])["revisionId"]==revision
        self.publish_and_wait("pre",frames)
        self.pre_frames=frames

    def check_bound(self, client, run, receipt, http, headers, calls, settings):
        super().check_bound(client,run,receipt,http,headers,calls,settings)
        frames=self.frames(run)
        assert json.loads(frames[0])["revisionId"]!=self.revision
        assert json.loads(frames[1])["connection"]==json.loads(self.pre_frames[1])["connection"]
        self.publish_and_wait("post",frames)
        self.post_payload=frames

    def publish_and_wait(self, phase, frames):
        # Access preflight only: the two exchange slots carry HTTP and SQL originals,
        # not two learning arms. No comparison, score, key or decision credit.
        pins=[]
        for slot,original in zip(("off","on"),frames):
            digest=sha256(original).hexdigest()
            pins.append(digest)
            self.exchange.offer_screened_and_wait(session=self.sid,phase=phase,arm=slot,
                                                  raw_digest=digest,payload=original)
        self.exchange.await_verified(phase,pins)
        assert self.identity()==self.pin

    def witness(self,binding):
        def verify(request):
            actor=self.reviewer if request.headers["Authorization"]=="Bearer a.b.c" else self.operator
            return httpx.Response(200,json={"aud":"authenticated","role":"authenticated",
                                          "is_anonymous":False,"id":str(actor)})
        if self.real:
            reader = CheckpointReads(os.environ["NEXUS_SOCKET"])
            auth = AcceptanceIdentity(binding, "sb_publishable_relay", reader.membership,
                                      transport=httpx.MockTransport(reader.transport))
            bearer = Path(os.environ["NEXUS_TOKEN_FILE"]).read_text()
        else:
            auth=AcceptanceIdentity(binding,"sb_publishable_fixture",lambda w,s:
                CurrentMembership(w,s,True,"viewer",False),transport=httpx.MockTransport(verify))
            bearer = "a.b.c"
        exchange=self.exchange
        received=[]
        try:
            with TestClient(create_connected_view(auth,exchange)) as api:
                headers={"Authorization":"Bearer " + bearer}
                blocked={"Authorization":"Bearer j.k.l"}
                for phase in ("pre","post"):
                    prefix=f"/rehearsal/{self.sid}/{phase}"
                    pair=[]
                    for slot in ("off","on"):
                        endpoint=f"{prefix}/{slot}"
                        stop=monotonic()+25
                        while monotonic()<stop:
                            original=api.get(endpoint+"/originals",headers=headers)
                            if original.status_code==200: break
                            sleep(.025)
                        assert original.status_code==200
                        assert api.get(endpoint+"/originals",headers=blocked).status_code==403
                        assert api.post(endpoint+"/inspect",headers=blocked,json=original.headers["x-rehearsal-bundle"]).status_code==403
                        assert api.post(endpoint+"/inspect",headers=headers,json=original.headers["x-rehearsal-bundle"]).status_code==204
                        assert sha256(original.content).hexdigest()==original.headers["x-rehearsal-original"]
                        received.append(original.content)
                        pair.append(original.headers["x-rehearsal-original"])
                    ack=prefix+"/acknowledge"
                    assert api.post(ack,headers=blocked,json=pair).status_code==403
                    assert api.post(ack,headers=headers,json=pair[::-1]).status_code==403
                    assert api.post(ack,headers=headers,json=pair).status_code==204
                    assert api.post(ack,headers=headers,json=pair).status_code==403
            return received
        finally:
            auth.close()

def run_native_goal(monkeypatch, probe):
    installed.run_installed_sla_rescue(
        monkeypatch, interrupt=True, triggered=True, restart=False, review_probe=probe,
        dated_goal={"statement": "Rescue 3 tickets per week", "metricKey": "tickets_rescued",
                    "definitionConfirmed": True, "target": 3, "period": "week"},
    )
    assert probe.checked
    assert probe.post_payload is not None, "registered native bound path never reached post-action readback"


def isolated_probe(monkeypatch):
    assert os.environ["APP_ENV"] == "test"
    assert os.environ["NEXUS_COMBINED"] == "1"
    assert [i["ifname"] for i in json.loads(subprocess.check_output(["ip", "-j", "link"]))] == ["lo"]
    monkeypatch.setattr(installed, "ENVIRONMENT", "staging")
    return NativeProbe()


def close_probe(probe):
    if hasattr(probe, "observer"):
        probe.observer.close()
        probe.application.close()


def run_manual_native_witness(monkeypatch):
    """Dedicated QA entry point; never falls back to the CI-controlled witness."""
    if os.environ.get("NEXUS_TOKEN_FILE"):
        raise ValueError("manual witness must not receive a reviewer token")
    probe = isolated_probe(monkeypatch)
    probe.sid = UUID(os.environ["NEXUS_REVIEW_SESSION"])
    probe.operator = UUID(os.environ["NEXUS_OPERATOR_SUBJECT"])
    custodian = UUID(os.environ["NEXUS_CUSTODIAN_SUBJECT"])
    if len({probe.reviewer, probe.operator, custodian}) != 3:
        raise ValueError("reviewer, operator, and custodian must be separate")
    bind = Binding("qa", ACCEPTANCE_ORIGIN, ACCEPTANCE_ORIGIN, True, probe.reviewer,
                   probe.operator, custodian, probe.workspace, probe.sid)
    reads = CheckpointReads(os.environ["NEXUS_SOCKET"])

    def produce(exchange):
        probe.exchange = exchange
        run_native_goal(monkeypatch, probe)

    try:
        run_manual_session(binding=bind, auth_reads=reads,
                           directory=os.environ["NEXUS_WITNESS_DIRECTORY"], produce=produce)
    finally:
        close_probe(probe)


@requires_pg
def test_hosted_acceptance_identity_crosses_both_native_checkpoints(monkeypatch):
    probe = isolated_probe(monkeypatch)
    probe.exchange = ReviewExchange(probe.sid, probe.reviewer, 150)
    bind = Binding("qa", ACCEPTANCE_ORIGIN, ACCEPTANCE_ORIGIN, True, probe.reviewer, probe.operator,
                   uuid4(), probe.workspace, probe.sid)
    with ThreadPoolExecutor(max_workers=1) as worker:
        witness = worker.submit(probe.witness, bind)
        try:
            run_native_goal(monkeypatch, probe)
            assert witness.result(timeout=5) == [*probe.pre_frames, *probe.post_payload]
            probe.exchange.require_complete()
        finally:
            probe.exchange.close()
            close_probe(probe)
