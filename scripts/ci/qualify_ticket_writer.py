"""No-grant SLA ticket writer qualification. Never use a privileged writer as
evidence for restricted admission. Synthetic signed input is transient.
"""
import json
import os
import re
import sys
from pathlib import Path

import psycopg

if __name__ != "__main__":
    import pytest
    from qualify_ticket_intent import check_binding, fx, no_work, pack_definition  # noqa: F401
    from app.core import db as app_db
    from app.workflows import repository

    pytestmark = fx.requires_pg


def test_signed_admission_boundary(monkeypatch):
    """Verify actual signed binding up to the first admission operation."""
    class Captured(Exception):
        pass

    def probe(pg, client, deliver, stage):
        assert stage == "admission"
        captured = []

        def before_write(trigger, store, claim):
            assert trigger.delivery is None and store is client
            check_binding(client.db, trigger, claim)
            assert trigger.role(client) == "admin"
            captured.append((trigger.admission(claim), claim))
            raise fx.admission.HTTPException(503, "test stopped before queueing")

        with monkeypatch.context() as patch:
            patch.setattr(fx.admission.TicketTrigger, "claim_event", before_write)
            client.db.execute("UPDATE organization_members SET role='viewer' WHERE org_id=%s AND user_id=%s",
                              (fx.ORG, fx.REQUESTER))
            assert deliver().status_code == 403 and not captured
            client.db.execute("UPDATE organization_members SET role='admin' WHERE org_id=%s AND user_id=%s",
                              (fx.ORG, fx.REQUESTER))
            assert deliver().status_code == 503
        (event, claim), = captured
        no_work(client.db, claim)
        assert not client.db.execute("SELECT 1 FROM domain_event_outbox WHERE org_id=%s AND idempotency_key=%s",
                                     (claim.org_id, event["idempotency_key"])).fetchall()
        assert not client.db.execute("SELECT 1 FROM webhook_event_receipts WHERE org_id=%s",
                                     (claim.org_id,)).fetchall()
        assert set(event["payload"]) == {"event", "actor", "config_digest", "play_run_id", "claim_digest"}
        Path(os.environ["RESERVATION_CAPTURE"]).write_text(json.dumps(event))
        raise Captured

    # Confirm which factory the registered webhook and Play actually import
    # before the existing installed-Play harness overrides their dependencies.
    assert fx.hooks.get_supabase_client is fx.plays.get_supabase_client is repository.get_supabase_client
    assert fx.goals.shared_service_client is app_db.shared_service_client
    monkeypatch.setattr(fx, "interrupt_admission", probe)
    with pytest.raises(Captured):
        fx.run_installed_sla_rescue(monkeypatch, True, True, "admission")


def inventory(db):
    db.execute("SET TRANSACTION READ ONLY")
    assert db.execute("SHOW transaction_read_only").fetchone() == ("on",)
    # Metadata only. No SET ROLE, table read, RPC execution or DDL.
    login, admin, bypass, member = db.execute("""
        SELECT rolcanlogin, rolsuper, rolbypassrls, pg_has_role('authenticator'::name,oid,'MEMBER')
        FROM pg_roles WHERE rolname='service_role'""").fetchone()
    print("authority: service_role login=%s superuser=%s bypassrls=%s authenticator_member=%s" %
          (login, admin, bypass, member))
    assert member and not admin
    for table in ("domain_event_outbox", "webhook_event_receipts"):
        row = db.execute("""
            SELECT c.relrowsecurity, pg_get_userbyid(c.relowner)='service_role',
                has_table_privilege('service_role', c.oid, 'SELECT'),
                has_table_privilege('service_role', c.oid, 'INSERT'),
                has_table_privilege('anon', c.oid, 'INSERT'),
                has_table_privilege('authenticated', c.oid, 'INSERT'),
                (SELECT count(*) FROM pg_policy WHERE polrelid=c.oid),
                (SELECT count(*) FROM pg_trigger WHERE tgrelid=c.oid AND NOT tgisinternal)
            FROM pg_class c WHERE c.oid=%s::regclass""", ("public." + table,)).fetchone()
        print("authority:", table, "rls=%s owner=%s select=%s insert=%s anon_insert=%s "
              "authenticated_insert=%s policies=%s user_triggers=%s" % row)
        assert row[:2] == (True, False) and not any(row[4:6])
    # Inventory installed SQL, including indirect RPC candidates by name.
    # Return only bounded identifiers and flags, never function bodies.
    functions = db.execute("""
        SELECT p.proname, p.prosecdef, has_function_privilege('service_role',p.oid,'EXECUTE'),
               p.prorettype='trigger'::regtype,
               p.prosrc ~* '(insert[[:space:]]+into|merge[[:space:]]+into)[[:space:]]+(public[.])?domain_event_outbox',
               p.prosrc ~* 'webhook_event_receipts|sla_rescue_requested'
        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public' AND p.prokind='f'
          AND (p.prosrc ~* 'domain_event_outbox|webhook_event_receipts|sla_rescue_requested'
               OR p.proname ~* '(admi(t|ss)|enqueue|reserv|claim).*([_]event|ticket|webhook|objective|outbox)')
        ORDER BY p.proname""").fetchall()
    assert functions
    for name, definer, allowed, trigger, inserts, ticket in functions:
        assert re.fullmatch("[a-zA-Z0-9_]{1,63}", name)
        print(f"writer: {name} definer={definer} execute={allowed} trigger={trigger} "
              f"outbox_insert={inserts} ticket_ref={ticket}")
    print("authority: direct non-trigger RPC insert candidates",
          sum(1 for _, _, allowed, trigger, inserts, _ in functions if allowed and not trigger and inserts))
    if bypass:
        print("authority: restricted admission BLOCKED, configured service_role has BYPASSRLS, no service DML sent")
    else:
        print("authority: review effective writer and policies before sending a new admission")


def probe_public_denial():
    from msp_local_config import local_stack_config
    from postgrest.exceptions import APIError
    from supabase import create_client

    cfg = local_stack_config()
    packet = json.loads(Path(os.environ["RESERVATION_CAPTURE"]).read_text())
    assert packet["event_type"] == "objective.sla_rescue_requested"
    # Negative control only. No user, service credential or authorization
    # change. Both relations must deny INSERT before any FK lookup.
    public = create_client(cfg["API_URL"], cfg["ANON_KEY"])
    event = packet["payload"]["event"]
    receipt = dict(org_id=packet["org_id"], provider="webhook",
                   event_id=event["event_id"] + ":" + event["workflow_id"])
    for table, body, conflict in (
        ("domain_event_outbox", packet, "event_type,idempotency_key"),
        ("webhook_event_receipts", receipt, "org_id,provider,event_id"),
    ):
        try:
            public.table(table).upsert(body, on_conflict=conflict, ignore_duplicates=True).execute()
        except APIError as exc:
            assert exc.code == "42501"
        else:
            raise AssertionError("public ticket write was not refused")
        print("authority:", table, "loopback anon denial 42501")


if __name__ == "__main__":
    if not __debug__ or os.environ.get("APP_ENV") != "test" or not os.environ.get("MSP_LOCAL_CONFIG"):
        sys.exit("Disposable test stack required")
    from msp_local_config import local_database_url

    try:
        with psycopg.connect(local_database_url()) as conn:
            inventory(conn)
        probe_public_denial()
    except Exception as exc:
        import traceback
        lines = [x.lineno for x in traceback.extract_tb(exc.__traceback__) if x.filename == __file__]
        sys.exit(f"authority: stopped {type(exc).__name__} at {lines}")
    print("authority: contract inventory and public refusals complete, no positive admission verdict")
