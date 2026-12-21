"""Ordinary signed sales Play only. No selector, experiment, or native preparation."""
import asyncio
import multiprocessing
import os
import signal
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.db.test_stale_run_committed_write_recovery_pg import SWEEP_COLUMNS, _service_rpc

from app.core.durable_insert import outcome_delivery_id
from app.schedulers import stale_run_recovery_scheduler as scheduler
from app.services import outcome_attribution_service as attribution
from app.services.execution_outcome import _write_audit as terminal_audit, _record_learning as terminal_observation
from app.workflows import audit as audit_writer
from app.workflows.audit import write_audit_event
from app.services.objective_decision_lineage import plan_decision_id
from app.services import stale_run_recovery
from qualify_crm_deal_preflight import (
    ACCOUNT, CHANGE, CID, DEAL, ENV, OPEN, ORG, ReviewProbe, application, fx, hubspot,
    install, signed, signed_goal, transport,
)
from qualify_crm_grant_boundary import ordinary_setup, receipt

pytestmark = fx.requires_pg
PLAY = "pipeline-progression"
ACTION = "hubspot.deals.update"
KEY = "ordinary-sales-next-step"


def execute(http, url, member, body):
    result = http.post(url + "/execute", headers={**member, "Idempotency-Key": KEY}, json=body)
    assert result.status_code == 200, result.status_code
    data = result.json()
    step, = [item for item in data["steps"] if item["playKey"] == PLAY]
    return data["started"], step


def snapshot(dsn, goal, body, play, workflow, run):
    # The source row is independent of both the returned HTTP body and receipt result.
    with psycopg.connect(dsn, autocommit=True) as audit:
        audit.execute("SET default_transaction_read_only=on")
        assert audit.execute("SELECT account,id,stage,writes,next_step FROM fixture_deal").fetchall() == [
            (ACCOUNT, DEAL, OPEN, 1, "Schedule a follow-up")]
        (pid, actor, key, linked, meta), = audit.execute("""
            SELECT id::text,created_by::text,play_key,to_jsonb(workflow_run_ids),metadata FROM play_runs
        """).fetchall()
        assert (pid, actor, key, linked) == (play, fx.REQUESTER, PLAY, [run])
        assert (meta["objective_id"], meta["plan_revision_id"], meta["decision_id"]) == (
            goal, body["revisionId"], body["decisionId"])
        assert meta["objective_execution"]["environment_id"] == fx.ENV_ID
        assert audit.execute("""SELECT id::text,org_id::text,workflow_id::text,triggered_by::text,
            environment,status FROM workflow_runs""").fetchall() == [
            (run, ORG, workflow, fx.REQUESTER, ENV, "completed")]
        saved = receipt(audit, run)
        (event, fact), = audit.execute("""SELECT id::text,metadata FROM intelligence_outcome_events
            WHERE workflow_run_id=%s AND metadata->>'verification_state'='ACTIONED'""", (run,)).fetchall()
        assert fact["governed_receipt"]["receiptId"] == saved[0]
        assert fact["governed_receipt"]["source"] == saved[1]["_approved_measurement_source"]
        counts = audit.execute("""SELECT (SELECT count(*) FROM run_approvals),
            (SELECT count(*) FROM intelligence_outcome_events),
            (SELECT count(*) FROM strategy_performance_records)""").fetchone()
        assert counts[2] == 0
        return saved, event, counts


def replay(host, port, settings, actors, url, body, play, run, done):
    # New interpreter and service client, same disposable database. No reseed, install,
    # or transport response. A replay must return the stored claim before dispatch.
    org, requester, approver = actors
    pg = SimpleNamespace(host=host, port=port, meter=None, review_probe=ReviewProbe(False))
    with psycopg.connect(host=host, port=port, user="postgres", dbname="postgres", autocommit=True) as db:
        db.execute("SET request.jwt.claim.role='service_role'")
        client = fx.InstalledClient(db, pg)
        with pytest.MonkeyPatch.context() as patch:
            unexpected = Mock(side_effect=AssertionError("unexpected transport during replay"))
            patch.setattr(hubspot, "_request", unexpected)
            with application(patch, client, settings) as http:
                durable_outputs(patch, client)
                member = {**signed(requester, settings), "x-org-id": org}
                repeated, step = execute(http, url, member, body)
                assert repeated == [] and step["state"] == "existing_execution"
                assert step["playRunId"] == play
                retry = http.post(f"/api/workflows/runs/{run}/resume", json={"decision": "approved"},
                                  headers={**signed(approver, settings), "x-org-id": org})
                assert retry.status_code == 400, retry.status_code
                unexpected.assert_not_called()
    done.send(os.getpid())
    done.close()


