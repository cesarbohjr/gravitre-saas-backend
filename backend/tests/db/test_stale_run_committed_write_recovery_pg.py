"""S2 G3-5 on a disposable PostgreSQL ledger: the stale sweep settles a committed write, once.

A real workflow worker writes through the governed spine (staging, reservation,
recovery binding, dispatch commit) and dies before the receipt is settled: every
finalize from it is lost, so the receipt stays ``in_progress`` with dispatch
committed, exactly the state a SIGKILL after the provider applied the write leaves.
The run and step stay ``running``. Then the real ``recover_stale_runs`` runs with
the real claim RPC as its fence and the real reconcile RPC as its settlement.

Fixture boundary: the provider is a local ticket table, and the read-back reads it.
Nothing here certifies a live provider.
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from app.services import stale_run_recovery as srr
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import Query
from tests.db.test_objective_receipt_outcome_pg import TICKET

pytestmark = requires_pg
ORG, RUN, ACTION, WRITE = receipt.ORG, receipt.RUN, receipt.ACTION, receipt.WRITE
FINALIZE = "finalize_write_invoke_idempotency"
SWEEP_COLUMNS = """
ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS created_at timestamptz DEFAULT now(),
    ADD COLUMN IF NOT EXISTS completed_at timestamptz, ADD COLUMN IF NOT EXISTS error_message text;
ALTER TABLE workflow_steps ADD COLUMN IF NOT EXISTS created_at timestamptz DEFAULT now(),
    ADD COLUMN IF NOT EXISTS started_at timestamptz, ADD COLUMN IF NOT EXISTS completed_at timestamptz,
    ADD COLUMN IF NOT EXISTS input_snapshot jsonb, ADD COLUMN IF NOT EXISTS output_snapshot jsonb,
    ADD COLUMN IF NOT EXISTS error_code text, ADD COLUMN IF NOT EXISTS error_message text,
    ADD COLUMN IF NOT EXISTS is_retryable boolean;
