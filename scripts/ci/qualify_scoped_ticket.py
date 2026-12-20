"""Restricted ticket writer experiment in the installed Play's private PG cluster only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import threading
import time
from types import SimpleNamespace

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
import pytest

import qualify_ticket_intent as previous
from qualify_ticket_intent import FIRST, SECOND, fx, pack_definition  # noqa: F401

pytestmark = fx.requires_pg
SCHEMA = Path(__file__).with_name("scoped_ticket_fixture.sql")
GATE = "SELECT intent_fixture.admit(%s,%s,%s,%s)"
PICK = "SELECT intent_fixture.pick(%s,%s)"
SETTLE = "SELECT intent_fixture.settle(%s,%s,%s)"


def restricted(pg, role):
    assert role in ("qa_ingress", "qa_relay")
    db = psycopg.connect(host=pg.host, port=pg.port, user="postgres",
                         dbname="postgres", autocommit=True)
    db.execute("SET statement_timeout='15s'")
    db.execute(sql.SQL("SET SESSION AUTHORIZATION {}").format(sql.Identifier(role)))
    assert db.execute("SELECT current_user,session_user").fetchone() == (role, role)
    return db


def existing(db):
    return db.execute("""
        SELECT rolname,rolsuper,rolbypassrls,rolcanlogin,oid::int,
          ARRAY(SELECT (c.oid,priv,has_table_privilege(r.oid,c.oid,priv))::text
                FROM pg_class c CROSS JOIN unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) priv
                WHERE c.relnamespace='public'::regnamespace AND c.relkind='r'
                ORDER BY c.oid,priv)
        FROM pg_roles r WHERE rolname IN ('service_role','anon','authenticated') ORDER BY rolname
    """).fetchall()


def install(db):
    before = existing(db)
    assert len(before) == 3
    with db.transaction():
        previous.install_guards(db)
        db.execute(SCHEMA.read_text().replace("{tenant}", sql.Literal(fx.ORG).as_string(db)))
    assert before == existing(db)
    assert db.execute("""
        SELECT count(*) FROM pg_roles r WHERE rolname IN ('qa_gate','qa_ingress','qa_relay')
          AND NOT (rolcanlogin OR rolsuper OR rolbypassrls OR rolinherit OR rolcreaterole OR rolcreatedb)
          AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member=r.oid OR roleid=r.oid)
          AND NOT EXISTS (SELECT 1 FROM pg_class WHERE relowner=r.oid AND relkind='r')
    """).fetchone() == (3,)
    assert db.execute("""
        SELECT count(*) FROM pg_proc p WHERE pronamespace='intent_fixture'::regnamespace
          AND prosecdef AND proowner='qa_gate'::regrole AND proconfig=ARRAY['search_path=pg_catalog']
          AND NOT EXISTS (SELECT FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                          WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
    """).fetchone() == (3,)
    with db.transaction(force_rollback=True):
        db.execute("SET LOCAL ROLE qa_gate")
        for table in ("public.domain_event_outbox", "public.webhook_event_receipts", "intent_fixture.execution"):
            assert db.execute("SELECT row_security_active(%s::regclass)", (table,)).fetchone() == (True,)


def permissions(db, relay):
    assert db.execute("""
        SELECT proname FROM pg_proc WHERE pronamespace='intent_fixture'::regnamespace
          AND has_function_privilege(oid,'EXECUTE') ORDER BY 1
    """).fetchall() == ([("pick",), ("settle",)] if relay else [("admit",)])
    assert not db.execute("""
        SELECT relname FROM pg_class WHERE relnamespace IN ('public'::regnamespace,'intent_fixture'::regnamespace)
          AND relkind='r' AND (has_any_column_privilege(oid,'SELECT,INSERT,UPDATE')
                               OR has_table_privilege(oid,'DELETE,TRUNCATE'))
    """).fetchall()
    for table in ("public.domain_event_outbox", "public.webhook_event_receipts", "intent_fixture.execution"):
        for query in ("SELECT 1 FROM ", "INSERT INTO ", "DELETE FROM "):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with db.transaction(force_rollback=True):
                    db.execute(query + table + (" DEFAULT VALUES" if query.startswith("INSERT") else " WHERE false"))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("SELECT intent_fixture.admit(NULL,NULL,NULL,NULL)" if relay
                   else "SELECT intent_fixture.pick(NULL,NULL)")


def request(reader, trigger, claim):
    # Capture the signed server's expected bindings before introducing any drift.
    # The caller sends digests only. Never serialize the webhook configuration.
    previous.check_binding(reader, trigger, claim)
    scope = trigger.scope
    (cfg, fingerprint, steps, definition, version), = reader.execute("""
        SELECT w.webhook_config, encode(sha256(convert_to(w.webhook_config::text,'UTF8')),'hex'),
           encode(sha256(convert_to(p.proposed_steps::text,'UTF8')),'hex'),
           encode(sha256(convert_to(v.definition::text,'UTF8')),'hex'), i.play_version
          FROM workflow_defs w JOIN goal_plans p ON p.org_id=w.org_id
          JOIN workflow_versions v ON v.org_id=w.org_id AND v.workflow_id=w.id
          JOIN play_installations i ON i.org_id=w.org_id
         WHERE w.org_id=%s AND w.id=%s AND p.id=%s AND v.id=%s AND i.id=%s""",
        (trigger.org, trigger.event.workflow_id, claim.revision, scope.version_id, scope.installation_id)).fetchall()
    assert fx.admission._digest(cfg) == trigger.config_digest
    expected = dict(scope=scope.model_dump(mode="json"), actor=trigger.actor, run=claim.run_id,
                    config_digest=trigger.config_digest, claim_digest=fx.admission._digest(claim.marker()),
                    steps=steps, definition=definition, version=version, config_sql=fingerprint,
                    vendor=fx.VENDOR, account=fx.ACCOUNT)
    event = trigger.admission(claim)
    return (trigger.org, Jsonb(event["payload"]), event["idempotency_key"], Jsonb(expected))


def empty(reader, claim):
    previous.no_work(reader, claim)
    assert not previous.election(reader, claim)
    for table in ("domain_event_outbox", "webhook_event_receipts", "usage_tracking", "overage_usage"):
        assert reader.execute("SELECT count(*) FROM " + table + " WHERE org_id=%s", (fx.ORG,)).fetchone() == (0,)


def assert_refused(caller, params, code):
    with pytest.raises(psycopg.Error) as failure:
        with caller.transaction(force_rollback=True):
            caller.execute(GATE, params)
    assert failure.value.sqlstate == code


def controls(pg, reader, params, trigger, claim):
    with restricted(pg, "qa_ingress") as caller, restricted(pg, "qa_relay") as relay:
        permissions(caller, False)
        permissions(relay, True)
        # Same unmodified legacy writer and reduced role as the original refusal.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with reader.transaction(force_rollback=True):
                reader.execute("SET LOCAL ROLE service_role")
                assert reader.execute("SELECT row_security_active('domain_event_outbox'), "
                                      "has_table_privilege('domain_event_outbox','INSERT')").fetchone() == (True, True)
                fx.InstalledClient(reader, pg).table("domain_event_outbox").upsert(
                    trigger.admission(claim), on_conflict="event_type,idempotency_key", ignore_duplicates=True).execute()

        assert_refused(caller, (fx.OTHER_ORG, *params[1:]), "P7620")
        for relation, column, value, original, key, identity in [
            ("organization_members", "role", "viewer", "admin", "user_id", fx.REQUESTER),
            ("play_installations", "status", "paused", "active", "id", trigger.scope.installation_id),
            ("fixture_source", "account", "changed", fx.ACCOUNT, "connector", fx.CONNECTOR),
        ]:
            change = sql.SQL("UPDATE {} SET {}=%s WHERE {}=%s").format(
                *map(sql.Identifier, (relation, column, key)))
            reader.execute(change, (value, identity))
            try:
                assert_refused(caller, params, "P0002")
            finally:
                reader.execute(change, (original, identity))
        reader.execute("INSERT INTO webhook_event_receipts(org_id,provider,event_id) VALUES (%s,'webhook',%s)",
                       (fx.ORG, FIRST + ":" + trigger.event.workflow_id))
        assert_refused(caller, params, "P7624")
        reader.execute("DELETE FROM webhook_event_receipts WHERE org_id=%s AND provider='webhook' AND event_id=%s",
                       (fx.ORG, FIRST + ":" + trigger.event.workflow_id))
        # The exception is reachable only after the AFTER INSERT election.
        reader.execute("""
            CREATE FUNCTION intent_fixture.stop_receipt() RETURNS trigger
            LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
            BEGIN
                IF EXISTS (SELECT 1 FROM intent_fixture.execution e JOIN public.domain_event_outbox o
                           ON e.selected->>'event'=o.event_id::text AND e.org=o.org_id
                           WHERE e.org=NEW.org_id AND o.created_at=NEW.received_at)
                THEN RAISE SQLSTATE 'P7640'; END IF;
                RAISE SQLSTATE 'P7641';
            END $$;
            REVOKE ALL ON FUNCTION intent_fixture.stop_receipt() FROM PUBLIC;
            CREATE TRIGGER late_fault BEFORE INSERT ON public.webhook_event_receipts
              FOR EACH ROW EXECUTE FUNCTION intent_fixture.stop_receipt()
        """)
        assert_refused(caller, params, "P7640")
        reader.execute("DROP TRIGGER late_fault ON public.webhook_event_receipts")
        empty(reader, claim)
    lost = restricted(pg, "qa_ingress")
    try:
        lost.execute("BEGIN")
        assert lost.execute(GATE, params).fetchone()[0]
        empty(reader, claim)
    finally:
        lost.close()
    empty(reader, claim)


def check_lease(pg, reader, event):
    with restricted(pg, "qa_relay") as a, restricted(pg, "qa_relay") as b:
        worker = "same-worker"
        old = a.execute(PICK, (event, worker)).fetchone()[0]
        assert old["attempts"] == 1
        assert b.execute(PICK, (event, "other-worker")).fetchone() == (None,)
        old_key = old["lease_owner"]
        assert a.execute(SETTLE, (event, old_key, "check")).fetchone() == (True,)
        # Advance the disposable clock boundary only. Neither role can write the table.
        reader.execute("UPDATE domain_event_outbox SET lease_expires_at=clock_timestamp()-interval '1 second' "
                       "WHERE event_id=%s AND lease_owner=%s", (event, old_key))

        def stale():
            for op in ("check", "complete", "fail", "release"):
                assert a.execute(SETTLE, (event, old_key, op)).fetchone() == (False,)

        stale()
        new = b.execute(PICK, (event, worker)).fetchone()[0]
        assert new["id"] == old["id"] and new["attempts"] == 2
        assert new["lease_owner"].startswith(worker + ":") and new["lease_owner"] != old_key
        stale()
        assert b.execute(SETTLE, (event, new["lease_owner"], "check")).fetchone() == (True,)
        assert b.execute(SETTLE, (event, new["lease_owner"], "release")).fetchone() == (True,)
        assert reader.execute("SELECT status,attempts,lease_owner FROM domain_event_outbox "
                              "WHERE event_id=%s", (event,)).fetchone() == ("pending", 1, None)


def recover(patch, pg, settings, deliver, event):
    # Reuse the registered scheduler and handler. A token lives only for the
    # current synchronous tick, never looked up by worker ID on settlement.
    original_rpc = fx.InstalledClient.rpc
    original_tick = fx.domain_events.DomainEventRelay.run_once
    observed = []
    local = threading.local()

    def tick(self):
        with restricted(pg, "qa_relay") as connection:
            local.db, local.row = connection, None
            try:
                return original_tick(self)
            finally:
                local.db, local.row = None, None

    def invoke(client, name, args):
        if name not in {"claim_domain_events", "complete_domain_event", "fail_domain_event", "release_domain_event"}:
            return original_rpc(client, name, args)

        def execute():
            if name == "claim_domain_events":
                assert fx.admission.ADMISSION in args["p_event_types"]
                local.row = local.db.execute(PICK, (event, args["p_worker"])).fetchone()[0]
                return SimpleNamespace(data=[local.row] if local.row else [])
            op = name.split("_", 1)[0]
            assert local.row["id"] == args["p_id"]
            assert local.row["lease_owner"].startswith(args["p_worker"] + ":")
            if op == "complete":
                assert args["p_delivered_handlers"] == [fx.admission.CONSUMER]
            if op == "fail":
                assert args["p_error"].endswith("SLA Rescue admission not confirmed")
            ok, = local.db.execute(SETTLE, (event, local.row["lease_owner"], op)).fetchone()
            assert ok
            observed.append(op)
            return SimpleNamespace(data="pending" if op == "fail" else True)

        return SimpleNamespace(execute=execute)

    def confirm(trigger, store, claim):
        if trigger.delivery is None:
            trigger.require_metering(store)
            with previous.connect(pg) as reader, restricted(pg, "qa_ingress") as caller:
                assert_refused(caller, request(reader, trigger, claim), "P7623")
            observed.append("inflight refusal")
            raise fx.admission.HTTPException(409, "Already processing")
        row = trigger.delivery
        assert row == local.row and row["event_id"] == str(event)
        assert all(row[k] == v for k, v in trigger.admission(claim).items())
        trigger.require_metering(store)
        assert local.db.execute(SETTLE, (event, row["lease_owner"], "check")).fetchone() == (True,)
        observed.append("check")

    patch.setattr(fx.domain_events.DomainEventRelay, "run_once", tick)
    patch.setattr(fx.InstalledClient, "rpc", invoke)
    patch.setattr(fx.admission.TicketTrigger, "claim_event", confirm)
    asyncio.run(fx.recover_admission(patch, pg, settings, deliver, "admission"))
    assert observed == ["fail", "check", "inflight refusal", "complete"]


@contextmanager
def restricted_after_setup(pg, reader):
    install(reader)
    with restricted(pg, "qa_ingress") as first, restricted(pg, "qa_ingress") as second:
        assert len({c.info.backend_pid for c in (reader, first, second)}) == 3
        yield {FIRST: first, SECOND: second}


@pytest.mark.parametrize("winner", [FIRST, SECOND], ids=["recovery", "reacquire"])
def test_scoped_ticket(monkeypatch, record_property, winner):
    config = []
    other = previous.signed_sender(monkeypatch, config)
    ready, release = threading.Event(), threading.Event()
    bindings, params, result = {}, {}, {}

    class StopBeforeApproval(Exception):
        pass

    def record(label):
        record_property("ticket_control", label)

    def race(pg, client, deliver, stage):
        assert stage == "admission"
        loser = SECOND if winner == FIRST else FIRST
        send = {FIRST: deliver, SECOND: other}
        with previous.connect(pg) as reader, restricted_after_setup(pg, reader) as sessions:
            mode = "capture"

            def admit(trigger, store, claim):
                assert trigger.delivery is None
                trigger.require_metering(store)
                name = trigger.event.event_id
                bindings[name] = trigger, claim
                params[name] = request(reader, trigger, claim)
                if mode == "capture":
                    raise fx.admission.HTTPException(503, "Captured before admission")
                db = sessions[name]
                try:
                    with db.transaction():
                        result[name] = db.execute(GATE, params[name]).fetchone()[0]
                        if name == winner:
                            ready.set()
                            assert release.wait(25)
                except psycopg.Error as exc:
                    assert name == loser and exc.sqlstate == "P7613", exc.sqlstate
                    raise fx.admission.HTTPException(409, "Competing event refused") from None
                raise fx.admission.HTTPException(503, "Interrupted after commit")

            with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
                patch.setattr(fx.admission.TicketTrigger, "claim_event", admit)
                if winner == FIRST:
                    with monkeypatch.context() as unavailable:
                        unavailable.setattr("app.billing.service.get_plan_for_org",
                                            lambda *_: {"workflow_runs_included": 1})
                        unavailable.setattr("app.billing.service.atomic_workflow_metering_available", lambda *_: False)
                        response = deliver()
                        assert response.status_code == 503 and "Atomic usage" in response.json()["detail"]
                        assert not params
                    assert deliver().status_code == 503
                    trigger, claim = bindings[FIRST]
                    empty(reader, claim)
                    controls(pg, reader, params[FIRST], trigger, claim)
                    record("caller and relay EXECUTE only, legacy denied, held meter, scope and authority refusals")
                    record("uncertain receipt refused, verified post-election rollback and precommit disconnect")
                mode = "compete"
                a = pool.submit(send[winner])
                try:
                    if not ready.wait(15):
                        pytest.fail(f"first call did not reach commit barrier: {a.result(timeout=1).status_code}")
                    b = pool.submit(send[loser])
                    until = time.monotonic() + 10
                    while not reader.execute("SELECT %s=ANY(pg_blocking_pids(%s))",
                            (sessions[winner].info.backend_pid, sessions[loser].info.backend_pid)).fetchone()[0]:
                        if b.done():
                            pytest.fail(f"second call missed lock: {b.result().status_code}")
                        assert time.monotonic() < until
                        time.sleep(.01)
                    empty(reader, bindings[winner][1])
                finally:
                    release.set()
                assert a.result(timeout=10).status_code == 503
                assert b.result(timeout=10).status_code == 409
            # Both ingress sessions close at the end of this block. A new
            # session below must reproduce the committed identity independently.
            sessions[winner].close()
            event = result[winner]
            trigger, claim = bindings[winner]
            assert bindings[loser][1].run_id == claim.run_id
            assert bindings[loser][1].key_digest != claim.key_digest
            assert previous.evidence(reader, bindings) == {winner: str(event)}
            (elected,) = previous.election(reader, claim)
            assert elected[4]["event"] == str(event) and elected[4]["id"] == claim.run_id
            assert elected[0] == fx.REQUESTER and elected[4]["connector"] == fx.CONNECTOR
            previous.no_work(reader, claim)
            with restricted(pg, "qa_ingress") as retry:
                assert retry.execute(GATE, params[winner]).fetchone() == (event,)
                # Same event and key, other real ticket in this fixture.
                body = trigger.admission(claim)["payload"]
                changed = {**body, "event": {**body["event"], "ticket_id": "43" if winner == FIRST else "42"}}
                assert_refused(retry, (fx.ORG, Jsonb(changed), *params[winner][2:]), "P7623")
            assert previous.evidence(reader, bindings) == {winner: str(event)}
            record("two signed contenders blocked in SQL, one intent, one exact receipt and event after reconnect")
            if winner == SECOND:
                check_lease(pg, reader, event)
                previous.no_work(reader, claim)
                record("expired and same-worker superseded tokens refused for check, complete, fail and release")
            else:
                with monkeypatch.context() as worker:
                    recover(worker, pg, config[0], deliver, event)
                with previous.connect(pg) as fresh:
                    run = trigger.workflow_run_id(claim)
                    assert previous.assert_winner(fresh, bindings) == str(event)
                    assert fresh.execute("SELECT status,attempts,delivered_handlers FROM domain_event_outbox "
                                         "WHERE event_id=%s", (event,)).fetchall() == [
                                             ("delivered", 2, [fx.admission.CONSUMER])]
                    assert fresh.execute("SELECT status FROM workflow_runs WHERE org_id=%s AND id=%s",
                                         (fx.ORG, run)).fetchall() == [("pending_approval",)]
                    initial = fx.read_creation(fresh, run, trigger.event.workflow_id, legacy=False, metered=False)
                    replay = deliver()
                    assert replay.status_code == 200 and replay.json()["status"] == "duplicate"
                    assert replay.json()["run_id"] == run
                    assert fx.read_creation(fresh, run, trigger.event.workflow_id, legacy=False, metered=False) == initial
                    assert previous.assert_winner(fresh, bindings) == str(event)
                    for table in ("run_approvals", "write_invoke_idempotency"):
                        assert not fresh.execute("SELECT 1 FROM " + table + " WHERE org_id=%s", (fx.ORG,)).fetchall()
                    assert not fresh.execute("SELECT 1 FROM fixture_source WHERE writes<>0").fetchall()
                record("registered relay failed on revocation then resumed to pending, one run-keyed usage, replay stable")
            raise StopBeforeApproval

    monkeypatch.setattr(fx, "interrupt_admission", race)
    with pytest.raises(StopBeforeApproval):
        fx.run_installed_sla_rescue(monkeypatch, True, True, "admission")
