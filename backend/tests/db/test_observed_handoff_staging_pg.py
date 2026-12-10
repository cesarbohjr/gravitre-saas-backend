"""Exercise the staging RPC under its granted role on a disposable registration schema."""
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb
import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, registration_dependencies


@pytest.fixture(scope="module")
def cluster():
    with pg_cluster(DDL, *registration_dependencies(),
                    next(MIGRATIONS.glob("20261210004000*")).read_text(),
                    "CREATE TABLE write_invoke_idempotency(org_id uuid, idempotency_key text)",
                    next(MIGRATIONS.glob("20261210005000*")).read_text()) as pg:
        yield pg


@requires_pg
@pytest.mark.parametrize("case,expected", [
    ("original", "staged"), ("legacy", "rejected"), ("other_workspace", "rejected"),
    ("other_step", "absent"), ("other_run", "absent"), ("foreign_org", "absent"),
    ("cancelled", "rejected"), ("wrong_action", "rejected"), ("stale_version", "rejected"),
    ("already_claimed", "rejected"), ("wrong_recommendation", "rejected"),
])
def test_stage(cluster, case, expected):
    org, env, run, step, decision, call, other, version, workflow = [uuid4() for _ in range(9)]
    with psycopg.connect(host=cluster.host, port=cluster.port, user="postgres", dbname="postgres") as db:
        db.execute("INSERT INTO organizations VALUES (%s)", (org,))
        for workspace in (env, other):
            db.execute("INSERT INTO environments VALUES (%s,%s,'qa',true)", (workspace,org))
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,workflow_version_id,run_hash,environment,
                   environment_id,run_type,status,approval_status,definition_snapshot)
                   VALUES (%s,%s,%s,%s,'h','qa',%s,'execute','pending_approval','pending_approval',%s)""",
                   (run,org,workflow,version,env,Jsonb({"steps":[{"id":"one","type":"invoke_tool","config":{"action":"fixture.create"}}]})))
        db.execute("INSERT INTO workflow_steps(id,org_id,run_id,step_id,step_type,status) VALUES (%s,%s,%s,'one','invoke_tool','pending')",(step,org,run))
        db.execute("SET LOCAL request.jwt.claim.role='service_role'")
        if case == "legacy":
            db.execute("""SELECT register_core_planner_handoff(%s,%s,'qa',%s,%s,'fixture.create',%s,
                       'model-selector','v1','seg','llm:fast')""",(org,env,run,step,decision))
        else:
            db.execute("INSERT INTO model_calls(id,org_id,task_type,provider,model_name) VALUES(%s,%s,'decision_reasoning','fixture','model')",(call,org))
            db.execute("SET LOCAL ROLE gravitre_model_attestor")
            assert db.execute("SELECT attest_nexus_moderated_model_call(%s,%s,%s,%s,'model','fixture','rec','fixture.create')",
                              (call,org,env,decision)).fetchone() == (True,)
            db.execute("SET LOCAL ROLE service_role")
            assert db.execute("""SELECT register_nexus_observed_handoff(%s,%s,'qa',%s,%s,'fixture.create',%s,
                        'model-selector','v1','seg','llm:fast',%s,'model','fixture','rec')""",
                              (org,env,run,step,decision,call)).fetchone() == ("unconsented",)
            db.execute("RESET ROLE")
        db.execute("UPDATE workflow_runs SET status='running',approval_status='approved',environment_id=%s,workflow_version_id=%s WHERE id=%s",
                   (other if case=="other_workspace" else env, other if case=="stale_version" else version,run))
        db.execute("UPDATE workflow_steps SET status=%s WHERE id=%s",("cancelled" if case=="cancelled" else "running",step))
        if case == "already_claimed":
            db.execute("INSERT INTO write_invoke_idempotency VALUES (%s,'write-key')",(org,))
        if case == "wrong_recommendation":
            db.execute("UPDATE core_planner_step_handoffs SET observed_recommendation_id='sibling' WHERE step_row_id=%s",(step,))
        db.execute("SET LOCAL ROLE service_role")
        stmt = "SELECT stage_durable_core_handoff(%s,'qa',%s,%s,%s,'write-key')"
        args = (other if case=="foreign_org" else org, other if case=="other_run" else run,
                "two" if case=="other_step" else "one","other.create" if case=="wrong_action" else "fixture.create")
        assert db.execute(stmt,args).fetchone() == (expected,)
        if expected == "staged":
            assert db.execute(stmt,args).fetchone() == ("duplicate",)
        db.execute("RESET ROLE")
        links = db.execute("SELECT environment_id,run_id,step_row_id,workflow_id,workflow_version_id,decision_id,receipt_id FROM core_governed_decision_links").fetchall()
        assert links == ([(env,run,step,workflow,version,decision,None)] if expected=="staged" else [])
        assert db.execute("SELECT count(*) FROM core_planner_step_handoffs").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM nexus_model_call_attestations").fetchone() == (int(case!="legacy"),)
        assert db.execute("SELECT count(*) FROM nexus_step_consent_pins").fetchone() == (0,)
        db.rollback()
