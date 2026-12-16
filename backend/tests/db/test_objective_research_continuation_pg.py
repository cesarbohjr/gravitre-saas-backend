"""Real PostgreSQL: original target confirmation then same-revision consent and restart."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import re
from threading import Barrier
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_objective_research_confirmation_pg import DDL, FENCE, MIGRATION

NEW = (MIGRATIONS / "20261216150000_enable_confirmed_objective_continuation.sql").read_text()
ORG, ENV, ACTOR, GOAL, PLAN, OTHER, GOAL2, PLAN2, ENV2 = (str(UUID(int=i)) for i in range(1,10))
FINGERPRINT = "a" * 64


def continuation_index():
    # Exercise the registered production scope index, not a test-only imitation.
    pattern = re.compile(r"CREATE\s+UNIQUE\s+INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:public\.)?goals_one_active_continuation_uidx\b[^;]*;",
                         re.I | re.S)
    found = [match.group(0) for path in MIGRATIONS.glob("*.sql")
             for match in pattern.finditer(path.read_text())]
    assert len(found) == 1, "expected exactly one registered active-continuation index"
    return found[0]


@requires_pg
def test_confirmed_continuation_keeps_one_goal_revision_and_consent_across_race_and_restart():
    today = datetime.now(timezone.utc).date()
    start, end = today+timedelta(days=1), today+timedelta(days=30)
    contract={"environmentId":ENV,"metricKey":"won_revenue","unit":"currency","direction":"increase",
              "definitionSource":"platform","sourceSystem":"hubspot","verificationRecipe":"crm-deal-progress",
              "constraints":{},"targetConfirmationRequired":True,"target":{"value":None,"requested":None,
              "relative":False,"period":"month","window":{"kind":"dated","timezone":"UTC","start":str(start),"end":str(end)}}}
    research={"status":"proposal","environmentId":ENV,"metricKey":"won_revenue","sourceSystem":"hubspot",
        "measurementRecipe":"crm-deal-progress","evidenceFingerprint":FINGERPRINT,
        "requiresConfirmation":True,"executionAuthorized":False,"notAForecast":True,"currency":"USD",
        "target":{"value":"100.5","start":str(start),"endExclusive":str(end+timedelta(days=1))}}
    metrics={"contract":contract}
    confirmed=deepcopy(contract)
    confirmed.pop("targetConfirmationRequired")
    confirmed.update(definitionConfirmed=True,confirmedBy=ACTOR,gap=None)
    confirmed["target"].update(value=100.5,requested=100.5,currency="USD")
    proposed={"proposed_steps":[{"playKey":"crm","status":"ready"}],"required_connectors":[],
              "approval_gates":[],"estimated_impact":{}}
    with pg_cluster(DDL,continuation_index(),FENCE,MIGRATION,NEW) as pg:
        def connect():
            return psycopg.connect(host=pg.host,port=pg.port,dbname="postgres",user="postgres",autocommit=True)
        def confirm(db,goal,plan):
            return db.execute("SELECT confirm_objective_research_target(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (ORG,ENV,"synthetic",ACTOR,goal,plan,FINGERPRINT,Jsonb(metrics),Jsonb(confirmed),Jsonb(proposed))).fetchone()[0]
        with connect() as db:
            db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin'),(%s,%s,'viewer')",(ORG,ACTOR,ORG,OTHER))
            db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true),(%s,%s,'staging',true)",(ENV,ORG,ENV2,ORG))
            for g,p in ((GOAL,PLAN),(GOAL2,PLAN2)):
                db.execute("INSERT INTO goals VALUES (%s,%s,'objective','draft',%s,now())",(g,ORG,Jsonb(metrics)))
                db.execute("INSERT INTO goal_plans VALUES (%s,%s,%s,%s,'[]','{}','[]',now())",
                    (p,ORG,g,Jsonb({"environmentId":ENV,"revision":1,"targetResearch":research})))
            assert db.execute("""SELECT has_function_privilege('authenticated',
              'public.enable_confirmed_objective_continuation(uuid,uuid,text,uuid,uuid,uuid,text,jsonb)','EXECUTE')""").fetchone()==(False,)
            assert db.execute("""SELECT has_function_privilege('anon',
              'public.enable_confirmed_objective_continuation(uuid,uuid,text,uuid,uuid,uuid,text,jsonb)','EXECUTE')""").fetchone()==(False,)
            db.execute("SET ROLE service_role")
            one,two=confirm(db,GOAL,PLAN),confirm(db,GOAL2,PLAN2)
            r1,r2=one["revisionId"],two["revisionId"]
            m1=db.execute("SELECT success_metrics FROM goals WHERE id=%s",(GOAL,)).fetchone()[0]
            m2=db.execute("SELECT success_metrics FROM goals WHERE id=%s",(GOAL2,)).fetchone()[0]

        def rpc(db,goal=GOAL,revision=r1,expected=m1,actor=ACTOR,env=ENV,fingerprint=FINGERPRINT):
            db.execute("SET ROLE service_role")
            return db.execute("SELECT enable_confirmed_objective_continuation(%s,%s,%s,%s,%s,%s,%s,%s)",
                (ORG,env,"synthetic",actor,goal,revision,fingerprint,Jsonb(expected))).fetchone()[0]
        with connect() as db:
            for invalid in (dict(actor=OTHER),dict(env=ENV2),dict(revision=PLAN),dict(fingerprint="b"*64),
                            dict(expected=m1|{"evil":True})):
                assert rpc(db,**invalid) is None
            assert db.execute("SELECT count(*) FROM goals WHERE status='active'").fetchone()==(0,)
        gate=Barrier(2)
        def attempt(goal,revision,expected):
            with connect() as db:
                gate.wait(timeout=10)
                return rpc(db,goal=goal,revision=revision,expected=expected)
        # Two distinct drafts with the same active objective scope cannot both opt in.
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks=[pool.submit(attempt,GOAL,r1,m1),pool.submit(attempt,GOAL2,r2,m2)]
            outcomes=[f.result() for f in tasks]
        good=[x for x in outcomes if x]
        assert len(good)==1 and good[0]["status"]=="consented"
        winner=good[0]["objectiveId"]
        revision,expected=(r1,m1) if winner==GOAL else (r2,m2)
        old_receipt=expected["contract"]["targetConfirmation"]
        with connect() as db:
            stored,status=db.execute("SELECT success_metrics,status FROM goals WHERE id=%s",(winner,)).fetchone()
            assert status=="active" and stored["contract"]==expected["contract"]
            assert stored["contract"]["targetConfirmation"]==old_receipt
            assert stored["continuation"]==good[0]["continuation"]
            assert stored["continuation"]["executionAuthorized"] is False
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone()==(4,)
            assert db.execute("SELECT count(*) FROM goals").fetchone()==(2,)
            assert db.execute("SELECT count(*) FROM audit_events WHERE action='objective.continuation_consented'").fetchone()==(1,)
            # Retry the same CAS payload from before the commit.
            replay=rpc(db,goal=winner,revision=revision,expected=expected)
            assert replay==good[0]|{"status":"replayed"}
        pg.restart()
        with connect() as db:
            assert rpc(db,goal=winner,revision=revision,expected=stored)==good[0]|{"status":"replayed"}
            assert db.execute("SELECT count(*) FROM audit_events WHERE action='objective.continuation_consented'").fetchone()==(1,)
            db.execute("RESET ROLE")
            db.execute("UPDATE organization_members SET role='viewer' WHERE org_id=%s AND user_id=%s",(ORG,ACTOR))
            assert rpc(db,goal=winner,revision=revision,expected=stored) is None
