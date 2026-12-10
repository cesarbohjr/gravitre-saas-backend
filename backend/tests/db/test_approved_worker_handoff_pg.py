"""Exercise ordinary workflow handler authority and real staging/reservation RPCs."""
from uuid import uuid4
from types import SimpleNamespace

import psycopg
from psycopg.types.json import Jsonb
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import workflows
from app.workflows import repository
from tests.db.test_goal_environment_handoff_pg import Query

from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, registration_dependencies


@requires_pg
@pytest.mark.parametrize("case", ["observed", "absent", "unobserved", "revoked"])
def test_worker_stages_before_atomic_reservation(case, monkeypatch):
    schema = "CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';"
    with pg_cluster(DDL, *registration_dependencies(), schema,
                    worker.MIGRATION.read_text(), worker.GRANTS.read_text(), worker.ATOMIC.read_text(),
                    worker.CONTEXT.read_text(), worker.DISPATCH.read_text(),
                    next(MIGRATIONS.glob("20261210004000*")).read_text(),
                    next(MIGRATIONS.glob("20261210005000*")).read_text()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        org, run, action = worker.ORG_A, worker.RUN, worker.ACTION
        env, step, decision, call, workflow, version = [uuid4() for _ in range(6)]
        db.execute("INSERT INTO organizations VALUES (%s)", (org,))
        db.execute("INSERT INTO environments VALUES (%s,%s,'acceptance',true)", (env,org))
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,workflow_version_id,run_hash,environment,
                   environment_id,run_type,status,required_approvals,approval_status,definition_snapshot)
                   VALUES (%s,%s,%s,%s,'hash','acceptance',%s,'execute','pending_approval',1,'pending_approval',%s)""",
                   (run,org,workflow,version,env,Jsonb({"steps":[{"id":"write-1","type":"invoke_tool","config":{"action":action}}]})))
        db.execute("INSERT INTO workflow_steps(id,org_id,run_id,step_id,step_type,status) VALUES (%s,%s,%s,'write-1','invoke_tool','pending')",(step,org,run))
        db.execute("SET request.jwt.claim.role='service_role'")
        if case == "unobserved":
            assert db.execute("""SELECT register_core_planner_handoff(%s,%s,'acceptance',%s,%s,%s,%s,'model-selector','v1','seg','llm:fast')""",
                              (org,env,run,step,action,decision)).fetchone()==("registered",)
        elif case != "absent":
            db.execute("INSERT INTO model_calls(id,org_id,task_type,provider,model_name) VALUES(%s,%s,'decision_reasoning','fixture','model')",(call,org))
            db.execute("SET ROLE gravitre_model_attestor")
            assert db.execute("SELECT attest_nexus_moderated_model_call(%s,%s,%s,%s,'model','fixture','rec',%s)",(call,org,env,decision,action)).fetchone()==(True,)
            db.execute("SET ROLE service_role")
            assert db.execute("""SELECT register_nexus_observed_handoff(%s,%s,'acceptance',%s,%s,%s,%s,'model-selector','v1','seg','llm:fast',%s,'model','fixture','rec')""",
                              (org,env,run,step,action,decision,call)).fetchone()==("unconsented",)
            db.execute("RESET ROLE")

        trace, effects = [], []
        original = worker.SqlRpc.execute
        def record(request):
            result = original(request)
            if request.name == "stage_durable_core_handoff":
                trace.append(("stage",request.args["p_write_key"],result.data))
                if case == "revoked":
                    db.execute("UPDATE workflow_runs SET status='cancelled',approval_status='revoked' WHERE id=%s",(run,))
            elif request.name == "claim_approved_autonomous_write":
                trace.append(("claim",request.args["p_key"],result.data["outcome"]))
            return result
        monkeypatch.setattr(worker.SqlRpc, "execute", record)
        def effect(ctx, args):
            effects.append(ctx.run_id)
            return worker.NormalizedResult(success=True, action=action, data={"id":"local"})
        def invoke():
            return worker.child_worker(pg.host,pg.port,"","lineage","",lineage=True,local_executor=effect)
        # The registered HTTP approval records the independent reviewer and performs
        # the real conditional pending -> running transition. The fixture replaces
        # the scheduling/step-engine boundary with the isolated worker adapter.
        db.execute("CREATE TABLE run_approvals(run_id uuid, org_id uuid, approver_id uuid, status text, comment text, UNIQUE(run_id,approver_id))")
        reviewer = str(uuid4())
        sql_client = SimpleNamespace(table=lambda table: Query(db, table, lambda: None))
        monkeypatch.setattr(worker.PgClient,"table",lambda _, table:sql_client.table(table),raising=False)
        noop = lambda *args, **kwargs: None
        for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started", "require_feature"):
            monkeypatch.setattr(workflows, name, noop)
        monkeypatch.setattr(workflows,"get_supabase_client",lambda _:sql_client)
        monkeypatch.setattr(workflows,"get_plan_for_org",lambda *_:{})
        monkeypatch.setattr(workflows,"get_user_role",lambda *_:"admin")
        monkeypatch.setattr(workflows,"has_capability",lambda *_:True)
        monkeypatch.setattr(repository,"mirror_legacy_run_to_contract",noop)
        monkeypatch.setattr("app.services.approval_record_service.finalize_contract_approval",noop)
        monkeypatch.setattr("app.services.transparency_service.record_human_override",noop)
        def execute(*args):
            assert db.execute("SELECT approval_status,status FROM workflow_runs WHERE id=%s",(run,)).fetchone()==("approved","running")
            assert db.execute("SELECT approver_id::text FROM run_approvals WHERE run_id=%s",(run,)).fetchone()==(reviewer,)
            db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s AND status='pending'",(step,))
            completed = invoke()
            return ("completed" if completed else "failed"), [], [], False
        monkeypatch.setattr(workflows,"execute_workflow_steps",execute)
        app=FastAPI()
        app.include_router(workflows.router)
        app.dependency_overrides.update({
            workflows.get_current_user:lambda:{"user_id":reviewer}, workflows.get_org_context:lambda:org,
            workflows.get_environment_context:lambda:"acceptance",
            workflows.get_settings:lambda:SimpleNamespace(disable_execute=False,disable_connectors=False),
        })
        with TestClient(app) as http:
            if case in ("observed","absent"):
                response=http.post(f"/api/workflows/runs/{run}/approve",json={})
                assert response.status_code==200 and response.json()["approval_status"]=="approved"
                invoke()
                assert response.json()["status"] == "completed"
            else:
                response=http.post(f"/api/workflows/runs/{run}/approve",json={})
                assert response.status_code == 200 and response.json()["status"] == "failed"
        verdicts = [(name, verdict) for name, _, verdict in trace]
        expected = {
            "observed":[("stage","staged"),("claim","claimed"),("stage","duplicate"),("claim","replay")],
            "absent":[("stage","absent"),("claim","claimed"),("stage","absent"),("claim","replay")],
            "unobserved":[("stage","rejected")], "revoked":[("stage","staged"),("claim","blocked")],
        }
        assert verdicts == expected[case]
        assert len({key for _,key,_ in trace}) == 1
        assert effects == ([run] if case in ("observed","absent") else [])
        links=db.execute("SELECT write_key, step_row_id, receipt_id FROM core_governed_decision_links").fetchall()
        assert links == ([(trace[0][1],step,None)] if case in ("observed","revoked") else [])
        assert db.execute("SELECT count(*) FROM nexus_step_consent_pins").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (len(effects),)
