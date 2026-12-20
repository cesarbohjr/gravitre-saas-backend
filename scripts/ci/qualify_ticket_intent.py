"""Disposable signed admission race. No product imports this script."""
import asyncio
import hashlib
import hmac
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest

from app.services.objective_decision_lineage import plan_decision_id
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


def signed_sender(monkeypatch, config):
    """Sign only the second synthetic event with the disposable config response."""
    send = []

    class LocalHTTP(fx.TestClient):
        def put(self, url, **kwargs):
            response = super().put(url, **kwargs)
            if url.endswith("/config") and response.status_code == 200:
                config[:] = [self.app.dependency_overrides[fx.goals.get_settings]()]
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


def install_guards(db):
    # Only the prior experiment's empty election relation. No trusted
    # staging table, projected plans, role changes or application grants.
    path = Path(__file__).parent
    spec = (path / "goal_intent_prototype.sql").read_text()
    begin = spec.index("CREATE TABLE intent_fixture.execution")
    table = spec[begin:spec.index(";", begin)+1]
    assert table.count("('bulk','single')") == 1
    db.execute("CREATE SCHEMA intent_fixture")
    db.execute(table.replace("('bulk','single')", "('bulk','single','ticket')"))
    db.execute((path / "ticket_intent_prototype.sql").read_text())


def election(db, claim):
    return db.execute("""SELECT actor::text, key_digest, request_digest, mode, selected
        FROM intent_fixture.execution WHERE org=%s AND workspace=%s AND goal=%s AND revision=%s""",
        (claim.org_id, claim.environment_id, claim.objective_id, claim.revision)).fetchall()


def assert_winner(db, bindings):
    queued = evidence(db, bindings)
    assert sorted(queued) == [FIRST]
    trigger, claim = bindings[FIRST]
    check_binding(db, trigger, claim)
    (actor, key, digest, mode, step), = election(db, claim)
    assert actor == trigger.actor and mode == "ticket"
    assert key == trigger.admission(claim)["idempotency_key"]
    assert digest == fx.admission._digest(claim.marker())
    assert step == dict(id=claim.run_id, event=queued[FIRST], workflow=trigger.event.workflow_id,
                        install=str(trigger.scope.installation_id), connector=fx.CONNECTOR,
                        version=db.execute("SELECT play_version FROM play_installations WHERE id=%s AND org_id=%s",
                            (trigger.scope.installation_id, fx.ORG)).fetchone()[0],
                        workflow_version=str(trigger.scope.version_id), play=fx.PLAY, index=0,
                        config_digest=trigger.config_digest)
    return queued[FIRST]


def no_work(db, claim):
    assert not db.execute("SELECT id FROM play_runs WHERE org_id=%s AND metadata->>'objective_id'=%s",
                          (claim.org_id, claim.objective_id)).fetchall()
    assert not db.execute("SELECT id FROM workflow_runs WHERE org_id=%s", (claim.org_id,)).fetchall()
    assert not db.execute("SELECT run_id FROM run_approvals WHERE org_id=%s", (claim.org_id,)).fetchall()
    assert not db.execute("SELECT 1 FROM write_invoke_idempotency WHERE org_id=%s",
                          (claim.org_id,)).fetchall()


