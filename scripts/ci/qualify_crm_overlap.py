"""Disposable signed CRM overlap. No application entry point imports this file."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from pathlib import Path
import time

import psycopg
import pytest

from qualify_crm_deal_preflight import (
    ACCOUNT, CHANGE, CID, DEAL, ENV, OPEN, ORG, PLAYS, application, fx, install, signed_goal,
)
from qualify_crm_ordinary_choice import ORDER, decision, mount, options

pytestmark = fx.requires_pg

# Scheduling barrier only. No changes to the election or either writer.
BARRIER = """
CREATE FUNCTION fixture_wait_after_insert() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(716410);
    RETURN NEW;
END;
$$;
CREATE TRIGGER pause_before_commit AFTER INSERT ON play_runs
    FOR EACH ROW EXECUTE FUNCTION fixture_wait_after_insert();
"""


def session(dsn):
    db = psycopg.connect(dsn, autocommit=True)
    db.execute("SET request.jwt.claim.role='service_role'")
    db.execute("SET statement_timeout='25s'")
    return db


def wait_for(reader, task, pid, blocker):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if task.done():
            pytest.fail(f"HTTP returned {task.result().status_code} before observed SQL overlap")
        reader.execute("SELECT pg_stat_clear_snapshot()")
        row = reader.execute("""SELECT CASE
            WHEN query ILIKE %s THEN 'insert'
            WHEN query ILIKE %s THEN 'goal'
            ELSE 'other' END FROM pg_stat_activity WHERE pid=%s AND state='active'
            AND wait_event_type='Lock' AND %s=ANY(pg_blocking_pids(pid))""",
            ("INSERT INTO %play_runs%", "SELECT id FROM goals%FOR UPDATE%", pid, blocker)).fetchone()
        if row:
            return row[0]
        time.sleep(.02)
    pytest.fail("No confirmed PostgreSQL blocking edge")


def counts(reader):
    return reader.execute("""SELECT (SELECT count(*) FROM fixture_intent),
        (SELECT count(*) FROM play_runs), (SELECT count(*) FROM workflow_runs),
        (SELECT count(*) FROM run_approvals), (SELECT count(*) FROM write_invoke_idempotency),
        (SELECT writes FROM fixture_deal), (SELECT count(*) FROM strategy_performance_records),
        (SELECT count(*) FROM intelligence_outcome_events)""").fetchone()


def preserved(reader, goal, revision, proposals, workflows, winner, key, actor):
    assert reader.execute("SELECT id::text,proposed_steps FROM goal_plans WHERE goal_id=%s",
                          (goal,)).fetchall() == [(revision, proposals)]
    (elected,) = reader.execute("""SELECT org::text,workspace::text,goal::text,revision::text,
        actor::text,selected::text,key_hash,vector FROM fixture_intent""").fetchall()
    assert elected[:5] == (ORG, fx.ENV_ID, goal, revision, actor)
    expected = [key] if winner == "single" else list(PLAYS)
    rows = reader.execute("""SELECT p.id::text,p.play_key,p.created_by::text,p.metadata,
        cardinality(p.workflow_run_ids),w.id::text,w.workflow_id::text,w.triggered_by::text
        FROM play_runs p JOIN workflow_runs w ON w.id=p.workflow_run_ids[1] AND w.org_id=p.org_id
        WHERE w.org_id=%s AND w.environment_id=%s ORDER BY p.play_key""", (ORG, fx.ENV_ID)).fetchall()
    assert [r[1] for r in rows] == sorted(expected)
    assert counts(reader)[:3] == (1, len(expected), len(expected))
    for play, name, author, metadata, length, run, workflow, owner in rows:
        assert (author, length, workflow, owner) == (actor, 1, workflows[name], actor)
        marker = metadata["objective_execution"]
        assert marker["index"] == list(PLAYS).index(name)
        assert metadata["decision_id"] == decision(goal, revision, name)
        assert (metadata["objective_id"], metadata["plan_revision_id"]) == (goal, revision)
        assert (marker["key_digest"], marker["request_digest"]) == elected[6:]
        assert marker.get("mode", "bulk") == winner
        assert elected[5] == (play if winner == "single" else None)
    return [(r[0], r[5]) for r in rows]


def read_http(http, headers, run, play, status, workflow):
    result = http.get("/api/workflows/runs/" + run, headers=headers)
    assert result.status_code == 200
    row = result.json()["run"]
    assert (row["id"], row["workflowId"], row["environment"], row["status"]) == (run, workflow, ENV, status)
    assert row["parameters"]["play"]["run_id"] == play
    return row


def approve(http, reader, member, reviewer, play, run, workflow):
    path = "/api/workflows/runs/" + run
    assert http.post(path+"/approve", headers=member, json={}).status_code == 403
    valid = http.post(path+"/approve", headers=reviewer, json={})
    assert valid.status_code == 200 and valid.json()["status"] == "awaiting_approval"
    proposed = read_http(http, member, run, play, "awaiting_approval", workflow)["parameters"]
    shown, = proposed["_graph_execution"]["approval_context"]["proposed_writes"]
    assert shown["arguments"] == {"connector_id": CID, "deal_id": DEAL, "properties": CHANGE}
    assert shown["invoke_action"] == "hubspot.deals.update"
    consent = {"decision": "approved"}
    assert http.post(path+"/resume", headers=member, json=consent).status_code == 403
    assert counts(reader)[4:7] == (0, 0, 0)
    completed = http.post(path+"/resume", headers=reviewer, json=consent)
    assert completed.status_code == 200 and completed.json()["status"] == "completed"
    parameters, = reader.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run,)).fetchone()
    seal, = parameters[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
    assert all(shown[k] == seal[k] for k in ("arguments", "invoke_action", "fingerprint"))
    assert reader.execute("SELECT approver_id::text FROM run_approvals WHERE run_id=%s",
                          (run,)).fetchall() == [(fx.REVIEWER,)]


def receipt(reader, run):
    (identity, source), = reader.execute("""SELECT id,original_args->'_approved_measurement_source'
        FROM write_invoke_idempotency WHERE authority_run_id=%s AND status='completed' AND org_id=%s
          AND connector_id=%s AND invoke_action='hubspot.deals.update' AND dispatch_committed_at IS NOT NULL
          AND dispatch_claim_generation=claim_generation""", (run, ORG, CID)).fetchall()
    assert source == dict(account=ACCOUNT, connector_id=CID, environment=ENV, record_id=DEAL)
    assert reader.execute("SELECT stage,next_step FROM fixture_deal").fetchone() == (OPEN, CHANGE["hs_next_step"])
    assert counts(reader)[:7] == (1, 1, 1, 1, 1, 1, 0)
    return identity


@pytest.mark.parametrize("case", ["single-same", "single-other", "bulk-same", "bulk-other", "withdraw"])
def test_signed_overlap(monkeypatch, record_property, case):
    with signed_goal(monkeypatch) as setup:
        db, client, settings, http, member, reviewer, _, route, goal, plan = setup
        rev = plan["id"]
        assert [s["playKey"] for s in plan["proposed_steps"]] == ORDER
        workflows = {k: install(db, client, http, member, k, goal) for k in PLAYS}
        options(client, goal, settings, rev)
        db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
        db.execute(Path(__file__).with_name("crm_ordinary_fixture.sql").read_text())
        db.execute(BARRIER)
        dsn = db.info.dsn
        same = case.endswith("-same")
        winner = case.split("-")[0]
        key = list(PLAYS)[0 if same else 1]
        actor = fx.REQUESTER if same or winner == "single" else fx.REVIEWER
        selected = dict(revisionId=rev, decisionId=decision(goal, rev, key), playKey=key)
        bulk = dict(revisionId=rev, decisionId=selected["decisionId"])
        headers = {**member, "Idempotency-Key": "choice-key"}
        bulk_headers = headers if same else {**reviewer, "Idempotency-Key": "bulk-key"}
        url = f"{route}/{goal}/execute"
        with session(dsn) as other, session(dsn) as reader, monkeypatch.context() as patch:
            mount(patch, db, client, settings, http.app)
            # TestClient copies the submitting thread's context into ASGI. Both
            # handlers retain the existing signed member and permission checks.
            legacy = fx.InstalledClient(other, client.pg)
            active = ContextVar("request_db", default=client)
            def lookup(*args, **kwargs):
                return active.get()
            patch.setattr("app.auth.dependencies._get_cached_service_client", lookup)
            patch.setattr(fx.goals, "shared_service_client", lookup)
            patch.setattr(fx.plays, "get_supabase_client", lookup)
            patch.setattr(fx.workflows, "get_supabase_client", lookup)
            ids = {"single": db.info.backend_pid, "bulk": other.info.backend_pid}
            coordinator = reader.info.backend_pid
            assert len({*ids.values(), coordinator}) == 3
            for conn in (db, other):
                assert conn.execute("""SELECT pg_get_userbyid(relowner)=current_user
                      FROM pg_class WHERE oid='play_runs'::regclass""").fetchone() == (True,)
            def send(kind):
                token = active.set(client if kind == "single" else legacy)
                try:
                    if kind == "single":
                        return http.post(url+"-one", headers=headers, json=selected)
                    return http.post(url, headers=bulk_headers, json=bulk)
                finally:
                    active.reset(token)

            with ThreadPoolExecutor(max_workers=2) as pool:
                if case == "withdraw":
                    # The request has passed signed membership when it waits on
                    # this Goal. Commit withdrawal before the locked recheck.
                    with reader.transaction():
                        reader.execute("SELECT id FROM goals WHERE id=%s FOR UPDATE", (goal,))
                        start = pool.submit(send, "single")
                        assert wait_for(reader, start, ids["single"], coordinator) == "goal"
                        reader.execute("UPDATE organization_members SET role='viewer' WHERE org_id=%s AND user_id=%s",
                                       (ORG, fx.REQUESTER))
                    assert start.result(timeout=15).status_code == 409
                    assert counts(reader) == (0,)*8
                    record_property("race", "signed actor withdrawn during SQL wait, no orphan intent or work")
                    return

                loser = "bulk" if winner == "single" else "single"
                reader.execute("SELECT pg_advisory_lock(716410)")
                try:
                    lead = pool.submit(send, winner)
                    assert wait_for(reader, lead, ids[winner], coordinator) == "insert"
                    follow = pool.submit(send, loser)
                    blocked = wait_for(reader, follow, ids[loser], ids[winner])
                    assert blocked == ("insert" if loser == "bulk" else "goal")
                    assert counts(reader) == (0,)*8 and not lead.done() and not follow.done()
                finally:
                    reader.execute("SELECT pg_advisory_unlock(716410)")
                yes, no = lead.result(timeout=20), follow.result(timeout=20)
                assert (yes.status_code, no.status_code) == (200, 409)
            record_property("race", "two signed sessions, PostgreSQL wait chain, no early rows, winner 200 loser 409")
            saved = preserved(reader, goal, rev, plan["proposed_steps"], workflows, winner, key, actor)
            assert counts(reader)[3:] == (0,)*5
            assert reader.execute("SELECT status FROM workflow_runs").fetchall() == [("pending_approval",)]*len(saved)
            if winner == "single":
                (play, run), = saved
                assert yes.json() == dict(playRunId=play, workflow=run, replay=False)
                approve(http, reader, member, reviewer, play, run, workflows[key])
                saved_receipt = receipt(reader, run)
            else:
                assert yes.json()["started"] == list(PLAYS)

        # Rebuild the application and use a new independent reader after the race.
        with session(dsn) as fresh, session(dsn) as audit, monkeypatch.context() as patch:
            assert fresh.info.backend_pid not in ids.values()
            reopened = fx.InstalledClient(fresh, client.pg)
            again = application(patch, reopened, settings)
            mount(patch, fresh, reopened, settings, again.app)
            if winner == "bulk":
                repeat = again.post(url, headers=bulk_headers, json=bulk)
                assert repeat.status_code == 200 and repeat.json()["started"] == []
                assert any(s.get("state") == "existing_execution" and s["playRunId"] == saved[0][0]
                           for s in repeat.json()["steps"])
                assert again.post(url+"-one", headers=headers, json=selected).status_code == 409
                for play, run in saved:
                    wf, = audit.execute("SELECT workflow_id::text FROM workflow_runs WHERE id=%s", (run,)).fetchone()
                    read_http(again, bulk_headers, run, play, "pending_approval", wf)
                assert counts(audit)[3:] == (0,)*5
                record_property("race", "native bulk replay, two original pending workflows and no write")
            else:
                repeat = again.post(url+"-one", headers=headers, json=selected)
                assert repeat.status_code == 200 and repeat.json() == {**yes.json(), "replay": True}
                assert again.post(url, headers=bulk_headers, json=bulk).status_code == 409
                read_http(again, member, run, play, "completed", workflows[key])
                assert again.post(f"/api/workflows/runs/{run}/resume", headers=reviewer,
                                  json={"decision": "approved"}).status_code == 400
                assert receipt(audit, run) == saved_receipt
                record_property("race", "signed run GET and resume refusal on fresh connection, one approved effect and original receipt")
            assert preserved(audit, goal, rev, plan["proposed_steps"], workflows, winner, key, actor) == saved
