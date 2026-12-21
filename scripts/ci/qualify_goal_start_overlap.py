"""Ordinary signed Goal starts. No approval, outcome, provider or role provisioning."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from app.routers import goal_play_selection
from app.services.objective_decision_lineage import plan_decision_id
from qualify_crm_overlap import BARRIER, session, wait_for
from qualify_revenue_eligibility import bind_intake_reader
from qualify_revenue_recurrence import PLAY, RIVAL, response
from qualify_sales_next_step_restart import ENV, ORG, fx, install, ordinary_setup, signed, signed_goal

pytestmark = fx.requires_pg


def inventory(conn):
    return conn.execute("""
        SELECT current_user, rolsuper, rolbypassrls,
               pg_get_userbyid(relowner) = current_user,
               has_table_privilege('organization_members', 'SELECT'),
               has_table_privilege('goals', 'UPDATE'),
               has_table_privilege('play_runs', 'INSERT'),
               has_table_privilege('workflow_runs', 'INSERT')
          FROM pg_roles CROSS JOIN pg_class
         WHERE rolname=current_user AND pg_class.oid='play_runs'::regclass
    """).fetchone()


def snapshot(reader):
    return reader.execute("""
        SELECT (SELECT count(*) FROM play_runs),
               (SELECT count(*) FROM workflow_runs),
               (SELECT count(*) FROM run_approvals),
               (SELECT count(*) FROM write_invoke_idempotency),
               (SELECT writes FROM fixture_deal),
               (SELECT count(*) FROM strategy_performance_records)
    """).fetchone()


@pytest.mark.parametrize("first,second,restricted", [
    pytest.param(RIVAL, "bulk", False, id="single-first"),
    pytest.param("bulk", RIVAL, False, id="bulk-first"),
    pytest.param(PLAY, RIVAL, False, id="competing-singles"),
    pytest.param(RIVAL, "bulk", True, id="service-single-first"),
    pytest.param("bulk", RIVAL, True, id="service-bulk-first"),
])
def test_member_overlap(monkeypatch, first, second, restricted, record_property):
    bind_intake_reader(monkeypatch)
    with signed_goal(monkeypatch, dated_sales=True) as setup:
        db, client, settings, http, admin, _, _, route, goal, plan = setup
        http.app.include_router(goal_play_selection.router)
        ordinary_setup(db, settings)
        workflows = {k: install(db, client, http, admin, k, goal) for k in (PLAY, RIVAL)}
        assert len(set(workflows.values())) == 2
        db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
        db.execute(Path(__file__).with_name("ordinary_goal_selection.sql").read_text())
        db.execute(BARRIER)
        revision = plan["id"]
        url = f"{route}/{goal}/execute"
        # Distinct ordinary members, neither of the setup administrators.
        actors = [str(uuid4()), str(uuid4())]
        for actor in actors:
            db.execute("INSERT INTO auth.users(id) VALUES (%s)", (actor,))
            db.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'member')",
                       (ORG, actor))
        headers = [{**signed(a, settings), "Idempotency-Key": f"ordinary-{i}"} for i, a in enumerate(actors)]
        decisions = {k: plan_decision_id(org_id=ORG, objective_id=goal,
                                        revision_id=revision, step_key=k) for k in workflows}
        dsn = db.info.dsn
        with session(dsn) as left, session(dsn) as right, session(dsn) as reader:
            reader.execute("SET default_transaction_read_only=on")
            clients = [fx.InstalledClient(conn, client.pg) for conn in (left, right)]
            pids = [c.db.info.backend_pid for c in clients]
            assert len({*pids, reader.info.backend_pid, db.info.backend_pid}) == 4
            if restricted:
                for c in clients:
                    c.db.execute("SET ROLE service_role")
            role = inventory(left)
            assert inventory(right) == role
            if restricted:
                assert role[:4] == ("service_role", False, False, False)
            else:
                assert role[3] is True  # Separate owner-backed transport control only.
            record_property("authority", str(role))

            current = ContextVar("start_session")

            def lookup(*args, **kwargs):
                return clients[current.get()]

            monkeypatch.setattr("app.auth.dependencies._get_cached_service_client", lookup)
            monkeypatch.setattr(goal_play_selection, "shared_service_client", lookup)
            monkeypatch.setattr(fx.goals, "shared_service_client", lookup)
            monkeypatch.setattr(fx.plays, "get_supabase_client", lookup)
            monkeypatch.setattr(fx.workflows, "get_supabase_client", lookup)

            def post(i, sync=None):
                kind = (first, second)[i]
                body = dict(revisionId=revision, decisionId=decisions[RIVAL if kind == "bulk" else kind])
                if kind != "bulk":
                    body.update(playKey=kind)
                token = current.set(i)
                try:
                    if sync:
                        sync.wait(timeout=10)
                    return http.post(url if kind == "bulk" else url + "-one", headers=headers[i], json=body)
                finally:
                    current.reset(token)

            assert snapshot(reader) == (0,) * 6
            with ThreadPoolExecutor(max_workers=2) as pool:
                if restricted and not all(role[4:]):
                    # Exercise both real requests and report the first blocked boundary.
                    # A refusal before INSERT cannot qualify serialization.
                    sync = Barrier(2)
                    pending = [pool.submit(post, i, sync) for i in (0, 1)]
                    results = [req.result(timeout=25).status_code for req in pending]
                    assert snapshot(reader) == (0,) * 6
                    assert inventory(left) == inventory(right) == role
                    pytest.fail(f"Database prerequisite missing: membership SELECT, Goal UPDATE, "
                                f"Play INSERT, workflow INSERT={role[4:]}; HTTP={results}; no work committed")

                reader.execute("SELECT pg_advisory_lock(716410)")
                try:
                    leader = pool.submit(post, 0)
                    assert wait_for(reader, leader, pids[0], reader.info.backend_pid) == "insert"
                    follower = pool.submit(post, 1)
                    assert wait_for(reader, follower, pids[1], pids[0]) == "insert"
                    assert not leader.done() and not follower.done()
                    assert snapshot(reader) == (0,) * 6
                finally:
                    reader.execute("SELECT pg_advisory_unlock(716410)")
                result = response(leader.result(timeout=25))
                denied = follower.result(timeout=25)
                assert denied.status_code == 409
                assert "This revision cannot start that Play" in denied.json()["detail"]

            expected = [PLAY, RIVAL] if first == "bulk" else [first]
            assert result["started"] == expected
            starts = {s["playKey"]: s["playRunId"] for s in result["steps"] if s["state"] == "started"}
            assert set(starts) == set(expected)

            def readback():
                assert snapshot(reader) == (len(expected), len(expected), 0, 0, 0, 0)
                rows = reader.execute("""
                    SELECT p.play_key,p.id::text,p.metadata,p.selected_goal_revision::text,w.id::text
                      FROM play_runs p JOIN workflow_runs w ON w.id=ANY(p.workflow_run_ids)
                     WHERE p.org_id=%s AND w.org_id=p.org_id AND p.created_by=%s
                       AND w.triggered_by=p.created_by AND w.status='pending_approval'
                       AND w.environment=%s AND cardinality(p.workflow_run_ids)=1
                       AND p.metadata->>'objective_id'=%s
                     ORDER BY p.play_key
                """, (ORG, actors[0], ENV, goal)).fetchall()
                assert [row[0] for row in rows] == sorted(expected)
                assert len(set(row[4] for row in rows)) == len(expected)
                for key, play, meta, selected, run in rows:
                    assert play == starts[key]
                    assert selected == (None if first == "bulk" else revision)
                    assert meta["plan_revision_id"] == revision and meta["decision_id"] == decisions[key]
                    assert meta["objective_execution"]["environment_id"] == fx.ENV_ID
                    assert reader.execute("SELECT workflow_id::text FROM workflow_runs WHERE id=%s",
                                          (run,)).fetchone() == (workflows[key],)
                return rows

            before = readback()
            retry = response(post(0))
            assert retry["started"] == []
            existing, = [s for s in retry["steps"] if s["state"] == "existing_execution"]
            assert existing["playRunId"] == starts[expected[0]]
            assert post(1).status_code == 409
            assert readback() == before
            assert inventory(left) == inventory(right) == role
            record_property("checked", f"{first} before {second}, two blocked inserts, "
                            f"409 loser, {len(expected)} pending, stable IDs on replay, zero effects")
