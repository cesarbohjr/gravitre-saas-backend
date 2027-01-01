import asyncio, os, sys, json
from types import SimpleNamespace as NS
from uuid import uuid4
from unittest.mock import patch, AsyncMock
import httpx
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion
from app.services import model_router as mr, decision_intelligence_service as di


from app.config import Settings

import secrets
import socket
import subprocess
import time
from contextlib import ExitStack
from uuid import uuid4

import httpx
import jwt
import psycopg
import pytest
from postgrest import SyncPostgrestClient

from app.services.nexus_attestation_repository import attest_observed_recommendation
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, registration_dependencies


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
        self.operation, self.data, self.filters, self.nulls = "select", {}, [], []

    def select(self, *_): return self
    def order(self, *_a, **_kw): return self
    def limit(self, *_): return self
    def eq(self, col, val):
        self.filters.append((col, val))
        return self
    def is_(self, col, val):
        assert val in (None, "null")
        self.nulls.append(col)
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
            if self.filters or self.nulls:
                # PostgREST-style JSON paths (a->b->>c) compare the text at that path.
                def where(col):
                    if "->" not in col:
                        return sql.Identifier(col)+sql.SQL("=%s")
                    root, *path = col.replace("->>", "->").split("->")
                    return sql.Identifier(root)+sql.SQL(" #>> ")+sql.Literal(path)+sql.SQL("=%s")
                stmt += sql.SQL(" WHERE ")+sql.SQL(" AND ").join([where(k) for k,_ in self.filters]+[sql.Identifier(k)+sql.SQL(" IS NULL") for k in self.nulls])
                params.extend(v for _,v in self.filters)
            if self.operation == "update": stmt += sql.SQL(" RETURNING to_jsonb({}.*)").format(self.table)
        try:
            rows = self.db.execute(stmt, params).fetchall()
        except psycopg.errors.CheckViolation as exc:
            raise APIError(dict(code=exc.sqlstate, message=exc.diag.message_primary, details=None, hint=None)) from exc
        return SimpleNamespace(data=[r[0] for r in rows])



from app.services.nexus_pending_review import bind_pending_review
from dataclasses import replace
from app.services.model_selector import ModelSelector
from app.services.nexus_scoped_llm_reader import LLMReadScope
async def trial(target, dec, logger, producer, mode):
    order=[]
    model=dec.requested_model
    org=target.org_id
    selected,other=[di.ScopedRecommendationOption(org,k,target.action_key,"synthetic") for k in ("one","two")]
    requests = []
    def transport(request):
        assert request.method == "POST" and str(request.url) == "https://offline.invalid/v1/chat/completions"
        body = json.loads(request.content)
        assert body["messages"] and body["model"] == model
        requests.append(body["model"])
        content=json.dumps({"recommendation_id":"two" if mode=="sibling" else "one"})
        return httpx.Response(200,json={"id":"fixture","model":model,"object":"chat.completion","created":0,"choices":[{"index":0,"message":{"role":"assistant","content":content},"finish_reason":"stop"}],"usage":{"prompt_tokens":4,"completion_tokens":3,"total_tokens":7}})
    async def moderate(*args): order.append("moderated")
    settings=Settings(openai_api_key="",anthropic_api_key="",gemini_api_key="",redis_url="",ai_failover_enabled=False,domain_adaptive_learning_enabled=False)
    router=mr.ModelRouter(settings)
    router._adapters={"openai":router._adapters["openai"]}
    with patch.object(router,"_assert_model_policy"),patch.object(router,"_enforce_rate_and_budget"),patch.object(router,"_log_guardrail_event",AsyncMock()),patch.object(mr,"get_supabase_client",return_value=logger),patch.object(mr,"get_model_router",return_value=router),patch.object(mr,"moderate_input",AsyncMock()),patch.object(mr,"moderate_output",side_effect=moderate):
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http, AsyncOpenAI(api_key="offline",http_client=http,base_url="https://offline.invalid/v1") as sdk:
            # The session stub refuses AsyncCompletions.create before it can
            # reach our MockTransport. Adapt only this offline client. Keep
            # the router, SDK HTTP/response handling and network guard active.
            async def fixture_completion(**kwargs):
                return await sdk.post("/chat/completions", body=kwargs, cast_to=ChatCompletion)

            router._openai=sdk
            with patch.object(sdk.chat.completions, "create", new=fixture_completion):
                bound=bind_pending_review(target,dec,selected,(selected,other),reviewer=di.DecisionIntelligenceService(settings),router=router,attestor_client=producer)
                assert await bound(replace(target,step_row_id=str(uuid4()))) is None
                assert requests == []
                reviewed=await bound(target)
                assert requests == [model]
                assert await bound(target) is None
    assert requests == [model]
    assert order==["moderated"]
    return reviewed

