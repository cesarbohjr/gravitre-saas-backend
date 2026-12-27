"""Receipt finalization after a provider-applied write, then restart (disposable PostgreSQL).

The provider applies the governed write, but settling its durable receipt fails.
Real, on one disposable PostgreSQL ledger: the workflow worker -> handler ->
``invoke_tool`` write spine with its staging, reservation, recovery-binding,
dispatch-commit, finalize and reconcile RPCs, and the workflow runtime's own
reconciliation read-back. Fixture boundary: the provider is a local ticket table
the executor changes, and a lost finalize is a transport error raised on the way
to the real finalize RPC. Nothing here certifies a live provider.

Cases (each applies the provider write exactly once):

* ``finalize_lost``: the answer to the ``completed`` finalize is lost.
* ``ledger_down``: every finalize from the first worker is lost, so the receipt
  stays reserved with dispatch committed.
* ``late_finalize_after_restart``: the worker's lease lapses during the provider
  call and a restarted worker takes the reservation; the first worker's late
  finalize must not settle it.

Invariants for every case: the first worker never reports success; no restart
writes again; no completed receipt exists until reconciliation reads the ticket
back; reconciliation settles that same receipt once; later restarts replay it.
The finalizer may or may not attempt an uncertain fallback after a lost
``completed`` settle (this tree does because its logger call raises; with #644 it
returns an uncertain result without one, leaving the reservation held until its
lease lapses). Both shapes are accepted and both must hold the invariants.
"""
from __future__ import annotations

from types import SimpleNamespace

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.tool_types import ToolOutcomeUncertainError
from app.workflows import execution_engine_runtime as runtime
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import Query
from tests.db.test_objective_receipt_outcome_pg import TICKET, Client
from tests.db.test_objective_reviewer_eligibility_pg import _rpc

pytestmark = requires_pg
ORG, RUN, ACTION, WRITE = receipt.ORG, receipt.RUN, receipt.ACTION, receipt.WRITE
FINALIZE, CLAIM = "finalize_write_invoke_idempotency", "claim_approved_autonomous_write"


