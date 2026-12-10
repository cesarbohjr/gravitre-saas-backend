"""SQL-contract checks only. These fixture observations do not originate from Goal."""
from uuid import uuid4
import psycopg
from psycopg.types.json import Jsonb
from tests.db.test_goal_environment_handoff_pg import DDL,registration_dependencies, MIGRATIONS
from tests.db.pg_harness import pg_cluster, requires_pg


@requires_pg
def test_model_logger_and_attestor_are_separate():
    with pg_cluster(
            DDL,*registration_dependencies(),next(MIGRATIONS.glob('20261210004000*')).read_text()) as pg, psycopg.connect(
            host=pg.host,port=pg.port,user='postgres',dbname='postgres') as db:
        for case,want in [('valid','pinned'),('other_recommendation','unobserved'),('other_attested_action','unobserved'),('absent_consent','unconsented'),('revoked','unconsented'),
                          ('wrong_action','rejected'),('wrong_workspace','rejected'),('approved','rejected'),
                          ('running_step','rejected'),('unattested','unobserved')]:
            org,env,run,step,decision,call,other=[uuid4() for _ in range(7)]
            for pin in (env,other): db.execute("INSERT INTO environments VALUES (%s,%s,'qa',true)",(pin,org))
            db.execute("INSERT INTO organizations VALUES (%s)",(org,))
            db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_version_id,run_hash,environment,environment_id,
                     run_type,status,approval_status,definition_snapshot) VALUES (%s,%s,%s,'hash','qa',%s,'execute',
                     'pending_approval',%s,%s)""",(run,org,uuid4(),env,'approved' if case=='approved' else 'pending_approval',
                     Jsonb({'steps':[{'id':'one','type':'invoke_tool','config':{'action':'fixture.create'}}]})))
            db.execute("INSERT INTO workflow_steps(id,org_id,run_id,step_id,step_type,status) VALUES(%s,%s,%s,'one','invoke_tool',%s)",
                       (step,org,run,'running' if case=='running_step' else 'pending'))
            scoped=other if case=='wrong_workspace' else env
            db.execute("INSERT INTO model_calls(id,org_id,task_type,provider,model_name) VALUES(%s,%s,'decision_reasoning','fixture','model')",(call,org))
            db.execute("SET LOCAL ROLE service_role")
            db.execute("INSERT INTO model_calls(org_id,task_type,provider,model_name,cost_usd) VALUES (%s,'logging','fixture','model',0.01)",(org,))
            assert db.execute("UPDATE model_calls SET cost_usd=0.02 WHERE org_id=%s AND task_type='logging' RETURNING cost_usd",(org,)).fetchone()
            for statement in ("INSERT INTO nexus_model_call_attestations DEFAULT VALUES",
                              "UPDATE nexus_model_call_attestations SET recommendation_id='other' WHERE false",
                              "SELECT attest_nexus_moderated_model_call(NULL,NULL,NULL,NULL,'model','fixture','rec','fixture.create')"):
                try:
                    with db.transaction():
                        db.execute(statement)
                except psycopg.errors.InsufficientPrivilege:
                    pass
                else:
                    raise AssertionError("ordinary logger gained attestation authority")
            db.execute("RESET ROLE")
            if case!='absent_consent':
                db.execute("""INSERT INTO nexus_exact_learning_consent VALUES(%s,%s,%s,'model-selector','v1','seg',
                           now()-interval '1 hour',now()+interval '1 hour',%s::timestamptz)""",(uuid4(),org,scoped,'now' if case=='revoked' else None))
            db.execute("SET LOCAL ROLE service_role")
            db.execute("SET LOCAL request.jwt.claim.role='service_role'")
            if case!='unattested':
                db.execute("RESET ROLE")
                db.execute("SET LOCAL ROLE gravitre_model_attestor")
                params=(call,org,scoped,decision,'different' if case=='other_recommendation' else 'rec',
                        'wrong.create' if case in ('other_attested_action','wrong_action') else 'fixture.create')
                query="SELECT attest_nexus_moderated_model_call(%s,%s,%s,%s,'model','fixture',%s,%s)"
                assert db.execute(query,params).fetchone()==(True,)
                assert db.execute(query,params).fetchone()==(False,)
                db.execute("RESET ROLE")
                db.execute("SET LOCAL ROLE service_role")
            verdict=db.execute("""SELECT register_nexus_observed_handoff(%s,%s,'qa',%s,%s,%s,%s,'model-selector','v1',
                        'seg','llm:fast',%s,'model','fixture','rec')""",(org,scoped,run,step,
                        'wrong.create' if case=='wrong_action' else 'fixture.create',decision,call)).fetchone()[0]
            db.execute('RESET ROLE')
            counts=db.execute("SELECT (SELECT count(*) FROM core_planner_step_handoffs),(SELECT count(*) FROM nexus_step_consent_pins)").fetchone()
            assert (verdict,counts)==(want,(int(want in ('pinned','unconsented')),int(want=='pinned')))
            print(case,verdict,counts)
            db.rollback()
