"""One rollback-only test of the workflow insert on a disposable full replay.

The existing signed SDK application uses its own reduced database. Its actual
server-generated inputs are the sole test vector for the full-schema operation.
No live work, approvals, billing or release path.
"""
import json
import sys
from copy import deepcopy

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
import pytest

import qualify_ticket_legacy_fence as full
import qualify_ticket_intent as signed
from qualify_scoped_ticket import existing
from qualify_ticket_intent import fx, pack_definition  # noqa: F401

pytestmark = fx.requires_pg


def socket_check(op, data, expected):
    # Original streams are piped to the fixed host test runner. No connection
    # password, admin session, shell command or test-supplied SQL crosses it.
    print("\nSLA_SOCKET " + json.dumps([op, data]), file=sys.__stdout__, flush=True)
    result = sys.__stdin__.readline().strip()
    assert result == expected, (op, expected, result)


FIELDS = ("id org_id workflow_id workflow_version_id environment environment_id run_type status "
          "approval_status triggered_by trigger_type parameters definition_snapshot run_hash "
          "required_approvals approver_roles").split()


def digest(db, value):
    return db.execute("SELECT encode(sha256(convert_to(%s::jsonb::text,'UTF8')),'hex')",
                      (Jsonb(value),)).fetchone()[0]


def setup(db, trigger, claim, row, snapshot):
    org, actor, wf = trigger.org, trigger.actor, trigger.event.workflow_id
    env, version = trigger.scope.environment, trigger.scope.version_id
    full.seed_org(db, org)
    full.install(db, row, env)
    db.execute("INSERT INTO auth.users(id,email) VALUES (%s,'test-sla-insert@example.invalid')", (actor,))
    db.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin')", (org,actor))
    db.execute("""INSERT INTO environments(id,org_id,name,is_active) VALUES (%s,%s,%s,true)
        ON CONFLICT(org_id,name) DO UPDATE SET id=EXCLUDED.id,is_active=true""", (claim.environment_id,org,env))
    db.execute("""INSERT INTO workflows(id,org_id,name,status,environment)
        VALUES (%s,%s,'Signed fixture','active',%s)""", (wf,org,env))
    db.execute("""INSERT INTO workflow_versions(id,org_id,workflow_id,environment,version,definition,schema_version)
        VALUES (%s,%s,%s,%s,1,%s,'1')""", (version,org,wf,env,Jsonb(snapshot["definition_snapshot"])))
    pins = {"org": org, "run": snapshot["id"], "actor": actor, "workflow": wf,
            "install": str(trigger.scope.installation_id), "play": claim.run_id,
            "env": claim.environment_id, "snapshot_digest": digest(db, snapshot),
            "payload_digest": digest(db, trigger.admission(claim)["payload"]),
            "ingress": trigger.event.event_id + ":" + wf}
    before = existing(db)
    memberships = "SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members ORDER BY 1,2,3"
    prior = db.execute(memberships).fetchall()
    assert db.execute("SELECT session_user,current_user").fetchone() == ("postgres","postgres")
    socket_check("bootstrap", pins, "ready")
    assert db.execute(memberships.replace(" ORDER", " WHERE member<>'qa_sla_harness'::regrole ORDER")).fetchall() == prior
    assert db.execute("""SELECT nspowner='qa_insert'::regrole FROM pg_namespace
                         WHERE nspname='qa_step'""").fetchone() == (True,)
    assert len(before) == 3 and before == existing(db)
    assert db.execute("""SELECT count(*) FROM pg_roles r
        WHERE rolname IN ('qa_insert','qa_caller')
        AND NOT (rolsuper OR rolbypassrls OR rolcanlogin OR rolinherit OR rolcreaterole OR rolcreatedb)
        AND NOT EXISTS (SELECT FROM pg_class WHERE relowner=r.oid AND relkind='r')""").fetchone() == (2,)
    assert db.execute("""SELECT count(*) FROM pg_proc p WHERE p.pronamespace='qa_step'::regnamespace
        AND proname='trial' AND prosecdef AND proowner='qa_insert'::regrole
        AND proconfig=ARRAY['search_path=pg_catalog']
        AND NOT EXISTS (SELECT FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                        WHERE a.grantee=0 AND a.privilege_type='EXECUTE')""").fetchone() == (1,)
    assert db.execute("""SELECT count(*) FROM pg_stat_activity
        WHERE usename='supabase_admin' AND state='active' AND application_name='psql'""").fetchone() == (0,)


def hint(exc):
    # Never emit SQL, request bodies or arbitrary database content.
    message = exc.diag.message_primary or ""
    labels = ("qa_insert","qa_caller","qa_step","workflow_runs","workflow_versions","workflows",
              "environments","organization_members","domain_event_outbox","webhook_event_receipts",
              "play_runs","play_installations","users","auth","public","organizations",
              "workflow_runs_status_check","role","policy","function","trigger")
    return [label for label in labels if label in message]


def refused(db, code, query, args):
    with pytest.raises(psycopg.Error) as result:
        with db.transaction(force_rollback=True):
            db.execute(query, args)
    assert result.value.sqlstate == code, (code, result.value.sqlstate, hint(result.value))


