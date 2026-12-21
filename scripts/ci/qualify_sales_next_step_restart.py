"""Ordinary signed sales Play only. No selector, experiment, or native preparation."""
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

from app.services.objective_decision_lineage import plan_decision_id
from app.services import stale_run_recovery
from qualify_crm_deal_preflight import (
    ACCOUNT, CHANGE, CID, DEAL, ENV, OPEN, ORG, ReviewProbe, application, fx, hubspot,
    install, signed, signed_goal,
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
            now = datetime.now(UTC) + timedelta(hours=2)
            first = stale_run_recovery.recover_stale_runs(client, dry_run=False, settings=settings, now=now)
            channel.send(("sweep", first["by_outcome"], observed))
            assert first["by_outcome"] == {"continued": 1} and observed == [("continued", "inline")]
            again = stale_run_recovery.recover_stale_runs(client, dry_run=False, settings=settings, now=now)
            assert again["candidates"] == again["applied"] == 0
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
        return identity, gen, committed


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
                    record_property("checkpoint", f"sweep={path} settlement={kw}")
                    assert recovering and path == {"continued": 1}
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
    assert (rid, gen, committed) == original
    assert (state, settlement, match) == ("completed", "reconciliation", "true")
    assert db.execute("""SELECT status,output_snapshot->>'recovered_by' FROM workflow_steps
        WHERE run_id=%s AND output_snapshot->>'reconciled'='true'""", (run,)).fetchall() == [
            ("completed", "stale_run_recovery")]


def test_signed_sales_inflight_restart(monkeypatch, record_property):
    sales_journey(monkeypatch, record_property, interrupt=True)


def test_signed_sales_next_step_restart(monkeypatch, record_property):
    sales_journey(monkeypatch, record_property, interrupt=False)


def sales_journey(monkeypatch, record_property, *, interrupt):
    with signed_goal(monkeypatch) as case:
        db, client, settings, http, member, reviewer, reads, route, goal, plan = case
        pg, dsn = client.pg, db.info.dsn
        db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
        if interrupt:
            journal_storage(monkeypatch, db)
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
        sent = []
        original = hubspot._request

        def observe(method, path, *args, **kw):
            if method == "PATCH":
                sent.append((path, kw["json_body"]))
            return original(method, path, *args, **kw)

        monkeypatch.setattr(hubspot, "_request", observe)
        started, step = execute(http, url, member, body)
        assert started == [PLAY] and step["state"] == "started"
        play = step["playRunId"]
        (run, state), = db.execute("SELECT id::text,status FROM workflow_runs").fetchall()
        assert state == "pending_approval"
        path = f"/api/workflows/runs/{run}"
        assert http.post(path + "/approve", headers=member, json={}).status_code == 403
        first = http.post(path + "/approve", headers=reviewer, json={})
        assert first.status_code == 200 and first.json()["status"] == "awaiting_approval"

        def parameters():
            return db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run,)).fetchone()[0]

        shown, = parameters()["_graph_execution"]["approval_context"]["proposed_writes"]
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
        record_property("evidence", "database restart, fresh process, existing_execution, repeat resume 400, unchanged source and receipt")
