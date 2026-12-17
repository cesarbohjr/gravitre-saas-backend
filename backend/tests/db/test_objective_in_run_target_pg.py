"""Disposable SQL qualification of the shared target-settlement successor."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

ORG, ENV, ACTOR, REQUESTER, GOAL, PLAN, RUN, PLAY, STEP, AUDIT, RESULT = (
    str(UUID(int=i)) for i in range(1, 12))
DDL = """
CREATE ROLE service_role; CREATE ROLE anon; CREATE ROLE authenticated;
CREATE TABLE environments(id uuid PRIMARY KEY,org_id uuid,name text,is_active boolean);
CREATE TABLE goals(id uuid PRIMARY KEY,org_id uuid,category text,status text,success_metrics jsonb,updated_at timestamptz);
CREATE TABLE goal_plans(id uuid PRIMARY KEY,org_id uuid,goal_id uuid,estimated_impact jsonb,
    proposed_steps jsonb,required_connectors text[],required_agents uuid[] NOT NULL DEFAULT '{}',approval_gates jsonb,created_at timestamptz DEFAULT now());
CREATE TABLE workflow_runs(id uuid PRIMARY KEY,org_id uuid,environment_id uuid,environment text,
    status text,run_type text,approval_status text,triggered_by uuid,parameters jsonb);
CREATE TABLE play_runs(id uuid PRIMARY KEY,org_id uuid,play_key text,created_by uuid,workflow_run_ids uuid[],metadata jsonb);
CREATE TABLE workflow_steps(id uuid PRIMARY KEY,org_id uuid,run_id uuid,step_id text,status text,
    output_snapshot jsonb,completed_at timestamptz);
CREATE TABLE audit_events(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),org_id uuid,actor_id uuid,
    action text,resource_type text,resource_id uuid,metadata jsonb);
CREATE TABLE intelligence_outcome_events(id uuid PRIMARY KEY,org_id uuid,workflow_run_id text,outcome_event text,
    metadata jsonb,measured_at timestamptz);
