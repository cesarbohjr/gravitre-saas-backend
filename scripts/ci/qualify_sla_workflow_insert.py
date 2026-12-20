"""One rollback-only test of the workflow insert on a disposable full replay.

The existing signed SDK application uses its own reduced database. Its actual
server-generated inputs are the sole test vector for the full-schema operation.
No live work, approvals, billing or release path.
"""
from pathlib import Path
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
TRIAL = "SELECT qa_step.trial(%s,%s,%s,%s)"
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
    statement = Path(__file__).with_name("sla_insert_fixture.sql").read_text()
    for name, value in pins.items():
        statement = statement.replace("{" + name + "}", sql.Literal(value).as_string(db))
    before = existing(db)
    prefix, boundary, rest = statement.partition("-- UPDATE on one column")
    assert boundary
    with db.transaction():
        db.execute(prefix)
        db.execute("REVOKE ALL ON FUNCTION qa_step.enforce() FROM PUBLIC,anon,authenticated,service_role")
    return before, boundary + rest


def prepare_writer(db, before, statement, emit):
    # Do not try SET ROLE, transfer ownership, or install any DML grants
    # without existing authority for both sides of the test contract.
    check = db.execute("""SELECT pg_has_role(current_user,'qa_insert','SET'),
        pg_has_role(current_user,'qa_caller','SET'),
        has_schema_privilege('qa_insert','qa_step','CREATE'),
        has_schema_privilege('qa_insert','qa_step','USAGE')""").fetchone()
    emit("effective fixture capabilities SET writer / SET caller / schema CREATE / schema USAGE " + str(check))
    assert before == existing(db)
    assert check[0] and check[1], "fixture SET ROLE unavailable"
    assert check[2] and check[3], "function ownership transfer unavailable"
    with db.transaction():
        db.execute(statement)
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
    with db.transaction(force_rollback=True):
        db.execute("SET LOCAL ROLE qa_insert")
        for table in ("domain_event_outbox", "webhook_event_receipts", "play_runs",
                      "play_installations", "environments", "organization_members", "workflow_runs"):
            assert db.execute("SELECT row_security_active(%s::regclass)", (table,)).fetchone() == (True,), table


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
    with full.full() as admin, full.full() as legacy, full.full() as reader, full.full() as caller:
        before, writer = setup(admin, trigger, claim, row, snapshot)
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
        prepare_writer(admin, before, writer, emit)
        caller.execute("SET ROLE qa_caller")
        assert caller.execute("SELECT current_user").fetchone() == ("qa_caller",)
        assert caller.execute("""SELECT proname FROM pg_proc WHERE pronamespace='qa_step'::regnamespace
            AND has_function_privilege(oid,'EXECUTE')""").fetchall() == [("trial",)]
        assert not caller.execute("""SELECT relname FROM pg_class
            WHERE relnamespace='public'::regnamespace AND relkind='r'
            AND (has_any_column_privilege(oid,'INSERT,UPDATE') OR has_table_privilege(oid,'DELETE,TRUNCATE'))""").fetchall()
        emit("nonowner nonbypass functions and RLS checked, caller no table DML, existing grants unchanged")
        assert not legacy.execute("""SELECT 1 FROM pg_proc WHERE pronamespace=(
            SELECT oid FROM pg_namespace WHERE nspname='qa_step') AND proname='trial'
            AND has_function_privilege(oid,'EXECUTE')""").fetchall()
        refused(caller, "42501", statement, (Jsonb(snapshot),))

        def attempt(lease, code, snap=snapshot, generation=None):
            refused(caller, code, TRIAL,
                    (event, lease["lease_owner"], generation or lease["attempts"], Jsonb(snap)))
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
