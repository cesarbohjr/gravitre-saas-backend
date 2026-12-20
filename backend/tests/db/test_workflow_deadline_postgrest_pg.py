"""Gate 4 observer reads under the application role through disposable PostgREST.

Core's independent check of 92ac10f1f. The capture, restart and audit pair come
from the existing journey; only the recovery reads move to a NOINHERIT login
that becomes a BYPASSRLS, non-superuser reader with SELECT and nothing else. Results must equal the
SQL-adapter recovery, and unreadable or pruned lineage must abstain.
"""
import os
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager

import httpx
import jwt
import pytest
from postgrest import SyncPostgrestClient

from app.ml import workflow_deadline as deadline
from tests.db import test_installed_sla_rescue_pg as installed
from tests.db import test_workflow_deadline_pg as journey
from tests.db.pg_harness import requires_pg
from tests.db.test_installed_sla_rescue_pg import pack_definition  # noqa: F401  (fixture)

pytestmark = requires_pg

LINEAGE = ("domain_event_outbox", "webhook_event_receipts", "audit_events", "audit_logs", "play_runs",
           "workflow_runs", "organization_members", "organizations")


def _read_only_observer_role(db):
    # The backend's service-role profile (NOLOGIN, BYPASSRLS, not superuser) with
    # SELECT only, so the observer provably cannot write. service_role itself is
    # left untouched for the rest of the journey.
    db.execute("""
        CREATE ROLE observer_reader NOLOGIN BYPASSRLS;
        GRANT USAGE ON SCHEMA public TO observer_reader;
        GRANT SELECT ON ALL TABLES IN SCHEMA public TO observer_reader;
        CREATE ROLE observer_login LOGIN NOINHERIT;
        GRANT observer_reader TO observer_login;
        CREATE FUNCTION public.assert_observer_role() RETURNS void LANGUAGE plpgsql
        SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
            IF current_user <> 'observer_reader' OR session_user <> 'observer_login'
               OR current_setting('request.jwt.claims',true)::jsonb->>'role' IS DISTINCT FROM 'observer_reader'
               OR current_setting('is_superuser') <> 'off' THEN
                RAISE EXCEPTION 'unexpected observer identity';
            END IF;
        END $$;
    """)


@contextmanager
def _postgrest(db, binary):
    host, port = db.info.host, db.info.port
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        api = sock.getsockname()[1]
    url = f"http://127.0.0.1:{api}"
    secret = secrets.token_urlsafe(48)
    token = jwt.encode({"role": "observer_reader", "exp": int(time.time()) + 300}, secret, algorithm="HS256")
    proc = subprocess.Popen([binary], env={
        "PGRST_DB_URI": f"postgresql://observer_login@{host}:{port}/postgres",
        "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(api),
        "PGRST_DB_PRE_REQUEST": "public.assert_observer_role", "PGRST_JWT_SECRET": secret,
        "PGRST_DB_PREPARED_STATEMENTS": "false",
    }, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    statuses = []
    try:
        with httpx.Client(trust_env=False, headers={"Authorization": "Bearer " + token},
                          event_hooks={"response": [lambda r: statuses.append((r.request.method, r.status_code))]}
                          ) as http:
            for _ in range(200):
                assert proc.poll() is None
                try:
                    if http.get(url + "/workflow_runs?limit=0").status_code == 200:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("disposable observer PostgREST startup timed out")
            client = SyncPostgrestClient(url, http_client=http)
            client.auth(token)
            statuses.clear()
            yield client, statuses
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_observer_recovery_reads_under_application_role_postgrest(monkeypatch):
    binary = os.environ.get("GRAVITRE_POSTGREST_BIN")
    if not binary:
        pytest.skip("set GRAVITRE_POSTGREST_BIN for disposable PostgREST")
    import sys

    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")

    original = journey.admission.TicketTrigger.reconnect
    checked = []

    def child(db, phase, expected=0):
        (play_run,), = db.execute("SELECT id::text FROM play_runs WHERE org_id=%s AND created_by=%s",
                                 (installed.ORG, installed.REQUESTER)).fetchall()
        result = subprocess.run([
            sys.executable, "-c",
            "import sys; from tests.db.test_workflow_deadline_pg import _observer; _observer(*sys.argv[1:])",
            db.info.host, str(db.info.port), phase, installed.ORG, installed.REQUESTER,
            installed.ENVIRONMENT, installed.ENV_ID, play_run,
        ], timeout=90, capture_output=True, text=True, check=False)
        assert result.returncode == expected, (phase, result.returncode, result.stderr[-800:])

    def capture(trigger, client, claim, **kwargs):
        prior = original(trigger, client, claim, **kwargs)
        journey.permission(client.db, "approved")
        child(client.db, "commit", 72)  # Committed observation pair, before the workflow insert.
        return prior

    def check(restored, run_id):
        db = restored.db
        (play_run,), = db.execute("SELECT id::text FROM play_runs WHERE org_id=%s AND created_by=%s",
                                 (installed.ORG, installed.REQUESTER)).fetchall()
        scope = deadline.ObserverScope(installed.ORG, installed.REQUESTER, installed.ENVIRONMENT,
                                       installed.ENV_ID, play_run)
        reference_client = installed.InstalledClient(db, None)
        reference = deadline.recovered_timing(reference_client, scope)
        reference_option = deadline.reopen(reference_client, scope, pending=False).option
        assert reference is not None and reference_option is not None

        _read_only_observer_role(db)
        counts = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone() for t in LINEAGE}
        with _postgrest(db, binary) as (api, statuses):
            # Same evidence, same timing, through the application role.
            assert deadline.reopen(api, scope, pending=False).option == reference_option
            assert deadline.reopen(api, scope, pending=True).option is None
            assert deadline.recovered_timing(api, scope) == reference
            assert statuses and all(m == "GET" and s == 200 for m, s in statuses), sorted(set(statuses))

            # Inaccessible lineage abstains.
            for table in LINEAGE:
                db.execute(f"REVOKE SELECT ON public.{table} FROM observer_reader")
                try:
                    assert deadline.recovered_timing(api, scope) is None, table
                finally:
                    db.execute(f"GRANT SELECT ON public.{table} TO observer_reader")
            assert deadline.recovered_timing(api, scope) == reference

            # Expired lineage (the 14-day prune of delivered outbox rows) abstains.
            db.execute("CREATE TEMP TABLE pruned AS SELECT * FROM domain_event_outbox "
                       "WHERE event_type='objective.sla_rescue_requested'")
            assert db.execute("SELECT count(*) FROM pruned").fetchone() == (1,)
            db.execute("DELETE FROM domain_event_outbox WHERE event_type='objective.sla_rescue_requested'")
            try:
                assert deadline.recovered_timing(api, scope) is None
                assert deadline.reopen(api, scope, pending=False).option is None
            finally:
                db.execute("INSERT INTO domain_event_outbox OVERRIDING SYSTEM VALUE SELECT * FROM pruned")
            assert deadline.recovered_timing(api, scope) == reference
        assert {t: db.execute(f"SELECT count(*) FROM {t}").fetchone() for t in LINEAGE} == counts
        checked.append(True)

    monkeypatch.setattr(journey.admission.TicketTrigger, "reconnect", capture)
    installed.run_installed_sla_rescue(monkeypatch, interrupt=True, triggered=True, restart=False,
        dated_goal={"statement": "Rescue 10 tickets this year", "metricKey": "tickets_rescued",
                    "definitionConfirmed": True, "target": 10}, after_recovery=check)
    assert checked == [True]
