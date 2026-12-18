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
from tests.db.test_objective_reviewer_eligibility_pg import _persist_substituted_execution_status


@requires_pg
@pytest.mark.parametrize("case", ["observed", "absent", "unobserved", "revoked", "mismatch", "cancel_before_dispatch"])
def test_worker_stages_before_atomic_reservation(case, monkeypatch):
    schema = "CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';"
    with pg_cluster(DDL, *registration_dependencies(), schema,
                    worker.MIGRATION.read_text(), worker.GRANTS.read_text(), worker.ATOMIC.read_text(),
                    worker.CONTEXT.read_text(), worker.DISPATCH.read_text(),
                    next(MIGRATIONS.glob("20261210004000*")).read_text(),
                    next(MIGRATIONS.glob("20261210005000*")).read_text(),
                    next(MIGRATIONS.glob("20261210006000*")).read_text()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        org, run, action = worker.ORG_A, worker.RUN, worker.ACTION
        env, step, decision, call, workflow, version = [uuid4() for _ in range(6)]
        db.execute("INSERT INTO organizations VALUES (%s)", (org,))
        db.execute("INSERT INTO environments VALUES (%s,%s,'acceptance',true)", (env,org))
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,workflow_version_id,run_hash,environment,
                   environment_id,run_type,status,required_approvals,approval_status,definition_snapshot)
                   VALUES (%s,%s,%s,%s,'hash','acceptance',%s,'execute','pending_approval',1,'pending_approval',%s)""",
                   (run,org,workflow,version,env,Jsonb({"steps":[{"id":"write-1","type":"invoke_tool","config":{"action":action}}]})))
        db.execute("INSERT INTO workflow_steps(id,org_id,run_id,step_id,step_index,step_name,step_type,status) VALUES (%s,%s,%s,'write-1',0,'Write','invoke_tool','pending')",(step,org,run))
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
        verified = []
        reads = []
        db.execute("CREATE TABLE fixture_contacts(id text PRIMARY KEY, firstname text)")
        db.execute("INSERT INTO fixture_contacts VALUES ('contact-1','Before')")
        def check_result(context, result, params):
            from app.workflows.handlers import _attach_step_verification
            snap = _attach_step_verification(context, action, params, result, {})
            verified.append(snap["outcome_verified"])
        def read_contact(ctx, read_action, params):
            assert ctx.org_id == org and ctx.environment_name == "acceptance"
            assert read_action == "hubspot.contacts.get" and "contact-1" in params.values()
            reads.append(read_action)
            firstname, = db.execute("SELECT firstname FROM fixture_contacts WHERE id='contact-1'").fetchone()
            return worker.NormalizedResult(success=True,action=read_action,data={"id":"contact-1","firstname":firstname})
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", read_contact)
        monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification",lambda **_:None)
        original = worker.SqlRpc.execute
        def record(request):
            result = original(request)
            if request.name == "stage_durable_core_handoff":
                trace.append(("stage",request.args["p_write_key"],result.data))
                if case == "revoked":
                    db.execute("UPDATE workflow_runs SET status='cancelled',approval_status='revoked' WHERE id=%s",(run,))
            elif request.name == "claim_approved_autonomous_write":
                trace.append(("claim",request.args["p_key"],result.data["outcome"]))
                if result.data["outcome"] == "claimed":
                    assert not db.execute("SELECT 1 FROM core_governed_decision_links WHERE receipt_id IS NOT NULL").fetchall()
                    if case == "cancel_before_dispatch":
                        db.execute("UPDATE workflow_steps SET status='cancelled' WHERE id=%s",(step,))

            return result
        monkeypatch.setattr(worker.SqlRpc, "execute", record)
        def effect(ctx, args):
            effects.append(ctx.run_id)
            if case != "absent":
                assert db.execute("""SELECT count(*) FROM core_governed_decision_links l JOIN write_invoke_idempotency w
                    ON l.receipt_id=w.id AND l.dispatched_generation=w.claim_generation
                    WHERE l.step_row_id=%s AND w.dispatch_committed_at IS NOT NULL AND w.status='in_progress'""",(step,)).fetchone()==(1,)
            if case != "mismatch":
                db.execute("UPDATE fixture_contacts SET firstname=%s WHERE id=%s",(args["firstname"],args["id"]))
            return worker.NormalizedResult(success=True, action=action, data={"id":"contact-1"})
        def invoke():
            return worker.child_worker(pg.host,pg.port,"","lineage","",lineage=True,local_executor=effect,check_result=check_result,
                                       write_params={"id":"contact-1","firstname":"After","connector_id":"qa-hubspot"})
        # The registered HTTP approval records the independent reviewer and performs
        # the real conditional pending -> running transition. The fixture replaces
        # the scheduling/step-engine boundary with the isolated worker adapter.
        db.execute("CREATE TABLE run_approvals(run_id uuid, org_id uuid, approver_id uuid, status text, comment text, UNIQUE(run_id,approver_id))")
        reviewer, requester = str(uuid4()), str(uuid4())
        # The dispatch commit (N4 gaps 1-3) counts approvals from current approve-capable members
        # and requires the run's trigger to still be a member: the reviewer and requester are both.
        db.execute("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS settings jsonb")
        db.execute("CREATE TABLE IF NOT EXISTS organization_members(org_id uuid, user_id uuid, role text)")
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin'),(%s,%s,'member')",
                   (org, reviewer, org, requester))
        db.execute("ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS triggered_by uuid")
        db.execute("UPDATE workflow_runs SET triggered_by=%s WHERE id=%s", (requester, run))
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
            if case == "revoked":
                assert not completed
                assert db.execute("SELECT status,approval_status FROM workflow_runs WHERE id=%s AND org_id=%s",
                                  (run,org)).fetchone() == ("cancelled","revoked")
                return "cancelled", [], [], False
            status = "completed" if completed else "failed"
            return _persist_substituted_execution_status(db,org,run,status), [], [], False
        monkeypatch.setattr(workflows,"execute_workflow_steps",execute)
        app=FastAPI()
        app.include_router(workflows.router)
        app.dependency_overrides.update({
            workflows.get_current_user:lambda:{"user_id":reviewer}, workflows.get_org_context:lambda:org,
            workflows.get_environment_context:lambda:"acceptance",
            workflows.get_settings:lambda:SimpleNamespace(disable_execute=False,disable_connectors=False),
        })
        with TestClient(app) as http:
            if case in ("observed","absent","mismatch"):
                response=http.post(f"/api/workflows/runs/{run}/approve",json={})
                assert response.status_code==200 and response.json()["approval_status"]=="approved"
                assert response.json()["status"] == "completed"
                # Exercise replay against the same receipt with the explicit
                # in-flight worker state required by the staging RPC.
                assert db.execute("UPDATE workflow_runs SET status='running' WHERE id=%s AND org_id=%s "
                                  "AND status='completed' AND approval_status='approved' RETURNING id",(run,org)).fetchone()
                assert invoke()
                _persist_substituted_execution_status(db,org,run,"completed")
            else:
                response=http.post(f"/api/workflows/runs/{run}/approve",json={})
                assert response.status_code == 200, response.text
                assert response.json()["status"] == ("cancelled" if case == "revoked" else "failed")
                assert response.json()["approval_status"] == ("revoked" if case == "revoked" else "approved")
            assert (response.json()["status"],response.json()["approval_status"]) == db.execute(
                "SELECT status,approval_status FROM workflow_runs WHERE id=%s AND org_id=%s",(run,org)).fetchone()
            returned_step, = response.json()["steps"]
            assert (returned_step["id"],returned_step["step_id"],returned_step["step_index"],returned_step["step_name"]) == (
                str(step),"write-1",0,"Write")
        verdicts = [(name, verdict) for name, _, verdict in trace]
        expected = {
            "observed":[("stage","staged"),("claim","claimed"),("stage","duplicate"),("claim","replay")],
            "absent":[("stage","absent"),("claim","claimed"),("stage","absent"),("claim","replay")],
            "unobserved":[("stage","rejected")], "revoked":[("stage","staged"),("claim","blocked")],
        }
        expected["mismatch"] = expected["observed"]
        expected["cancel_before_dispatch"] = [("stage","staged"),("claim","claimed")]
        assert verdicts == expected[case]
        assert len({key for _,key,_ in trace}) == 1
        assert effects == ([run] if case in ("observed","absent","mismatch") else [])
        links=db.execute("SELECT write_key, step_row_id, receipt_id FROM core_governed_decision_links").fetchall()
        if case in ("observed","mismatch"):
            receipt, generation = db.execute("SELECT id,dispatch_claim_generation FROM write_invoke_idempotency WHERE status='completed'").fetchone()
            assert links == [(trace[0][1],step,receipt)]
            assert db.execute("SELECT dispatched_generation FROM core_governed_decision_links").fetchone() == (generation,)
        else:
            assert links == ([(trace[0][1],step,None)] if case in ("revoked","cancel_before_dispatch") else [])
        assert verified == ([case != "mismatch"] * 2 if effects else [])
        assert bool(reads) == bool(effects)
        assert db.execute("SELECT count(*) FROM nexus_step_consent_pins").fetchone() == (0,)
        if case == "cancel_before_dispatch":
            assert db.execute("SELECT dispatch_committed_at FROM write_invoke_idempotency").fetchall() == [(None,)]
        else:
            assert db.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (len(effects),)