def journal_storage(monkeypatch, db):
    # The ordinary fixture acknowledges journal_graph_dispatch without persisting it.
    # Use the repository SQL for this crash test. Never construct the journal by hand.
    db.execute(SWEEP_COLUMNS)
    v8 = (fx.MIGRATIONS / "20260708161000_outcome_dependency_optimization_v8_v10.sql").read_text()
    assert "-- v10: optimization_suggestions" in v8
    db.execute(v8.split("-- v10: optimization_suggestions", 1)[0])
    for name in ("20261107235500_p27_graph_recovery_leases.sql",
                 "20261215200000_graph_recovery_owner_fence.sql"):
        db.execute((fx.MIGRATIONS / name).read_text())
    original = fx.InstalledClient.rpc

    def rpc(client, name, args):
        if name == "journal_graph_dispatch":
            def invoke():
                with client.db.transaction():
                    client.db.execute("SET LOCAL ROLE service_role")
                    value, = client.db.execute(
                        "SELECT public.journal_graph_dispatch(%s,%s,%s,%s,%s,%s)",
                        (args["p_run_id"], args["p_org_id"], args["p_step_uuid"],
                         Jsonb(args["p_input_snapshot"]), Jsonb(args["p_checkpoint"]),
                         args.get("p_recovery_token"))).fetchone()
                return SimpleNamespace(data=value)
            return SimpleNamespace(execute=invoke)
        if name == "reconcile_write_invoke_idempotency":
            with client.db.transaction():
                client.db.execute("SET LOCAL ROLE service_role")
                return _service_rpc(client.db, [])(name, args)
        return original(client, name, args)

    monkeypatch.setattr(fx.InstalledClient, "rpc", rpc)


def durable_outputs(patch, client):
    # Restore the real writers after application() installs its delivery sinks.
    # Only the database transport is local. No SIEM export or notification delivery.
    patch.setattr(fx.terminal, "_write_audit", terminal_audit)
    patch.setattr(fx.terminal, "_record_learning", terminal_observation)
    patch.setattr(audit_writer, "write_audit_event", write_audit_event)
    patch.setattr(audit_writer, "_schedule_siem_dispatch", lambda *a, **kw: None)
    patch.setattr(attribution, "get_supabase_client", lambda _: client)


def baseline_row(db, run):
    (row,), = db.execute("SELECT to_jsonb(a) FROM agent_action_outcomes a").fetchall()
    assert (row["org_id"], row["workflow_run_id"], row["action_type"]) == (ORG, run, ACTION)
    assert (row["target_entity_type"], row["target_entity_id"]) == ("deal", DEAL)
    assert (row["metric_name"], row["metric_value_before"]) == ("deal_amount", 1000)
    assert row["attribution_window_days"] == 14 and row["action_taken_at"]
    assert row["metric_value_after"] is None and row["measured_at"] is None
    return row


def durable_snapshot(dsn, run, workflow, *, recovered):
    with psycopg.connect(dsn, autocommit=True) as audit:
        audit.execute("SET default_transaction_read_only=on")
        baseline = baseline_row(audit, run)
        if recovered:
            (step,), = audit.execute("""SELECT id::text FROM workflow_steps WHERE run_id=%s AND org_id=%s
                AND status='completed' AND output_snapshot->>'recovered_by'='stale_run_recovery'""",
                (run, ORG)).fetchall()
            # The reconciliation actor is a system name, so the contract audit_logs
            # projection is authoritative here. A UUID actor is required for audit_events.
            (reconciled,), = audit.execute("""SELECT to_jsonb(l) FROM audit_logs l
                WHERE action='workflow.run.write_reconciled'""").fetchall()
            assert (reconciled["org_id"], reconciled["resource_type"], reconciled["resource_id"]) == (
                ORG, "workflow_run", run)
            details = reconciled["details"]
            assert (details["step_id"], details["invoke_action"], details["settlement"]) == (
                step, ACTION, "reconciliation")
            assert details["continued"] is True and details["continued_via"] == "inline"
        else:
            reconciled = None
            assert not audit.execute("SELECT id FROM audit_logs WHERE action='workflow.run.write_reconciled'").fetchall()
        delivery = outcome_delivery_id(ORG, run, "completed", "audit")
        (log,), = audit.execute("""SELECT to_jsonb(l) FROM audit_logs l
            WHERE action='workflow.execute.completed'""").fetchall()
        (event,), = audit.execute("""SELECT to_jsonb(e) FROM audit_events e
            WHERE action='workflow.execute.completed'""").fetchall()
        # Inline completion runs under the signed resumer. Recovery restores the initiator.
        for row, column in ((log, "details"), (event, "metadata")):
            assert (row["id"], row["org_id"], row["actor_id"], row["resource_type"], row["resource_id"]) == (
                delivery, ORG, fx.REQUESTER if recovered else fx.SECOND, "workflow_run", run)
            assert row[column]["status"] == "completed"
        (outcome,), = audit.execute("""SELECT to_jsonb(o) FROM intelligence_outcome_events o
            WHERE outcome_event='workflow_executed'""").fetchall()
        assert (outcome["org_id"], outcome["workflow_run_id"], outcome["workflow_id"]) == (ORG, run, workflow)
        assert outcome["id"] == outcome_delivery_id(ORG, run, "completed", "learning")
        assert outcome["metadata"]["terminal_status"] == "completed"
        # A successful edit on an open deal is neither a measured win nor a training signal.
        assert audit.execute("""SELECT
            (SELECT count(*) FROM intelligence_outcome_events WHERE metadata ? 'verified_from_actioned_outcome_id'
                OR metadata->>'counted_in_total'='true'),
            (SELECT count(*) FROM intelligence_learning_signals),
            (SELECT count(*) FROM strategy_performance_records)""").fetchone() == (0, 0, 0)
        return baseline, reconciled, log, event, outcome