GRANT SELECT,INSERT,UPDATE ON ALL TABLES IN SCHEMA public TO service_role;
"""
FENCE = (MIGRATIONS / "20261216030000_objective_revision_successor_fence.sql").read_text()
MIGRATION = (MIGRATIONS / "20261216170000_settle_objective_in_run_target.sql").read_text()


@requires_pg
def test_settlement_requires_verified_run_and_exact_gate_then_appends_once():
    now = datetime.now(timezone.utc)
    contract = {"environmentId": ENV, "metricKey": "won_revenue", "unit": "currency", "direction": "increase",
                "definitionSource": "platform", "constraints": {}, "verificationRecipe": "crm-deal-progress", "target": {"value": None, "requested": None,
                "window": {"kind": "dated", "timezone": "UTC", "start": str(now.date()),
                           "end": str(now.date() + timedelta(days=30))}}}
    metrics = {"contract": contract, "continuation": {"mode": "unattended_with_approval", "actorId": REQUESTER,
                                                     "environmentId": ENV}}
    confirmed = deepcopy(contract)
    confirmed.update(definitionConfirmed=True, confirmedBy=ACTOR, gap=None)
    confirmed["target"].update(value=100.5, requested=100.5, currency="USD", numericStatus="specified")
    receipt = {"version": 1, "runId": RUN, "gateId": "review", "objectiveId": GOAL, "parentRevisionId": PLAN,
               "environmentId": ENV, "actorId": ACTOR, "confirmedAt": (now-timedelta(seconds=1)).isoformat(),
               "evidenceFingerprint": "a"*64, "target": confirmed["target"], "executionAuthorized": False,
               "confirmedContract": confirmed}
    audit = {k: v for k, v in receipt.items() if k != "confirmedContract"}
    output = {"approved": True, "decision": "approved", "objective_target_confirmation": receipt}
    verified = {"objective_id": GOAL, "metric_key": "opportunities_created", "recipe_key": "crm-deal-progress", "currency": None,
                "source_of_record_verified": True, "verification_state": "VERIFIED SUCCESS"}
    impact = {"environmentId": ENV, "revision": 1, "strategyComparison": {"selected": "play"}}
    with pg_cluster(DDL, FENCE, MIGRATION) as pg:
        def connect():
            return psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True)
        with connect() as db:
            db.execute("INSERT INTO environments VALUES (%s,%s,'staging',true)", (ENV, ORG))
            db.execute("INSERT INTO goals VALUES (%s,%s,'objective','active',%s,now())", (GOAL, ORG, Jsonb(metrics)))
            db.execute("INSERT INTO goal_plans VALUES (%s,%s,%s,%s,'[]','{}',%s,'[]',now())", (PLAN, ORG, GOAL, Jsonb(impact), [UUID(ACTOR)]))
            db.execute("INSERT INTO workflow_runs VALUES (%s,%s,%s,'staging','running','execute','approved',%s,%s)",
                       (RUN, ORG, ENV, REQUESTER, Jsonb({"_core_objective_environment": ENV,
                                                        "play": {"objective_id": GOAL, "run_id": PLAY, "key": "play"}})))
            db.execute("INSERT INTO play_runs VALUES (%s,%s,'play',%s,%s,%s)", (PLAY, ORG, REQUESTER, [UUID(RUN)], Jsonb({
                "objective_id": GOAL, "execution_authority": "canonical_workflow_runtime",
                "objective_execution": {"revision": PLAN, "environment_id": ENV}})))
            db.execute("INSERT INTO workflow_steps VALUES (%s,%s,%s,'review','completed',%s,%s)",
                       (STEP, ORG, RUN, Jsonb(output), now))
            db.execute("INSERT INTO audit_events VALUES (%s,%s,%s,'objective.in_run_target_confirmed','workflow_run',%s,%s)",
                       (AUDIT, ORG, ACTOR, RUN, Jsonb(audit)))
            db.execute("INSERT INTO intelligence_outcome_events VALUES (%s,%s,%s,'play_business_result',%s,%s)",
                       (RESULT, ORG, RUN, Jsonb(verified | {"source_of_record_verified": False}), now+timedelta(seconds=1)))
            assert db.execute("""SELECT has_function_privilege('authenticated',
              'public.settle_objective_in_run_target(uuid,uuid,text,uuid,uuid,jsonb,uuid,uuid,uuid,uuid)','EXECUTE')""").fetchone() == (False,)

        def rpc(db, *, org=ORG, env=ENV, gate=STEP, audit_id=AUDIT, result=RESULT):
            db.execute("SET ROLE service_role")
            return db.execute("SELECT settle_objective_in_run_target(%s,%s,'staging',%s,%s,%s,%s,%s,%s,%s)",
                (org, env, GOAL, PLAN, Jsonb(metrics), RUN, gate, audit_id, result)).fetchone()[0]

        with connect() as db:
            assert rpc(db) == {"status": "deferred", "reason": "run_scope"}  # in flight
            db.execute("UPDATE workflow_runs SET status='completed' WHERE id=%s", (RUN,))
            assert rpc(db) == {"status": "deferred", "reason": "independent_result"}  # no independent verification
            db.execute("UPDATE intelligence_outcome_events SET metadata=%s WHERE id=%s", (Jsonb(verified), RESULT))
            assert rpc(db, org=ENV) == {"status": "deferred", "reason": "environment_unavailable"}
            assert rpc(db, audit_id=STEP) == {"status": "deferred", "reason": "audit_receipt"}
            assert rpc(db, gate=AUDIT) == {"status": "deferred", "reason": "gate_not_approved"}
            assert rpc(db, result=GOAL) == {"status": "deferred", "reason": "independent_result"}
            db.execute("UPDATE intelligence_outcome_events SET metadata=%s WHERE id=%s",
                       (Jsonb(verified | {"recipe_key": "another-recipe"}), RESULT))
            assert rpc(db)["status"] == "deferred"
            db.execute("UPDATE intelligence_outcome_events SET metadata=%s WHERE id=%s", (Jsonb(verified), RESULT))
            db.execute("UPDATE workflow_steps SET output_snapshot=%s WHERE id=%s",
                       (Jsonb(output | {"objective_target_confirmation": receipt | {"target": confirmed["target"] | {"value": 999}}}), STEP))
            assert rpc(db)["status"] == "deferred"
            db.execute("UPDATE workflow_steps SET output_snapshot=%s WHERE id=%s", (Jsonb(output), STEP))
            # Do not turn a real competing execution into an ignored row to
            # make target confirmation pass. No successor until it is resolved.
            competitor = str(UUID(int=30))
            db.execute("INSERT INTO workflow_runs VALUES (%s,%s,%s,'staging','pending_approval','execute','pending',%s,%s)",
                       (competitor, ORG, ENV, REQUESTER, Jsonb({"play": {"objective_id": GOAL}})))
            assert rpc(db) == {"status": "deferred", "reason": "competing_run"}
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone() == (1,)
            assert db.execute("SELECT success_metrics FROM goals WHERE id=%s", (GOAL,)).fetchone()[0] == metrics
            db.execute("UPDATE workflow_runs SET status='cancelled' WHERE id=%s", (competitor,))
        barrier = Barrier(2)
        def attempt():
            with connect() as db:
                barrier.wait(timeout=10)
                return rpc(db)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            results = [future.result() for future in futures]
        winners = [r for r in results if r["status"] == "confirmed"]
        assert sum(r["status"] == "deferred" for r in results) == 1
        assert len(winners) == 1 and winners[0]["executionAuthorized"] is False
        with connect() as db:
            assert rpc(db)["status"] == "deferred"  # already settled; no duplicate
            saved_metrics = db.execute("SELECT success_metrics FROM goals WHERE id=%s", (GOAL,)).fetchone()[0]
            assert saved_metrics["continuation"] == metrics["continuation"]
            assert saved_metrics["contract"]["target"]["value"] == 100.5
            assert saved_metrics["contract"]["targetConfirmation"]["originVerifiedResultId"] == RESULT
            assert db.execute("SELECT estimated_impact FROM goal_plans WHERE id=%s", (PLAN,)).fetchone()[0] == impact
            successor = db.execute("SELECT estimated_impact FROM goal_plans WHERE id=%s",
                                   (winners[0]["revisionId"],)).fetchone()[0]
            assert successor["targetConfirmation"] == saved_metrics["contract"]["targetConfirmation"]
            assert successor["predecessorId"] == PLAN
            assert db.execute("SELECT required_agents FROM goal_plans WHERE id=%s",
                              (winners[0]["revisionId"],)).fetchone()[0] == [UUID(ACTOR)]
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone() == (2,)
            assert db.execute("SELECT count(*) FROM intelligence_outcome_events").fetchone() == (1,)
            assert db.execute("SELECT count(*) FROM audit_events").fetchone() == (2,)