@pytest.mark.parametrize("case", ["finalize_lost", "ledger_down", "late_finalize_after_restart"])
def test_unsettled_receipt_survives_restart_and_settles_once(case, monkeypatch):
    with pg_cluster(*receipt._schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = receipt._seed(db)
        receipt.approve_directly(db)
        db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s", (step,))
        db.execute("SET request.jwt.claim.role='service_role'")
        monkeypatch.setattr(worker, "ACTION", ACTION)
        route_client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=_rpc(db))
        monkeypatch.setattr(worker.PgClient, "table", lambda _, t: route_client.table(t), raising=False)
        monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification",
                            lambda **_: None)

        writes, trace, claims, lost = [], [], [], {"on": True}
        original = worker.SqlRpc.execute

        def ledger(request):
            if request.name == CLAIM:
                claims.append(dict(request.args))
            if request.name == FINALIZE and lost["on"]:
                status = request.args.get("p_status")
                if case == "ledger_down" or (case == "finalize_lost" and status == "completed"):
                    trace.append((FINALIZE, status, "lost"))
                    raise ConnectionError("finalize answer lost in transit")
            result = original(request)
            body = result.data if isinstance(result.data, dict) else {}
            trace.append((request.name, request.args.get("p_status"), body.get("outcome")))
            return result
        monkeypatch.setattr(worker.SqlRpc, "execute", ledger)

        def restart_claim():
            # What a restarted worker's reservation does once the first lease has lapsed.
            db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
            return original(worker.SqlRpc(pg.host, pg.port, CLAIM, claims[0])).data

        def provider(ctx, args):
            assert ctx.run_id == RUN and args["ticket_id"] == TICKET
            db.execute("UPDATE fixture_tickets SET status=%s WHERE id=%s", (args["status"], TICKET))
            writes.append(ctx.run_id)
            if case == "late_finalize_after_restart":
                taken = restart_claim()
                assert (taken["outcome"], taken.get("reason")) == ("blocked", "reconciliation_required")
            return worker.NormalizedResult(success=True, action=ACTION, data={"ticket": {"id": TICKET, "status": 4}})

        # Independently modeled provider-account identity. Do not echo the
        # requested connector into the observed response: wrong-source reads
        # must be refused even when record ID and status match.
        observed_connector = {"id": "qa-freshservice"}
        def read_ticket(ctx, read_action, params):
            assert ctx.org_id == ORG and ctx.environment_name == "acceptance"
            assert ctx.connector_id == WRITE["connector_id"]
            assert read_action == "freshservice.tickets.get"
            status, = db.execute("SELECT status FROM fixture_tickets WHERE id=%s", (TICKET,)).fetchone()
            return worker.NormalizedResult(success=True, action=read_action,
                                           connector_id=observed_connector["id"], data={"ticket": {"id": TICKET, "status": status}})
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", read_ticket)

        def run_worker():
            try:
                return worker.child_worker(pg.host, pg.port, "", "lineage", "", lineage=True,
                                           local_executor=provider, write_params=dict(WRITE))
            except AssertionError:
                return None  # the handler saw an unsuccessful write; the ledger says why

        def rows():
            return db.execute("""SELECT id::text, status, dispatch_committed_at IS NOT NULL,
                                        dispatch_claim_generation = claim_generation
                                 FROM write_invoke_idempotency""").fetchall()

        client = Client(db)

        def reconcile_rpc(name, args):
            assert name == "reconcile_write_invoke_idempotency"
            row = db.execute("SELECT public.reconcile_write_invoke_idempotency(%s,%s,%s,%s)",
                             (args["p_org_id"], args["p_key"], args["p_status"], Jsonb(args["p_result"])))
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=row.fetchone()[0]))
        runtime_ctx = SimpleNamespace(
            settings=SimpleNamespace(write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
                                     private_connector_runtime_enabled=False,
                                     nexus_durable_core_handoff_enabled=True),
            org_id=ORG, user_id=receipt.REVIEWER, run_id=RUN, environment_name="acceptance", parameters={},
            client=SimpleNamespace(table=client.table, rpc=reconcile_rpc))
        config = {"action": ACTION, "params": dict(WRITE)}
        unconfirmed = ToolOutcomeUncertainError("the write could not be durably settled", details={
            "action": ACTION, "params": dict(WRITE), "requires_reconciliation": True})

        def reconcile(*, expect_applied=True):
            recon = runtime._reconcile_step(runtime_ctx, step_type="invoke_tool", config=config, exc=unconfirmed)
            if expect_applied:
                assert recon.state == "applied", recon.as_dict()
            else:
                assert recon.state == "unknown", recon.as_dict()
            return runtime._reconciled_step_output(runtime_ctx, recon, config, {}, unconfirmed)

        # 1. The provider applies the write, but the receipt is not settled as completed.
        assert not run_worker()
        assert writes == [RUN]
        assert db.execute("SELECT status FROM fixture_tickets").fetchone() == (4,)
        (receipt_id, status, committed, own_generation), = rows()
        assert committed and own_generation
        assert ("commit_run_write_dispatch", None, "committed") in trace
        settles = [t for t in trace if t[0] == FINALIZE]
        # The first settle attempt is the completed one; anything after it is an uncertain
        # fallback. Whether that fallback runs depends on how the finalizer reports an
        # unconfirmed settle (it does on this tree; with #644 it returns without one), so
        # both shapes are accepted and each must stay fail-closed below.
        first = {"finalize_lost": "lost", "ledger_down": "lost", "late_finalize_after_restart": "rejected"}[case]
        assert settles[0] == (FINALIZE, "completed", first)
        assert all(s == "uncertain" for _, s, _ in settles[1:]) and len(settles) <= 2
        assert not any(outcome == "finalized" and s == "completed" for _, s, outcome in settles)
        fallback = settles[1][2] if len(settles) == 2 else None
        if case == "finalize_lost":
            assert (status, fallback) in (("uncertain", "finalized"), ("in_progress", None))
        elif case == "ledger_down":
            assert (status, fallback) in (("in_progress", "lost"), ("in_progress", None))
        else:
            # The first worker's claim was taken: its late settles are refused.
            assert (status, fallback) in (("uncertain", "rejected"), ("uncertain", None))
        assert committed_run_receipt(client, ORG, RUN, ACTION) is None
        # The runtime refuses an absent or substituted key. Bind the actual key
        # captured from the original fenced claim, not a guessed action lookup.
        assert runtime._reconcile_step(runtime_ctx, step_type="invoke_tool", config=config,
                                       exc=unconfirmed).detail == "durable_recovery_key_missing"
        key, = db.execute("SELECT idempotency_key FROM write_invoke_idempotency").fetchone()
        assert key == claims[0]["p_key"]
        unconfirmed.details["idempotency_key"] = "wrong-key"
        assert runtime._reconcile_step(runtime_ctx, step_type="invoke_tool", config=config,
                                       exc=unconfirmed).detail == "durable_recovery_context_unavailable"
        unconfirmed.details["idempotency_key"] = key

        # 2. Restarts on the same ledger never write again.
        lost["on"] = False
        if status == "in_progress":
            # While the first lease is live the reservation is in flight: a restart is
            # blocked and reconciliation cannot settle it yet.
            assert not run_worker()
            assert writes == [RUN] and rows()[0][1] == "in_progress"
            assert reconcile(expect_applied=False)["receipt_settlement"] != "settled"
            assert rows()[0][1] == "in_progress"
        db.execute("UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'")
        assert not run_worker()
        assert writes == [RUN]
        assert [r[:2] for r in rows()] == [(receipt_id, "uncertain")]
        assert committed_run_receipt(client, ORG, RUN, ACTION) is None

        # 3. A value-identical read from another account cannot settle the
        # receipt. The correct independent source then settles it exactly once.
        observed_connector["id"] = "wrong-freshservice-account"
        assert reconcile(expect_applied=False)["receipt_settlement"] != "settled"
        assert rows()[0][1] == "uncertain" and writes == [RUN]
        assert committed_run_receipt(client, ORG, RUN, ACTION) is None
        observed_connector["id"] = "qa-freshservice"
        # The right account's ticket holds the value, but not who changed it: still unconfirmed.
        assert reconcile(expect_applied=False)["receipt_settlement"] != "settled"
        assert rows()[0][1] == "uncertain" and writes == [RUN]
        receipt.record_proves_the_write(monkeypatch)
        # The runtime's reconciliation reads the ticket back and settles the same receipt.
        assert reconcile()["receipt_settlement"] == "settled"
        assert db.execute("SELECT id::text, status, result->>'settlement' FROM write_invoke_idempotency"
                          ).fetchall() == [(receipt_id, "completed", "reconciliation")]
        settled = committed_run_receipt(client, ORG, RUN, ACTION)
        assert settled is not None

        # Settlement is final: neither the runtime nor the ledger RPC can settle it again.
        assert reconcile(expect_applied=False)["receipt_settlement"] != "settled"
        key, = db.execute("SELECT idempotency_key FROM write_invoke_idempotency").fetchone()
        verdict = reconcile_rpc("reconcile_write_invoke_idempotency", {
            "p_org_id": ORG, "p_key": key, "p_status": "failed", "p_result": {}}).execute().data
        assert verdict["outcome"] == "rejected"
        assert db.execute("SELECT id::text, status, result->>'settlement' FROM write_invoke_idempotency"
                          ).fetchall() == [(receipt_id, "completed", "reconciliation")]

        # 4. A restart after settlement replays the receipt: same ID, no second write.
        db.execute("UPDATE workflow_runs SET status='running' WHERE id=%s", (RUN,))
        db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s", (step,))
        assert run_worker()
        assert writes == [RUN]
        assert (CLAIM, None, "replay") in trace
        assert [r[:2] for r in rows()] == [(receipt_id, "completed")]
        assert committed_run_receipt(client, ORG, RUN, ACTION) == settled