async def automatic_pickup(patch, client, settings):
    # The app's scheduler supplies the scan, thresholds, worker thread and repeat
    # ticks. No run identifier is given to it. Only this fixture's clock advances.
    config = settings.model_copy(update={"stale_run_recovery_enabled": True,
                                         "stale_run_recovery_interval_seconds": 1})
    patch.setattr(scheduler, "get_settings", lambda: config)
    patch.setattr(scheduler, "shared_service_client", lambda *_: client)
    scans = []
    candidates = stale_run_recovery._candidates

    def observe_scan(store, cutoff):
        found = candidates(store, cutoff)
        scans.append(len(found))
        return found

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + (timedelta(hours=2) if scans else timedelta())

    patch.setattr(stale_run_recovery, "_candidates", observe_scan)
    patch.setattr(stale_run_recovery, "datetime", Clock)
    task = scheduler.start_stale_run_recovery_scheduler()
    assert task is not None
    try:
        async with asyncio.timeout(40):
            while len(scans) < 3:
                assert not task.done()
                await asyncio.sleep(0.05)
    finally:
        await scheduler.stop_stale_run_recovery_scheduler(task)
    assert scans == [0, 1, 0], scans
    return scans


def worker(channel, pg, settings, run, recover):
    # Fork only to retain the fixture's random identities and local mocks.
    # Never use the parent's connection. Only the supervisor serves the deal.
    def request(method, path, access_token, **kw):
        assert access_token == "synthetic-only"
        channel.send((method, path, kw))
        return channel.recv()

    with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        db.execute("SET request.jwt.claim.role='service_role'")
        client = fx.InstalledClient(db, pg)
        with pytest.MonkeyPatch.context() as patch, application(patch, client, settings) as http:
            durable_outputs(patch, client)
            patch.setattr(hubspot, "_request", request)
            if not recover:
                result = http.post(f"/api/workflows/runs/{run}/resume", headers=signed(fx.SECOND, settings),
                                   json={"decision": "approved"})
                raise AssertionError(("worker returned before interruption", result.status_code))
            from app.workers import workflow_worker
            patch.setattr(workflow_worker, "get_supabase_client", lambda _: client)
            settle = stale_run_recovery._settle_committed_write
            observed = []

            def trace(*args, **kwargs):
                result = settle(*args, **kwargs)
                observed.append((result.outcome, result.detail))
                return result

            patch.setattr(stale_run_recovery, "_settle_committed_write", trace)
            scans = asyncio.run(automatic_pickup(patch, client, settings))
            channel.send(("sweep", scans, observed))
            assert observed == [("continued", "inline")]
            channel.send(("done", os.getpid(), None))


def interrupted_receipt(dsn, run):
    with psycopg.connect(dsn, autocommit=True) as audit:
        audit.execute("SET default_transaction_read_only=on")
        assert audit.execute("SELECT account,id,stage,writes,next_step FROM fixture_deal").fetchall() == [
            (ACCOUNT, DEAL, OPEN, 1, "Schedule a follow-up")]
        (identity, gen, committed), = audit.execute("""
            SELECT id::text,claim_generation,dispatch_committed_at FROM write_invoke_idempotency
            WHERE authority_run_id=%s AND org_id=%s AND connector_id=%s AND invoke_action=%s
            AND status='in_progress' AND dispatch_claim_generation=claim_generation
            AND recovery_context_bound_at IS NOT NULL AND dispatch_committed_at IS NOT NULL
            AND original_args#>>'{properties,hs_next_step}'=%s
        """, (run, ORG, CID, ACTION, CHANGE["hs_next_step"])).fetchall()
        assert audit.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (1,)
        assert audit.execute("""SELECT r.status,s.status,r.parameters#>>'{_graph_execution,pause_reason}',
            r.parameters#>>'{_graph_execution,recovery_owner}' FROM workflow_runs r JOIN workflow_steps s
            ON r.id=s.run_id AND s.id::text=r.parameters#>>'{_graph_execution,journal_step_uuid}'
            WHERE r.id=%s AND r.org_id=%s""", (run, ORG)).fetchall() == [
                ("running", "running", "executor_in_flight", "run_receipt")]
        assert audit.execute("SELECT count(*) FROM intelligence_outcome_events WHERE metadata ? 'governed_receipt'").fetchone() == (0,)
        baseline = baseline_row(audit, run)
        assert audit.execute("""SELECT count(*) FROM audit_logs
            WHERE action IN ('workflow.run.write_reconciled','workflow.execute.completed')""").fetchone() == (0,)
        return identity, gen, committed, baseline


