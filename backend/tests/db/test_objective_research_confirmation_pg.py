"""Registered disposable SQL qualification for atomic target/revision confirmation."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

ORG, ENV, ACTOR, GOAL, PLAN, OTHER = (str(UUID(int=i)) for i in range(1, 7))
FINGERPRINT = "a" * 64
DDL = """
CREATE ROLE service_role; CREATE ROLE anon; CREATE ROLE authenticated;
CREATE TABLE organization_members(org_id uuid,user_id uuid,role text);
CREATE TABLE environments(id uuid PRIMARY KEY,org_id uuid,name text,is_active boolean);
CREATE TABLE goals(id uuid PRIMARY KEY,org_id uuid,category text,status text,success_metrics jsonb,updated_at timestamptz);
CREATE TABLE goal_plans(id uuid PRIMARY KEY,org_id uuid,goal_id uuid,estimated_impact jsonb,
    proposed_steps jsonb,required_connectors text[],approval_gates jsonb,created_at timestamptz DEFAULT now());
CREATE TABLE audit_events(org_id uuid,actor_id uuid,action text,resource_type text,resource_id uuid,metadata jsonb);
GRANT SELECT,INSERT,UPDATE ON ALL TABLES IN SCHEMA public TO service_role;
"""
FENCE = (MIGRATIONS / "20261216030000_objective_revision_successor_fence.sql").read_text()
MIGRATION = (MIGRATIONS / "20261216050000_confirm_objective_research_target.sql").read_text()
CONVERGENCE = (MIGRATIONS / "20261216160000_confirm_research_numeric_status.sql").read_text()


@requires_pg
def test_atomic_research_confirmation_concurrent_replay_and_scope():
    today = datetime.now(timezone.utc).date()
    start, end = today + timedelta(days=1), today + timedelta(days=30)
    contract = {"environmentId": ENV, "metricKey": "won_revenue", "unit": "currency", "direction": "increase",
                "definitionSource": "platform", "sourceSystem": "hubspot", "verificationRecipe": "crm-deal-progress",
                "constraints": {}, "targetConfirmationRequired": True, "target": {"value": None, "requested": None,
                    "relative": False, "window": {"kind": "dated", "timezone": "UTC", "start": str(start), "end": str(end)}}}
    research = {"status": "proposal", "environmentId": ENV, "metricKey": "won_revenue", "sourceSystem": "hubspot",
                "measurementRecipe": "crm-deal-progress", "evidenceFingerprint": FINGERPRINT,
                "requiresConfirmation": True, "executionAuthorized": False, "notAForecast": True,
                "currency": "USD", "target": {"value": "100.5", "start": str(start), "endExclusive": str(end + timedelta(days=1))}}
    metrics = {"contract": contract}
    confirmed = deepcopy(contract)
    confirmed.pop("targetConfirmationRequired")
    confirmed.update(definitionConfirmed=True, confirmedBy=ACTOR, gap=None)
    confirmed["target"].update(value=100.5, requested=100.5, currency="USD", numericStatus="specified")
    proposed = {"proposed_steps": [], "required_connectors": [], "approval_gates": [], "estimated_impact": {}}
    with pg_cluster(DDL, FENCE, MIGRATION, CONVERGENCE) as pg:
        def connect():
            return psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True)
        with connect() as db:
            db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin'),(%s,%s,'viewer')", (ORG, ACTOR, ORG, OTHER))
            db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
            db.execute("INSERT INTO goals VALUES (%s,%s,'objective','draft',%s,now())", (GOAL, ORG, Jsonb(metrics)))
            db.execute("INSERT INTO goal_plans VALUES (%s,%s,%s,%s,'[]','{}','[]',now())",
                       (PLAN, ORG, GOAL, Jsonb({"environmentId": ENV, "revision": 1, "targetResearch": research})))
            assert db.execute("""SELECT has_function_privilege('authenticated',
                'public.confirm_objective_research_target(uuid,uuid,text,uuid,uuid,uuid,text,jsonb,jsonb,jsonb)','EXECUTE')""").fetchone() == (False,)

        def rpc(db, *, actor=ACTOR, evidence=FINGERPRINT, expected=metrics, target=confirmed, plan=proposed):
            db.execute("SET ROLE service_role")
            return db.execute("SELECT confirm_objective_research_target(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (ORG, ENV, "synthetic", actor, GOAL, PLAN, evidence, Jsonb(expected),
                 Jsonb(target) if target is not None else None, Jsonb(plan) if plan is not None else None)).fetchone()[0]

        with connect() as db:
            assert rpc(db, actor=OTHER) is None
            assert rpc(db, evidence="b" * 64) is None
            assert rpc(db, target=confirmed | {"target": confirmed["target"] | {"value": 101}}) is None
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone() == (1,)
            assert db.execute("SELECT count(*) FROM audit_events").fetchone() == (0,)
        barrier = Barrier(2)
        def attempt():
            with connect() as db:
                barrier.wait(timeout=10)
                return rpc(db)
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(attempt) for _ in range(2)]
            results = [f.result() for f in futures]
        successes = [r for r in results if r]
        assert len(successes) == 1 and successes[0]["status"] == "confirmed"
        receipt = successes[0]["targetConfirmation"]
        assert not successes[0]["executionAuthorized"] and not receipt["executionAuthorized"]
        with connect() as db:
            latest, status = db.execute("SELECT success_metrics,status FROM goals").fetchone()
            assert status == "draft"
            assert latest["contract"]["targetConfirmation"] == receipt
            assert latest["contract"]["target"]["value"] == 100.5
            assert receipt["target"]["numericStatus"] == latest["contract"]["target"]["numericStatus"] == "specified"
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone() == (2,)
            assert db.execute("SELECT count(*) FROM audit_events").fetchone() == (1,)
            replay = rpc(db, expected=latest, target=None, plan=None)
            assert replay["status"] == "replayed" and replay["revisionId"] == successes[0]["revisionId"]
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone() == (2,)
            assert db.execute("SELECT count(*) FROM audit_events").fetchone() == (1,)
