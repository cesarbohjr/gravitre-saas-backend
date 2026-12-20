"""AUTO-3c. Only the billing transport changes in the signed installed Play journey."""
import os
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from functools import partial

import httpx
import jwt
import pytest
from postgrest import SyncPostgrestClient
from psycopg import sql

from tests.db import test_installed_sla_rescue_pg as journey
from tests.db.pg_harness import MIGRATIONS, requires_pg
from tests.db.test_installed_sla_rescue_pg import pack_definition  # noqa: F401

pytestmark = requires_pg
ATOMIC = "record_usage_with_overage_atomic"
WRAPPER = "record_usage_with_allowance_contract"


def install_meter(db, wrapper):
    # Model the service writer from test_assistant_usage_atomic_pg. The
    # PostgREST login itself cannot inherit its privileges or bypass RLS.
    db.execute((MIGRATIONS / "20260531000800_usage_tracking_rls.sql").read_text())
    db.execute("""
        ALTER ROLE service_role NOLOGIN BYPASSRLS;
        GRANT SELECT, INSERT ON public.usage_tracking, public.overage_usage TO service_role;
        CREATE ROLE meter_login LOGIN NOINHERIT;
        GRANT service_role TO meter_login;
        CREATE FUNCTION public.assert_meter_role() RETURNS void LANGUAGE plpgsql
        SECURITY INVOKER SET search_path = '' AS $$
        BEGIN
            IF current_user <> 'service_role' OR session_user <> 'meter_login'
               OR current_setting('request.jwt.claims',true)::jsonb->>'role' IS DISTINCT FROM 'service_role'
               OR current_setting('is_superuser') <> 'off' THEN
                RAISE EXCEPTION 'unexpected metering identity';
            END IF;
        END $$;
    """)
    if wrapper:
        # Only the allowance table, invoker functions and their exact grants.
        contract = (MIGRATIONS / "20261016032109_assistant_billing_recovery_contract.sql").read_text()
        db.execute(contract[contract.index("CREATE TABLE public.billing_period_allowances"):
                            contract.index("CREATE FUNCTION public.settle_assistant_model_usage")])
        db.execute(contract[contract.index("REVOKE ALL ON FUNCTION public.lock_billing_allowance"):
                            contract.index("REVOKE ALL ON FUNCTION public.settle_assistant_model_usage")])


class Meter:
    def __init__(self, db, wrapper):
        self.db = db
        self.wrapper = wrapper
        self.rpc = WRAPPER if wrapper else ATOMIC
        self.results = []

    def observe(self, response):
        # Record only the selected RPC, status and bounded result, never HTTP headers.
        if response.request.url.path == "/rpc/" + self.rpc:
            response.read()
            body = response.json()
            result = body.get("code") if isinstance(body, dict) else body
            self.results.append((response.status_code, result if result in (
                "22023", "42501", "P0001", "inserted", "duplicate") else "unexpected"))

    def assert_unbilled(self, code):
        assert self.results[-1] == (403 if code == "42501" else 400, code)
        assert self.db.execute("SELECT idempotency_key FROM usage_tracking").fetchall() == [("fixture-prior-run",)]
        for name in ("overage_usage", "approvals", "write_invoke_idempotency"):
            assert self.db.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(name))).fetchone() == (0,)
        assert self.db.execute("SELECT count(*) FROM fixture_source WHERE writes<>0").fetchone() == (0,)
        if self.wrapper:
            assert self.db.execute("SELECT count(*) FROM billing_period_allowances").fetchone() == (0,)

    def check_revoked(self, held):
        for name in dict.fromkeys((self.rpc, ATOMIC)):
            before = len(self.results)
            self.db.execute(sql.SQL("REVOKE EXECUTE ON FUNCTION public.{} FROM service_role").format(
                sql.Identifier(name)))
            try:
                held()
                assert len(self.results) > before
                self.assert_unbilled("42501")
            finally:
                self.db.execute(sql.SQL("GRANT EXECUTE ON FUNCTION public.{} TO service_role").format(
                    sql.Identifier(name)))

    @contextmanager
    def without_overage_insert(self):
        assert self.results[-1] == (400, "22023")
        self.db.execute("REVOKE INSERT ON public.overage_usage FROM service_role")
        try:
            yield
        finally:
            self.db.execute("GRANT INSERT ON public.overage_usage TO service_role")

    def verify(self, stage):
        assert (400, "22023") in self.results
        # The ack-loss case inserted in a child that exited. The parent's
        # first real charge attempt must recover that pair as a duplicate.
        if stage == "overage_ack":
            assert (200, "duplicate") in self.results and (200, "inserted") not in self.results
        else:
            assert self.results.count((200, "inserted")) == 1
        if self.wrapper:
            assert self.db.execute("SELECT included FROM billing_period_allowances").fetchall() == [(1,)]
            assert self.db.execute("""
                SELECT count(*) FROM billing_period_allowances JOIN usage_tracking
                USING (org_id, environment, metric_type, period_start, period_end)
                WHERE source='workflow_run'
            """).fetchone() == (1,)


@contextmanager
def metering(pg, db, *, binary, wrapper, stage):
    assert pg.host == "127.0.0.1"
    install_meter(db, wrapper)
    meter = Meter(db, wrapper)
    with socket.socket() as sock:
        sock.bind((pg.host, 0))
        port = sock.getsockname()[1]
    url = f"http://{pg.host}:{port}"
    secret = secrets.token_urlsafe(48)
    token = jwt.encode({"role": "service_role", "exp": int(time.time()) + 300}, secret, algorithm="HS256")
    proc = subprocess.Popen([binary], env={
        "PGRST_DB_URI": f"postgresql://meter_login@{pg.host}:{pg.port}/postgres",
        "PGRST_SERVER_HOST": pg.host, "PGRST_SERVER_PORT": str(port),
        "PGRST_DB_PRE_REQUEST": "public.assert_meter_role", "PGRST_JWT_SECRET": secret,
        "PGRST_DB_PREPARED_STATEMENTS": "false",
    }, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        # No pooled TCP connection crosses the simulated worker exit.
        with httpx.Client(trust_env=False, headers={"Authorization": "Bearer " + token},
                          limits=httpx.Limits(max_keepalive_connections=0),
                          event_hooks={"response": [meter.observe]}) as http:
            for _ in range(120):
                assert proc.poll() is None
                try:
                    response = http.get(url + "/usage_tracking?limit=0")
                    if response.status_code == 200:
                        break
                    assert response.status_code == 503, response.status_code
                except httpx.ConnectError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("disposable billing PostgREST startup timed out")
            meter.client = SyncPostgrestClient(url, http_client=http)
            meter.client.auth(token)
            yield meter
            meter.verify(stage)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.mark.parametrize("stage", ["allowance_hold", "overage_rollback", "overage_ack"])
@pytest.mark.parametrize("wrapper", [False, True], ids=["atomic", "wrapper"])
def test_registered_metering(monkeypatch, wrapper, stage):
    binary = os.environ.get("GRAVITRE_POSTGREST_BIN")
    if not binary:
        pytest.skip("set GRAVITRE_POSTGREST_BIN for disposable PostgREST")
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    journey.run_installed_sla_rescue(
        monkeypatch, True, True, stage,
        metering=partial(metering, binary=binary, wrapper=wrapper, stage=stage),
    )
