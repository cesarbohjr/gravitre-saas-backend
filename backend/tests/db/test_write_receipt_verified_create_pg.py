"""A9 for creates on a disposable PostgreSQL ledger (Core ruling, #638 7686358689).

The record a governed create made is recorded once on its receipt, under the claim generation that
completed it: never on an open, failed, uncommitted or reclaimed receipt, never changed or cleared, and
the same id again is a no-op. ``original_args`` is untouched. Nothing here touches a managed database.
"""
from __future__ import annotations

import json
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg
ORG = receipt.ORG
MIGRATION = MIGRATIONS / "20261214040000_write_receipt_verified_create_record.sql"
ARGS = {"connector_id": "conn-hs", "properties": {"dealname": "Acme expansion", "dealstage": "appointmentscheduled"}}


@pytest.fixture(scope="module")
def db():
    with pg_cluster(*receipt._schema(), MIGRATION.read_text()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as conn:
        conn.execute("INSERT INTO organizations (id) VALUES (%s) ON CONFLICT DO NOTHING", (ORG,))
        yield conn


def _receipt(db, *, status="completed", generation=2, dispatch_generation=2, committed=True) -> str:
    key = f"create:{uuid4()}"
    db.execute(
        """INSERT INTO write_invoke_idempotency (org_id, idempotency_key, invoke_action, status, claim_generation,
               dispatch_claim_generation, dispatch_committed_at, original_args)
           VALUES (%s, %s, 'hubspot.deals.create', %s, %s, %s, %s, %s)""",
        (ORG, key, status, generation, dispatch_generation, "2026-12-14T03:00:00Z" if committed else None, Jsonb(ARGS)))
    return key


def _record(db, key, generation, record_id, role="service_role") -> dict:
    db.execute(f"SET ROLE {role}")
    try:
        value = db.execute("SELECT public.record_verified_create(%s, %s, %s, %s)",
                           (ORG, key, generation, record_id)).fetchone()[0]
    finally:
        db.execute("RESET ROLE")
    return value if isinstance(value, dict) else json.loads(value)


def _row(db, key) -> tuple:
    return db.execute("""SELECT verified_record_id, verified_record_generation, original_args
                         FROM write_invoke_idempotency WHERE idempotency_key=%s""", (key,)).fetchone()


def test_the_completing_generation_records_the_id_once_and_again_is_a_no_op(db):
    key = _receipt(db)
    assert _record(db, key, 2, "9002000") == {"outcome": "recorded", "already": False}
    assert _record(db, key, 2, "9002000") == {"outcome": "recorded", "already": True}
    assert _row(db, key) == ("9002000", 2, ARGS)  # original_args untouched


def test_a_recorded_id_never_changes(db):
    key = _receipt(db)
    _record(db, key, 2, "9002000")
    assert _record(db, key, 2, "9002001") == {"outcome": "rejected", "reason": "already_recorded"}
    for stmt in ("UPDATE write_invoke_idempotency SET verified_record_id='9002001' WHERE idempotency_key=%s",
                 "UPDATE write_invoke_idempotency SET verified_record_id=NULL WHERE idempotency_key=%s",
                 "UPDATE write_invoke_idempotency SET verified_record_generation=3 WHERE idempotency_key=%s"):
        with pytest.raises(psycopg.errors.CheckViolation, match="verified_record_is_write_once"):
            db.execute(stmt, (key,))
    assert _row(db, key)[:2] == ("9002000", 2)


@pytest.mark.parametrize(("seed", "generation", "record_id", "reason"), [
    ({"status": "in_progress"}, 2, "9002000", "not_the_completing_generation"),
    ({"status": "uncertain"}, 2, "9002000", "not_the_completing_generation"),
    ({"status": "failed"}, 2, "9002000", "not_the_completing_generation"),
    ({"committed": False}, 2, "9002000", "not_the_completing_generation"),
    ({"dispatch_generation": 1}, 2, "9002000", "not_the_completing_generation"),  # reclaimed after dispatch
    ({}, 1, "9002000", "not_the_completing_generation"),                          # a stale generation
    ({}, 2, "deal-abc", "invalid_record_id"),
    ({}, 2, "0", "invalid_record_id"),
])
def test_nothing_is_recorded_outside_the_completing_generation(db, seed, generation, record_id, reason):
    key = _receipt(db, **seed)
    assert _record(db, key, generation, record_id) == {"outcome": "rejected", "reason": reason}
    assert _row(db, key)[:2] == (None, None)


def test_only_the_service_role_may_record(db):
    key = _receipt(db)
    for role in ("anon", "authenticated"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            _record(db, key, 2, "9002000", role=role)
    assert _row(db, key)[:2] == (None, None)
