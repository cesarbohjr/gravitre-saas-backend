"""O1: an ACTIONED row records the attested recommendation behind its receipted write.

Disposable PostgreSQL with the real handoff, attestation and receipt
migrations plus ``20261212110000_objective_actioned_observed_recommendation``.
The step lineage is registered through the real attestor and
``register_nexus_observed_handoff`` RPCs, as the pre-write binding test does.
Only the receipt row is written directly: its committed shape is what
``committed_run_receipt`` reads, and the dispatch path that produces it is
proven in ``test_objective_freshservice_receipt_pg``.

The read returns the recommendation only when the receipt is the run's one
committed receipt for its action, the run has exactly one handoff for that
action, and the handoff's observation matches its attestation and active pinned grant. Anything else
returns NULL, and the ACTIONED bridge then writes the row with no
recommendation.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest

from app.services import execution_outcome as eo
from app.services import managed_service_desk_tools as desk
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_freshservice_prewrite_binding_pg import _register_observed_lineage

pytestmark = requires_pg
ORG, RUN = worker.ORG_A, worker.RUN
ACTION = desk.FRESHSERVICE_STATUS_WRITE
MIGRATION = next((Path(__file__).resolve().parents[3] / "supabase" / "migrations")
                 .glob("20261212110000_*.sql")).read_text()


def _schema():
    return (*receipt._schema(), MIGRATION, (MIGRATIONS / "20261220063000_require_consent_for_observed_receipt.sql").read_text())


def _consent(db):
    grant = uuid4()
    db.execute("""INSERT INTO nexus_exact_learning_consent
        (grant_id,org_id,environment_id,consumer,policy_version,segment_key,granted_at,expires_at)
        VALUES(%s,%s,%s,'model-selector','v1','seg',now()-interval '1 hour',now()+interval '1 hour')""",
               (grant, ORG, receipt.ENV))
    return grant


def _pinned(db, step):
    grant = _consent(db)
    receipt._register_lineage(db, step)
    assert db.execute("SELECT grant_id FROM nexus_step_consent_pins WHERE step_row_id=%s",
                      (step,)).fetchall() == [(grant,)]
    return grant


def _receipt(db, *, run=RUN, org=ORG, action=ACTION, status="completed", committed=True, generation=(2, 2)):
    rid = uuid4()
    db.execute(
        """INSERT INTO write_invoke_idempotency(id, org_id, idempotency_key, invoke_action, status,
               claim_generation, dispatch_claim_generation, dispatch_committed_at, authority_run_id)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (rid, org, f"k-{rid}", action, status, generation[0], generation[1],
         "2026-12-09T00:00:00+00:00" if committed else None, run))
    return str(rid)


def _read(db, receipt_id, *, role="service_role", org=ORG, run=RUN):
    with db.transaction():
        db.execute(f"SET LOCAL request.jwt.claim.role='{role}'")
        db.execute(f"SET LOCAL ROLE {role}")
        return db.execute("SELECT public.observed_recommendation_for_receipt(%s,%s,%s)",
                          (org, run, receipt_id)).fetchone()[0]


CASES = {
    # case: expected recommendation
    "observed": "rec",
    "no_lineage": None,
    "uncommitted": None,
    "uncertain": None,
    "generation_mismatch": None,
    "second_committed_receipt": None,
    "other_action": None,
    "other_run": None,
    "other_org": None,
    "attestation_moved": None,
}


@pytest.mark.parametrize("case", list(CASES))
def test_observed_recommendation_is_returned_only_for_a_proven_lineage(case):
    with pg_cluster(*_schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = receipt._seed(db)
        if case != "no_lineage":
            _pinned(db, step)
        rid = _receipt(
            db,
            committed=case != "uncommitted",
            status="uncertain" if case == "uncertain" else "completed",
            generation=(3, 2) if case == "generation_mismatch" else (2, 2),
            action="freshservice.tickets.add_note" if case == "other_action" else ACTION,
        )
        if case == "second_committed_receipt":
            _receipt(db)
        if case == "attestation_moved":
            # Evidence edited after registration no longer matches the handoff.
            db.execute("UPDATE nexus_model_call_attestations SET recommendation_id='other'")
        org, run = ORG, RUN
        if case == "other_run":
            run = str(uuid4())
        if case == "other_org":
            org = str(uuid4())
        assert _read(db, rid, org=org, run=run) == CASES[case]


def test_only_service_role_may_read_and_lineage_tables_stay_revoked():
    with pg_cluster(*_schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = receipt._seed(db)
        _pinned(db, step)
        rid = _receipt(db)
        assert _read(db, rid) == "rec"
        for role in ("authenticated", "anon"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                _read(db, rid, role=role)
        # The new read does not reopen the tables it reads.
        for table in ("core_planner_step_handoffs", "nexus_model_call_attestations",
                      "nexus_step_consent_pins", "nexus_exact_learning_consent"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
                db.execute("SET LOCAL ROLE service_role")
                db.execute(f"SELECT 1 FROM {table}")


def _client(db):
    """The bridge's RPC, executed on the disposable database as service_role."""
    def call(name, args):
        assert name == "observed_recommendation_for_receipt"
        value = _read(db, args["p_receipt_id"], org=args["p_org_id"], run=args["p_run_id"])
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=value))
    return SimpleNamespace(rpc=call)


@pytest.mark.parametrize("lineage,expected", [(True, "rec"), (False, None)])
def test_bridge_reads_the_recommendation_through_the_registered_rpc(lineage, expected):
    with pg_cluster(*_schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = receipt._seed(db)
        if lineage:
            _pinned(db, step)
        rid = _receipt(db)
        governed = {"receiptId": rid, "runId": RUN, "action": ACTION}
        assert eo._observed_recommendation(_client(db), ORG, RUN, governed) == expected
        assert eo._observed_recommendation(_client(db), ORG, RUN, None) is None


@pytest.mark.parametrize("change", ["no_pin", "regrant", "expired", "wrong_scope"])
def test_receipt_requires_original_active_consent(change):
    with pg_cluster(*_schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = receipt._seed(db)
        if change == "no_pin":
            _register_observed_lineage(db, step)
            _consent(db)  # a later grant cannot retroactively authorize that observation
            rid = _receipt(db)
        else:
            grant = _pinned(db, step)
            rid = _receipt(db)
            assert _read(db, rid) == "rec"
            if change == "regrant":
                db.execute("UPDATE nexus_exact_learning_consent SET revoked_at=now() WHERE grant_id=%s", (grant,))
                _consent(db)
            elif change == "expired":
                db.execute("UPDATE nexus_exact_learning_consent SET expires_at=now() WHERE grant_id=%s", (grant,))
            else:
                db.execute("UPDATE nexus_exact_learning_consent SET segment_key='other' WHERE grant_id=%s", (grant,))
        assert _read(db, rid) is None
        assert db.execute("SELECT observed_recommendation_id FROM core_planner_step_handoffs").fetchall() == [("rec",)]
        assert db.execute("SELECT status FROM write_invoke_idempotency WHERE id=%s", (rid,)).fetchone() == ("completed",)