def interrupt_and_recover(pg, db, settings, run, reads, record_property):
    ctx = multiprocessing.get_context("fork")
    for recovering in (False, True):
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=worker, args=(child, pg, settings, run, recovering))
        proc.start()
        child.close()
        try:
            for _ in range(12):
                assert parent.poll(60), "worker timed out"
                method, path, kw = parent.recv()
                if method == "sweep":
                    record_property("checkpoint", f"scheduler_scans={path} settlement={kw}")
                    assert recovering and path == [0, 1, 0] and kw == [("continued", "inline")]
                    continue
                if method == "done":
                    assert recovering and path == proc.pid and path != killed
                    break
                assert path == f"/crm/v3/objects/deals/{DEAL}"
                if not recovering and method == "GET":
                    # Ordinary deal updates capture the open record before writing.
                    baseline = hubspot._request(method, path, "synthetic-only", **kw)
                    assert baseline["id"] == DEAL and baseline["properties"]["dealstage"] == OPEN
                    assert "hs_next_step" not in baseline["properties"]
                    parent.send(baseline)
                    continue
                assert method == ("GET" if recovering else "PATCH")
                response = hubspot._request(method, path, "synthetic-only", **kw)
                if not recovering:
                    # Commit observed externally, while the signed worker still awaits its response.
                    assert reads and all(stage == OPEN for stage in reads)
                    baseline_count = len(reads)
                    reads.clear()
                    original = interrupted_receipt(db.info.dsn, run)
                    assert proc.is_alive()
                    killed = proc.pid
                    proc.kill()
                    proc.join(10)
                    assert proc.exitcode == -signal.SIGKILL
                    assert interrupted_receipt(db.info.dsn, run) == original
                    record_property("checkpoint", f"SIGKILL before acknowledgement, baseline_reads={baseline_count}, in_progress receipt={original[0]}")
                    # Advance only the abandoned claim's lease. No edits to run, step, journal or result.
                    assert db.execute("""UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'
                        WHERE id=%s AND status='in_progress' AND lease_expires_at>now()""", (original[0],)).rowcount == 1
                    break
                assert kw["params"]["properties"] == "hs_next_step"
                parent.send({"id": response["id"], "properties": {"hs_next_step": response["properties"]["hs_next_step"]}})
            else:
                pytest.fail("unexpected repeated transport")
            proc.join(10)
            if recovering:
                assert proc.exitcode == 0
        finally:
            if proc.is_alive():
                proc.kill()
                proc.join(10)
            parent.close()
    (rid, gen, committed, state, settlement, match), = db.execute("""
        SELECT id::text,claim_generation,dispatch_committed_at,status,result->>'settlement',
               result#>>'{data,reconciliation,matched}' FROM write_invoke_idempotency
    """).fetchall()
    assert (rid, gen, committed) == original[:3]
    assert baseline_row(db, run) == original[3]
    assert (state, settlement, match) == ("completed", "reconciliation", "true")
    assert db.execute("""SELECT status,output_snapshot->>'recovered_by' FROM workflow_steps
        WHERE run_id=%s AND output_snapshot->>'reconciled'='true'""", (run,)).fetchall() == [
            ("completed", "stale_run_recovery")]


def test_signed_sales_inflight_restart(monkeypatch, record_property):
    sales_journey(monkeypatch, record_property, interrupt=True)


def test_signed_sales_next_step_restart(monkeypatch, record_property):
    sales_journey(monkeypatch, record_property, interrupt=False)


def test_signed_sales_dated_loss(monkeypatch, record_property):
    sales_journey(monkeypatch, record_property, interrupt=True, dated=True)


