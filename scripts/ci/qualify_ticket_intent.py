"""Disposable signed admission race. No product imports this script."""
import hashlib
import hmac
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from tests.db import test_installed_sla_rescue_pg as fx
from tests.db.test_installed_sla_rescue_pg import pack_definition  # noqa: F401

pytestmark = fx.requires_pg
FIRST, SECOND = "threshold-1", "threshold-2"


def connect(pg):
    db = psycopg.connect(host=pg.host, port=pg.port, user="postgres",
                         dbname="postgres", autocommit=True)
    db.execute("SET request.jwt.claim.role='service_role'")
    db.execute("SET statement_timeout='15s'")
    return db


def signed_sender(monkeypatch):
    """Sign only the second synthetic event with the disposable config response."""
    send = []

    class LocalHTTP(fx.TestClient):
        def put(self, url, **kwargs):
            response = super().put(url, **kwargs)
            if url.endswith("/config") and response.status_code == 200:
                path = url.removesuffix("/config")
                key = response.json()["secret"].encode()

                def other():
                    raw = json.dumps(dict(workflow_id=path.rsplit("/", 1)[1], event_id=SECOND,
                                          ticket_id="43", sla_minutes_remaining=60)).encode()
                    stamp = str(int(time.time()))
                    signature = hmac.new(key, stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
                    return self.post(path, content=raw, headers={"Content-Type": "application/json",
                        "X-Gravitre-Timestamp": stamp, "X-Gravitre-Signature": signature,
                        "X-Gravitre-Event-Id": SECOND})

                send[:] = [other]
            return response

    monkeypatch.setattr(fx, "TestClient", LocalHTTP)
    return lambda: send[0]()


def check_binding(db, trigger, claim):
    scope = trigger.scope
    assert trigger.org == claim.org_id == fx.ORG
    assert trigger.actor == claim.actor_id == fx.REQUESTER
    assert claim.objective_id == str(scope.objective_id)
    assert claim.revision == str(scope.revision_id)
    assert claim.environment_id == str(scope.environment_id) == fx.ENV_ID
    assert str(scope.connector_id) == fx.CONNECTOR and claim.index == 0
    (steps, config), = db.execute("""
        SELECT p.proposed_steps, w.webhook_config FROM goal_plans p
        JOIN workflow_defs w ON w.org_id=p.org_id
        WHERE p.org_id=%s AND p.goal_id=%s AND p.id=%s AND w.id=%s""",
        (fx.ORG, claim.objective_id, claim.revision, trigger.event.workflow_id)).fetchall()
    assert config["sla_rescue"] == scope.model_dump(mode="json")
    assert config["configured_by"] == trigger.actor and fx.admission._digest(config) == trigger.config_digest
    step, = [s for s in steps if s["playKey"] == fx.PLAY]
    assert step["status"] == "ready" and step["capabilityActions"] == fx.ACTIONS
    assert {"approval": "always", "capability": "support.ticket.update"} in step["approvals"]


def evidence(db, bindings):
    queued = {}
    for event, (trigger, claim) in bindings.items():
        expected = trigger.admission(claim)
        rows = db.execute("""SELECT to_jsonb(o) FROM domain_event_outbox o
            WHERE org_id=%s AND event_type=%s AND idempotency_key=%s""",
            (claim.org_id, fx.admission.ADMISSION, expected["idempotency_key"])).fetchall()
        receipts = db.execute("""SELECT to_jsonb(r)->>'received_at' FROM webhook_event_receipts r
            WHERE org_id=%s AND provider='webhook' AND event_id=%s""",
            (claim.org_id, event + ":" + trigger.event.workflow_id)).fetchall()
        if rows:
            (row,), = rows
            assert all(row[k] == v for k, v in expected.items())
            assert receipts == [(row["created_at"],)]
            queued[event] = row["event_id"]
        else:
            assert not receipts
    return queued


def test_signed_ticket_election(monkeypatch):
    other = signed_sender(monkeypatch)
    original = fx.admission.TicketTrigger.claim_event
    ready, release = threading.Event(), threading.Event()
    bindings = {}

    def race(pg, client, deliver, stage):
        assert stage == "admission"
        with connect(pg) as first, connect(pg) as second, connect(pg) as reader:
            assert len({db.info.backend_pid for db in (first, second, reader)}) == 3

            def intercept(trigger, store, claim):
                event = trigger.event.event_id
                assert event in (FIRST, SECOND) and trigger.delivery is None
                db = first if event == FIRST else second
                check_binding(db, trigger, claim)
                bindings[event] = trigger, claim
                original(trigger, fx.InstalledClient(db, pg), claim)
                if event == FIRST:
                    ready.set()
                    assert release.wait(25)
                raise fx.admission.HTTPException(503, "interrupted before Play insertion")

            with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
                patch.setattr(fx.admission.TicketTrigger, "claim_event", intercept)
                a = pool.submit(deliver)
                try:
                    if not ready.wait(20):
                        pytest.fail(f"first event missed admission, HTTP {a.result(timeout=1).status_code}")
                    b = pool.submit(other)
                    status = b.result(timeout=20).status_code
                finally:
                    release.set()
                assert a.result(timeout=10).status_code == 503
            assert set(bindings) == {FIRST, SECOND}
            left, right = bindings[FIRST][1], bindings[SECOND][1]
            assert left.run_id == right.run_id and left.revision == right.revision
            assert left.key_digest != right.key_digest
            assert reader.execute("SELECT id FROM play_runs WHERE id=%s", (left.run_id,)).fetchall() == []
            assert reader.execute("SELECT id FROM workflow_runs WHERE org_id=%s", (left.org_id,)).fetchall() == []
            queued = evidence(reader, bindings)
            assert len(set(queued.values())) == len(queued)
            assert (sorted(queued), status) == ([FIRST], 409), "competing ticket queued for same revision and slot"

    monkeypatch.setattr(fx, "interrupt_admission", race)
    fx.run_installed_sla_rescue(monkeypatch, True, True, "admission")
