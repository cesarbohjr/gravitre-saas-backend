"""Disposable transaction boundary around the installed ticket handler only.

This uses a single local PostgreSQL connection per delivery. It does not
provide a PostgREST transaction, runtime role or deployment contract.
"""
from concurrent.futures import ThreadPoolExecutor
import threading
from contextlib import ExitStack
from functools import wraps
import time
from types import SimpleNamespace

import pytest
import psycopg
from tests.db.test_goal_environment_handoff_pg import Query
from psycopg.types.json import Jsonb

import qualify_ticket_workflow_takeover as red
from qualify_ticket_intent import connect, fx, pack_definition  # noqa: F401

pytestmark = fx.requires_pg


class Refused(Exception):
    pass


class LostAck(Exception):
    pass


def demand(ok):
    if not ok:
        raise Refused


def guard(db, delivery):
    # Scope the lock to the exact generation returned by claim_domain_events.
    # A worker name alone is reusable. Never wait on accounting before this lock.
    return db.execute("""SELECT 1 FROM domain_event_outbox
        WHERE id=%s AND event_id=%s AND org_id=%s AND event_type=%s AND payload=%s
          AND status='processing' AND lease_owner=%s AND attempts=%s
          AND lease_expires_at>clock_timestamp() FOR UPDATE""",
        (delivery["id"], delivery["event_id"], delivery["org_id"], fx.admission.ADMISSION,
         Jsonb(delivery["payload"]), delivery["lease_owner"], delivery["attempts"])).fetchall() == [(1,)]


def lock_scope(client, trigger, claim, expected):
    db = client.db
    delivery = trigger.delivery
    demand(guard(db, delivery))
    demand(all(delivery.get(k) == v for k, v in trigger.admission(claim).items()))
    demand(db.execute("""SELECT 1 FROM webhook_event_receipts r JOIN domain_event_outbox e
        ON e.org_id=r.org_id AND e.created_at=r.received_at WHERE e.event_id=%s
        AND r.provider='webhook' AND r.event_id=%s FOR SHARE OF r""",
        (delivery["event_id"], trigger.event.event_id + ":" + trigger.event.workflow_id)).fetchall() == [(1,)])
    demand(db.execute("""SELECT 1 FROM play_runs WHERE org_id=%s AND id=%s AND created_by=%s
        AND installation_id=%s AND status='running' AND cardinality(workflow_run_ids)=0
        AND metadata->>'ticket_workflow_run_id'=%s FOR UPDATE""",
        (trigger.org, claim.run_id, trigger.actor, trigger.scope.installation_id,
         trigger.workflow_run_id(claim))).fetchall() == [(1,)])
    trigger.require_reservation(client, claim, expected)
    demand(db.execute("""SELECT 1 FROM organization_members m JOIN environments e ON e.org_id=m.org_id
        JOIN play_installations i ON i.org_id=m.org_id AND i.environment_name=e.name
        WHERE m.org_id=%s AND m.user_id=%s AND m.role IN ('admin','owner') AND e.id=%s AND e.is_active
          AND i.id=%s AND i.status='active' AND i.play_key=%s AND i.operating_mode='ACT WITH APPROVAL'
        FOR SHARE OF m,e,i""", (trigger.org, trigger.actor, claim.environment_id,
                                trigger.scope.installation_id, fx.admission.PLAY)).fetchall() == [(1,)])
    demand(db.execute("""SELECT 1 FROM workflow_active_versions WHERE workflow_id=%s AND org_id=%s
        AND environment=%s AND active_version_id=%s FOR SHARE""",
        (trigger.event.workflow_id, trigger.org, trigger.scope.environment,
         trigger.scope.version_id)).fetchall() == [(1,)])
    demand(db.execute("""SELECT 1 FROM connectors WHERE id=%s AND org_id=%s AND environment=%s
        AND status='active' AND deleted_at IS NULL FOR SHARE""",
        (trigger.scope.connector_id, trigger.org, trigger.scope.environment)).fetchall() == [(1,)])
    demand(guard(db, delivery))