SINGLE = [{"id":"one","name":"One","type":"invoke_tool","config":{"action":"hubspot.contacts.create"}}]
# The SLA Rescue shape: two reads, then the one approved write (classified by the product, see C1 tests).
GET, ACTIVITIES, WRITE = "freshservice.tickets.get", "freshservice.tickets.activities", "freshservice.tickets.update_status"
MULTI = [{"id":f"s{i}","name":a,"type":"invoke_tool","config":{"action":a}} for i,a in enumerate((GET,ACTIVITIES,WRITE))]


@pytest.mark.parametrize("mode",["valid","sibling","cancelled"])
def test_goal_binding(monkeypatch,tmp_path,mode):
    _goal_binding(monkeypatch,tmp_path,mode,SINGLE)


@pytest.mark.parametrize("mode",["multi_valid","multi_sibling","multi_absent"])
def test_multi_step_play_binds_only_the_selected_write(monkeypatch,tmp_path,mode):
    """The reviewer is asked once, for the write's own pending row; the reads before it get no lineage."""
    _goal_binding(monkeypatch,tmp_path,mode,MULTI)


def test_multi_step_play_without_a_reviewer_registers_nothing(monkeypatch,tmp_path):
    _goal_binding(monkeypatch,tmp_path,"multi_unreviewed",MULTI)


