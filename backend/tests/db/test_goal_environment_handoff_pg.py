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
CREATE TABLE approval_policies(id uuid PRIMARY KEY, org_id uuid, workflow_id uuid, run_types text[], required_approvals int, approver_roles text[]);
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


_REVIEW_CASES = {"observed", "unmapped_attestor", "different_recommendation", "empty_scoped_state"}


def install_disposable_reviewer(app, db, client, change, monkeypatch):
    """Bind the real reviewer/receiver to synthetic inputs in this isolated SQL fixture."""
    from app.services.decision_intelligence_service import DecisionIntelligenceService, ScopedRecommendationOption
    from app.services.nexus_pending_review import build_pending_goal_reviewer, scoped_pending_decision_resolver
    from app.services.nexus_planner_decision import DecisionScope, PlannerDecision
    from app.services.providers.provider_tool_router import resolve_provider_for_model
    from uuid import uuid4

    decision_id, call_id = str(uuid4()), str(uuid4())
    model = "gpt-4.1-mini"
    provider = resolve_provider_for_model(model)
    assert provider
    segment, policy = "sales:objective_review", "v1"
    recommendation = "original-observed-recommendation"
    action = "hubspot.contacts.create"
    db.execute("INSERT INTO organizations VALUES (%s)", (ORG,))
    db.execute("INSERT INTO nexus_exact_learning_consent(grant_id,org_id,environment_id,consumer,"
               "policy_version,segment_key,granted_at,expires_at) "
               "VALUES(%s,%s,%s,'model-selector',%s,%s,clock_timestamp()-interval '1 minute',"
               "clock_timestamp()+interval '1 hour')", (uuid4(),ORG,ENV,policy,segment))
    scope = DecisionScope(ORG, "synthetic", "model-selector", policy, segment, "llm:fast")
    selected = ScopedRecommendationOption(ORG,recommendation,action,"Eligible pending CRM create")
    other = ScopedRecommendationOption(ORG,"alternative","hubspot.contacts.update","Eligible alternative")
    def invoke(role, allowed):
        def rpc(name, kwargs):
            assert name == allowed
            def execute():
                query = sql.SQL("SELECT public.{}({})").format(sql.Identifier(name), sql.SQL(",").join(
                    sql.SQL("{}=>%s").format(sql.Identifier(k)) for k in kwargs))
                try:
                    with db.transaction():
                        db.execute("SET LOCAL request.jwt.claim.role='service_role'")
                        db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
                        value=db.execute(query,tuple(kwargs.values())).fetchone()[0]
                    return SimpleNamespace(data=value)
                except psycopg.errors.InsufficientPrivilege:
                    raise APIError({"message":"role not mapped","code":"42501","details":None,"hint":None})
            return SimpleNamespace(execute=execute)
        return rpc
    client.rpc = invoke("service_role","register_nexus_observed_handoff")
    role = "service_role" if change == "unmapped_attestor" else "gravitre_model_attestor"
    attestor = SimpleNamespace(rpc=invoke(role,"attest_nexus_moderated_model_call"))
    async def decide(target):
        assert (target.org_id,target.environment_id,target.action_key)==(ORG,ENV,action)
        return PlannerDecision(decision_id,ENV,scope,model)
    async def shortlist(_target):
        return (selected,other),selected
    async def complete(*args, **kwargs):
        assert kwargs["org_id"] == ORG and kwargs["model_override"] == model and kwargs["use_cache"] is False
        db.execute("INSERT INTO model_calls(id,org_id,task_type,provider,model_name) "
                   "VALUES(%s,%s,'decision_reasoning',%s,%s)", (call_id,ORG,provider,model))
        return SimpleNamespace(cache_hit=False,model_call_id=call_id,model=model,provider=provider,
                               parsed={"recommendation_id": "alternative" if change=="different_recommendation" else recommendation})
    scope_reads = []
    if change == "empty_scoped_state":
        from app.config import Settings
        from app.services import model_selector as selection
        from app.services.nexus_scoped_llm_reader import LLMReadScope
        reader_rpc=invoke("service_role","read_nexus_scoped_llm_state")
        def read_only_rpc(name, args):
            assert name=="read_nexus_scoped_llm_state"
            assert (args["p_org_id"],args["p_environment_id"],args["p_environment"])==(ORG,ENV,"synthetic")
            result=reader_rpc(name,args)
            def execute():
                data=result.execute().data
                scope_reads.append(data)
                return SimpleNamespace(data=data)
            return SimpleNamespace(execute=execute)
        monkeypatch.setattr(selection,"get_supabase_client",lambda _settings:SimpleNamespace(rpc=read_only_rpc))
        async def load_scope(target):
            assert (target.org_id,target.environment_id)==(ORG,ENV)
            return LLMReadScope(ENV,"synthetic",policy),dict(intent="objective_review",risk_level="low")
        decide=scoped_pending_decision_resolver(selection.ModelSelector(Settings()),load_scope)
    app.state.goal_recommendation_reviewer = build_pending_goal_reviewer(
        resolve_decision=decide,resolve_shortlist=shortlist,reviewer=DecisionIntelligenceService(SimpleNamespace()),
        router=SimpleNamespace(complete=complete),attestor_client=attestor)
    return call_id,recommendation,scope_reads