def sales_journey(monkeypatch, record_property, *, interrupt, dated=False):
    with signed_goal(monkeypatch, dated_sales=dated) as case:
        db, client, settings, http, member, reviewer, reads, route, goal, plan = case
        pg, dsn = client.pg, db.info.dsn
        db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
        journal_storage(monkeypatch, db)
        durable_outputs(monkeypatch, client)
        approver = ordinary_setup(db, settings)
        url = f"{route}/{goal}"
        progress = http.get(url + "/progress", headers=member)
        assert progress.status_code == 200
        displayed, = [s for s in progress.json()["plan"] if s["playKey"] == PLAY]
        assert displayed["movesPrimary"] and displayed["measurementEligibility"] == "receipt_required"
        assert [s["playKey"] for s in progress.json()["plan"]] == [s["playKey"] for s in plan["proposed_steps"]]
        decision = plan_decision_id(org_id=ORG, objective_id=goal, revision_id=plan["id"], step_key=PLAY)
        body = {"revisionId": plan["id"], "decisionId": decision}
        workflow = install(db, client, http, member, PLAY, goal)
        sent, researched = [], []
        original = hubspot._request

        def observe(method, path, *args, **kw):
            if method == "PATCH":
                sent.append((path, kw["json_body"]))
            response = original(method, path, *args, **kw)
            if path == "/crm/v3/objects/deals/search":
                row, = response["results"]
                researched.append((row["id"], row["properties"]["dealstage"], row["properties"]["amount"]))
            return response

        monkeypatch.setattr(hubspot, "_request", observe)
        started, step = execute(http, url, member, body)
        assert started == [PLAY] and step["state"] == "started"
        play = step["playRunId"]
        (run, state), = db.execute("SELECT id::text,status FROM workflow_runs").fetchall()
        assert state == "pending_approval"
        path = f"/api/workflows/runs/{run}"
        assert http.post(path + "/approve", headers=member, json={}).status_code == 403
        assert not researched and not sent
        first = http.post(path + "/approve", headers=reviewer, json={})
        assert first.status_code == 200 and first.json()["status"] == "awaiting_approval"

        def parameters():
            return db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run,)).fetchone()[0]

        shown, = parameters()["_graph_execution"]["approval_context"]["proposed_writes"]
        assert researched == [(DEAL, OPEN, "1000")]
        assert CHANGE == {"hs_next_step": "Schedule a follow-up"}
        assert shown["invoke_action"] == ACTION
        assert shown["arguments"] == {"connector_id": CID, "deal_id": DEAL, "properties": CHANGE}
        approve = {"decision": "approved"}
        assert http.post(path + "/resume", headers=member, json=approve).status_code == 403
        assert db.execute("SELECT stage,writes,next_step FROM fixture_deal").fetchall() == [(OPEN, 0, None)]
        assert not sent and db.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (0,)
        if interrupt:
            reads.clear()
            interrupt_and_recover(pg, db, settings, run, reads, record_property)
            assert reads == [OPEN]
        else:
            final = http.post(path + "/resume", headers=approver, json=approve)
            assert final.status_code == 200 and final.json()["status"] == "completed"
        seal, = parameters()[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
        assert all(seal[k] == shown[k] for k in ("invoke_action", "arguments", "fingerprint"))
        before = snapshot(dsn, goal, body, play, workflow, run)
        saved, event, _ = before
        stored = durable_snapshot(dsn, run, workflow, recovered=interrupt)
        reads.clear()
        result = stale_run_recovery._reconcile_from_recovery_context(
            {"id": run, "org_id": ORG, "environment": ENV, "triggered_by": fx.REQUESTER},
            {"step_type": "connector"},
            {"id": saved[0], "invoke_action": ACTION, "connector_id": CID, "original_args": saved[1],
             "claim_generation": saved[2], "dispatch_committed_at": saved[3]}, client, settings)
        assert reads == [OPEN] and result.state == "applied" and result.resource_id == DEAL
        assert result.lookup_action == "hubspot.deals.get"
        assert sent == [(f"/crm/v3/objects/deals/{DEAL}", {"properties": CHANGE})]
        record_property("evidence", f"goal={goal} revision={plan['id']} decision={decision} play={play} run={run}")
        record_property("evidence", f"distinct reviewers, exact proposed field, PATCH=1 GET=applied receipt={saved[0]} action={event}")
        http.close()
        db.close()
        pg.restart()
        assert snapshot(dsn, goal, body, play, workflow, run) == before
        assert durable_snapshot(dsn, run, workflow, recovered=interrupt) == stored
        ctx = multiprocessing.get_context("spawn")
        reader, writer = ctx.Pipe(duplex=False)
        child = ctx.Process(target=replay, args=(pg.host, pg.port, settings, (ORG, fx.REQUESTER, fx.SECOND),
                                                url, body, play, run, writer))
        child.start()
        writer.close()
        child.join(90)
        if child.is_alive():
            child.terminate()
            child.join(5)
            pytest.fail("replay process timed out")
        assert child.exitcode == 0 and reader.poll() and reader.recv() == child.pid != os.getpid()
        reader.close()
        assert snapshot(dsn, goal, body, play, workflow, run) == before
        assert durable_snapshot(dsn, run, workflow, recovered=interrupt) == stored
        if interrupt:
            record_property("checkpoint", f"stable recovery_log={stored[1]['id']} terminal_audit={stored[2]['id']} "
                            f"attribution={stored[0]['id']} workflow_observation={stored[4]['id']} "
                            "no measured result, learning signal or strategy vote")
        record_property("evidence", "database restart, fresh process, existing_execution, repeat resume 400, unchanged source and receipt")
        verify_loss(dsn, pg, settings, goal, plan["id"], run, saved, event, stored, dated, record_property)


def verify_loss(dsn, pg, settings, goal, revision, run, saved, event, stored, dated, record_property):
    """External loss after replay. Only the source changes, never product evidence."""
    from scheduler_tick import run_product_tick
    from observe import observe_update_learning, plan_state as observed_plan, read_update_learning
    from app.services import strategy_performance_ledger as ranking
    from app.services.objective_outcome_receipts import _required_decisions
    from app.services.play_outcome_measurement import claim_key
    from app.outcome_packs.registry import get_recipe
    from app.plays.outcomes import list_play_business_results
    from app.services.objective_outcome_receipts import credit_objective_results
    from app.services.objective_performance_intelligence import qualified_objective_decisions
    from tests.db.test_nexus_signed_goal_decision_proof_pg import _ReadClient

    class SalesEvidenceClient(fx.InstalledClient):
        def table(self, name):
            # Dated pace joins verified rows to their parents by ID. The basic
            # event adapter lacks PostgREST in_(). Preserve every SQL predicate.
            if name in {"intelligence_outcome_events", "intelligence_learning_signals", "strategy_performance_records"}:
                return _ReadClient(self.db).table(name)
            return super().table(name)

    metric = "won_revenue" if dated else "deals_won"
    anchor = datetime.now(UTC)
    lost = anchor + timedelta(days=2)
    with psycopg.connect(dsn, autocommit=True) as app_db, psycopg.connect(dsn, autocommit=True) as audit, \
            pytest.MonkeyPatch.context() as patch:
        audit.execute("SET default_transaction_read_only=on")
        app_db.execute("SET request.jwt.claim.role='service_role'")
        client = SalesEvidenceClient(app_db, pg)
        # Use the existing isolated settings and reopened DB for implicit
        # delivery and explicit planner reads. Never supply candidates or ranks.
        patch.setattr(ranking, "_ledger", None)
        patch.setattr(ranking, "get_settings", lambda: settings)
        patch.setattr(ranking, "get_supabase_client", lambda profile: client if profile is settings else None)
        observer = _ReadClient(audit)
        prior = observed_plan(observer, ORG, goal)
        assert prior["id"] == revision and prior["environment"] == fx.ENV_ID
        assert not prior["candidates"]
        app_db.execute("ALTER TABLE fixture_deal ADD COLUMN closed_at timestamptz")
        reads = transport(patch, app_db, reread=True)
        patch.setattr(attribution, "get_supabase_client", lambda _: client)

        def plan_state():
            (pid, impact, contract), = audit.execute("""
                SELECT p.id::text,p.estimated_impact,g.success_metrics->'contract'
                FROM goal_plans p JOIN goals g ON g.id=p.goal_id AND g.org_id=p.org_id
                WHERE p.goal_id=%s AND p.org_id=%s
                ORDER BY (p.estimated_impact->>'revision')::int DESC NULLS LAST, p.created_at DESC LIMIT 1
            """, (goal, ORG)).fetchall()
            assert impact["environmentId"] == contract["environmentId"] == fx.ENV_ID
            assert contract["metricKey"] == metric
            return pid, impact, contract

        original, _, contract = plan_state()
        assert original == revision
        if dated:
            target = contract["target"]
            window = target["window"]
            assert (target["value"], target["currency"], window["timezone"], window["kind"]) == (
                10000, "USD", "UTC", "dated")
            start = datetime.fromisoformat(window["start"]).replace(tzinfo=UTC)
            end = datetime.fromisoformat(window["end"]).replace(tzinfo=UTC) + timedelta(days=1)
            lost = max(start + timedelta(hours=2), lost)
            assert start < lost < end - timedelta(days=1)

        def tick(clock):
            observed = asyncio.run(run_product_tick(client=client, org_id=ORG, clock=clock, settings=settings))
            summary = observed["summary"]
            record_property("tick", f"{clock.isoformat()} scanned={summary.get('scanned')} "
                            f"failures={summary.get('failed')} errors={summary.get('errors')} "
                            f"pending={summary.get('learning_pending')} replan={observed['replan']}")
            assert all(observed[k] for k in ("loop_completed", "measurement_completed_once", "replan_completed_once"))
            assert summary["verified"] == 0
            return summary

        def decisions():
            return audit.execute("""SELECT id::text,metadata FROM intelligence_outcome_events
                WHERE metadata ? 'verified_from_actioned_outcome_id' ORDER BY id""").fetchall()

        def deliveries():
            signals = audit.execute("""SELECT id::text,polarity,metadata->>'verified_result_id'
                FROM intelligence_learning_signals ORDER BY id""").fetchall()
            votes = audit.execute("""SELECT id::text,outcome_polarity,metadata->>'verified_result_id'
                FROM strategy_performance_records ORDER BY id""").fetchall()
            return signals, votes

        def credit():
            events = list_play_business_results(client, ORG, limit=5000, max_limit=5000, paginate=True)
            balances = credit_objective_results(events, goal)
            assert balances["creditedReceipts"] == balances["verifiedWithoutReceipt"] == 0
            return balances

        tick(anchor + timedelta(hours=1))
        credit()
        early = observed_plan(observer, ORG, goal)
        assert early == prior
        assert not decisions() and deliveries() == ([], []) and not reads
        with psycopg.connect(dsn, autocommit=True) as source:
            assert source.execute("""UPDATE fixture_deal SET stage='closedlost',closed_at=%s
                WHERE account=%s AND id=%s AND stage=%s AND writes=1 AND next_step=%s AND closed_at IS NULL""",
                (lost, ACCOUNT, DEAL, OPEN, CHANGE["hs_next_step"])).rowcount == 1
        due = tick(lost + timedelta(hours=1))
        rows = decisions()
        assert "closedlost" in reads and due["failed"] == len(rows) > 0
        assert len({meta["metric_key"] for _, meta in rows}) == len(rows)
        for _, meta in rows:
            assert meta["verified_from_actioned_outcome_id"] == event
            assert meta["governed_receipt"]["receiptId"] == saved[0]
            assert meta["measurement_source"] == saved[1]["_approved_measurement_source"]
            assert meta["verification_state"] == "VERIFIED FAILURE" and meta["source_of_record_verified"] is True
            assert meta["counted_in_total"] is False and meta["recipe_key"] == "crm-deal-progress"
            assert meta["play_key"] == PLAY and meta["objective_id"] == goal
        (result, primary), = [r for r in rows if r[1]["metric_key"] == metric]
        balances = credit()
        # The open/won-only pipeline-value contribution has no failure predicate.
        assert balances["measurementsClosedWithoutCredit"] == len(rows) == 3
        assert {m["metric_key"] for _, m in rows} == {"opportunities_created", "deals_won", "won_revenue"}
        matching, excluded = qualified_objective_decisions(
            client, ORG, ENV, fx.ENV_ID, {goal}, list_play_business_results(client, ORG, limit=5000, max_limit=5000),
            datetime.min.replace(tzinfo=UTC), lost + timedelta(hours=1))
        assert not excluded, excluded
        assert {d["resultId"] for d in matching} == set(dict(rows))
        assert all(d["receiptId"] == saved[0] and d["revisionId"] == revision and d["workflowRunId"] == run
                   and d["won"] is False for d in matching)
        signals, votes = deliveries()
        for items, polarity in ((signals, "negative"), (votes, "loss")):
            assert all(p == polarity and rid in dict(rows) for _, p, rid in items)
            assert len(items) == len(rows) and {rid for _, _, rid in items} == set(dict(rows))
        record_property("outcome", f"receipt={saved[0]} result={result} metric={metric} "
                        f"pending={balances['measurementsAwaitingVerification']} verified_losses={len(rows)} positive_credit=0 signals={len(signals)} votes={len(votes)}")
        def source_events():
            return [r for (r,) in audit.execute("""
                SELECT to_jsonb(e) FROM intelligence_outcome_events e
                WHERE org_id=%s AND workflow_run_id=%s ORDER BY id""", (ORG, run))]

        actioned, = [r for r in source_events() if r["id"] == event]
        verified = [r for r in source_events() if r["id"] in dict(rows)]
        assert len(verified) == len(rows)
        required = _required_decisions(event, actioned["metadata"])
        pending = required - {m["decision_key"] for _, m in rows}
        unresolved = []
        for candidate in actioned["metadata"]["source_record_candidates"]:
            recipe = get_recipe(candidate["recipe_key"])[1]
            for contribution in recipe.contributions:
                key = claim_key(contribution.metric_key, candidate["system"],
                                candidate["record_type"], str(candidate["record_id"]))
                if f"{event}|{key}" in pending:
                    unresolved.append(f"{recipe.key}/{contribution.metric_key}")
        record_property("pending", f"unsettled={sorted(set(unresolved))}")
        assert len(pending) == balances["measurementsAwaitingVerification"] and len(unresolved) >= len(pending)
        due_learning = read_update_learning(observer, org=ORG, environment=fx.ENV_ID, verified=verified)
        confirmed = observed_plan(observer, ORG, goal)
        successor = plan_state()
        assert successor[2] == contract
        tick(lost + timedelta(hours=2))
        assert plan_state() == successor
        repeated = observed_plan(observer, ORG, goal)
        diagnostic = {}
        learning = observe_update_learning(
            observer, org=ORG, objective=goal, run=run, original=prior, early=early,
            confirmed=confirmed, repeated=repeated, verified=verified, actioned=actioned,
            settings=settings, decision_at=lost + timedelta(hours=1),
            due_learning=due_learning, diagnostic=diagnostic)
        assert learning["one_scoped_shadow_per_eligible_verified_loss"], diagnostic["by_metric"]
        assert learning["learning_replay_identical"] and repeated == confirmed
        record_property("shadow", f"shadows={len(due_learning)} exact_receipt_revision=True replay=stable")
        if dated:
            assert primary["currency"] == "USD" and primary["business_effective_date"] == lost.date().isoformat()
            tick(end - timedelta(hours=1))
            last = plan_state()
            tick(end + timedelta(hours=1))
            terminal = plan_state()
            tick(end + timedelta(hours=2))
            assert terminal == plan_state() and terminal[2] == last[2] == contract
            record_property("dated", f"primary={result} day={primary['business_effective_date']} "
                            f"due={successor[1].get('reason')} last={last[1].get('reason')} "
                            f"terminal={terminal[1].get('reason')}")
            assert last[0] != revision and last[1]["reason"] == "below_target"
            pace = last[1]["verifiedProgress"]["datedOutcome"]
            refs = [{"receiptId": saved[0], "resultId": result}]
            assert pace["status"] == "behind" and pace["measured"] == 0 and pace["expected"] > 0
            assert pace["evidenceRefs"] == refs
            assert terminal[0] != last[0] and terminal[1]["reason"] == "dated_outcome_verdict"
            verdict = terminal[1]["datedVerdict"]
            assert verdict["verdict"] == "inconclusive" and verdict["contributionStatus"] == "missed"
            assert verdict["window"] == window and verdict["evidence"]["evidenceRefs"] == refs
            candidate, = [r["metadata"]["learning_candidate"]["id"] for r in due_learning
                          if r["metadata"]["verified_result_id"] == result]
            assert learning["later_saved_plan_references_candidate"]
            assert confirmed["strategy"]["learningCandidateIds"] == [candidate]
            assert candidate not in confirmed["stale_candidates"]
            assert confirmed["strategy"]["evidenceUsed"] is False
            review = confirmed["shortfall_review"]
            before_order = [step[0] for step in prior["approach"]]
            after_order = [step[0] for step in confirmed["approach"]]
            if review:
                assert review["executionAuthorized"] is False and review["causalSuperiorityEstablished"] is False
                assert review["evidenceFingerprint"] == pace["evidenceFingerprint"]
                assert PLAY in review["deferredPlayKeys"] and review["alternativePlayKeys"]
                assert PLAY not in review["alternativePlayKeys"]
            record_property("review", f"successor={confirmed['id']} candidate={candidate} "
                            f"order_changed={before_order != after_order} "
                            f"review_only={review.get('executionAuthorized') is False} terminal={terminal[0]}")
            assert confirmed["id"] == last[0] and confirmed["signal"] == "dated:behind:" + pace["evidenceFingerprint"]
            assert verdict["evidenceFingerprint"] == pace["evidenceFingerprint"]
        assert read_update_learning(observer, org=ORG, environment=fx.ENV_ID, verified=verified) == due_learning
        assert decisions() == rows and deliveries() == (signals, votes) and credit() == balances
        assert audit.execute("SELECT account,id,stage,writes,next_step,closed_at FROM fixture_deal").fetchall() == [
            (ACCOUNT, DEAL, "closedlost", 1, CHANGE["hs_next_step"], lost)]
        assert audit.execute("""SELECT id::text,original_args,claim_generation,dispatch_committed_at
            FROM write_invoke_idempotency WHERE status='completed'""").fetchall() == [saved]
        assert audit.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (1,)
        assert audit.execute("SELECT id::text,status FROM workflow_runs").fetchall() == [(run, "completed")]
        assert audit.execute("SELECT count(*) FROM play_runs").fetchone() == (1,)
        assert audit.execute("""SELECT to_jsonb(e) FROM audit_events e
            WHERE action='workflow.execute.completed'""").fetchall() == [(stored[3],)]
        assert audit.execute("SELECT id::text FROM agent_action_outcomes").fetchall() == [(stored[0]["id"],)]
