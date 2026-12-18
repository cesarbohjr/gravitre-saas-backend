"""Nexus N2: the remaining durable-outbox properties, on a real throwaway PostgreSQL.

The other N2 properties are already proven in test_domain_event_outbox_pg.py: same-transaction
writes, rollback, dedupe, SKIP LOCKED, leases and fencing, retry, dead-letter, RLS, and
two-replica exactly-once delivery. This file adds:
- tenant isolation under failure: one tenant's failing event does not block another's;
- restart: a new relay process resumes from the per-handler offsets (delivered_handlers)
  and does not re-run handlers that already succeeded;
- missed hints: delivery is by polling, so events written while no relay runs are delivered
  when one starts;
- retention: pruning never removes an event that has not been delivered.
The migrations are applied unchanged; nothing here changes the schema.
"""
from __future__ import annotations

import json

import pytest

from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_domain_event_outbox_pg import (
    BOOTSTRAP_SQL,
    CLAIM_TYPES_MIGRATION,
    MIGRATION,
    ORG,
    _PsqlRpcClient,
)

pytestmark = requires_pg

ORG_B = "33333333-3333-4333-8333-333333333333"


@pytest.fixture(scope="module")
def pg():
    boot = BOOTSTRAP_SQL + f"\nINSERT INTO public.organizations VALUES ('{ORG_B}');\n"
    with pg_cluster(boot, MIGRATION.read_text(), CLAIM_TYPES_MIGRATION.read_text()) as server:
        yield server


@pytest.fixture(autouse=True)
def _clean(pg):
    from app.services import domain_events as de

    pg.psql("TRUNCATE public.domain_event_outbox;")
    de.reset_domain_event_handlers_for_tests()
    yield
    de.reset_domain_event_handlers_for_tests()


def _emit(pg, org: str, key: str, event_type: str = "test.event") -> None:
    pg.psql(
        f"""INSERT INTO public.domain_event_outbox (org_id, event_type, aggregate_type, aggregate_id, idempotency_key)
        VALUES ('{org}', '{event_type}', 'test', '{key}', '{key}');"""
    )


def _row(pg, key: str) -> dict:
    return json.loads(pg.value(
        f"SELECT row_to_json(o) FROM public.domain_event_outbox o WHERE idempotency_key = '{key}';"))


def test_one_tenants_failing_event_does_not_block_another_tenant(pg):
    from app.services import domain_events as de

    _emit(pg, ORG, "a1")
    _emit(pg, ORG_B, "b1")
    seen: list[str] = []

    def handler(_client, event):
        if event["org_id"] == ORG:
            raise RuntimeError("tenant A handler down")
        seen.append(event["org_id"])

    de.register_domain_event_handler("test.event", "h", handler)
    tick = de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="w", batch_size=10).run_once()
    assert tick.delivered == 1 and seen == [ORG_B]
    a, b = _row(pg, "a1"), _row(pg, "b1")
    assert b["status"] == "delivered"
    assert a["status"] == "pending" and a["attempts"] == 1 and "tenant A handler down" in a["last_error"]
    # A's retry backs off; B's later events keep flowing in the meantime.
    _emit(pg, ORG_B, "b2")
    tick = de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="w", batch_size=10).run_once()
    assert tick.delivered == 1 and _row(pg, "b2")["status"] == "delivered"
    assert _row(pg, "a1")["status"] == "pending"


def test_restarted_relay_resumes_from_handler_offsets_without_rerunning(pg):
    from app.services import domain_events as de

    _emit(pg, ORG, "e1")
    calls: dict[str, int] = {"first": 0, "second": 0}
    second_ok = {"value": False}

    def first(_c, _e):
        calls["first"] += 1

    def second(_c, _e):
        calls["second"] += 1
        if not second_ok["value"]:
            raise RuntimeError("downstream unavailable")

    de.register_domain_event_handler("test.event", "first", first)
    de.register_domain_event_handler("test.event", "second", second)
    de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="before-restart").run_once()
    assert _row(pg, "e1")["delivered_handlers"] == ["first"]

    # Process restart: a new relay with a new worker id, after the backoff elapses.
    pg.psql("UPDATE public.domain_event_outbox SET available_at = now();")
    second_ok["value"] = True
    tick = de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="after-restart").run_once()
    row = _row(pg, "e1")
    assert tick.delivered == 1 and row["status"] == "delivered"
    assert sorted(row["delivered_handlers"]) == ["first", "second"]
    assert calls == {"first": 1, "second": 2}


def test_crash_mid_lease_is_reclaimed_by_a_new_process(pg):
    from app.services import domain_events as de

    _emit(pg, ORG, "c1")
    pg.value("SELECT id FROM public.claim_domain_events('crashed', 1, 60);")  # claims, then dies
    pg.psql("UPDATE public.domain_event_outbox SET lease_expires_at = now() - interval '1 second';")
    handled: list[str] = []
    de.register_domain_event_handler("test.event", "h", lambda _c, e: handled.append(e["idempotency_key"]))
    tick = de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="fresh").run_once()
    assert tick.delivered == 1 and handled == ["c1"]
    assert _row(pg, "c1")["attempts"] == 2


def test_events_written_while_no_relay_runs_are_delivered_on_start(pg):
    from app.services import domain_events as de

    for i in range(25):
        _emit(pg, ORG if i % 2 else ORG_B, f"m{i}")
    handled: list[str] = []
    de.register_domain_event_handler("test.event", "h", lambda _c, e: handled.append(e["idempotency_key"]))
    relay = de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="late", batch_size=10)
    for _ in range(3):
        relay.run_once()
    assert sorted(handled) == sorted(f"m{i}" for i in range(25))
    # Delivery depends on polling, not on a notification that could be missed.
    sql = MIGRATION.read_text() + CLAIM_TYPES_MIGRATION.read_text()
    assert "pg_notify" not in sql and "LISTEN" not in sql


def test_prune_never_removes_an_undelivered_event(pg):
    for key in ("pending", "processing", "dead", "delivered"):
        _emit(pg, ORG, key)
    pg.value("SELECT id FROM public.claim_domain_events('w', 1, 60);")  # 'pending' row becomes processing
    pg.psql(
        """UPDATE public.domain_event_outbox SET status = 'dead', lease_owner = NULL, lease_expires_at = NULL
           WHERE idempotency_key = 'dead';
           UPDATE public.domain_event_outbox SET status = 'delivered', delivered_at = now() - interval '30 days',
             lease_owner = NULL, lease_expires_at = NULL WHERE idempotency_key = 'delivered';
           UPDATE public.domain_event_outbox SET created_at = now() - interval '90 days';"""
    )
    assert pg.value("SELECT public.prune_domain_events(14, 100);") == "1"
    left = pg.value("SELECT string_agg(idempotency_key, ',' ORDER BY idempotency_key) FROM public.domain_event_outbox;")
    assert left == "dead,pending,processing"