@pytest.mark.parametrize("legacy_first", [False, True], ids=["transaction", "legacy_gap"])
def test_signed_ticket_election(monkeypatch, record_property, legacy_first):
    settings = []
    other = signed_sender(monkeypatch, settings)
    original = fx.admission.TicketTrigger.claim_event
    recover = fx.recover_admission
    ready, release = threading.Event(), threading.Event()
    bindings, receipts = {}, []
    conflicts = []

    class DownstreamFailure(Exception):
        pass

    class PendingVerified(Exception):
        """Stop this admission-only test before the fixture approves anything."""

    def race(pg, client, deliver, stage):
        assert stage == "admission"
        with connect(pg) as first, connect(pg) as second, connect(pg) as reader:
            assert len({db.info.backend_pid for db in (first, second, reader)}) == 3
            install_guards(reader)
            scenario = "restricted"

            def intercept(trigger, store, claim):
                event = trigger.event.event_id
                assert event in (FIRST, SECOND) and trigger.delivery is None
                db = first if event == FIRST else second
                check_binding(db, trigger, claim)
                bindings[event] = trigger, claim
                adapter = fx.InstalledClient(db, pg)
                if scenario == "restricted":
                    # Use exactly the signed payload. No security definer,
                    # RLS changes or synthetic privileges to make it succeed.
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        with db.transaction(force_rollback=True):
                            db.execute("SET LOCAL ROLE service_role")
                            assert db.execute("SELECT current_user").fetchone() == ("service_role",)
                            assert db.execute("""SELECT row_security_active('public.domain_event_outbox'),
                                has_table_privilege('public.domain_event_outbox','INSERT'),
                                has_schema_privilege('intent_fixture','USAGE')""").fetchone() == (True, True, False)
                            adapter.table("domain_event_outbox").upsert(trigger.admission(claim),
                                on_conflict="event_type,idempotency_key", ignore_duplicates=True).execute()
                    conflicts.append("restricted")
                    raise fx.admission.HTTPException(503, "restricted adapter unavailable")
                try:
                    if scenario == "receipt_gap":
                        # Original autocommit writer, stopped between the two service calls.
                        original(trigger, adapter, claim)
                        pytest.fail("simulated receipt outage did not interrupt legacy admission")
                    if scenario == "legacy":
                        # Current unmodified service call, autocommit outbox insert.
                        original(trigger, adapter, claim)
                        pytest.fail("legacy signed contender queued")
                    with db.transaction():
                        if scenario == "revoked":
                            # Revoke after signed API preflight, before queue admission.
                            reader.execute("UPDATE organization_members SET role='viewer' "
                                           "WHERE org_id=%s AND user_id=%s", (fx.ORG, fx.REQUESTER))
                        original(trigger, adapter, claim)
                        if scenario == "rollback":
                            assert_winner(db, bindings)
                            assert not evidence(reader, bindings) and not election(reader, claim)
                            no_work(reader, claim)
                            raise DownstreamFailure
                        if event == FIRST:
                            assert_winner(db, bindings)
                            ready.set()
                            assert release.wait(25)
                except DownstreamFailure:
                    conflicts.append("after_election")
                    raise fx.admission.HTTPException(503, "forced transaction rollback") from None
                except fx.admission.HTTPException as exc:
                    if scenario == "receipt_gap":
                        assert exc.detail == "Event receipt unavailable"
                        raise
                    cause = exc.__context__
                    assert exc.status_code == 503 and isinstance(cause, psycopg.Error)
                    assert cause.sqlstate == ("P0002" if scenario == "revoked" else "P7613"), (scenario, cause.sqlstate)
                    conflicts.append(scenario)
                    if scenario == "legacy":
                        raise
                    # Only the new test adapter maps the specific refusal.
                    raise fx.admission.HTTPException(409, "ticket intent conflict") from None
                raise fx.admission.HTTPException(503, "interrupted before Play insertion")

            with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
                patch.setattr(fx.admission.TicketTrigger, "claim_event", intercept)
                if legacy_first:
                    from app.services import event_triggered_runs as events

                    scenario = "receipt_gap"
                    with monkeypatch.context() as outage:
                        outage.setattr(events, "claim_webhook_event", lambda *_a, **_k: events.UNAVAILABLE)
                        assert deliver().status_code == 503
                    trigger, claim = bindings[FIRST]
                    expected = trigger.admission(claim)
                    (row,), = reader.execute("""SELECT to_jsonb(o) FROM domain_event_outbox o
                        WHERE org_id=%s AND event_type=%s AND idempotency_key=%s""",
                        (fx.ORG, fx.admission.ADMISSION, expected["idempotency_key"])).fetchall()
                    assert all(row[k] == v for k, v in expected.items()) and row["status"] == "pending"
                    intent, = election(reader, claim)
                    assert intent[4]["event"] == row["event_id"] and intent[4]["id"] == claim.run_id
                    receipts.append(row["event_id"])
                    scenario = "contender"
                    assert other().status_code == 409 and conflicts == ["contender"]
                    assert bindings[SECOND][1].run_id == claim.run_id
                    assert not evidence(reader, {SECOND: bindings[SECOND]})
                    assert election(reader, claim) == [intent]
                    assert not reader.execute("""SELECT 1 FROM webhook_event_receipts
                        WHERE org_id=%s AND provider='webhook' AND event_id=%s""",
                        (fx.ORG, FIRST + ":" + trigger.event.workflow_id)).fetchall()
                    no_work(reader, claim)
                    record_property("ticket_control", "legacy-first committed intent and queue before receipt, competing 409")
                    patch.undo()
                    with monkeypatch.context() as worker:
                        asyncio.run(verify_pickup(worker, pg, settings[0], deliver, stage))
                    pytest.fail("relay check did not stop at pending approval")

                for scenario, code in (("restricted", 503), ("revoked", 409), ("rollback", 503)):
                    try:
                        assert deliver().status_code == code
                    finally:
                        if scenario == "revoked":
                            reader.execute("UPDATE organization_members SET role='admin' "
                                           "WHERE org_id=%s AND user_id=%s", (fx.ORG, fx.REQUESTER))
                    claim = bindings[FIRST][1]
                    assert not evidence(reader, bindings) and not election(reader, claim)
                    no_work(reader, claim)
                assert conflicts == ["restricted", "revoked", "after_election"]
                record_property("ticket_control", "restricted role refused, late revocation refused, post-election rollback clean")
                scenario = "contender"
                a = pool.submit(deliver)
                try:
                    if not ready.wait(20):
                        pytest.fail(f"first event missed admission, HTTP {a.result(timeout=1).status_code}")
                    b = pool.submit(other)
                    until = time.monotonic() + 10
                    while not reader.execute("SELECT %s = ANY(pg_blocking_pids(%s))",
                            (first.info.backend_pid, second.info.backend_pid)).fetchone()[0]:
                        if b.done():
                            pytest.fail(f"contender did not wait, HTTP {b.result().status_code}")
                        assert time.monotonic() < until, "contender did not wait for admission"
                        time.sleep(.01)
                    assert not evidence(reader, bindings) and not election(reader, claim)
                    no_work(reader, claim)
                finally:
                    release.set()
                assert a.result(timeout=10).status_code == 503
                status = b.result(timeout=10).status_code
                scenario = "legacy"
                assert other().status_code == 503
                assert conflicts[-2:] == ["contender", "legacy"]
            assert set(bindings) == {FIRST, SECOND}
            left, right = bindings[FIRST][1], bindings[SECOND][1]
            assert left.run_id == right.run_id and left.revision == right.revision
            assert left.key_digest != right.key_digest
            no_work(reader, left)
            queued = evidence(reader, bindings)
            assert len(set(queued.values())) == len(queued)
            assert (sorted(queued), status) == ([FIRST], 409), "competing ticket queued for same revision and slot"
            receipts.append(assert_winner(reader, bindings))
            record_property("ticket_control", "observed lock wait, new 409 and legacy 503, one bound event and receipt, unlinked")

    async def verify_pickup(patch, pg, settings, send_again, stage):
        await recover(patch, pg, settings, send_again, stage)
        trigger, claim = bindings[FIRST]
        run = trigger.workflow_run_id(claim)
        with connect(pg) as reader:
            assert [assert_winner(reader, bindings)] == receipts
            assert reader.execute("""SELECT status, attempts, delivered_handlers FROM domain_event_outbox
                WHERE org_id=%s AND event_id=%s AND event_type=%s""",
                (claim.org_id, receipts[0], fx.admission.ADMISSION)).fetchall() == [
                    ("delivered", 2, [fx.admission.CONSUMER])]
            (meta, links, actor, installation), = reader.execute("""SELECT metadata, to_jsonb(workflow_run_ids),
                created_by::text, installation_id::text FROM play_runs WHERE org_id=%s AND id=%s""",
                (claim.org_id, claim.run_id)).fetchall()
            assert links == [run] and actor == claim.actor_id and installation == str(trigger.scope.installation_id)
            assert meta["objective_execution"] == claim.marker()
            assert meta["decision_id"] == plan_decision_id(org_id=fx.ORG, objective_id=claim.objective_id,
                revision_id=claim.revision, step_key=fx.PLAY)
            (state, version, definition), = reader.execute("""SELECT status, workflow_version_id::text,
                definition_snapshot FROM workflow_runs WHERE org_id=%s AND environment_id=%s AND id=%s
                AND workflow_id=%s AND triggered_by=%s""",
                (fx.ORG, fx.ENV_ID, run, trigger.event.workflow_id, fx.REQUESTER)).fetchall()
            assert state == "pending_approval" and version == str(trigger.scope.version_id)
            bound = definition["steps"][0]["config"]
            assert bound["connector_id"] == fx.CONNECTOR and bound["param_sources"]["ticket_id"] == "42"
            replay = send_again()
            assert replay.status_code == 200 and replay.json()["status"] == "duplicate"
            assert replay.json()["run_id"] == run
            assert [assert_winner(reader, bindings)] == receipts
            assert reader.execute("SELECT id::text FROM workflow_runs WHERE org_id=%s", (fx.ORG,)).fetchall() == [(run,)]
            assert not reader.execute("SELECT run_id FROM run_approvals WHERE org_id=%s", (fx.ORG,)).fetchall()
            assert not reader.execute("SELECT 1 FROM write_invoke_idempotency WHERE org_id=%s", (fx.ORG,)).fetchall()
            assert not reader.execute("SELECT 1 FROM fixture_source WHERE writes<>0").fetchall()
            record_property("ticket_control", "registered relay recovered original slot, approval pending, replay stable, zero writes")
            raise PendingVerified

    monkeypatch.setattr(fx, "interrupt_admission", race)
    monkeypatch.setattr(fx, "recover_admission", verify_pickup)
    with pytest.raises(PendingVerified):
        fx.run_installed_sla_rescue(monkeypatch, True, True, "admission")