def qualify(pg, trigger, claim, row, snapshot, emit):
    with full.full() as admin, full.full() as legacy, full.full() as reader:
        setup(admin, trigger, claim, row, snapshot)
        emit("bootstrap exited before runtime, actual postgres fixture identity, existing memberships and service ACL unchanged")
        full.as_writer(legacy)
        # The shipping service writer still admits legitimate work. No blanket
        # enqueue block. Stop at the exact post-reservation storage boundary.
        trigger.claim_event(fx.InstalledClient(legacy, pg), claim)
        full.reserve(legacy, row, claim)
        bindings = {signed.FIRST: (trigger, claim)}
        event = signed.evidence(reader, bindings)[signed.FIRST]
        full.readback(reader, bindings, event, 1)
        statement = sql.SQL("INSERT INTO public.workflow_runs ({cols}) SELECT {cols} FROM "
                            "jsonb_populate_record(NULL::public.workflow_runs,%s)").format(
                                cols=sql.SQL(",").join(map(sql.Identifier, FIELDS)))
        refused(legacy, "P7670", statement, (Jsonb(snapshot),))
        full.readback(reader, bindings, event, 1)
        emit("signed vector through original producer and reservation, old direct workflow refused before lease")
        old = full.take(legacy)
        assert old["event_id"] == event and old["attempts"] == 1
        refused(legacy, "P7670", statement, (Jsonb(snapshot),))
        full.readback(reader, bindings, event, 1)
        emit("leased legacy insert also refused, original queue receipt and reservation intact, no workflow or charge")
        socket_check("writer", None, "42501")
        socket_check("peer", None, "42501")
        socket_check("direct", None, "42501")
        emit("dedicated local login denied writer and direct function use, caller has no table DML or schema CREATE")
        assert not legacy.execute("""SELECT 1 FROM pg_proc WHERE pronamespace=(
            SELECT oid FROM pg_namespace WHERE nspname='qa_step') AND proname='trial'
            AND has_function_privilege(oid,'EXECUTE')""").fetchall()
        full.readback(reader, bindings, event, 1)

        def attempt(lease, code, snap=snapshot, generation=None):
            socket_check("trial", [event, lease["lease_owner"], generation or lease["attempts"], snap], code)
            full.readback(reader, bindings, event, 1)

        admin.execute("""UPDATE domain_event_outbox SET lease_expires_at=clock_timestamp()-interval '1 second'
                         WHERE event_id=%s""", (event,))
        attempt(old, "P7672")
        current = full.take(legacy)
        assert current["event_id"] == event and current["attempts"] == 2
        attempt(old, "P7672")
        attempt(current, "P7672", generation=1)
        attempt(current, "P7671", {**snapshot, "required_approvals": 0})
        admin.execute("UPDATE organization_members SET role='viewer' WHERE org_id=%s", (trigger.org,))
        attempt(current, "P7677")
        admin.execute("UPDATE organization_members SET role='admin' WHERE org_id=%s", (trigger.org,))
        refused(legacy, "P7670", statement, (Jsonb(snapshot),))
        emit("expired, superseded, wrong generation, changed approval, revoked actor and direct legacy writer refused")
        attempt(current, "P7679")
        assert reader.execute("SELECT count(*) FROM runs WHERE org_id=%s", (trigger.org,)).fetchone() == (0,)
        assert reader.execute("""SELECT attempts,status,delivered_handlers FROM domain_event_outbox
            WHERE event_id=%s""", (event,)).fetchone() == (2, "processing", [])
        emit("current generation reached exact sealed workflow insert and internal read, forced rollback, no publication")


def test_restricted_workflow_insert(monkeypatch, record_property):
    capture, reservations = [], []
    original = fx.admission.TicketTrigger.claim_event

    class Done(Exception):
        pass

    def check(pg, client, deliver, stage):
        def observe(trigger, store, claim):
            signed.check_binding(client.db, trigger, claim)
            assert trigger.delivery is None and trigger.role(client) == "admin"
            capture.append((trigger, claim))
            return original(trigger, store, claim)
        reserve = fx.plays.reserve_objective_play

        def observe_row(store, row, claim):
            reservations.append(deepcopy(row))
            return reserve(store, row, claim)

        with monkeypatch.context() as patch:
            patch.setattr(fx.plays, "reserve_objective_play", observe_row)
            patch.setattr(fx.admission.TicketTrigger, "claim_event", observe)
            response = deliver()
            assert response.status_code == 200 and response.json()["status"] == "pending_approval"
        (trigger, claim), = capture
        (play,), = client.db.execute("SELECT to_jsonb(p) FROM play_runs p").fetchall()
        (saved,), = client.db.execute("SELECT to_jsonb(w) FROM workflow_runs w").fetchall()
        assert play["workflow_run_ids"] == [saved["id"]] == [trigger.workflow_run_id(claim)]
        assert saved["parameters"][fx.APPROVAL_SCOPE_KEY] and saved["status"] == "pending_approval"
        assert client.db.execute("SELECT count(*) FROM fixture_source WHERE writes<>0").fetchone() == (0,)
        play, = reservations
        assert play["metadata"]["ticket_workflow_run_id"] == saved["id"]
        qualify(pg, trigger, claim, play, {k: saved[k] for k in FIELDS},
                lambda msg: record_property("proof", msg))
        raise Done

    monkeypatch.setattr(fx, "interrupt_admission", check)
    try:
        with pytest.raises(Done):
            fx.run_installed_sla_rescue(monkeypatch, True, True, "reservation")
    except psycopg.Error as exc:
        trace = exc.__traceback__
        lines = []
        while trace:
            if trace.tb_frame.f_code.co_filename == __file__:
                lines.append(trace.tb_lineno)
            trace = trace.tb_next
        raise AssertionError((exc.sqlstate, hint(exc), lines)) from None
