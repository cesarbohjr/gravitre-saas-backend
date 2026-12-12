"""One registered confirmation, with independent synthetic ticket identity controls."""
from types import SimpleNamespace
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import goals, plays
from app.services import objective_capability_composer as composer
from unittest.mock import AsyncMock
from app.services import objective_capability_binding as binding
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, Query, ACTOR, ENV, GOAL, ORG, PLAN


@requires_pg
def test_confirm_source_ticket_and_deadline(monkeypatch):
    connector = str(UUID(int=81))
    schema = """
    CREATE TABLE organization_members (org_id uuid,user_id uuid,role text);
    ALTER TABLE environments ADD COLUMN created_at timestamptz DEFAULT '2026-12-01';
    CREATE TABLE connectors (id uuid PRIMARY KEY, org_id uuid, environment text, type text, vendor text,
        status text, config jsonb, created_at timestamptz DEFAULT '2026-12-02', updated_at timestamptz DEFAULT '2026-12-03', deleted_at timestamptz);
    ALTER TABLE goal_plans ALTER COLUMN id SET DEFAULT gen_random_uuid(),
        ADD COLUMN required_connectors text[], ADD COLUMN required_agents uuid[], ADD COLUMN approval_gates jsonb;
    CREATE TABLE audit_events(org_id uuid,actor_id uuid,action text,resource_type text,resource_id uuid,metadata jsonb);
    GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO service_role;
    """
    migration = MIGRATIONS / "20261210007000_confirm_objective_ticket_deadline.sql"
    with pg_cluster(DDL, "CREATE TABLE organizations(id uuid PRIMARY KEY);", (MIGRATIONS/"20261016032018_write_invoke_idempotency.sql").read_text(), schema, migration.read_text()) as pg, psycopg.connect(
        host=pg.host,port=pg.port,dbname="postgres",user="postgres",autocommit=True
    ) as db:
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')",(ORG,ACTOR))
        db.execute("INSERT INTO environments(id,org_id,name,is_active) VALUES (%s,%s,'synthetic',true)",(ENV,ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'planned')",(GOAL,ORG,Jsonb({"contract":{"environmentId":ENV}})))
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,%s)",(PLAN,ORG,GOAL,Jsonb({"revision":1,"environmentId":ENV}),Jsonb([{"playKey":"sla-rescue","capabilityActions":{"status":"freshservice.tickets.update_status"},"capabilityVendors":{"status":"freshservice"}}])))
        db.execute("INSERT INTO connectors(id,org_id,environment,type,status,config) VALUES (%s,%s,'synthetic','freshservice','active',%s)",(connector,ORG,Jsonb({"auth_provider":"managed","freshservice_workspace_id":7,"freshservice_client_id":9,"freshservice_subdomain":"acme-msp"})))
        db.execute("SET ROLE service_role")
        class Table(Query):
            def is_(self, key, value):
                assert (key,value)==("deleted_at","null")
                assert self.table == sql.Identifier("connectors")
                self.live_connector = True
                return self

            def execute(self):
                if not getattr(self, "live_connector", False):
                    return super().execute()
                predicates = [sql.Identifier(k) + sql.SQL("=%s") for k, _ in self.filters]
                query = sql.SQL("SELECT to_jsonb(c.*) FROM connectors c WHERE deleted_at IS NULL AND ") + sql.SQL(" AND ").join(predicates)
                rows = db.execute(query, [v for _, v in self.filters]).fetchall()
                return SimpleNamespace(data=[row[0] for row in rows])
        def rpc(name,args):
            assert name=="confirm_objective_capability_binding"
            keys=("p_org","p_actor","p_env","p_env_name","p_objective","p_expected","p_connector","p_selection","p_binding")
            def execute():
                values=[args[k] for k in keys[:-1]]+[Jsonb(args["p_binding"])]
                result=db.execute("SELECT confirm_objective_capability_binding(%s,%s,%s,%s,%s,%s,%s,%s,%s)",values).fetchone()[0]
                return SimpleNamespace(data=result)
            return SimpleNamespace(execute=execute)
        client=SimpleNamespace(table=lambda t:Table(db,t,lambda:None),rpc=rpc)
        monkeypatch.setattr(goals,"shared_service_client",lambda *_:client)
        deadline="2026-12-08T12:00:00.123456789Z"
        ticket={"id":42,"workspace_id":7,"client_id":9,"status":2,"due_by":deadline}
        def read(ctx,args):
            assert ctx.org_id==ORG and ctx.environment_name=="synthetic" and args=={"connector_id":connector,"ticket_id":42}
            return SimpleNamespace(success=True,connector_id=connector,data={"ticket":dict(ticket)})
        monkeypatch.setattr(binding,"_freshservice_tickets_get",read)
        app=FastAPI()
        app.include_router(goals.router)
        app.dependency_overrides.update({goals.require_org_member:lambda:({"user_id":ACTOR},ORG,"admin"),goals.get_environment_context:lambda:"synthetic",goals.get_settings:lambda:SimpleNamespace()})
        body=dict(revisionId=PLAN,playKey="sla-rescue",action="freshservice.tickets.update_status",connectorId=connector,ticketId=42,targetStatus=4,confirmed=True)
        def confirm():
            result=TestClient(app).post(f"/api/goals/objectives/{GOAL}/inputs/confirm",json=body)
            assert result.status_code==200,result.text
            return result.json()
        for key,value in (("id",43),("workspace_id",8),("client_id",10)):
            original=ticket[key]
            ticket[key]=value
            assert confirm()["status"]=="clarification_required"
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone()==(1,)
            ticket[key]=original
        # A connection not pinned to its original Freshservice account can't be bound.
        for pin in (None, "acme-msp.evil.com"):
            db.execute("UPDATE connectors SET config = jsonb_set(config,'{freshservice_subdomain}',%s) WHERE id=%s",
                       (Jsonb(pin), connector))
            assert confirm()["status"]=="clarification_required"
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone()==(1,)
        db.execute("UPDATE connectors SET config = jsonb_set(config,'{freshservice_subdomain}','\"acme-msp\"') WHERE id=%s",
                   (connector,))
        result=confirm()
        assert result["status"]=="prepared" and result["dispatchable"] is False,result
        seal=db.execute("SELECT estimated_impact->'capabilityInputBinding' FROM goal_plans WHERE id=%s",(result["revisionId"],)).fetchone()[0]
        assert (seal["record_id"],seal["due_by"],seal["connector_id"],seal["provider_workspace_id"],seal["provider_client_id"])==(42,deadline,connector,7,9)
        assert seal["scope"]==dict(org_id=ORG,environment_id=ENV,environment_name="synthetic",actor_id=ACTOR,objective_id=GOAL,revision_id=PLAN,play_key="sla-rescue")
        assert db.execute("SELECT count(*) FROM workflow_runs").fetchone()==(0,)

        # Make the Play runnable so readiness cannot hide an unbound fallback.
        monkeypatch.setattr(composer, "org_context", lambda *a, **kw: {"playInstallations": {}})
        monkeypatch.setattr(composer, "execution_requests", lambda *_: [
            {"state": "runnable", "playKey": "sla-rescue", "installationId": connector,
             "capabilityVendors": {"status": "freshservice"}}
        ])
        dispatch = AsyncMock(side_effect=AssertionError("unbound Play dispatch"))
        monkeypatch.setattr(plays, "_run_play", dispatch)
        start = TestClient(app).post(f"/api/goals/objectives/{GOAL}/execute", json={})
        dispatch.assert_not_awaited()
        assert start.status_code == 200
        assert start.json()["started"] == []
        assert start.json()["steps"][0]["reason"]["code"] == "binding_awaits_approval_integration"
        db.execute("RESET ROLE")
        assert db.execute("SELECT (SELECT count(*) FROM play_runs), (SELECT count(*) FROM workflow_runs), (SELECT count(*) FROM write_invoke_idempotency)").fetchone() == (0, 0, 0)

        # Exercise the retained compiler against the exact stored revision. It
        # creates an approval candidate only; the registered start stays held.
        from dataclasses import replace
        import pytest
        from app.services.workflow_approval_scope import definition_digest_matches

        plan = client.table("goal_plans").select("*").eq("id", result["revisionId"]).execute().data[0]
        scope = binding.BindingScope(ORG, "synthetic", ENV, ACTOR, GOAL, plan["id"], "sla-rescue")
        template = {"steps": [{"id": "status", "type": "invoke_tool", "config": {
            "action": "freshservice.tickets.update_status",
            "param_sources": {"ticket_id": "$TICKET_ID", "status": "$TARGET_STATUS"},
        }}]}
        candidate = binding.compile_objective_approval_candidate(scope=scope, prepared_plan=plan, definition=template)
        compiled = candidate["definition"]
        marker = compiled["_core_objective_binding"]
        assert marker["scope"]["revision_id"] == result["revisionId"]
        assert (marker["scope"]["objective_id"], marker["scope"]["environment_id"]) == (GOAL, ENV)
        assert marker["parentRevisionId"] == PLAN and marker["dueBy"] == deadline
        assert marker["connectorRevision"] == seal["connector_revision"]
        assert (marker["providerWorkspaceId"], marker["providerClientId"]) == (7, 9)
        assert marker["arguments"] == {"connector_id": connector, "ticket_id": 42, "status": 4}
        assert compiled["steps"][0]["config"]["params"] == marker["arguments"]
        assert definition_digest_matches(candidate["approval_scope"], compiled)
        for changed_scope in (replace(scope, environment_id=GOAL), replace(scope, revision_id=PLAN)):
            with pytest.raises(binding.CapabilityBindingRequired):
                binding.compile_objective_approval_candidate(scope=changed_scope, prepared_plan=plan, definition=template)
        marker["dueBy"] = "2026-12-09T12:00:00Z"
        assert not definition_digest_matches(candidate["approval_scope"], compiled)
        assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)
