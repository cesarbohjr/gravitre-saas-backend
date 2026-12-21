"""Development only. Two genuine installations, no histories or outcome comparison."""
from pathlib import Path

import psycopg
import pytest

from app.routers import goal_play_selection
from app.services.objective_decision_lineage import plan_decision_id
from qualify_revenue_eligibility import bind_intake_reader
from qualify_revenue_recurrence import ORDER, PLAY, RIVAL, check_plan, response
from qualify_sales_next_step_restart import (
    ACCOUNT, ACTION, CHANGE, CID, DEAL, ENV, OPEN, ORG, durable_outputs, fx, install,
    journal_storage, ordinary_setup, signed_goal,
)

pytestmark = fx.requires_pg


@pytest.mark.parametrize("first", ["selected", "bulk"])
def test_signed_member_choice(monkeypatch, first, record_property):
    bind_intake_reader(monkeypatch)
    with signed_goal(monkeypatch, dated_sales=True) as case:
        db, client, settings, http, member, reviewer, _, route, goal, plan = case
        http.app.include_router(goal_play_selection.router)
        monkeypatch.setattr(goal_play_selection, "shared_service_client", lambda *_: client)
        db.execute((fx.MIGRATIONS / "20261207050000_objective_play_key_replay_fence.sql").read_text())
        journal_storage(monkeypatch, db)
        durable_outputs(monkeypatch, client)
        approver = ordinary_setup(db, settings)
        workflows = {k: install(db, client, http, member, k, goal) for k in (PLAY, RIVAL)}
        assert len(set(workflows.values())) == 2
        revision = plan["id"]
        url = f"{route}/{goal}"
        single, bulk = url + "/execute-one", url + "/execute"
        headers = {**member, "Idempotency-Key": "selected-play"}
        decisions = {k: plan_decision_id(org_id=ORG, objective_id=goal,
                                         revision_id=revision, step_key=k) for k in workflows}
        choice = dict(playKey=RIVAL, decisionId=decisions[RIVAL], revisionId=revision)
        vector = dict(revisionId=revision, decisionId=decisions[RIVAL])

        def post(path=single, body=choice, who=headers):
            return http.post(path, headers=who, json=body)

        # Missing guard cannot silently dispatch the entire vector or even a single start.
        assert post().status_code == 409
        assert db.execute("SELECT count(*) FROM play_runs").fetchone() == (0,)
        db.execute(Path(__file__).with_name("ordinary_goal_selection.sql").read_text())
        view = response(http.get(url + "/progress", headers=member))
        assert check_plan(view, goal, revision) == ORDER
        assert view.get("singlePlayDecisions") == decisions
        assert post(who={"Idempotency-Key": "anonymous"}).status_code == 401
        assert post(who={**headers, "x-org-id": fx.OTHER_ORG}).status_code == 403
        assert post(who=member).status_code == 422
        for changed in ({"revisionId": fx.OTHER_ORG}, {"decisionId": decisions[PLAY]}, {"playKey": PLAY}):
            assert post(body={**choice, **changed}).status_code == 409
        with psycopg.connect(db.info.dsn, autocommit=True) as audit:
            audit.execute("SET default_transaction_read_only=on")

            def counts():
                return audit.execute("""SELECT (SELECT count(*) FROM play_runs),
                    (SELECT count(*) FROM workflow_runs), (SELECT count(*) FROM write_invoke_idempotency),
                    (SELECT writes FROM fixture_deal), (SELECT count(*) FROM strategy_performance_records)
                """).fetchone()

            assert counts() == (0, 0, 0, 0, 0)
            if first == "bulk":
                assert response(post(bulk, vector))["started"] == [PLAY, RIVAL]
                assert post().status_code == 409
                assert post(who={**reviewer, "Idempotency-Key": "peer"}).status_code == 409
                assert response(post(bulk, vector))["started"] == []
                assert counts() == (2, 2, 0, 0, 0)
                assert audit.execute("SELECT status FROM workflow_runs").fetchall() == [("pending_approval",)] * 2
                record_property("checked", "bulk kept both, no cross-mode alias or duplicate")
                return

            answer = response(post())
            assert answer["started"] == [RIVAL]
            step, = answer["steps"]
            assert step["playKey"] == RIVAL and step["state"] == "started"
            assert counts() == (1, 1, 0, 0, 0)
            (play, meta, links, bound), = audit.execute("""SELECT id::text, metadata,
                to_jsonb(workflow_run_ids), selected_goal_revision::text FROM play_runs
                WHERE org_id=%s AND created_by=%s AND play_key=%s""", (ORG, fx.REQUESTER, RIVAL)).fetchall()
            assert (play, bound) == (step["playRunId"], revision)
            assert (meta["objective_id"], meta["plan_revision_id"], meta["decision_id"]) == (
                goal, revision, decisions[RIVAL])
            marker = meta["objective_execution"]
            assert (marker["environment_id"], marker["index"], marker["mode"]) == (fx.ENV_ID, 1, "single")
            run, = links
            path = f"/api/workflows/runs/{run}"

            def state():
                row, = audit.execute("""SELECT status,parameters FROM workflow_runs WHERE org_id=%s
                    AND id=%s AND workflow_id=%s AND environment=%s AND triggered_by=%s""",
                    (ORG, run, workflows[RIVAL], ENV, fx.REQUESTER)).fetchall()
                return row

            def replay():
                repeated = response(post())
                same, = repeated["steps"]
                assert repeated["started"] == [] and same["playRunId"] == play
                assert same["state"] == "existing_execution"

            assert state()[0] == "pending_approval"
            replay()
            assert post(body=dict(choice, playKey=PLAY, decisionId=decisions[PLAY])).status_code == 409
            assert post(who={**headers, "Idempotency-Key": "different"}).status_code == 409
            for who in (headers, {**reviewer, "Idempotency-Key": "peer"}):
                assert post(bulk, vector, who).status_code == 409
            assert counts() == (1, 1, 0, 0, 0)
            assert http.post(path + "/approve", headers=member, json={}).status_code == 403
            assert response(http.post(path + "/approve", headers=reviewer, json={}))["status"] == "awaiting_approval"
            shown, = state()[1]["_graph_execution"]["approval_context"]["proposed_writes"]
            assert shown["invoke_action"] == ACTION
            assert shown["arguments"] == dict(connector_id=CID, deal_id=DEAL, properties=CHANGE)
            approval = {"decision": "approved"}
            assert http.post(path + "/resume", headers=member, json=approval).status_code == 403
            assert counts()[3] == 0
            assert response(http.post(path + "/resume", headers=approver, json=approval))["status"] == "completed"
            status, params = state()
            assert status == "completed"
            seal, = params[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
            assert all(seal[k] == shown[k] for k in ("invoke_action", "arguments", "fingerprint"))

            def receipt():
                assert counts() == (1, 1, 1, 1, 0)
                assert audit.execute("SELECT account,id,stage,next_step FROM fixture_deal").fetchall() == [
                    (ACCOUNT, DEAL, OPEN, CHANGE["hs_next_step"])]
                (identity, source), = audit.execute("""SELECT id::text, original_args->'_approved_measurement_source'
                    FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s AND status='completed'
                    AND invoke_action=%s AND connector_id=%s AND dispatch_committed_at IS NOT NULL
                    AND dispatch_claim_generation=claim_generation""", (ORG, run, ACTION, CID)).fetchall()
                assert source == dict(account=ACCOUNT, connector_id=CID, environment=ENV, record_id=DEAL)
                return identity

            saved = receipt()
            replay()
            assert http.post(path + "/resume", headers=approver, json=approval).status_code == 400
            assert receipt() == saved
            assert audit.execute("SELECT proposed_steps FROM goal_plans").fetchall() == [(plan["proposed_steps"],)]
            record_property("checked", f"one start {play}, workflow {run}, receipt {saved}, zero sibling starts")
