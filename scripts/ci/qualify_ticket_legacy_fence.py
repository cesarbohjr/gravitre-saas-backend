"""One migration-complete loopback DB, separate synthetic application fixtures.

No live service, new grants, histories or approval. The HTTP Goal/SDK harness
uses its own reduced PG for application preflight. The signed ticket producer,
queue, claims and first Play reservation use the full replay, not that adapter's DB.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
import threading
import time
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from msp_local_config import local_database_url
from qualify_goal_reservations import SqlRuns, scope
import qualify_ticket_intent as signed
from qualify_ticket_intent import fx, pack_definition  # noqa: F401

pytestmark = fx.requires_pg
FENCE = Path(__file__).with_name("ticket_legacy_fence.sql").read_text()


def full():
    assert __debug__ and os.environ.get("APP_ENV") == "test" and os.environ.get("MSP_LOCAL_CONFIG")
    db = psycopg.connect(local_database_url(), autocommit=True)
    assert db.info.server_version // 10000 == 17
    db.execute("SET statement_timeout='15s'")
    return db


def as_writer(db, *, local=False):
    db.execute("SET LOCAL ROLE service_role" if local else "SET ROLE service_role")
    assert db.execute("""SELECT current_user,rolsuper,rolbypassrls,
           has_table_privilege('domain_event_outbox','INSERT'),has_table_privilege('play_runs','INSERT')
           FROM pg_roles WHERE rolname=current_user""").fetchone() == ("service_role", False, True, True, True)


def seed_org(db, org):
    db.execute("INSERT INTO organizations(id,name,slug,status) VALUES (%s,'Isolated',%s,'active')",
               (org, "writer-" + uuid4().hex[:12]))


def install(db, row, environment):
    db.execute("""INSERT INTO play_installations
        (id,org_id,play_key,play_version,environment_name,operating_mode,status)
        VALUES (%s,%s,%s,%s,%s,%s,'active')""",
        (row["installation_id"], row["org_id"], row["play_key"], row["play_version"],
         environment, row["operating_mode"]))


def reserve(db, row, claim):
    assert row["id"] == claim.run_id and row["metadata"]["objective_execution"] == claim.marker()
    assert scope.reserve_objective_play(SqlRuns(db), row, claim) is None


def refused(db, row, claim, code):
    with pytest.raises(psycopg.Error) as error:
        with db.transaction(force_rollback=True):
            reserve(db, row, claim)
    assert error.value.sqlstate == code


def take(db):
    # The existing SQL worker parameter carries a fresh claim generation on
    # a dedicated DB session. The shipped scheduler does NOT mint this token.
    label = f"legacy-fixture:{db.info.backend_pid}:{uuid4()}"
    (row,), = db.execute("""SELECT to_jsonb(q) FROM public.claim_domain_events(
        %s,1,120,%s::text[]) q""", (label, [fx.admission.ADMISSION])).fetchall()
    assert row["lease_owner"] == label
    return row


def present(db, lease):
    db.execute("SELECT set_config('legacy_probe.expected_lease',%s,true)", (lease["lease_owner"],))


def readback(reader, bindings, event, count):
    trigger, claim = bindings[signed.FIRST]
    assert signed.evidence(reader, bindings) == {signed.FIRST: event}
    assert reader.execute("""SELECT count(*) FROM play_runs WHERE org_id=%s
        AND metadata->>'objective_id'=%s""", (fx.ORG, claim.objective_id)).fetchone() == (count,)
    for table in ("workflow_runs", "run_approvals", "write_invoke_idempotency", "usage_tracking", "overage_usage"):
        assert reader.execute("SELECT count(*) FROM " + table + " WHERE org_id=%s", (fx.ORG,)).fetchone() == (0,)


def takeover(pg, reader, bindings, event, row):
    trigger, claim = bindings[signed.FIRST]
    ready, go = threading.Event(), threading.Event()

    def late():
        with full() as old:
            as_writer(old)
            lease = take(old)
            assert lease["event_id"] == event and lease["attempts"] == 1
            # Original pre-reservation delivery check really succeeds first.
            replace(trigger, delivery=lease).claim_event(fx.InstalledClient(old, pg), claim)
            ready.set()
            assert go.wait(25)
            with old.transaction():
                present(old, lease)
                refused(old, row, claim, "P7654")
            return lease

    with ThreadPoolExecutor(max_workers=1) as pool, full() as current, full() as contender:
        as_writer(current)
        as_writer(contender)
        delayed = pool.submit(late)
        try:
            if not ready.wait(15):
                delayed.result(timeout=2)
                pytest.fail("first relay did not reach pre-insert boundary")
            assert reader.execute("""UPDATE domain_event_outbox
                SET lease_expires_at=clock_timestamp()-interval '1 second'
                WHERE event_id=%s AND status='processing' AND attempts=1""", (event,)).rowcount == 1
            live = take(current)
            assert live["event_id"] == event and live["attempts"] == 2
        finally:
            go.set()
        old = delayed.result(timeout=10)
        assert old["lease_owner"] != live["lease_owner"]
        readback(reader, bindings, event, 0)
        # Even the latest worker string cannot authorize a different DB session.
        with contender.transaction():
            present(contender, live)
            refused(contender, row, claim, "P7654")
        replace(trigger, delivery=live).claim_event(fx.InstalledClient(current, pg), claim)
        with current.transaction(force_rollback=True):
            present(current, live)
            reserve(current, row, claim)
        readback(reader, bindings, event, 0)

        def expire_while_inserting():
            return contender.execute("""UPDATE domain_event_outbox SET lease_expires_at=clock_timestamp()
                WHERE event_id=%s AND lease_owner=%s""", (event, live["lease_owner"])).rowcount

        with current.transaction():
            present(current, live)
            reserve(current, row, claim)
            waiting = pool.submit(expire_while_inserting)
            until = time.monotonic() + 8
            while not reader.execute("SELECT %s=ANY(pg_blocking_pids(%s))",
                    (current.info.backend_pid, contender.info.backend_pid)).fetchone()[0]:
                assert not waiting.done() and time.monotonic() < until
                time.sleep(.02)
            readback(reader, bindings, event, 0)
        assert waiting.result(timeout=8) == 1
    with full() as fresh:
        readback(fresh, bindings, event, 1)
        (saved,), = fresh.execute("SELECT to_jsonb(p) FROM play_runs p WHERE org_id=%s AND id=%s",
                                   (fx.ORG, claim.run_id)).fetchall()
        assert all(saved[k] == v for k, v in row.items() if k != "started_at")
        assert saved["metadata"]["ticket_workflow_run_id"] == trigger.workflow_run_id(claim)
        assert fresh.execute("SELECT status,attempts FROM domain_event_outbox WHERE event_id=%s",
                             (event,)).fetchone() == ("processing", 2)
        assert scope.existing_objective_claim(SqlRuns(fresh), claim, play_key=row["play_key"])["id"] == claim.run_id


def manual_vector(path, patch, tmp_path):
    if path == "bulk":
        import qualify_goal_reservations as bulk
        capture = tmp_path / "signed.json"
        patch.setenv("RESERVATION_CAPTURE", str(capture))
        bulk.test_signed_bulk_and_unsupported_single(patch)
        rows = json.loads(capture.read_text())["inserts"]
        assert len(rows) == 2
        return [(r["row"], scope.ObjectivePlayClaim(**r["claim"])) for r in rows]

    from tests.db import test_objective_continuation_pg as continuation
    from tests.db import test_prepared_revision_execute_pg as prepared
    captured = []
    original = fx.plays.reserve_objective_play

    def capture_row(store, row, claim):
        captured.append((deepcopy(row), claim))
        return original(store, row, claim)

    patch.setattr(fx.plays, "reserve_objective_play", capture_row)
    if path == "continuation":
        continuation.test_continuation_runs_once_on_valid_consent(patch, "none")
    else:
        prepared.test_registered_execute_requires_exact_prepared_revision(patch)
    assert len(captured) == 1
    return captured


@pytest.mark.parametrize("path", ["bulk", "continuation", "prepared"])
def test_existing_writer(path, monkeypatch, tmp_path, record_property):
    # First capture the actual rows at the application boundary. Continuation
    # and prepared fixtures use synthetic authority, unlike the signed bulk.
    with monkeypatch.context() as patch:
        vector = manual_vector(path, patch, tmp_path)
    base = vector[0][1]
    with full() as db, db.transaction(force_rollback=True):
        seed_org(db, base.org_id)
        for row, claim in vector:
            assert claim.revision == base.revision and claim.objective_id == base.objective_id
            install(db, row, "staging" if path == "bulk" else "synthetic")
        db.execute(FENCE)
        for held in (base.revision, "unknown"):
            # DDL fixture represents a pre-existing single/uncertain claim,
            # never grants admission. Roll back the denial and the role switch.
            with db.transaction(force_rollback=True):
                db.execute(sql.SQL("""CREATE TRIGGER held_before_legacy BEFORE INSERT ON public.play_runs
                    FOR EACH ROW EXECUTE FUNCTION legacy_probe.before_reservation({}, {}, {})""").format(
                        *map(sql.Literal, (base.org_id, base.objective_id, held))))
                as_writer(db, local=True)
                for row, claim in vector:
                    refused(db, row, claim, "P7652")
                assert not db.execute("SELECT 1 FROM play_runs WHERE org_id=%s", (base.org_id,)).fetchall()
        as_writer(db, local=True)
        for row, claim in vector:
            reserve(db, row, claim)
            assert scope.existing_objective_claim(SqlRuns(db), claim, play_key=row["play_key"])["id"] == claim.run_id
        assert db.execute("SELECT count(*) FROM play_runs WHERE org_id=%s", (base.org_id,)).fetchone() == (len(vector),)
        for table in ("workflow_runs", "domain_event_outbox", "webhook_event_receipts"):
            assert not db.execute("SELECT 1 FROM " + table + " WHERE org_id=%s", (base.org_id,)).fetchall()
    record_property("proof", path + ": protected revision and uncertain Goal refused, ordinary vector and identity preserved")


def test_signed_legacy(monkeypatch, record_property):
    other = signed.signed_sender(monkeypatch, [])
    original = fx.admission.TicketTrigger.claim_event
    bindings, inserted, errors = {}, [], []

    class Done(Exception):
        pass

    def interrupt(pg, client, deliver, stage):
        assert stage == "admission"
        with full() as setup, full() as legacy, full() as reader:
            seed_org(setup, fx.ORG)
            as_writer(legacy)
            assert not setup.execute("SELECT 1 FROM pg_namespace WHERE nspname='legacy_probe'").fetchall()

            def submit(trigger, store, claim):
                signed.check_binding(client.db, trigger, claim)
                assert trigger.role(client) == "admin" and trigger.delivery is None
                bindings[trigger.event.event_id] = trigger, claim
                try:
                    # No substitution of the producer, its statement order, or receipt helper.
                    return original(trigger, fx.InstalledClient(legacy, pg), claim)
                except fx.admission.HTTPException as exc:
                    cause = exc.__context__
                    errors.append(cause.sqlstate if isinstance(cause, psycopg.Error) else "other")
                    raise

            def first_insert(store, row, claim):
                assert not inserted
                inserted.append(deepcopy(row))
                setup_install = bindings[signed.FIRST][0].scope.environment
                install(setup, row, setup_install)
                # No trigger yet. Preserve the committed queue and receipt but
                # roll the trial Play insert back to model interruption.
                with legacy.transaction(force_rollback=True):
                    reserve(legacy, row, claim)
                    assert legacy.execute("SELECT count(*) FROM play_runs WHERE id=%s",
                                          (claim.run_id,)).fetchone() == (1,)
                raise fx.admission.HTTPException(503, "test interruption before Play commit")

            with monkeypatch.context() as patch:
                patch.setattr(fx.admission.TicketTrigger, "claim_event", submit)
                patch.setattr(fx.plays, "reserve_objective_play", first_insert)
                assert deliver().status_code == 503 and not errors
                row, = inserted
                event = signed.evidence(reader, bindings)[signed.FIRST]
                readback(reader, bindings, event, 0)
                record_property("proof", "unfenced signed route committed separate queue and receipt, direct Play insert possible")
                with setup.transaction():
                    setup.execute(FENCE)
                assert other().status_code == 503 and errors == ["P7650"]
                assert set(bindings) == {signed.FIRST, signed.SECOND}
                trigger, claim = bindings[signed.FIRST]
                assert bindings[signed.SECOND][1].run_id == claim.run_id
                assert bindings[signed.SECOND][1].key_digest != claim.key_digest
                assert deliver().status_code == 409
                refused(legacy, row, claim, "P7654")
                readback(reader, bindings, event, 0)
                record_property("proof", "legacy signed competitor stopped before queue and receipt, unleased direct start refused")
            takeover(pg, reader, bindings, event, row)
            record_property("proof", "paused delivery refused after takeover, current lease locked through first reservation, one unlinked Play")
            raise Done

    monkeypatch.setattr(fx, "interrupt_admission", interrupt)
    with pytest.raises(Done):
        fx.run_installed_sla_rescue(monkeypatch, True, True, "admission")
