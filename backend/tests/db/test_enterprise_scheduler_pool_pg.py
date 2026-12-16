"""Real transaction admission tests; no remote database or provider calls."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg
ORG='00000000-0000-4000-8000-000000000001'
OP1='00000000-0000-4000-8000-000000000002'
OP2='00000000-0000-4000-8000-000000000003'
S1='00000000-0000-4000-8000-000000000004'
S2='00000000-0000-4000-8000-000000000005'
WF='00000000-0000-4000-8000-000000000006'
ACTOR='00000000-0000-4000-8000-000000000007'
SCHED=MIGRATIONS/'20261216010000_enterprise_schedule_admission.sql'
POOL=MIGRATIONS/'20261216020000_enterprise_autonomous_resource_pool.sql'
BUDGET=MIGRATIONS/'20260608100000_operator_autonomous_budgets.sql'
BOOT=f'''
CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role;
CREATE SCHEMA auth; CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS $$ SELECT NULL::uuid $$;
CREATE TABLE organizations(id uuid PRIMARY KEY, settings jsonb);
CREATE TABLE organization_members(org_id uuid,user_id uuid);
CREATE TABLE operators(id uuid PRIMARY KEY, org_id uuid REFERENCES organizations(id), status text, execution_mode text);
CREATE TABLE workflow_schedules(id uuid PRIMARY KEY, org_id uuid, environment text, workflow_id uuid, enabled boolean,
  next_run_at timestamptz, created_by uuid);
CREATE TABLE workflow_runs(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, environment text, workflow_id uuid,
  schedule_id uuid, trigger_type text, triggered_by uuid, run_type text, status text, parameters jsonb);
INSERT INTO organizations VALUES('{ORG}', '{{}}');
INSERT INTO operators VALUES('{OP1}','{ORG}','active','auto_trusted_scopes'),('{OP2}','{ORG}','active','auto_trusted_scopes');
INSERT INTO workflow_schedules VALUES('{S1}','{ORG}','production','{WF}',true,'2026-01-01T00:00:00Z','{ACTOR}'),
 ('{S2}','{ORG}','production','{WF}',true,'2026-01-01T00:00:00Z','{ACTOR}');
'''


def insert_run(sid, status='running'):
    return f"INSERT INTO workflow_runs(org_id,environment,workflow_id,schedule_id,trigger_type,triggered_by,run_type,status,parameters) VALUES ('{ORG}','production','{WF}','{sid}','schedule','{ACTOR}','execute','{status}',jsonb_build_object('schedule_window','{sid}:2026-01-01T00:00:00+00:00'))"


def test_concurrent_schedules_share_capacity_and_dependency_releases_on_completion():
    with pg_cluster(BOOT, SCHED.read_text()) as pg:
        pg.psql(f"UPDATE organizations SET settings='{{\"enterprise\":{{\"workflowScheduling\":{{\"maxActiveScheduledRuns\":1}}}}}}';")
        assert pg.value("SELECT enterprise_schedule_admission_ready()") == "t"
        barrier=Barrier(2)
        def run(sid):
            with psycopg.connect(host=pg.host,port=pg.port,user='postgres',dbname='postgres',autocommit=True) as db:
                barrier.wait(timeout=10)
                try: db.execute(insert_run(sid)); return sid
                except psycopg.errors.RaiseException: return None
        with ThreadPoolExecutor(max_workers=2) as ex: results=list(ex.map(run,[S1,S2]))
        winner=next(x for x in results if x); loser=S1 if winner==S2 else S2
        assert results.count(None)==1
        pg.psql(f"UPDATE organizations SET settings=jsonb_build_object('enterprise',jsonb_build_object('workflowScheduling',jsonb_build_object('maxActiveScheduledRuns',1,'sameWindowDependencies',jsonb_build_object('{loser}',jsonb_build_array('{winner}')))));")
        denied=pg.psql(insert_run(loser),check=False)
        assert denied.returncode != 0 and 'dependency incomplete' in denied.stderr
        pg.psql("UPDATE workflow_runs SET status='completed';")
        pg.psql(insert_run(loser))
        assert pg.value('SELECT count(*) FROM workflow_runs')=='2'
        assert pg.psql(insert_run(winner),check=False).returncode != 0


def test_cross_operator_pool_last_slot_atomic_and_overage_retained():
    with pg_cluster(BOOT, BUDGET.read_text(), POOL.read_text()) as pg:
        pg.psql("UPDATE organizations SET settings='{\"enterprise\":{\"autonomousResourcePool\":{\"maxActionsPerDay\":1}}}';")
        barrier=Barrier(2)
        def run(op):
            with psycopg.connect(host=pg.host,port=pg.port,user='postgres',dbname='postgres',autocommit=True) as db:
                barrier.wait(timeout=10)
                return db.execute('SELECT record_enterprise_autonomous_usage(%s,%s,current_date,1,0,0,true)',(ORG,op)).fetchone()[0]['status']
        with ThreadPoolExecutor(max_workers=2) as ex: assert sorted(ex.map(run,[OP1,OP2]))==['blocked','reserved']
        assert pg.value('SELECT action_count FROM organization_autonomous_usage_daily')=='1'
        direct=pg.psql(f"UPDATE operator_autonomous_usage_daily SET action_count=action_count+1 WHERE org_id='{ORG}' AND operator_id='{OP2}';",check=False)
        assert direct.returncode != 0 and 'resource pool exhausted' in direct.stderr
        pg.psql(f"SELECT record_enterprise_autonomous_usage('{ORG}','{OP1}',current_date,1,0,0,false);")
        pg.psql(f"DELETE FROM operators WHERE id='{OP1}';")
        assert pg.value('SELECT action_count FROM organization_autonomous_usage_daily')=='2'
        assert pg.value(f"SELECT record_enterprise_autonomous_usage('{ORG}','{OP2}',current_date,1,0,0,true)->>'status'")=='blocked'
        assert pg.value("SELECT has_function_privilege('authenticated','record_enterprise_autonomous_usage(uuid,uuid,date,integer,integer,numeric,boolean)','execute')")=='f'