class Query:
    def __init__(self, db, table, before_insert):
        self.db, self.table, self.before_insert = db, sql.Identifier(table), before_insert
        self.operation, self.data, self.filters = "select", {}, []
        self.null_filters = []
        self.scan_filters = []
        self.ordering = []
        self.bounds = None

    def select(self, *_): return self
    def order(self, col, desc=False, nullsfirst=None):
        self.ordering.append((col, desc, nullsfirst))  # As the real client does: each one after the last.
        return self
    def limit(self, n):
        self.bounds = (0, n)
        return self
    def range(self, first, last):
        self.bounds = (first, last - first + 1)
        return self
    def in_(self, col, values):
        self.scan_filters.append((sql.Identifier(col) + sql.SQL(" = ANY(%s)"), list(values)))
        return self
    def lt(self, col, val):
        self.scan_filters.append((sql.Identifier(col) + sql.SQL(" < %s"), val))
        return self
    def eq(self, col, val):
        self.filters.append((col, val))
        return self
    def is_(self, col, val):
        assert val in (None, "null"), "fixture supports SQL NULL checks only"  # The real client takes either.
        self.null_filters.append(col)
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
            if self.filters or self.null_filters or self.scan_filters:
                # PostgREST-style JSON paths (a->b->>c) compare the text at that path.
                def where(col):
                    if "->" not in col:
                        return sql.Identifier(col)+sql.SQL("=%s")
                    root, *path = col.replace("->>", "->").split("->")
                    return sql.Identifier(root)+sql.SQL(" #>> ")+sql.Literal(path)+sql.SQL("=%s")
                clauses = [where(k) for k,_ in self.filters]
                clauses.extend(sql.Identifier(k)+sql.SQL(" IS NULL") for k in self.null_filters)
                clauses.extend(c for c, _ in self.scan_filters)
                stmt += sql.SQL(" WHERE ")+sql.SQL(" AND ").join(clauses)
                params.extend(v for _,v in self.filters)
                params.extend(v for _,v in self.scan_filters)
            if self.operation == "select":
                if self.ordering:
                    stmt += sql.SQL(" ORDER BY ") + sql.SQL(", ").join(
                        sql.SQL("{} {}{}").format(sql.Identifier(col), sql.SQL("DESC" if desc else "ASC"), sql.SQL(
                            "" if first is None else " NULLS FIRST" if first else " NULLS LAST"))
                        for col, desc, first in self.ordering)
                if self.bounds is not None:
                    offset, limit = self.bounds
                    stmt += sql.SQL(" LIMIT %s OFFSET %s")
                    params.extend((limit, offset))
            if self.operation == "update": stmt += sql.SQL(" RETURNING to_jsonb({}.*)").format(self.table)
        try:
            rows = self.db.execute(stmt, params).fetchall()
        except psycopg.errors.CheckViolation as exc:
            raise APIError(dict(code=exc.sqlstate, message=exc.diag.message_primary, details=None, hint=None)) from exc
        return SimpleNamespace(data=[r[0] for r in rows])