"""


class SweepQuery:
    """The PostgREST calls the sweep makes, as SQL on the disposable database."""

    def __init__(self, db, table):
        self.db, self.table, self.op, self.data, self.where, self.params = db, table, "select", {}, [], []

    def select(self, *_a, **_k): return self
    def order(self, *_a, **_k): return self
    def range(self, *_a, **_k): return self
    def limit(self, *_a, **_k): return self

    def eq(self, col, val):
        self.where.append(sql.Identifier(col) + sql.SQL("::text=%s"))
        self.params.append(str(val))
        return self

    def in_(self, col, values):
        self.where.append(sql.Identifier(col) + sql.SQL("::text = ANY(%s)"))
        self.params.append([str(v) for v in values])
        return self

    def lt(self, col, val):
        self.where.append(sql.Identifier(col) + sql.SQL("<%s::timestamptz"))
        self.params.append(val)
        return self

    def update(self, data):
        self.op, self.data = "update", data
        return self

    def execute(self):
        table = sql.Identifier(self.table)
        values = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in self.data.values()]
        if self.op == "update":
            stmt = sql.SQL("UPDATE {} t SET ").format(table) + sql.SQL(",").join(
                sql.Identifier(k) + sql.SQL("=%s") for k in self.data)
        else:
            stmt = sql.SQL("SELECT to_jsonb(t.*) FROM {} t").format(table)
        if self.where:
            stmt += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(self.where)
        if self.op == "update":
            stmt += sql.SQL(" RETURNING to_jsonb(t.*)")
        rows = self.db.execute(stmt, values + self.params).fetchall()
        return SimpleNamespace(data=[r[0] for r in rows])


def _service_rpc(db, calls):
    """The registered service-role RPCs the sweep calls, executed on the disposable database."""

    def call(name, args):
        calls.append(name)
        if name == "claim_approved_autonomous_write":
            row = db.execute("SELECT public.claim_approved_autonomous_write(%s,%s,%s,%s,%s,%s)",
                             (args["p_org_id"], args["p_run_id"], args["p_key"], args["p_invoke_action"],
                              args["p_logical_action_id"], args["p_lease_seconds"]))
        elif name == "reconcile_write_invoke_idempotency":
            row = db.execute("SELECT public.reconcile_write_invoke_idempotency(%s,%s,%s,%s)",
                             (args["p_org_id"], args["p_key"], args["p_status"], Jsonb(args["p_result"])))
        else:
            raise AssertionError(f"unexpected RPC {name}")
        value = row.fetchone()[0]
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=value))

    return call


@pytest.mark.parametrize("provider_state", ["applied", "applied_not_attributable", "not_applied"])
def test_sweep_settles_a_committed_write_once_or_flags_it(provider_state, monkeypatch):
    with pg_cluster(*receipt._schema(), SWEEP_COLUMNS) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = receipt._seed(db)
        receipt.approve_directly(db)
        db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s", (step,))
        db.execute("SET request.jwt.claim.role='service_role'")
        monkeypatch.setattr(worker, "ACTION", ACTION)
        route_client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None))
        monkeypatch.setattr(worker.PgClient, "table", lambda _, t: route_client.table(t), raising=False)
        monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification",
                            lambda **_: None)

        writes, reads = [], []
        original = worker.SqlRpc.execute

        def ledger(request):
            if request.name == FINALIZE:
                raise ConnectionError("worker killed before the receipt was settled")
            return original(request)
        monkeypatch.setattr(worker.SqlRpc, "execute", ledger)

        def provider(ctx, args):
            db.execute("UPDATE fixture_tickets SET status=%s WHERE id=%s", (args["status"], TICKET))
            writes.append(ctx.run_id)
            return worker.NormalizedResult(success=True, action=ACTION, data={"ticket": {"id": TICKET, "status": 4}})

        def read_ticket(ctx, read_action, params):
            reads.append((read_action, dict(params)))
            status, = db.execute("SELECT status FROM fixture_tickets WHERE id=%s", (TICKET,)).fetchone()
            # The normalized response names the connection that served the read, as the real path does.
            return worker.NormalizedResult(success=True, action=read_action, connector_id=params.get("connector_id"),
                                           data={"ticket": {"id": TICKET, "status": status}})
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", read_ticket)

        if provider_state == "applied":
            receipt.record_proves_the_write(monkeypatch)

        # 1. The provider applies the write; the worker dies before settling the receipt.
        try:
            worker.child_worker(pg.host, pg.port, "", "lineage", "", lineage=True,
                                local_executor=provider, write_params=dict(WRITE))
        except AssertionError:
            pass
        assert writes == [RUN]
        receipt_id, status, committed, bound = db.execute(
            """SELECT id::text, status, dispatch_committed_at IS NOT NULL AND dispatch_claim_generation=claim_generation,
                      recovery_context_bound_at IS NOT NULL FROM write_invoke_idempotency""").fetchone()
        assert (status, committed, bound) == ("in_progress", True, True)
        # What the dead worker leaves: run and step running, no activity since, the claim lease lapsed.
        db.execute("UPDATE workflow_runs SET status='running', created_at=now()-interval '3 hours' WHERE id=%s",
                   (RUN,))
        db.execute("""UPDATE workflow_steps SET status='running', created_at=now()-interval '3 hours',
                      started_at=now()-interval '3 hours', completed_at=NULL, output_snapshot=NULL,
                      input_snapshot=NULL WHERE id=%s""", (step,))
        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        if provider_state == "not_applied":
            db.execute("UPDATE fixture_tickets SET status=2 WHERE id=%s", (TICKET,))

        # 2. One tick of the real sweep.
        rpc_calls, continued, audits = [], [], []
        client = SimpleNamespace(table=lambda t: SweepQuery(db, t), rpc=_service_rpc(db, rpc_calls))
        monkeypatch.setattr("app.workers.workflow_dispatch.try_enqueue_workflow_run_sync",
                            lambda settings, c, **kw: continued.append(kw) or True)
        monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda c, **kw: audits.append(kw))
        monkeypatch.setattr("app.workflows.repository.mirror_legacy_run_to_contract", lambda *a, **k: None)
        out = srr.recover_stale_runs(client, threshold_minutes=5, dry_run=False,
                                     now=datetime.now(timezone.utc), settings=object())

        ledger_row = db.execute("SELECT id::text, status, result FROM write_invoke_idempotency").fetchone()
        step_row = db.execute("SELECT status, error_code, output_snapshot FROM workflow_steps WHERE id=%s",
                              (step,)).fetchone()
        run_status, = db.execute("SELECT status FROM workflow_runs WHERE id=%s", (RUN,)).fetchone()
        assert writes == [RUN]  # never re-dispatched
        assert rpc_calls[0] == "claim_approved_autonomous_write"  # the fence is the existing claim
        assert reads and all(a == "freshservice.tickets.get" and p.get("connector_id") == WRITE["connector_id"]
                             for a, p in reads)
        if provider_state == "applied":
            assert out["by_outcome"] == {"continued": 1}
            assert ledger_row[:2] == (receipt_id, "completed")
            evidence = ledger_row[2]["data"]["reconciliation"]
            assert ledger_row[2]["settlement"] == "reconciliation"
            assert evidence["resource_id"] == str(TICKET)
            assert evidence["compared"] == [{"field": "status", "sealed": "4", "observed": "4", "match": True}]
            assert step_row[0] == "completed" and step_row[2]["reconciled"] is True
            # The continuation job carries the recovery key, so a repeated enqueue is one job.
            from app.workflows.recovery_continuation import recovery_job_key
            assert run_status == "running" and continued == [{"org_id": ORG, "workflow_id": receipt.WF,
                                                              "run_id": RUN,
                                                              "idempotency_key": recovery_job_key(RUN)}]
            assert rpc_calls.count("reconcile_write_invoke_idempotency") == 1

            # A second sweep acting on the same stale snapshot settles nothing and continues nothing.
            stale_steps = [{"id": step, "step_id": "write-1", "step_type": "invoke_tool", "status": "running"}]
            run = {"id": RUN, "org_id": ORG, "workflow_id": receipt.WF, "environment": "acceptance",
                   "triggered_by": receipt.REQUESTER}
            again = srr._settle_committed_write(client, run, stale_steps, datetime.now(timezone.utc), object())
            assert again.outcome == "skip"
            assert len(continued) == 1 and rpc_calls.count("reconcile_write_invoke_idempotency") == 1
            assert db.execute("SELECT status, result->>'settlement' FROM write_invoke_idempotency"
                              ).fetchone() == ("completed", "reconciliation")
        else:
            assert out["by_outcome"] == {"flagged_for_review": 1}
            assert ledger_row[:2] == (receipt_id, "uncertain")  # fenced, never settled
            assert step_row[:2] == ("failed", "interrupted") and run_status == "flagged_for_review"
            # Whoever checks the held run can see why it wasn't confirmed.
            why = {"applied_not_attributable": "change_not_attributable", "not_applied": "record_field_mismatch_not_authoritative"}
            assert [a["metadata"]["not_settled"] for a in audits] == [f"reconciliation_unknown:{why[provider_state]}"]
            assert continued == [] and "reconcile_write_invoke_idempotency" not in rpc_calls
        assert writes == [RUN]
