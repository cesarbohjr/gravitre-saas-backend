"""Ordinary signed sales Play only. No selector, experiment, or native preparation."""
import multiprocessing
import os
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
import pytest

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


def test_signed_sales_next_step_restart(monkeypatch, record_property):
    with signed_goal(monkeypatch) as case:
        db, client, settings, http, member, reviewer, reads, route, goal, plan = case
        pg, dsn = client.pg, db.info.dsn
        db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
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