def _goal_binding(monkeypatch,tmp_path,mode,steps):
    # The shared PG harness defaults to a Unix socket. PostgREST uses TCP in
    # these disposable cases, so enable loopback only for this fixture.
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    binary=os.environ["GRAVITRE_POSTGREST_BIN"]
    mapping="CREATE ROLE fixture_api LOGIN NOINHERIT; GRANT anon,service_role,gravitre_model_attestor TO fixture_api;"
    # Read the role supplied by PostgREST after JWT verification.
    mapping += """CREATE OR REPLACE FUNCTION auth.role() RETURNS text LANGUAGE sql STABLE
        AS $$ SELECT nullif(current_setting('request.jwt.claims',true),'')::jsonb->>'role' $$;"""
    change="none"
    with pg_cluster(DDL,*registration_dependencies(),(MIGRATIONS/"20261210004000_observed_pending_step_registration.sql").read_text(),(MIGRATIONS/"20261206202000_bind_workflow_run_environment_at_insert.sql").read_text(),mapping) as pg, ExitStack() as stack:
        db = stack.enter_context(psycopg.connect(host=pg.host, port=pg.port, user="postgres",
                                                dbname="postgres", autocommit=True))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        secret = secrets.token_hex(32)
        process = subprocess.Popen([binary], env={
            "HOME": str(tmp_path), "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port),
            "PGRST_DB_URI": f"postgresql://fixture_api@127.0.0.1:{pg.port}/postgres",
            "PGRST_DB_ANON_ROLE": "anon", "PGRST_JWT_SECRET": secret,
        }, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        stack.callback(process.wait, 5)
        stack.callback(process.terminate)
        url = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False) as http:
            for _ in range(100):
                try:
                    if http.get(url).is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("disposable PostgREST unavailable")
        def client(role):
            token = jwt.encode({"role": role, "exp": int(time.time()) + 120}, secret, algorithm="HS256")
            return stack.enter_context(SyncPostgrestClient(url, headers={"Authorization": f"Bearer {token}"}))
        logger = client("service_role")
        producer = client("gravitre_model_attestor")

        db.execute("INSERT INTO organizations VALUES (%s)",(ORG,))
        scope=LLMReadScope(ENV,"synthetic","v2")
        selector=ModelSelector(Settings(redis_url="",domain_adaptive_learning_enabled=False))
        def scoped_rpc(name, args):
            assert name=="read_nexus_scoped_llm_state"
            assert args==dict(p_org_id=ORG,p_environment_id=ENV,p_environment="synthetic",p_consumer="model-selector",p_policy_version="v2",p_segment_key="sales:objective_review")
            rows=[dict(strategy_key="llm:"+key,wins=5,losses=0,weight=weight) for key,weight in (("standard",1),("reasoning",1.05))]
            return NS(execute=lambda:NS(data=rows))
        with patch("app.services.model_selector.get_supabase_client",return_value=NS(rpc=scoped_rpc)):
            selection,dec=asyncio.run(selector.select_scoped_llm_with_decision(ORG,dict(intent="objective_review",department="sales",risk_level="low"),scope))
        assert dec and dec.requested_model==selection["llm_model"] and dec.scope.selected_key=="llm:reasoning"
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)",(ENV,ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,%s,%s,'active')",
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
        verdicts = []
        sent = []
        def unexpected_rpc(name, *args, **kwargs):
            rpc_calls.append(name)
            sent.append(args[0] if args else kwargs.get("params"))
            assert name=="register_nexus_observed_handoff"
            request = logger.rpc(name,*args,**kwargs)
            def execute():
                response = request.execute()
                verdicts.append(response.data)
                return response
            return SimpleNamespace(execute=execute)
        client = SimpleNamespace(table=lambda t:Query(db,t,before_insert), rpc=unexpected_rpc)
        settings = SimpleNamespace(policy_allowed_envs="",policy_max_steps=0,policy_max_runtime_seconds=0)
        definition = {"name":"Synthetic","steps":steps}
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
                       s.step_id, r.definition_snapshot->'steps'->s.step_index->'config'->>'action'
                FROM workflow_steps s JOIN workflow_runs r ON r.id=s.run_id AND r.org_id=s.org_id
                WHERE r.org_id=%s AND r.id=%s AND r.workflow_id=%s ORDER BY s.step_index
            """, (org,run_id,workflow_id)).fetchall()
            assert [row[8] for row in stored] == [step["id"] for step in steps]
            observed.extend(stored)
        monkeypatch.setattr(workflows, "emit_execute_pending_approval", observe_pending)
        app=FastAPI()
        targets=[]
        async def review(target):
            targets.append(target)
            if mode == "multi_absent":
                return None  # the reviewer declines: no observation exists to register
            reviewed = await trial(target,dec,logger,producer,mode.removeprefix("multi_"))
            if mode == "cancelled":
                changed = db.execute("UPDATE workflow_steps SET status='cancelled' WHERE org_id=%s AND run_id=%s AND id=%s AND status='pending' RETURNING id::text",
                                     (target.org_id, target.run_id, target.step_row_id)).fetchone()
                assert changed == (target.step_row_id,)
            return reviewed
        app.state.goal_recommendation_reviewer=None if mode=="multi_unreviewed" else review
        app.include_router(goals.router)
        app.dependency_overrides.update({goals.require_org_member:lambda:({"user_id":ACTOR},ORG,"admin"),
                                         goals.get_environment_context:lambda:"synthetic",goals.get_settings:lambda:settings})
        # A named decision must be the step's own server-derived one (Core 2cbfff506); OTHER is refused 422.
        from app.services.objective_decision_lineage import plan_decision_id
        named=plan_decision_id(org_id=ORG,objective_id=GOAL,revision_id=PLAN,step_key="sla-rescue")
        if mode == "valid":
            for field in ("decision_id", "decisionId"):
                refused = TestClient(app).post(f"/api/goals/objectives/{GOAL}/execute", json={field: OTHER})
                assert refused.status_code == 422
                assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)
                assert not targets and not rpc_calls
        response=TestClient(app).post(f"/api/goals/objectives/{GOAL}/execute",json={"decision_id":named})
        assert response.status_code==200 and response.json()["started"]==["sla-rescue"]
        handoffs = lambda: db.execute("SELECT h.step_row_id::text FROM core_planner_step_handoffs h").fetchall()
        if mode == "multi_unreviewed":
            assert targets == [] and rpc_calls == [] and handoffs() == []
            assert db.execute("SELECT count(*) FROM model_calls").fetchone() == (0,)
            assert [row[7] for row in observed] == ["pending"] * len(steps)
            return
        target,=targets
        selected_row = next(row for row in observed if row[1] == target.step_row_id)
        assert selected_row[0:3] == (target.run_id, target.step_row_id, target.run_id)
        assert (selected_row[8], selected_row[9]) == (steps[-1]["id"], target.action_key)
        assert target.step_key == steps[-1]["id"] and target.action_key == steps[-1]["config"]["action"]
        if mode == "multi_absent":
            assert rpc_calls == [] and handoffs() == []
            assert db.execute("SELECT count(*) FROM model_calls").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM nexus_model_call_attestations").fetchone() == (0,)
            return
        assert db.execute("SELECT count(*) FROM model_calls").fetchone()==(1,)
        rows=db.execute("SELECT h.run_id::text,h.step_row_id::text,a.model_call_id::text,a.decision_id::text,a.recommendation_id,a.action_key FROM core_planner_step_handoffs h JOIN nexus_model_call_attestations a ON a.model_call_id=h.observed_model_call_id").fetchall()
        if mode in ("valid","multi_valid"):
            assert len(rows)==1 and rows[0][:2]==(target.run_id,target.step_row_id)
            assert rows[0][3:]==(dec.decision_id,"one",target.action_key)
            assert rpc_calls==["register_nexus_observed_handoff"]
            assert verdicts == ["unconsented"]
        elif mode == "cancelled":
            assert observed[0][7] == "cancelled"
            assert rpc_calls == ["register_nexus_observed_handoff"] and verdicts == ["rejected"]
            assert not rows
            assert db.execute("SELECT count(*) FROM core_planner_step_handoffs").fetchone() == (0,)
            assert db.execute("SELECT decision_id::text,action_key FROM nexus_model_call_attestations").fetchall() == [(dec.decision_id,target.action_key)]
        else:
            assert not rows and not rpc_calls and not verdicts
            assert db.execute("SELECT count(*) FROM nexus_model_call_attestations").fetchone()==(0,)
        assert db.execute("SELECT count(*) FROM nexus_step_consent_pins").fetchone()==(0,)
        if mode == "multi_valid":
            # The reads have pending rows of their own and none of them carries lineage.
            reads = [row[1] for row in observed if row[1] != target.step_row_id]
            assert len(reads) == 2 and handoffs() == [(target.step_row_id,)]
            # The write's observation cannot be moved onto a read's row either.
            for read_row in reads:
                moved = logger.rpc("register_nexus_observed_handoff", {**sent[0], "p_step_row_id": read_row}).execute()
                assert moved.data in {"conflict", "rejected"}, moved.data
            assert handoffs() == [(target.step_row_id,)]
        print(mode, "RPC verdicts", verdicts, "handoffs", len(rows), "pins", 0)
        if mode in ("valid", "multi_valid"):
            _accept_observed_step(monkeypatch, db, client, target)


def _accept_observed_step(monkeypatch, db, client, target):
    """Acceptance rechecks the reviewer; the observed recommendation stays advisory until then."""
    reviewer, member = str(uuid4()), str(uuid4())
    db.execute("CREATE TABLE organization_members(org_id uuid, user_id uuid, role text)")
    db.execute("CREATE TABLE run_approvals(run_id uuid, org_id uuid, approver_id uuid, status text, comment text, UNIQUE(run_id,approver_id))")
    db.execute("CREATE TABLE approval_policies(id uuid, org_id uuid, workflow_id uuid, run_types text[], required_approvals int, approver_roles text[])")
    # The claim itself is the atomic database function (source-only migration, disposable cluster).
    from tests.db.test_objective_reviewer_eligibility_pg import ATOMIC_CLAIM, _rpc
    db.execute("ALTER TABLE organizations ADD COLUMN settings jsonb")
    db.execute(ATOMIC_CLAIM)
    registered, atomic = client.rpc, _rpc(db)
    client.rpc = lambda name, *a, **k: atomic(name, *a, **k) if name == "claim_objective_run" else registered(name, *a, **k)
    for user, role in ((ACTOR, "admin"), (reviewer, "admin"), (member, "member")):
        db.execute("INSERT INTO organization_members VALUES (%s,%s,%s)", (ORG, user, role))
    noop = lambda *_a, **_k: None
    for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started", "emit_execute_rejected"):
        monkeypatch.setattr(workflows, name, noop)
    monkeypatch.setattr(workflows, "has_capability", lambda _c, _o, role, cap: cap == "approve_writes" and role in {"admin", "member"})
    monkeypatch.setattr("app.services.approval_record_service.finalize_contract_approval", noop)
    monkeypatch.setattr("app.services.transparency_service.record_human_override", noop)
    claimed = []
    monkeypatch.setattr(workflows, "execute_workflow_steps", lambda *a: claimed.append(a[3]) or ("completed", [], [], False))
    app = FastAPI()
    app.include_router(workflows.router)
    current = {}
    app.dependency_overrides.update({
        workflows.get_current_user: lambda: dict(current), workflows.get_org_context: lambda: ORG,
        workflows.get_environment_context: lambda: "synthetic",
        workflows.get_settings: lambda: SimpleNamespace(disable_execute=False, disable_connectors=False),
    })
    http = TestClient(app)
    state = lambda: db.execute("SELECT status,approval_status FROM workflow_runs WHERE id=%s", (target.run_id,)).fetchone()
    for user, reason in ((ACTOR, "requester"), (member, "role_not_selected")):
        current["user_id"] = user
        response = http.post(f"/api/workflows/runs/{target.run_id}/approve", json={})
        assert response.status_code == 403 and response.json()["detail"]["reason"] == reason, response.text
        assert state() == ("pending_approval", "pending_approval") and not claimed
    # The observation alone authorizes nothing: still one advisory handoff, no consent pin, no claim.
    assert db.execute("SELECT count(*) FROM core_planner_step_handoffs").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM nexus_step_consent_pins").fetchone() == (0,)
    current["user_id"] = reviewer
    response = http.post(f"/api/workflows/runs/{target.run_id}/approve", json={})
    assert response.status_code == 200, response.text
    assert state() == ("running", "approved") and claimed == [target.run_id]
