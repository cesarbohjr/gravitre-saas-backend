"""Registered scoped Goal -> Play -> pending run, over a disposable SQL transport."""
from types import SimpleNamespace
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from postgrest.exceptions import APIError
import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from app.routers import goals, plays, workflows
from app.services import objective_capability_composer as composer
from app.workflows import repository

ORG, ENV, ACTOR, GOAL, PLAN, INSTALL, WF, VERSION, OTHER = (str(UUID(int=i)) for i in range(1, 10))
DDL = """
CREATE ROLE service_role; CREATE ROLE anon; CREATE ROLE authenticated;
CREATE TABLE environments(id uuid primary key, org_id uuid, name text, is_active boolean);
CREATE TABLE goals(id uuid primary key, org_id uuid, category text, success_metrics jsonb,status text);
CREATE TABLE goal_plans(id uuid primary key, org_id uuid,goal_id uuid,estimated_impact jsonb, proposed_steps jsonb,created_at timestamptz default now());
CREATE TABLE play_runs(id uuid primary key,org_id uuid,installation_id uuid, play_key text,play_version text,operating_mode text,trigger_type text,status text,workflow_run_ids jsonb,created_by uuid,started_at timestamptz,metadata jsonb);
CREATE TABLE workflow_steps(id uuid primary key default gen_random_uuid(), run_id uuid,
 org_id uuid, step_id text, step_index int, step_name text, step_type text, status text);
CREATE TABLE workflow_runs(id uuid primary key default gen_random_uuid(),org_id uuid,workflow_id uuid,run_type text,status text,triggered_by uuid,definition_snapshot jsonb,parameters jsonb,run_hash text,required_approvals int,approver_roles jsonb,environment text,trigger_type text,workflow_version_id uuid,approval_status text, environment_id uuid references environments(id) on delete set null);
"""

# Use the published model-call definitions and service-role grant.
def registration_dependencies():
    base = (MIGRATIONS / "20260429013000_ai_services_layer.sql").read_text()
    models = (MIGRATIONS / "20260606160000_agent_finetuned_models.sql").read_text()
    grants = (MIGRATIONS / "20261016032109_assistant_billing_recovery_contract.sql").read_text()
    grant = next(line for line in grants.splitlines() if line.startswith("GRANT SELECT, INSERT, UPDATE ON public.model_calls"))
    return (
        """CREATE SCHEMA auth;
        CREATE FUNCTION auth.role() RETURNS text LANGUAGE sql STABLE AS
          $$ SELECT current_setting('request.jwt.claim.role', true) $$;
        CREATE TABLE organizations(id uuid PRIMARY KEY);
        CREATE TABLE agents(id uuid PRIMARY KEY);
        CREATE TABLE trained_models(id uuid PRIMARY KEY);""",
        base.split("CREATE TABLE IF NOT EXISTS decisions", 1)[0],
        "ALTER TABLE public.model_calls" + models.split("ALTER TABLE public.model_calls", 1)[1].split(";", 1)[0] + ";",
        grant,
    )


class Query:
    def __init__(self, db, table, before_insert):
        self.db, self.table, self.before_insert = db, sql.Identifier(table), before_insert
        self.operation, self.data, self.filters = "select", {}, []

    def select(self, *_): return self
    def order(self, *_a, **_kw): return self
    def limit(self, *_): return self
    def eq(self, col, val):
        self.filters.append((col, val))
        return self
    def insert(self, data):
        self.operation, self.data = "insert", data
        return self
    def update(self, data):
        self.operation, self.data = "update", data
        return self
    def execute(self):
        params = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in self.data.values()]
        keys = list(map(sql.Identifier, self.data))
        if self.operation == "insert":
            if self.table == sql.Identifier("workflow_runs"): self.before_insert()
            stmt = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING to_jsonb({}.*)").format(
                self.table, sql.SQL(",").join(keys), sql.SQL(",").join(sql.Placeholder() for _ in keys), self.table)
        else:
            if self.operation == "update":
                stmt = sql.SQL("UPDATE {} SET ").format(self.table) + sql.SQL(",").join(k+sql.SQL("=%s") for k in keys)
            else:
                stmt = sql.SQL("SELECT to_jsonb(t.*) FROM {} t").format(self.table)
            if self.filters:
                # PostgREST-style JSON paths (a->b->>c) compare the text at that path.
                def where(col):
                    if "->" not in col:
                        return sql.Identifier(col)+sql.SQL("=%s")
                    root, *path = col.replace("->>", "->").split("->")
                    return sql.Identifier(root)+sql.SQL(" #>> ")+sql.Literal(path)+sql.SQL("=%s")
                stmt += sql.SQL(" WHERE ")+sql.SQL(" AND ").join(where(k) for k,_ in self.filters)
                params.extend(v for _,v in self.filters)
            if self.operation == "update": stmt += sql.SQL(" RETURNING to_jsonb({}.*)").format(self.table)
        try:
            rows = self.db.execute(stmt, params).fetchall()
        except psycopg.errors.CheckViolation as exc:
            raise APIError(dict(code=exc.sqlstate, message=exc.diag.message_primary, details=None, hint=None)) from exc
        return SimpleNamespace(data=[r[0] for r in rows])