@requires_pg
@pytest.mark.parametrize("change", ["none", "client_evidence", "review_unavailable", "deleted", "replaced", "foreign", *sorted(_REVIEW_CASES)])
def test_original_uuid_survives_only_in_its_original_workspace(monkeypatch, change):
    with pg_cluster(DDL, *registration_dependencies(), (MIGRATIONS / "20261210004000_observed_pending_step_registration.sql").read_text(), (MIGRATIONS/"20261206202000_bind_workflow_run_environment_at_insert.sql").read_text(), (MIGRATIONS/"20261215031000_nexus_exact_scope_state_reader.sql").read_text()) as pg, psycopg.connect(
        host=pg.host,port=pg.port,dbname="postgres",user="postgres",autocommit=True) as db:
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)",(ENV,ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,%s,%s,'draft')",
                   (GOAL,ORG,composer.GOAL_CATEGORY,Jsonb({"contract":{"environmentId":ENV}})))
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,%s)",
                   (PLAN,ORG,GOAL,Jsonb({"environmentId":ENV}),Jsonb([{"playKey":"sla-rescue"}])))
        def before_insert():
            if change not in ({"none", "client_evidence", "review_unavailable"} | _REVIEW_CASES):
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
            "app.services.org_approval_rules.required_approvals_for_definition":lambda *_, **_k:1,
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
        if change in _REVIEW_CASES:
            call_id,recommendation,scope_reads=install_disposable_reviewer(app,db,client,change,monkeypatch)
        elif change != "client_evidence":
            app.state.goal_recommendation_reviewer = no_observation
        app.include_router(goals.router)
        app.dependency_overrides.update({goals.require_org_member:lambda:({"user_id":ACTOR},ORG,"admin"),
                                         goals.get_environment_context:lambda:"synthetic",goals.get_settings:lambda:settings})
        payload = {"environment_id":OTHER,"_core_objective_environment":OTHER}
        if change == "client_evidence":
            # A named decision that is not this plan step's own is refused before anything is written;
            # the other client evidence is ignored, as before.
            refused = TestClient(app).post(f"/api/goals/objectives/{GOAL}/execute",
                                           json={**payload, "decision_id": OTHER, "recommendation_id": "untrusted"})
            assert refused.status_code == 422, refused.text
            assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)
            assert not observed and not targets and rpc_calls == []
            payload.update(recommendation_id="untrusted", environment_id=OTHER)
        response=TestClient(app).post(f"/api/goals/objectives/{GOAL}/execute",
                                     json=payload)
        review_counts=db.execute("""
            SELECT (SELECT count(*) FROM model_calls), (SELECT count(*) FROM core_planner_step_handoffs),
                   (SELECT count(*) FROM nexus_exact_learning_consent), (SELECT count(*) FROM nexus_step_consent_pins)
        """).fetchone()
        if change in _REVIEW_CASES:
            observed_handoff=(change=="observed")
            assert review_counts==(int(change!="empty_scoped_state"),int(observed_handoff),1,int(observed_handoff))
            assert scope_reads==([[]] if change=="empty_scoped_state" else [])
            records=db.execute("SELECT observed_model_call_id::text,observed_recommendation_id,action_key,"
                               "environment_id::text FROM core_planner_step_handoffs").fetchall()
            assert records==([(call_id,recommendation,"hubspot.contacts.create",ENV)] if observed_handoff else [])
        else:
            assert review_counts==(0,0,0,0)
        assert rpc_calls == []
        assert response.status_code==200,response.text
        if change in ({"none", "client_evidence", "review_unavailable"} | _REVIEW_CASES):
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
            assert db.execute("SELECT status FROM goals").fetchone()==("draft",)
