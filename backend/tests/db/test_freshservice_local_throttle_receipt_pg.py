"""F1: a write the local connector throttle declines is not recorded as possibly sent.

Disposable PostgreSQL. Real: the workflow worker, ``invoke_tool``, the
staging/claim/dispatch-commit/finalize RPCs, the sealed pre-write verification,
the real ``freshservice.tickets.update_status`` executor, the real
``enforce_rate_limit`` over the migration's ``consume_connector_token`` bucket
(set here to one call at a time, so the write meets an empty bucket) and the real
``nango_client.proxy_request``. Fixture boundary: Nango and Freshservice answer
from the documented fixtures through an ``httpx.MockTransport`` (no network).

* ``throttled``: the sealed pre-write check takes the bucket's token. On
  development 58ff6ebeb the write's own check then declined it after dispatch
  committed, so a write that never left Gravitre was fenced ``uncertain``.
  It must be refused before dispatch commits and released ``failed``; once the
  bucket refills, the same sealed write completes exactly once.
* ``ambiguous`` (control): the bucket has refilled, the write request is sent
  and the connection drops before a response. That receipt must stay
  ``uncertain``.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import time
from types import SimpleNamespace

import httpx
import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.connectors import nango_client
from app.connectors import rate_limit
from app.config import Settings
from app.services import managed_service_desk_tools as desk
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_freshservice_prewrite_binding_pg import WRITE, _register_observed_lineage
from tests.db.test_goal_environment_handoff_pg import Query
from tests.db.test_objective_reviewer_eligibility_pg import _rpc
from tests.services.test_freshservice_write_binding import CONNECTOR, Provider, _binding

pytestmark = requires_pg
ORG, RUN = worker.ORG_A, worker.RUN
MIGRATIONS = Path(__file__).resolve().parents[3] / "supabase" / "migrations"
RATE_LIMITS = (MIGRATIONS / "20250220000002_phase6_connector_rate_limits.sql").read_text()


def _schema():
    return (*receipt._schema(),
            "CREATE TABLE IF NOT EXISTS connectors(id uuid PRIMARY KEY);",
            RATE_LIMITS)


@pytest.fixture(autouse=True)
def _one_call_at_a_time(monkeypatch):
    for module in (rate_limit, desk):
        monkeypatch.setattr(module, "connector_capacity", lambda _vendor: (1.0, 1.0))


class _Bucket:
    """The real enforce_rate_limit, its RPC executed on the disposable database."""

    def __init__(self, db):
        self.db, self.decisions = db, []

    def rpc(self, name, args):
        assert name == "consume_connector_token"
        row = self.db.execute(
            "SELECT public.consume_connector_token(%s::uuid,%s,%s,%s::uuid,%s::numeric,%s::numeric)",
            (args["p_org_id"], args["p_step_type"], args["p_connector_type"], args["p_connector_id"],
             args["p_capacity"], args["p_refill_per_sec"])).fetchone()
        self.decisions.append(row[0])
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=row[0]))


def _transport(provider, *, drop_put):
    """Freshservice behind the real Nango proxy client, answered locally."""
    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/proxy")
        provider.calls.append((request.method, path))
        if request.method == "PUT" and drop_put:
            raise httpx.RemoteProtocolError("connection closed before a response", request=request)
        if request.method == "GET":
            return httpx.Response(200, json=provider.ticket)
        import json
        return httpx.Response(200, json={"ticket": {**provider.ticket["ticket"], **json.loads(request.content)}})
    real_client = httpx.Client
    return lambda **kw: real_client(transport=httpx.MockTransport(handle), **kw)


@contextmanager
def prepared_write(monkeypatch, *, drop_put=False, extra=()):
    """An approved, sealed Freshservice write about to be sent, and the real worker that sends it."""
    with pg_cluster(*_schema(), *extra) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = receipt._seed(db)
        db.execute("INSERT INTO connectors(id) VALUES (%s) ON CONFLICT DO NOTHING", (CONNECTOR,))
        binding = {**_binding(), "scope": {**_binding()["scope"], "org_id": ORG}}
        db.execute("UPDATE workflow_runs SET definition_snapshot = definition_snapshot || %s WHERE id=%s",
                   (Jsonb({"_core_objective_binding": binding}), RUN))
        _register_observed_lineage(db, step)
        receipt.approve_directly(db)
        db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s", (step,))
        db.execute("SET request.jwt.claim.role='service_role'")
        monkeypatch.setattr(worker, "ACTION", desk.FRESHSERVICE_STATUS_WRITE)
        route_client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=_rpc(db))
        monkeypatch.setattr(worker.PgClient, "table", lambda _, t: route_client.table(t), raising=False)
        monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification",
                            lambda **_: None)

        provider = Provider()
        provider.connection["tags"]["organization_id"] = ORG
        provider.connector["org_id"] = ORG
        db.execute("""INSERT INTO connectors(id,org_id,environment,type,status,config,updated_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET
                   org_id=excluded.org_id,environment=excluded.environment,type=excluded.type,
                   status=excluded.status,config=excluded.config,updated_at=excluded.updated_at""",
                   (CONNECTOR, ORG, provider.connector["environment"], provider.connector["type"],
                    provider.connector["status"], Jsonb(provider.connector["config"]), provider.connector["updated_at"]))
        provider.install(monkeypatch)
        # Undo the fixture shortcuts: the real bucket and the real Nango proxy client.
        bucket = _Bucket(db)
        monkeypatch.setattr(desk, "enforce_rate_limit", lambda _c, *a: rate_limit.enforce_rate_limit(bucket, *a))
        monkeypatch.setattr(desk, "proxy_request", nango_client.proxy_request)
        monkeypatch.setattr(nango_client, "_base_url", lambda _s: "https://nango.fixture")
        monkeypatch.setattr(nango_client, "_auth_headers", lambda _s: {"Authorization": "Bearer synthetic"})
        monkeypatch.setattr(nango_client.httpx, "Client", _transport(provider, drop_put=drop_put))

        def run_worker():
            try:
                return worker.child_worker(pg.host, pg.port, "", "lineage", "", lineage=True,
                                           local_executor=desk._freshservice_ticket_update_status,
                                           write_params=dict(WRITE), settings_override=Settings(
                                               write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
                                               private_connector_runtime_enabled=False, nexus_durable_core_handoff_enabled=True,
                                               nango_secret_key="fixture-only", nango_webhook_signing_key="fixture-only"))
            except AssertionError:
                return None

        yield SimpleNamespace(db=db, step=step, provider=provider, bucket=bucket, client=route_client, run_worker=run_worker)


@pytest.mark.parametrize("case", ["throttled", "refill_wait", "ambiguous"])
def test_local_throttle_after_dispatch_commit_is_not_possibly_sent(case, monkeypatch):
    with prepared_write(monkeypatch, drop_put=case == "ambiguous") as world:
        db, step, provider, bucket, run_worker = world.db, world.step, world.provider, world.bucket, world.run_worker
        verify = desk.verify_freshservice_write_binding
        def verify_then_wait(*args, **kwargs):
            scope = verify(*args, **kwargs)
            if case == "ambiguous":
                time.sleep(1.1)  # real refill: the write gets its own token
            return scope
        monkeypatch.setattr(desk, "verify_freshservice_write_binding", verify_then_wait)
        if case == "throttled":
            # A throttle that does not free within the admission window (F1b's wait set to 0).
            monkeypatch.setattr(desk, "ADMISSION_MAX_WAIT_S", 0.0)

        done = run_worker()
        receipts = db.execute("SELECT status, dispatch_committed_at IS NOT NULL FROM write_invoke_idempotency").fetchall()
        puts = [c for c in provider.calls if c[0] == "PUT"]
        assert bucket.decisions[0] is True  # the sealed pre-write check took a token
        if case == "refill_wait":
            # F1b: admission waits (bounded) for the real refill instead of refusing, then the
            # write takes that one token and is sent exactly once. Capacity and refill unchanged.
            assert done
            assert bucket.decisions[1] is False and bucket.decisions[-1] is True
            assert bucket.decisions.count(True) == 2  # the sealed read's token and the write's token
            assert puts == [("PUT", "/api/v2/tickets/4242")]
            assert receipts == [("completed", True)], receipts
            return
        assert not done
        if case == "ambiguous":
            # Sent, connection lost: may have been applied. Reconcile, never retry.
            assert puts == [("PUT", "/api/v2/tickets/4242")]
            assert receipts == [("uncertain", True)]
            return

        # The write's own token is taken before dispatch commits, so the local
        # decline is an ordinary refusal: never committed, nothing sent, released
        # as failed (re-claimable), never fenced as uncertain. invoke_tool's
        # existing pre-dispatch rate-limit retries repeat only the sealed check.
        assert bucket.decisions[:2] == [True, False]
        assert puts == []
        assert all(method == "GET" for method, _ in provider.calls)
        assert receipts == [("failed", False)], receipts

        # Once the bucket refills, the same sealed write completes exactly once.
        time.sleep(1.1)
        provider.calls.clear()
        db.execute("UPDATE workflow_runs SET status='running' WHERE id=%s", (RUN,))
        db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s", (step,))
        monkeypatch.setattr(desk, "verify_freshservice_write_binding",
                            lambda *a, **k: (verify(*a, **k), time.sleep(1.1))[0])
        assert run_worker()
        assert [c for c in provider.calls if c[0] == "PUT"] == [("PUT", "/api/v2/tickets/4242")]
        assert db.execute("SELECT status, dispatch_committed_at IS NOT NULL, claim_generation, dispatch_claim_generation "
                          "FROM write_invoke_idempotency").fetchall() == [("completed", True, 2, 2)]


def test_freshservice_takes_a_runs_calls_together_then_one_a_second():
    from app.connectors.dispatch import connector_capacity

    capacity, refill = connector_capacity("freshservice")
    assert (capacity, refill) == (5.0, 1.0)
    assert connector_capacity("zendesk") == (1.0, 1.0)
    take = "SELECT public.consume_connector_token(%s::uuid,'freshservice','freshservice',%s::uuid,%s::numeric,%s::numeric)"
    with pg_cluster(*_schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        receipt._seed(db)
        db.execute("INSERT INTO connectors(id) VALUES (%s) ON CONFLICT DO NOTHING", (CONNECTOR,))
        args = (ORG, CONNECTOR, capacity, refill)
        with db.transaction():  # One transaction, so the database's clock stands still and nothing refills.
            assert [db.execute(take, args).fetchone()[0] for _ in range(7)] == [True] * 5 + [False] * 2
        with db.transaction():
            db.execute("UPDATE connector_rate_limits SET tokens = 0, last_refill = now() - interval '2 seconds'")
            assert [db.execute(take, args).fetchone()[0] for _ in range(3)] == [True, True, False]