@requires_pg
@pytest.mark.parametrize("change", ["none", "client_evidence", "client_decision", "review_unavailable", "deleted",
                                    "replaced", "foreign"])
def test_original_uuid_survives_only_in_its_original_workspace(monkeypatch, change):
    with pg_cluster(DDL, *registration_dependencies(), (MIGRATIONS / "20261210004000_observed_pending_step_registration.sql").read_text(), (MIGRATIONS/"20261206202000_bind_workflow_run_environment_at_insert.sql").read_text()) as pg, psycopg.connect(
        host=pg.host,port=pg.port,dbname="postgres",user="postgres",autocommit=True) as db:
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)",(ENV,ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,%s,%s,'planned')",
                   (GOAL,ORG,composer.GOAL_CATEGORY,Jsonb({"contract":{"environmentId":ENV}})))
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,%s)",
                   (PLAN,ORG,GOAL,Jsonb({"environmentId":ENV}),Jsonb([{"playKey":"sla-rescue"}])))
        def before_insert():
            if change not in ("none", "client_evidence", "review_unavailable"):
                db.execute("DELETE FROM environments WHERE id=%s",(ENV,))
                if change != "deleted":
                    db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)",
                               (OTHER, ORG if change=="replaced" else OTHER))
        rpc_calls = []
        def unexpected_rpc(name, *args, **kwargs):
            rpc_calls.append(name)
            raise AssertionError(f"Unexpected RPC: {name}")
        client = SimpleNamespace(table=lambda t:Query(db,t,before_insert), rpc=unexpected_rpc)
        settings = SimpleNamespace(policy_allowed_envs="",policy_max_steps=0,policy_max_runtime_seconds=0)
        definition = {"name":"Synthetic","steps":[{"id":"one","name":"One","type":"invoke_tool","config":{"action":"hubspot.contacts.create"}}]}
        active = lambda *_: {"id":VERSION,"definition":definition}
        for module, replacements in (
            (goals, {"shared_service_client":lambda *_:client}),
            (composer, {"org_context":lambda *_a,**_k:{"playInstallations":{}},
                        "execution_requests":lambda *_:[dict(playKey="sla-rescue",installationId=INSTALL,state="runnable",capabilityVendors={})]}),
            (plays, {"get_supabase_client":lambda *_:client,"_load_installation":lambda *_a,**_k:{"operating_mode":"ACT WITH APPROVAL"},
                     "connected_vendors":lambda *_:set(),"resolve_play_readiness":lambda *_a,**_k:SimpleNamespace(act_with_approval_ready=True),
                     "_observed_signals":lambda *_:set(),"list_play_workflow_bindings":lambda *_:[{"workflowId":WF}],
                     "get_workflow_def":lambda *_:{"id":WF},"resolve_policy":lambda *_:(1,["admin"]),"write_audit_event":lambda *_a,**_k:None}),
            (workflows, {"get_supabase_client":lambda *_:client,"get_plan_for_org":lambda *_:{},
                         "get_workflow_def":lambda *_:{"id":WF},"stored_play_binding":lambda *_a,**_k:{"key":"sla-rescue","version":"1"},
                         "get_active_workflow_version":active,"validate_definition":lambda d:d,"validate_execute_steps":lambda *_:None,
                         "enrich_vertical_workflow_parameters":lambda _o,_w,p,*_a,**_k:p,"resolve_policy":lambda *_:(1,["admin"]),
                         "get_user_role":lambda *_:"admin","check_concurrency":lambda *_a,**_k:None,"require_feature":lambda *_:None,
                         "evaluate_policy":lambda *_:SimpleNamespace(allowed=True,required_approvals=1,approver_roles=["admin"],approval_floor_applied=False),
                         **dict.fromkeys(["_record_workflow_run_usage","emit_execute_created","emit_execute_pending_approval"],lambda *_a,**_k:None)}),
            (repository,{"get_active_workflow_version":active,"mirror_legacy_run_to_contract":lambda *_:None}),
        ):
            for name, value in replacements.items(): monkeypatch.setattr(module,name,value)
        for path, fn in {
            "app.workflows.definition_resolver.resolve_executable_definition":lambda _c,_o,_w,v,_e:v,
            "app.services.vertical_workflow_helper.enrich_vertical_workflow_parameters":lambda *_a,**_k:{},
            "app.services.work_loop_links.resolve_run_links":lambda *_a,**_k:(None,None),
            "app.services.org_approval_rules.required_approvals_for_definition":lambda *_:1,
            "app.services.workflow_approval_scope.persist_run_approval_scope":lambda *_:None,
            "app.services.approval_record_service.sync_workflow_pending_approval":lambda *_a,**_k:None,
            "app.services.notification_emitter.emit_notification":lambda *_a,**_k:None,
        }.items(): monkeypatch.setattr(path,fn)
        observed = []
        def observe_pending(_client, org, _actor, run_id, workflow_id):
            stored = db.execute("""
                SELECT r.id::text, s.id::text, s.run_id::text, r.environment_id::text,
                       r.workflow_version_id::text, r.status, r.approval_status, s.status,
                       s.step_id, r.definition_snapshot->'steps'->0->'config'->>'action'
                FROM workflow_steps s JOIN workflow_runs r ON r.id=s.run_id AND r.org_id=s.org_id
                WHERE r.org_id=%s AND r.id=%s AND r.workflow_id=%s
            """, (org,run_id,workflow_id)).fetchall()
            assert len(stored) == 1
            observed.append(stored[0])
        monkeypatch.setattr(workflows, "emit_execute_pending_approval", observe_pending)
        app=FastAPI()
        targets = []
        async def no_observation(target):
            targets.append(target)
            if change == "review_unavailable":
                raise ConnectionError("fixture reviewer unavailable")
            return None
        if change not in ("client_evidence", "client_decision"):
            app.state.goal_recommendation_reviewer = no_observation
        app.include_router(goals.router)
        app.dependency_overrides.update({goals.require_org_member:lambda:({"user_id":ACTOR},ORG,"admin"),
                                         goals.get_environment_context:lambda:"synthetic",goals.get_settings:lambda:settings})
        payload = {"environment_id":OTHER,"_core_objective_environment":OTHER}
        if change == "client_evidence":
            payload.update(recommendation_id="untrusted", environment_id=OTHER)
        if change == "client_decision":
            # A client decision id is never evidence: one that does not resolve to a
            # runnable step's server-derived decision is refused before any write.
            payload.update(decision_id=OTHER)
        response=TestClient(app).post(f"/api/goals/objectives/{GOAL}/execute",
                                     json=payload)
        assert db.execute("""
            SELECT (SELECT count(*) FROM model_calls), (SELECT count(*) FROM core_planner_step_handoffs),
                   (SELECT count(*) FROM nexus_exact_learning_consent), (SELECT count(*) FROM nexus_step_consent_pins)
        """).fetchone() == (0,0,0,0)
        assert rpc_calls == []
        if change == "client_decision":
            assert response.status_code == 422, response.text
            assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM play_runs").fetchone() == (0,)
            assert db.execute("SELECT status FROM goals").fetchone() == ("planned",)
            return
        assert response.status_code==200,response.text
        if change in ("none", "client_evidence", "review_unavailable"):
            assert len(observed) == 1
            run, step, step_run, *scope = observed[0]
            if change in ("none", "review_unavailable"):
                target, = targets
                assert (target.org_id,target.actor_id,target.environment_id,target.objective_id,target.run_id,
                        target.step_row_id,target.step_key,target.action_key) == (
                            ORG,ACTOR,ENV,GOAL,run,step,"one","hubspot.contacts.create")
            else:
                assert not targets
            assert UUID(run) and UUID(step) and run == step_run and run != step
            assert scope == [ENV,VERSION,"pending_approval","pending_approval","pending","one","hubspot.contacts.create"]
            print("pending event", change, "run", run, "step", step, "registration RPCs", rpc_calls)
            assert response.json()["started"]==["sla-rescue"],response.text
            assert db.execute("SELECT environment_id::text,parameters->>'_core_objective_environment',status,approval_status FROM workflow_runs").fetchone()==(ENV,ENV,"pending_approval","pending_approval")
        else:
            assert response.json()["started"]==[],response.text
            assert db.execute("SELECT count(*) FROM workflow_runs").fetchone()==(0,)
            assert db.execute("SELECT status FROM goals").fetchone()==("planned",)
