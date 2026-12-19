"""Signed Goal draft HTTP journeys with loopback PostgREST and disposable SQL fixtures."""
import os
import secrets
import socket
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import jwt
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from postgrest import SyncPostgrestClient

from app.auth import dependencies
from app.config import Settings, get_settings
from app.routers import goals, workflows
from app.services.goal_service import GoalService
from tests.audit_reader_pg_transport import tcp_pg_cluster
from tests.db.pg_harness import requires_pg

pytestmark = requires_pg
SCHEMA = """
CREATE ROLE draft_reader NOLOGIN;
CREATE ROLE draft_transport LOGIN NOINHERIT;
GRANT draft_reader TO draft_transport;
CREATE TABLE platform_admins(user_id uuid);
CREATE TABLE organization_members(user_id uuid, org_id uuid, role text, created_at timestamptz DEFAULT now());
CREATE TABLE goals(id uuid PRIMARY KEY, org_id uuid);
CREATE TABLE connectors(id uuid DEFAULT gen_random_uuid(), org_id uuid, environment text, vendor text,
 type text, name text, config jsonb DEFAULT '{}', status text, created_at timestamptz DEFAULT now(),
 updated_at timestamptz DEFAULT now(), deleted_at timestamptz);
CREATE TABLE goal_plans(id uuid DEFAULT gen_random_uuid(), org_id uuid, goal_id uuid, proposed_steps jsonb,
 required_connectors jsonb, required_agents jsonb, approval_gates jsonb, estimated_impact jsonb);
CREATE TABLE workflow_defs(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, name text, goal text,
 description text, definition jsonb, schema_version text, status text, stage text, version text, created_by uuid);
CREATE TABLE workflows(id uuid PRIMARY KEY, org_id uuid, name text, description text, status text,
 environment text, nodes jsonb, edges jsonb, config jsonb, created_by uuid);
CREATE TABLE organizations(id uuid PRIMARY KEY, settings jsonb DEFAULT '{}');
CREATE TABLE audit_events(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, actor_id uuid, resource_id uuid, action text, resource_type text, metadata jsonb);
CREATE TABLE audit_logs(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, actor_id uuid, resource_id uuid, action text, resource_type text, details jsonb);
GRANT INSERT, UPDATE ON workflows TO draft_reader;
GRANT INSERT ON audit_events, audit_logs TO draft_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO draft_reader;
GRANT INSERT ON goal_plans, workflow_defs TO draft_reader;
"""


