"""Registered disposable SQL test: refresh and confirmation share one successor slot."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

ORG, ENV, ACTOR, GOAL, PLAN = (str(UUID(int=i)) for i in range(1, 6))
FP = "a" * 64
DDL = """
CREATE ROLE service_role; CREATE ROLE anon; CREATE ROLE authenticated;
CREATE TABLE organization_members(org_id uuid,user_id uuid,role text);
CREATE TABLE environments(id uuid PRIMARY KEY,org_id uuid,name text,is_active boolean);
CREATE TABLE goals(id uuid PRIMARY KEY,org_id uuid,category text,status text,success_metrics jsonb,updated_at timestamptz);
CREATE TABLE goal_plans(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),org_id uuid,goal_id uuid,estimated_impact jsonb,
    proposed_steps jsonb,required_connectors text[],required_agents uuid[] DEFAULT '{}',approval_gates jsonb,
    created_at timestamptz DEFAULT now());
CREATE TABLE audit_events(org_id uuid,actor_id uuid,action text,resource_type text,resource_id uuid,metadata jsonb);
GRANT SELECT,INSERT,UPDATE ON ALL TABLES IN SCHEMA public TO service_role;
"""
MIGRATIONS_SQL = [(MIGRATIONS / name).read_text() for name in (
    "20261216030000_objective_revision_successor_fence.sql",
    "20261216050000_confirm_objective_research_target.sql",
    "20261216060000_objective_research_refresh_lifecycle.sql")]


def seed(db):
    day = datetime.now(timezone.utc).date()
    start, end = day+timedelta(days=1), day+timedelta(days=30)
    contract = {"environmentId": ENV, "metricKey": "won_revenue", "unit": "currency", "direction": "increase",
        "definitionSource": "platform", "sourceSystem": "hubspot", "verificationRecipe": "crm-deal-progress",
        "targetConfirmationRequired": True, "constraints": {}, "target": {"value": None, "requested": None,
            "relative": False, "window": {"kind": "dated", "timezone": "UTC", "start": str(start), "end": str(end)}}}
    research = {"status": "proposal", "environmentId": ENV, "metricKey": "won_revenue", "sourceSystem": "hubspot",
        "measurementRecipe": "crm-deal-progress", "evidenceFingerprint": FP, "requiresConfirmation": True,
        "executionAuthorized": False, "notAForecast": True, "currency": "USD", "baseline": {"endExclusive": str(day)},
        "target": {"value": "100", "start": str(start), "endExclusive": str(end+timedelta(days=1))}}
    metrics = {"contract": contract}
    db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG,ACTOR))
    db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV,ORG))
    db.execute("INSERT INTO goals VALUES (%s,%s,'objective','draft',%s,now())", (GOAL,ORG,Jsonb(metrics)))
    db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps,required_connectors,approval_gates) VALUES (%s,%s,%s,%s,'[]','{}','[]')",
               (PLAN,ORG,GOAL,Jsonb({"environmentId": ENV,"revision": 1,"targetResearch": research})))
    return day, metrics, research


def refresh(db, *, expected=PLAN, mode, day, metrics, research):
    db.execute("SET ROLE service_role")
    return db.execute("SELECT append_objective_research_refresh(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (ORG,ENV,"synthetic",ACTOR,GOAL,expected,Jsonb(metrics),mode,day,
         Jsonb(research) if research is not None else None)).fetchone()[0]


@requires_pg
def test_refresh_opt_in_is_bounded_revocable_and_does_not_confirm():
    with pg_cluster(DDL,*MIGRATIONS_SQL) as pg, psycopg.connect(
        host=pg.host,port=pg.port,dbname="postgres",user="postgres",autocommit=True) as db:
        day, metrics, proposal = seed(db)
        assert db.execute("""SELECT has_function_privilege('authenticated',
            'public.append_objective_research_refresh(uuid,uuid,text,uuid,uuid,uuid,jsonb,text,date,jsonb)','EXECUTE')""").fetchone() == (False,)
        assert refresh(db,mode="scheduled",day=day,metrics=metrics,research=proposal) is None
        enabled = refresh(db,mode="enable_daily",day=day,metrics=metrics,research=proposal)
        assert enabled["status"] == "refreshed" and enabled["executionAuthorized"] is False
        revision = enabled["revisionId"]
        assert refresh(db,expected=revision,mode="scheduled",day=day,metrics=metrics,research=proposal) is None
        assert refresh(db,expected=revision,mode="manual",day=day,metrics=metrics,research=proposal)["status"] == "unchanged"
        # Simulate a prior-day check in the disposable fixture; database still decides current UTC day.
        db.execute("UPDATE goal_plans SET estimated_impact=jsonb_set(estimated_impact,'{researchRefresh,lastCheckedDay}',%s) WHERE id=%s",
                   (Jsonb(str(day-timedelta(days=1))),revision))
        unknown = {"status":"unknown","requiresConfirmation":True,"executionAuthorized":False,"target":{"value":"999"}}
        db.execute("UPDATE organization_members SET role='viewer'")
        assert refresh(db,expected=revision,mode="scheduled",day=day,metrics=metrics,research=unknown) is None
        db.execute("UPDATE organization_members SET role='admin'")
        result = refresh(db,expected=revision,mode="scheduled",day=day,metrics=metrics,research=unknown)
        assert result["status"] == "refreshed" and "target" not in result["targetResearch"]
        stopped = refresh(db,expected=result["revisionId"],mode="stop_daily",day=day,metrics=metrics,research=None)
        assert stopped["status"] == "stopped"
        assert refresh(db,expected=stopped["revisionId"],mode="scheduled",day=day,metrics=metrics,research=proposal) is None
        assert db.execute("SELECT success_metrics,status FROM goals").fetchone() == (metrics,"draft")
        assert db.execute("SELECT count(*) FROM goal_plans").fetchone() == (4,)
        assert db.execute("SELECT count(*) FROM audit_events").fetchone() == (3,)


@requires_pg
def test_refresh_and_target_confirmation_cannot_both_win():
    with pg_cluster(DDL,*MIGRATIONS_SQL) as pg:
        def connect():
            return psycopg.connect(host=pg.host,port=pg.port,dbname="postgres",user="postgres",autocommit=True)
        with connect() as db:
            day, metrics, proposal = seed(db)
        confirmed = deepcopy(metrics["contract"])
        confirmed.pop("targetConfirmationRequired")
        confirmed.update(definitionConfirmed=True,confirmedBy=ACTOR,gap=None)
        confirmed["target"].update(value=100,requested=100,currency="USD")
        new_plan = {"proposed_steps":[],"required_connectors":[],"approval_gates":[],"estimated_impact":{}}
        barrier = Barrier(2)
        def a():
            with connect() as db:
                barrier.wait(timeout=10)
                return refresh(db,mode="enable_daily",day=day,metrics=metrics,research=proposal)
        def b():
            with connect() as db:
                db.execute("SET ROLE service_role")
                barrier.wait(timeout=10)
                return db.execute("SELECT confirm_objective_research_target(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (ORG,ENV,"synthetic",ACTOR,GOAL,PLAN,FP,Jsonb(metrics),Jsonb(confirmed),Jsonb(new_plan))).fetchone()[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            fa, fb = pool.submit(a), pool.submit(b)
            results = [fa.result(), fb.result()]
        assert sum(r is not None for r in results) == 1
        with connect() as db:
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone() == (2,)
            assert db.execute("SELECT count(*) FROM audit_events").fetchone() == (1,)
            current = db.execute("SELECT success_metrics FROM goals").fetchone()[0]
            assert current["contract"]["target"]["value"] == (None if results[0] else 100)
