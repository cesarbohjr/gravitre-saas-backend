"""Ordinary signed revenue selection preflight. Stop at the first sibling, before approval."""
import json

import psycopg

from qualify_crm_deal_preflight import ACCOUNT, CID, DEAL, ENV, OPEN, ORG, fx, install, signed_goal
from app.services.objective_decision_lineage import plan_decision_id
from qualify_revenue_recurrence import ORDER, PLAY, RIVAL, check_plan, response

pytestmark = fx.requires_pg


def test_revenue_selection_before_approval(monkeypatch, record_property):
    with signed_goal(monkeypatch, dated_sales=True) as case:
        db, client, _, http, member, _, reads, route, goal, plan = case
        revision = plan["id"]
        workflows = {key: install(db, client, http, member, key, goal) for key in (PLAY, RIVAL)}
        assert len(set(workflows.values())) == 2
        url = f"{route}/{goal}"
        view = response(http.get(url + "/progress", headers=member))
        order = check_plan(view, goal, revision)
        assert order == ORDER
        decisions = {key: plan_decision_id(org_id=ORG, objective_id=goal,
                                           revision_id=revision, step_key=key) for key in workflows}

        with psycopg.connect(db.info.dsn, autocommit=True) as audit:
            audit.execute("SET default_transaction_read_only=on")
            (steps,), = audit.execute("""SELECT proposed_steps FROM goal_plans
                WHERE org_id=%s AND goal_id=%s AND id=%s""", (ORG, goal, revision)).fetchall()
            assert steps == view["plan"]
            installations = dict(audit.execute("""SELECT play_key,id::text FROM play_installations
                WHERE org_id=%s AND goal_id=%s AND environment_name=%s AND status='active'
                AND operating_mode='ACT WITH APPROVAL'""", (ORG, goal, ENV)).fetchall())
            assert installations.keys() == workflows.keys() and len(set(installations.values())) == 2
            assert audit.execute("""SELECT id::text,config->>'hub_id' FROM connectors
                WHERE org_id=%s AND environment=%s AND vendor='hubspot' AND status='active'
                AND deleted_at IS NULL""", (ORG, ENV)).fetchall() == [(CID, ACCOUNT)]
            assert audit.execute("SELECT count(*) FROM play_runs").fetchone() == (0,)
            assert audit.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)

            # Name the second primary by its actual decision. Do not disable the first,
            # filter the plan, submit an unsupported mode, or approve either workflow.
            prior_reads = list(reads)
            request = {"revisionId": revision, "decisionId": decisions[RIVAL]}
            data = response(http.post(url + "/execute", json=request,
                                      headers={**member, "Idempotency-Key": "revenue-selection-preflight"}))
            assert data["objectiveId"] == goal
            started = data["started"]
            rows = audit.execute("""SELECT play_key,id::text,installation_id::text,metadata,
                to_jsonb(workflow_run_ids) FROM play_runs WHERE org_id=%s""", (ORG,)).fetchall()
            runs = audit.execute("""SELECT id::text,workflow_id::text,status FROM workflow_runs
                WHERE org_id=%s AND environment=%s""", (ORG, ENV)).fetchall()
            assert len(rows) == len(runs) == len(started) == len(set(started))
            assert set(started) == {r[0] for r in rows} <= set(workflows)
            assert audit.execute("SELECT count(*) FROM workflow_runs").fetchone() == (len(runs),)
            assert audit.execute("SELECT count(*) FROM play_runs").fetchone() == (len(rows),)
            pending = {}
            for key, play_run, installation, meta, links in rows:
                step, = [s for s in data["steps"] if s["playKey"] == key]
                assert step["state"] == "started" and step["playRunId"] == play_run
                assert installation == installations[key]
                assert (meta["objective_id"], meta["plan_revision_id"], meta["decision_id"]) == (
                    goal, revision, decisions[key])
                assert meta["objective_execution"]["environment_id"] == fx.ENV_ID
                run, = links
                assert (run, workflows[key], "pending_approval") in runs
                pending[key] = dict(playRun=play_run, workflowRun=run, decision=decisions[key])
            assert reads == prior_reads
            assert audit.execute("SELECT account,id,stage,writes,next_step FROM fixture_deal").fetchall() == [
                (ACCOUNT, DEAL, OPEN, 0, None)]
            counts = audit.execute("""SELECT (SELECT count(*) FROM run_approvals),
                (SELECT count(*) FROM write_invoke_idempotency), (SELECT count(*) FROM intelligence_outcome_events),
                (SELECT count(*) FROM intelligence_learning_signals), (SELECT count(*) FROM strategy_performance_records)
            """).fetchone()
            assert counts == (0,) * 5
            siblings = [key for key in started if key != RIVAL]
            evidence = dict(goal=goal, revision=revision, workspace=fx.ENV_ID, order=order,
                            installations=installations, named=RIVAL, decision=decisions[RIVAL],
                            started=started, pending=pending, siblings=siblings,
                            reviewRequired=view.get("strategyReviewRequired", False),
                            approvals=counts[0], writes=0, receipts=counts[1], outcomes=counts[2],
                            signals=counts[3], votes=counts[4])
            record_property("selection", json.dumps(evidence, sort_keys=True))
            print("SELECTION", json.dumps(evidence, sort_keys=True), flush=True)
            assert not siblings, "A different revenue Play started alongside the named decision"
            assert started == [RIVAL] or (not started and evidence["reviewRequired"])
