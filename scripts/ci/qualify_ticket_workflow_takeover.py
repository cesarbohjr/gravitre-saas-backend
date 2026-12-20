"""Signed disposable SLA Rescue. Pause after reservation, before workflow creation."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from qualify_ticket_intent import connect, fx, pack_definition  # noqa: F401

pytestmark = fx.requires_pg


class CheckedBeforeApproval(Exception):
    """Stop before the installed fixture would submit an approval."""


def reservation(db):
    (row,) = db.execute("""
        SELECT p.id::text, p.metadata->>'ticket_workflow_run_id', e.event_id,
               e.aggregate_id::text, e.payload->>'actor', p.created_by::text
          FROM play_runs p JOIN domain_event_outbox e
            ON e.org_id=p.org_id AND e.payload->>'play_run_id'=p.id::text
         WHERE e.event_type=%s AND p.org_id=%s AND p.trigger_type='webhook'
    """, (fx.admission.ADMISSION, fx.ORG)).fetchall()
    assert row[0] and row[1] and row[4:] == (fx.REQUESTER, fx.REQUESTER)
    assert db.execute("SELECT org_id::text,provider,event_id FROM webhook_event_receipts").fetchall() == [
        (fx.ORG, "webhook", "threshold-1:" + row[3])]
    return row[:4]


def effects(db):
    return db.execute("""
        SELECT (SELECT count(*) FROM workflow_runs),
               (SELECT count(*) FROM play_runs WHERE cardinality(workflow_run_ids)>0),
               (SELECT count(*) FROM approvals),
               (SELECT count(*) FROM usage_tracking WHERE idempotency_key IS DISTINCT FROM 'fixture-prior-run'),
               (SELECT count(*) FROM overage_usage),
               (SELECT count(*) FROM notifications WHERE type='approval_needed'),
               (SELECT count(*) FROM workflow_steps),
               (SELECT count(*) FROM audit_events WHERE action LIKE 'workflow.execute.%'),
               (SELECT count(*) FROM audit_logs WHERE action LIKE 'workflow.execute.%')
    """).fetchone()


def pending(db, original):
    play, run, event, workflow = original
    assert reservation(db) == original
    assert db.execute("SELECT id::text,status,to_jsonb(workflow_run_ids) FROM play_runs").fetchall() == [
        (play, "awaiting_approval", [run])]
    assert db.execute("""SELECT event_id,status,attempts,delivered_handlers FROM domain_event_outbox
                         WHERE event_type=%s""", (fx.admission.ADMISSION,)).fetchall() == [
        (event, "delivered", 2, [fx.admission.CONSUMER])]
    (row,) = db.execute("""SELECT id::text,workflow_id::text,status,trigger_type,triggered_by::text,
                                 parameters,definition_snapshot FROM workflow_runs""").fetchall()
    assert row[:5] == (run, workflow, "pending_approval", "webhook", fx.REQUESTER)
    assert row[5]["_core_objective_environment"] == fx.ENV_ID
    binding = row[6]["steps"][0]["config"]
    assert (binding["connector_id"], binding["param_sources"]["ticket_id"]) == (fx.CONNECTOR, "42")
    (approval,) = db.execute("SELECT id,run_id::text,status,requested_by::text,context FROM approvals").fetchall()
    assert approval[1:4] == (run, "pending", fx.REQUESTER)
    assert approval[4]["parameters"][fx.APPROVAL_SCOPE_KEY] == row[5][fx.APPROVAL_SCOPE_KEY]
    (notice,) = db.execute("""SELECT id,entity_id::text FROM notifications
                              WHERE type='approval_needed'""").fetchall()
    assert notice[1] == run
    assert db.execute("SELECT id::text,approval_status FROM runs").fetchall() == [(run, "pending")]
    assert db.execute("SELECT count(*) FROM run_approvals").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM fixture_source WHERE writes<>0").fetchone() == (0,)
    assert effects(db) == (1, 1, 1, 1, 1, 1, len(row[6]["steps"]), 2, 2)
    return approval[0], notice[0], fx.read_creation(db, run, workflow, legacy=False, metered=True)


def overlap(patch, pg, settings, replay, abandon, record):
    # The two workers use separate disposable connections. Only the clock and
    # scheduling change. The registered handler, SQL claim and settlement run.
    local = threading.local()
    ready, resume, claimed, consume = (threading.Event() for _ in range(4))
    fx.admission.register_ticket_admission_handler()
    patch.setattr("app.config.get_settings", lambda: settings)
    for module, attr in [(fx.plays, "get_supabase_client"), (fx.workflows, "get_supabase_client"),
                         (fx.hooks, "get_supabase_client"), (fx.goals, "shared_service_client")]:
        previous = getattr(module, attr)

        def service(*args, original=previous, **kwargs):
            return local.store if hasattr(local, "store") else original(*args, **kwargs)

        patch.setattr(module, attr, service)

    create = fx.workflows.create_execute_run

    def before_insert(*args, **kwargs):
        if local.name == "first":
            ready.set()
            assert resume.wait(35)
            if abandon:
                raise ConnectionError("fixture abandoned before insert")
        return create(*args, **kwargs)

    patch.setattr(fx.workflows, "create_execute_run", before_insert)
    relay = fx.domain_events.DomainEventRelay
    dispatch = relay._dispatch

    def after_claim(self, event):
        if self.worker_id == "second":
            claimed.set()
            assert consume.wait(45)
        return dispatch(self, event)

    patch.setattr(relay, "_dispatch", after_claim)

    def tick(name):
        with connect(pg) as connection:
            local.name = name
            local.store = fx.InstalledClient(connection, pg)
            local.store.scans = []
            return relay(local.store, worker_id=name, batch_size=1, lease_seconds=120).run_once()

    with connect(pg) as db, ThreadPoolExecutor(max_workers=2) as pool:
        original = reservation(db)
        event = original[2]

        def lease():
            return db.execute("""SELECT status,lease_owner,attempts,lease_expires_at>clock_timestamp()
                                 FROM domain_event_outbox WHERE event_id=%s""", (event,)).fetchone()

        assert db.execute("SELECT status,workflow_run_ids FROM play_runs").fetchall() == [("running", [])]
        assert db.execute("SELECT idempotency_key FROM usage_tracking").fetchall() == [("fixture-prior-run",)]
        assert db.execute("""UPDATE domain_event_outbox SET available_at=now()
                            WHERE event_id=%s AND status='pending' AND attempts=0""", (event,)).rowcount == 1
        try:
            first = pool.submit(tick, "first")
            assert ready.wait(20), first.result(timeout=1).as_dict()
            assert lease() == ("processing", "first", 1, True)
            assert effects(db) == (0,) * 9
            assert db.execute("""UPDATE domain_event_outbox SET lease_expires_at=clock_timestamp()-interval '1 second'
                                 WHERE event_id=%s AND lease_owner='first'""", (event,)).rowcount == 1
            second = pool.submit(tick, "second")
            assert claimed.wait(20), second.result(timeout=1).as_dict()
            assert lease() == ("processing", "second", 2, True)
            assert effects(db) == (0,) * 9
            resume.set()
            old = first.result(timeout=20)
            assert (old.claimed, old.delivered, old.lease_lost) == (1, 0, 1)
            assert lease() == ("processing", "second", 2, True)
            stale = effects(db)
            record("replacement held before dispatch, old settlement refused, stale counts " + str(stale))
        finally:
            resume.set()
            consume.set()
        current = second.result(timeout=25)
        assert (current.claimed, current.delivered) == (1, 1)
    with connect(pg) as reader:
        ids = pending(reader, original)
        record("original reservation linked once, pending only, one run usage and matching atomic overage")
    duplicate = replay()
    assert duplicate.status_code == 200 and duplicate.json()["status"] == "duplicate"
    with connect(pg) as reader:
        assert pending(reader, original) == ids
        record("signed replay stable including approval, notice, audit, usage and overage IDs")
    # Preserve the independent stale-writer verdict even if final deduplication works.
    assert stale == (0,) * 9, "superseded relay mutated storage before current dispatch"


@pytest.mark.parametrize("mode", ["abandoned", "resumed"])
def test_registered_takeover(monkeypatch, record_property, mode):
    interrupt = fx.interrupt_admission
    clients = []

    class LocalHTTP(fx.TestClient):
        def __init__(self, app, *args, **kwargs):
            super().__init__(app, *args, **kwargs)
            clients.append(self)

    def checkpoint(pg, client, deliver, stage):
        assert stage == "overage_ack"
        # Use the existing positive-allowance setup, but stop the signed
        # ingress child at the earlier reservation boundary in both arms.
        interrupt(pg, client, deliver, "reservation")
        settings = clients[-1].app.dependency_overrides[fx.goals.get_settings]()
        with monkeypatch.context() as patch:
            overlap(patch, pg, settings, deliver, mode == "abandoned",
                    lambda value: record_property("ticket_control", value))
        raise CheckedBeforeApproval

    monkeypatch.setattr(fx, "TestClient", LocalHTTP)
    monkeypatch.setattr(fx, "interrupt_admission", checkpoint)
    with pytest.raises(CheckedBeforeApproval):
        fx.run_installed_sla_rescue(monkeypatch, True, True, "overage_ack")