@pytest.fixture(scope="module")
def database():
    binary = os.getenv("GRAVITRE_POSTGREST_BIN")
    if not binary:
        pytest.skip("requires loopback PostgREST")
    with tcp_pg_cluster() as pg, psycopg.connect(host=pg.host, port=pg.port, dbname="postgres",
                                                user="postgres", autocommit=True) as sql:
        sql.execute(SCHEMA)
        tenants = [(str(uuid4()), str(uuid4()), str(uuid4())) for _ in range(2)]
        for actor, org, goal in tenants:
            sql.execute("INSERT INTO organization_members(user_id,org_id,role) VALUES (%s,%s,'owner')", (actor,org))
            sql.execute("INSERT INTO organizations(id) VALUES (%s)", (org,))
            sql.execute("INSERT INTO goals VALUES (%s,%s)", (goal,org))
        for index, environment, vendor in [(0,"staging","nvd"), (0,"production","world_bank"), (1,"staging","cisa_kev")]:
            sql.execute("INSERT INTO connectors(org_id,environment,vendor,type,name,status) VALUES (%s,%s,%s,%s,%s,'active')",
                        (tenants[index][1],environment,vendor,vendor,vendor))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = {key:value for key,value in os.environ.items() if not key.startswith("PGRST_")}
        env.update(PGRST_DB_URI=f"postgresql://draft_transport@127.0.0.1:{pg.port}/postgres",
                   PGRST_DB_ANON_ROLE="draft_reader", PGRST_SERVER_HOST="127.0.0.1", PGRST_SERVER_PORT=str(port))
        process = subprocess.Popen([binary], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(trust_env=False) as probe:
                for _ in range(100):
                    assert process.poll() is None
                    try:
                        if probe.get(url+"/goals?limit=0").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(.1)
                else:
                    pytest.fail("disposable PostgREST failed to become ready")
            with SyncPostgrestClient(url) as client:
                yield sql, client, tenants
        finally:
            process.terminate()
            process.wait(timeout=10)


@pytest.mark.parametrize("route,fault", [("goal", None), ("workflow", None), ("workflow", "workflows"),
                                         ("workflow", "audit_events"), ("workflow", "audit_logs")])
@pytest.mark.parametrize("index,environment,expected", [
    (0,"staging","nvd"), (0,"production","world_bank"), (1,"staging","cisa_kev"),
])
def test_signed_draft_inventory(database, monkeypatch, route, fault, index, environment, expected):
    sql, client, tenants = database
    actor, org, goal = tenants[index]
    settings = Settings(app_env="dev", supabase_url="http://127.0.0.1:1", supabase_anon_key="fixture",
                        supabase_service_role_key="fixture", supabase_jwt_secret=secrets.token_urlsafe(48))
    model = AsyncMock()
    model.complete.return_value = SimpleNamespace(parsed=dict(intent="Read NVD", department="ops",
        key_entities=[], required_systems=["nvd"], complexity="simple", risk_factors=[], success_metrics=[]))
    service = GoalService(model_router=model)
    app = FastAPI()
    app.include_router(goals.router)
    app.include_router(workflows.router)
    app.dependency_overrides.update({get_settings: lambda: settings, workflows.get_goal_service: lambda: service})
    monkeypatch.setattr(goals, "get_goal_service", lambda: service)
    monkeypatch.setattr(dependencies, "_get_cached_service_client", lambda _: client)
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)
    monkeypatch.setattr(workflows, "get_supabase_client", lambda _: client)
    now = int(time.time())
    token = jwt.encode({"sub":actor,"aud":settings.jwt_audience,"iss":settings.jwt_issuer,
                        "iat":now,"exp":now+300}, settings.supabase_jwt_secret, algorithm="HS256")
    headers = {"Authorization":"Bearer "+token, "x-org-id":org, "x-environment":environment}
    path = f"/api/goals/{goal}/generate-plan" if route=="goal" else "/api/workflows/from-goal"
    body = {"objective":"Review NVD records"} if route=="goal" else {"goal":"Review NVD records","connectors":["nvd"]}
    def counts():
        return sql.execute("""
            SELECT (SELECT count(*) FROM goal_plans), (SELECT count(*) FROM workflow_defs),
                   (SELECT count(*) FROM workflows), (SELECT count(*) FROM audit_events),
                   (SELECT count(*) FROM audit_logs)
        """).fetchone()
    with TestClient(app) as http:
        before = counts()
        assert http.post(path, json=body).status_code == 401
        assert http.post(path, json=body, headers={**headers,"x-org-id":tenants[1-index][1]}).status_code == 403
        assert counts() == before
        if fault:
            # Fail a real insert after the authoring transaction has committed.
            sql.execute(f"ALTER TABLE {fault} ADD CONSTRAINT qa_fault CHECK (false) NOT VALID")
            try:
                partial = http.post(path, json=body, headers=headers)
                assert partial.status_code == 503, partial.text
                detail = partial.json()["detail"]
                assert detail["code"] == "goal_draft_completion_pending"
            finally:
                sql.execute(f"ALTER TABLE {fault} DROP CONSTRAINT qa_fault")
            original = detail["id"]
            body["requestId"] = detail["requestId"]
            def versions():
                return {
                    table: sql.execute(f"SELECT xmin::text FROM {table} WHERE {column}=%s", (original,)).fetchall()
                    for table, column in [("workflow_defs", "id"), ("workflows", "id"),
                                          ("audit_logs", "resource_id"), ("audit_events", "resource_id")]
                }
            partial_versions = versions()
            assert all(len(rows) == int(table != fault) for table, rows in partial_versions.items())
            assert http.post(path, json={**body, "goal":"A different goal"}, headers=headers).status_code == 409
            assert versions() == partial_versions
        response = http.post(path, json=body, headers=headers)
        if fault:
            assert response.status_code == 201, response.text
            assert response.json()["id"] == original
            completed = versions()
            assert all(len(rows) == 1 for rows in completed.values())
            assert all(completed[k] == rows for k, rows in partial_versions.items() if k != fault)
            replay = http.post(path, json=body, headers=headers)
            assert replay.json() == response.json()
            assert versions() == completed
            assert model.complete.await_count == 1
    assert response.status_code == (200 if route=="goal" else 201), response.text
    data = response.json()
    if route=="goal":
        required = data["requiredConnectors"]
        impact = data["estimatedImpact"]
        available, missing = impact["availableConnectors"], impact["missingConnectors"]
        assert sql.execute("SELECT org_id::text,estimated_impact FROM goal_plans WHERE id=%s",
                           (data["planId"],)).fetchone() == (org,impact)
    else:
        draft = data["workflow"]
        required, available, missing = draft["required_connectors"], draft["available_connectors"], draft["missing_connectors"]
        assert sql.execute("SELECT org_id::text,created_by::text,status FROM workflow_defs WHERE id=%s",
                           (data["id"],)).fetchone() == (org,actor,"draft")
        mirror = sql.execute("SELECT org_id::text, created_by::text, status, environment, nodes FROM workflows WHERE id=%s",
                             (data["id"],)).fetchone()
        assert mirror[:4] == (org, actor, "draft", environment)
        assert {node["id"] for node in mirror[4]} == {node["id"] for node in draft["nodes"]}
        audit_rows = sql.execute("""
            SELECT org_id::text, actor_id::text, resource_type, action, metadata->>'environment'
              FROM audit_events WHERE resource_id=%s
            UNION ALL
            SELECT org_id::text, actor_id::text, resource_type, action, details->>'environment'
              FROM audit_logs WHERE resource_id=%s
        """, (data["id"], data["id"])).fetchall()
        assert audit_rows == [(org, actor, "workflow", "workflow.created.from_goal", environment)] * 2
        assert counts() == tuple(n + delta for n, delta in zip(before, (0, 1, 1, 1, 1)))
    assert required == ["nvd"]
    assert available == [expected]
    assert missing == ([] if expected=="nvd" else ["nvd"])