def install(patch, mode, seen, inserted, proceed, notes):
    local = threading.local()
    relay = fx.domain_events.DomainEventRelay
    dispatch = relay._dispatch
    cls = fx.admission.TicketTrigger
    require, create, record = cls.require_reservation, fx.workflows.create_execute_run, cls.record_creation
    rpc = fx.InstalledClient.rpc
    read = Query.execute

    def isolated_read(query):
        # The installed adapter normally uses autocommit. Preserve the
        # caller's optional-read error boundary within the outer transaction.
        # All errors propagate. No reservation, accounting or other DML is retried.
        if query.operation != "select" or query.db is not getattr(local, "db", None):
            return read(query)
        try:
            with query.db.transaction():
                return read(query)
        except psycopg.Error as exc:
            name = query.table.as_string(query.db).strip('"')
            if name not in {"organizations", "organization_members", "workflows", "workflow_runs",
                            "workflow_versions", "goals", "play_runs", "connectors", "agents",
                            "goal_plans", "play_installations", "operators", "environments"}:
                name = "other"
            code = exc.sqlstate if exc.sqlstate in {"42703", "42P01", "42883", "22P02", "25P02"} else "other"
            client_notes = getattr(local, "notes", None)
            if client_notes is not None:
                client_notes.add(f"read {name} {code}")
            raise

    patch.setattr(Query, "execute", isolated_read)

    def begin(db):
        if local.db is None:
            local.stack.enter_context(db.transaction())
            local.db = db
        demand(local.db is db)

    def trace(fn, stage):
        @wraps(fn)
        def call(*args, **kwargs):
            try:
                value = fn(*args, **kwargs)
            except Exception as exc:
                kind = type(exc).__name__
                if kind not in {"Refused", "HTTPException", "TypeError", "AttributeError",
                                "UndefinedColumn", "UndefinedTable", "InFailedSqlTransaction",
                                "KeyError", "InvalidTextRepresentation", "UniqueViolation"}:
                    kind = "other"
                tb = exc.__traceback__
                while tb.tb_next:
                    tb = tb.tb_next
                notes.add(f"{stage} {kind} line {tb.tb_lineno}")
                raise
            notes.add(stage)
            return value
        return call

    def reservation(trigger, client, claim, expected):
        require(trigger, client, claim, expected)
        if trigger.delivery is not None:
            local.binding = client, trigger, claim, expected

    def before_create(*args, **kwargs):
        binding = local.binding
        client, trigger, claim, _ = binding
        demand(kwargs["client"] is client and kwargs["ticket_run_id"] == trigger.workflow_run_id(claim))
        demand(kwargs["workflow_version_id"] == str(trigger.scope.version_id))
        begin(client.db)
        if not guard(client.db, trigger.delivery):
            seen.append("stale-before-insert")
            raise Refused
        lock_scope(*binding)
        return create(*args, **kwargs)

    reconnect = cls.reconnect

    def reconnect_locked(trigger, client, claim, **kwargs):
        if trigger.delivery is not None and client.db.execute(
                "SELECT 1 FROM workflow_runs WHERE org_id=%s AND id=%s",
                (trigger.org, trigger.workflow_run_id(claim))).fetchone():
            begin(client.db)
            lock_scope(*local.binding)
        return reconnect(trigger, client, claim, **kwargs)

    patch.setattr(cls, "reconnect", trace(reconnect_locked, "reconnect"))

    def before_charge(trigger, client, run_id, plan, floor):
        demand(client is local.binding[0] and trigger is local.binding[1])
        demand(run_id == trigger.workflow_run_id(local.binding[2]))
        if mode == "between" and trigger.delivery["attempts"] == 1:
            demand(red.effects(client.db)[:5] == (1, 0, 0, 0, 0))
            inserted.set()
            demand(proceed.wait(35))
        if not guard(client.db, trigger.delivery):
            seen.append("expired-before-charge")
            raise Refused
        demand(plan["workflow_runs_included"] == 1)
        record(trigger, client, run_id, plan, floor)

    def atomic(self, delivery):
        if delivery["event_type"] != fx.admission.ADMISSION:
            return dispatch(self, delivery)
        client = self._client
        db = client.db
        local.binding = None
        local.db, local.notes = None, set()
        client.fixture_delivery = delivery
        try:
            # Keep registered admission reads outside the transaction. Start
            # immediately before creation or reconnect, retain through link.
            with ExitStack() as stack:
                local.stack = stack
                done, error = dispatch(self, delivery)
                demand(error is None and done == [fx.admission.CONSUMER])
                begin(db)  # read-only duplicate also validates before settling
                demand(guard(db, delivery))
                # A successful linked duplicate can be read-only. In either
                # case refuse settlement until the original linkage is durable.
                demand(db.execute("""SELECT 1 FROM play_runs p JOIN workflow_runs w ON w.id=p.workflow_run_ids[1]
                    WHERE p.id=%s AND p.org_id=%s AND p.created_by=%s AND cardinality(p.workflow_run_ids)=1
                    AND p.metadata->>'ticket_workflow_run_id'=w.id::text AND w.status='pending_approval'
                    AND p.status='awaiting_approval' AND w.org_id=p.org_id""",
                    (delivery["payload"]["play_run_id"], delivery["org_id"],
                     delivery["payload"]["actor"])).fetchall() == [(1,)])
                demand(db.execute("""SELECT 1 FROM play_runs p JOIN approvals a ON a.run_id=p.workflow_run_ids[1]
                    JOIN usage_tracking u ON u.source_id=p.workflow_run_ids[1]::text AND u.org_id=p.org_id
                    JOIN overage_usage o ON o.org_id=p.org_id AND o.idempotency_key=u.idempotency_key || ':overage'
                    JOIN notifications n ON n.entity_id::text=a.run_id::text AND n.org_id=p.org_id
                    WHERE p.id=%s AND p.org_id=%s AND a.org_id=p.org_id AND a.status='pending'
                      AND n.type='approval_needed' AND u.source='workflow_run' AND u.quantity=1 AND o.quantity=1""",
                    (delivery["payload"]["play_run_id"], delivery["org_id"])).fetchall() == [(1,)])
                demand(guard(db, delivery))
        except Refused as exc:
            notes.add(f"rollback line {exc.__traceback__.tb_lineno}")
            return [], "lease or admission not confirmed"
        finally:
            if local.notes:
                notes.update(local.notes)
            local.db = None
        if mode == "lost" and delivery["attempts"] == 1:
            raise LostAck
        return done, None

    def fenced_rpc(client, name, args):
        op = rpc(client, name, args)
        if name not in {"complete_domain_event", "fail_domain_event", "release_domain_event"}:
            return op

        def execute():
            with client.db.transaction():
                event = client.fixture_delivery
                if args["p_id"] != event["id"] or not guard(client.db, event):
                    return SimpleNamespace(data=False)
                return op.execute()

        return SimpleNamespace(execute=execute)

    patch.setattr(relay, "_dispatch", trace(atomic, "dispatch"))
    patch.setattr(cls, "require_reservation", trace(reservation, "reservation"))
    patch.setattr(fx.workflows, "create_execute_run", trace(before_create, "insert"))
    patch.setattr(cls, "record_creation", trace(before_charge, "charge"))
    patch.setattr(fx.InstalledClient, "rpc", fenced_rpc)

