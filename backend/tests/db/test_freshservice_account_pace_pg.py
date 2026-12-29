"""Connections to one Freshservice account, in any workspace, share that account's one allowance.

Real PostgreSQL, the real function the limiter calls, and for the last test the real worker, write gate and receipt; only
Nango and Freshservice answer from fixtures. Freshservice counts a whole account; it is reported to allow 100 a minute.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.config import Settings
from app.connectors import nango_client, rate_limit
from app.services import managed_service_desk_tools as desk
from app.services.outcome_verification import verify_sealed_write_readback
from app.services.tool_types import ToolContext
from tests.db import test_freshservice_local_throttle_receipt_pg as throttle
from tests.db.pg_harness import pg_cluster, requires_pg

pytestmark = requires_pg
PACE = (throttle.MIGRATIONS / "20261230110000_freshservice_account_pace.sql").read_text()
ROLES = "DO $$ BEGIN CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS; EXCEPTION WHEN duplicate_object THEN NULL; END $$;"
TABLES = """CREATE TABLE organizations(id uuid PRIMARY KEY); CREATE TABLE organization_members(org_id uuid, user_id uuid);
CREATE SCHEMA auth; CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
CREATE TABLE connectors(id uuid PRIMARY KEY, org_id uuid, config jsonb NOT NULL DEFAULT '{}');"""
TAKE = "SELECT public.consume_connector_token(%s::uuid,'freshservice','freshservice',%s::uuid,5,1)"


def connect(pg):
    return psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True)


def connection(db, account):
    org, one = str(uuid4()), str(uuid4())
    db.execute("INSERT INTO organizations VALUES (%s)", (org,))
    db.execute("INSERT INTO connectors VALUES (%s,%s,%s)", (one, org, Jsonb({"freshservice_subdomain": account} if account else {})))
    return org, one


@pytest.fixture
def pg():
    with pg_cluster(ROLES, TABLES, throttle.RATE_LIMITS, PACE) as running:
        yield running


def test_three_workspaces_on_one_account_share_ten_and_others_keep_their_own(pg):
    with connect(pg) as db:
        first, second, third = (connection(db, "acme") for _ in range(3))
        elsewhere, unknown = connection(db, "other"), connection(db, None)
        with db.transaction():  # The clock stands still, so nothing refills.
            def take(who):
                return [db.execute(TAKE, who).fetchone()[0] for _ in range(6)].count(True)
            assert [take(x) for x in (first, second, third)] == [5, 5, 0]
            assert take(elsewhere) == take(unknown) == 5
        # The one that was refused only because its account was used up didn't lose its own turn.
        assert db.execute("SELECT tokens FROM connector_rate_limits WHERE connector_id=%s", (third[1],)).fetchone()[0] == 5


def test_a_busy_minute_on_two_connections_stays_under_the_reported_limit(pg):
    """Every request that could be sent in a minute, asked for ten times a second on both connections."""
    with connect(pg) as db:
        both, sent = [connection(db, "acme") for _ in range(2)], 0
        with db.transaction():
            for _ in range(600):
                sent += sum(db.execute(TAKE, who).fetchone()[0] for who in both)
                for table in ("connector_rate_limits", "provider_account_rate_limits"):  # A tenth of a second goes by.
                    db.execute(f"UPDATE {table} SET last_refill = last_refill - interval '100 milliseconds'")
        assert 80 <= sent <= 85


def test_both_connections_asking_at_once_never_get_more_than_the_account_has(pg):
    with connect(pg) as db:
        both = [connection(db, "acme") for _ in range(2)]
        for who in both:  # Neither connection's own turn is what stops it, and nothing refills.
            db.execute(TAKE, who)
        soon = datetime.now(timezone.utc) + timedelta(hours=1)
        db.execute("UPDATE connector_rate_limits SET tokens = 5, last_refill = %s", (soon,))
        db.execute("UPDATE provider_account_rate_limits SET tokens = 6, last_refill = %s", (soon,))

    def ask(n):
        with connect(pg) as own:
            return own.execute(TAKE, both[n % 2]).fetchone()[0]
    with ThreadPoolExecutor(16) as pool:
        assert list(pool.map(ask, range(32))).count(True) == 6


def test_no_signed_in_person_can_read_or_spend_the_account(pg):
    with connect(pg) as db:
        who = connection(db, "acme")
        for role in ("anon", "authenticated"):
            for sql, args in ((TAKE, who), ("SELECT * FROM provider_account_rate_limits", ())):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
                    db.execute(f"SET LOCAL ROLE {role}")
                    db.execute(sql, args)


def test_a_check_held_back_by_the_account_never_repeats_the_write(monkeypatch):
    """The ticket is changed, another workspace uses up the account, and the read that proves the change has to wait."""
    settings = Settings(write_authority_mode="enforce", write_invoke_idempotency_enabled=True, private_connector_runtime_enabled=False,
                        nexus_durable_core_handoff_enabled=True, nango_secret_key="fixture-only", nango_webhook_signing_key="fixture-only")
    with throttle.prepared_write(monkeypatch, extra=(PACE,)) as world:
        db, provider = world.db, world.provider
        monkeypatch.setattr(rate_limit, "connector_capacity", lambda _vendor: (5.0, 1.0))
        assert world.run_worker()
        writes = lambda: [c for c in provider.calls if c[0] == "PUT"]  # noqa: E731
        assert writes() == [("PUT", "/api/v2/tickets/4242")]
        assert db.execute("SELECT account FROM provider_account_rate_limits").fetchall() == [("acme-msp",)]
        provider.ticket["ticket"]["status"] = 4
        db.execute("UPDATE provider_account_rate_limits SET tokens = 0, last_refill = now() + interval '1 hour'")

        monkeypatch.setattr("app.services.tool_service._RETRY_BACKOFF_SEC", (0, 0))
        context = ToolContext(settings=settings, client=SimpleNamespace(rpc=world.bucket.rpc, table=world.client.table), org_id=throttle.ORG,
                              actor_id=str(uuid4()), environment_name=provider.connector["environment"], connector_id=throttle.CONNECTOR)
        def check():
            return verify_sealed_write_readback(ctx=context, invoke_action=desk.FRESHSERVICE_STATUS_WRITE, sealed_args=dict(throttle.WRITE),
                                                result_data={"ticket": {"id": 4242}})
        reads = len(provider.calls)
        held, refused = check(), world.bucket.decisions[-1]
        assert not held.verified and refused is False and len(provider.calls) == reads  # Nothing was asked, so nothing is claimed.

        db.execute("UPDATE workflow_runs SET status='running' WHERE id=%s", (throttle.RUN,))
        db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s", (world.step,))
        world.run_worker()  # The step is tried again, as after a restart.
        db.execute("UPDATE provider_account_rate_limits SET tokens = 10, last_refill = now()")
        world.run_worker()
        assert check().verified
        assert writes() == [("PUT", "/api/v2/tickets/4242")]
        assert db.execute("SELECT status, dispatch_committed_at IS NOT NULL FROM write_invoke_idempotency").fetchall() == [("completed", True)]