def checkpoint(patch, pg, settings, replay, record, mode, inserted, proceed):
    local = threading.local()
    patch.setattr("app.config.get_settings", lambda: settings)
    fx.admission.register_ticket_admission_handler()
    for module, name in [(fx.plays, "get_supabase_client"), (fx.workflows, "get_supabase_client"),
                         (fx.hooks, "get_supabase_client"), (fx.goals, "shared_service_client")]:
        previous = getattr(module, name)

        def service(*a, original=previous, **kw):
            return local.store if hasattr(local, "store") else original(*a, **kw)

        patch.setattr(module, name, service)

    def tick():
        with connect(pg) as db:
            local.store = fx.InstalledClient(db, pg)
            local.store.scans = []
            relay = fx.domain_events.DomainEventRelay(local.store, worker_id="same-worker",
                                                       batch_size=1, lease_seconds=10)
            return relay.run_once()

    with ThreadPoolExecutor(max_workers=2) as pool, connect(pg) as db:
        original = red.reservation(db)
        event = original[2]
        earlier = None
        old = pool.submit(tick)
        if mode == "between":
            try:
                assert inserted.wait(18), old.result(timeout=1).as_dict()
                assert red.effects(db) == (0,) * 9
                # Real expiry. An overlapping claim must skip the locked event.
                limit = time.monotonic() + 15
                while db.execute("""SELECT lease_expires_at>clock_timestamp() FROM domain_event_outbox
                    WHERE event_id=%s AND status='processing' AND attempts=1""", (event,)).fetchone() == (True,):
                    assert time.monotonic() < limit
                    time.sleep(0.1)
                assert pool.submit(tick).result(timeout=5).claimed == 0
                assert red.effects(db) == (0,) * 9
            finally:
                proceed.set()
            assert old.result(timeout=8).lease_lost == 1
            assert red.effects(db) == (0,) * 9
            assert db.execute("SELECT count(*) FROM runs").fetchone() == (0,)
            record("uncommitted insert invisible, competing claim skipped lock, expiry before charge rolled back")
        else:
            with pytest.raises(LostAck):
                result = old.result(timeout=20)
                pytest.fail(f"lost ack not reached, retry count {result.retried}")
            assert db.execute("""SELECT status,attempts,delivered_handlers FROM domain_event_outbox
                WHERE event_id=%s""", (event,)).fetchone() == ("processing", 1, [])
            earlier = fx.read_creation(db, original[1], original[3], legacy=False, metered=True)
            assert db.execute("""UPDATE domain_event_outbox SET lease_expires_at=clock_timestamp()-interval '1 second'
                WHERE event_id=%s AND status='processing' AND attempts=1""", (event,)).rowcount == 1
            record("committed workflow, link and metering pair survived lost acknowledgement before settlement")
        assert red.reservation(db) == original
        current = pool.submit(tick).result(timeout=20)
        assert (current.claimed, current.delivered, current.errors) == (1, 1, [])
    with connect(pg) as reader:
        ids = red.pending(reader, original)
        assert earlier is None or earlier == ids[2]
        record("same worker name generation two, one linked sealed pending workflow and one exact usage/overage pair")
    duplicate = replay()
    assert duplicate.status_code == 200 and duplicate.json()["status"] == "duplicate"
    with connect(pg) as reader:
        assert red.pending(reader, original) == ids
        record("signed replay stable, no approval vote, sibling or ticket write")


@pytest.mark.parametrize("mode", ["resumed", "between", "lost"])
def test_lease_transaction(monkeypatch, record_property, mode):
    seen = []
    inserted, proceed = threading.Event(), threading.Event()
    notes = set()
    install(monkeypatch, mode, seen, inserted, proceed, notes)
    if mode != "resumed":
        def run(patch, pg, settings, replay, abandon, record):
            checkpoint(patch, pg, settings, replay, record, mode, inserted, proceed)
        monkeypatch.setattr(red, "overlap", run)

    # Reuse the untouched regression. In resumed mode the original barrier
    # and assertions are identical, only the transactional adapter changes.
    try:
        red.test_registered_takeover(monkeypatch, record_property, "resumed")
    finally:
        for note in sorted(notes):
            record_property("adapter", note)
    assert seen == {"resumed": ["stale-before-insert"], "between": ["expired-before-charge"],
                    "lost": []}[mode]
