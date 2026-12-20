"""POST /api/workflows must leave a contract ``workflows`` row a run can reference.

Disposable PostgreSQL + PostgREST. The tables follow the migration DDL
(``workflow_defs`` from 20250204000004 and later ALTERs, the contract
``workflows`` from 20260424 without the auth.users FK, and
``workflow_runs.workflow_id`` -> ``workflows(id)`` from 20260708120100).
Nothing is seeded except the organization; the workflow is created by the
real route, the contract row by the real mirror, and the run by the real
``repository.create_run``.

On development 58ff6ebeb (without the Core M1 candidate 95c14cbc3/5f4bb8ffb)
this fails: the route writes ``version = "v1.0.0"``, the mirror copies it into
the ``workflows`` upsert, the contract table has no ``version`` column,
PostgREST answers PGRST204, the mirror swallows it as a warning, create still
returns 201 with no contract row, and the next run insert fails the FK (23503).
"""
from __future__ import annotations

from contextlib import ExitStack
import logging
import os
import socket
import subprocess
import time
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
from postgrest import SyncPostgrestClient
from postgrest.exceptions import APIError
import pytest

from app.auth.dependencies import get_current_user, get_environment_context, get_org_context, require_capability
from app.config import Settings, get_settings
from app.main import app
from app.workflows import repository
from tests.db.pg_harness import pg_cluster, requires_pg

ORG = "11111111-1111-4111-8111-111111111111"
USER = {"user_id": "22222222-2222-4222-8222-222222222222", "email": "u@example.com"}

SCHEMA = f"""
    CREATE ROLE wf_api;
    CREATE TABLE organizations(id uuid PRIMARY KEY, name text);
    CREATE TABLE workflow_defs(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
      name text NOT NULL, description text, definition jsonb NOT NULL DEFAULT '{{}}'::jsonb,
      schema_version text, status text NOT NULL DEFAULT 'draft', stage text,
      version text, goal text, environment_id uuid, created_by uuid, config jsonb,
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());
    CREATE TABLE workflows(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
      name text NOT NULL, description text,
      status text NOT NULL DEFAULT 'draft', environment text NOT NULL DEFAULT 'production',
      nodes jsonb NOT NULL DEFAULT '[]'::jsonb, edges jsonb NOT NULL DEFAULT '[]'::jsonb,
      config jsonb NOT NULL DEFAULT '{{}}'::jsonb, created_by uuid,
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());
    CREATE TABLE workflow_runs(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
      workflow_id uuid CONSTRAINT workflow_runs_workflow_id_fkey
        REFERENCES workflows(id) ON DELETE SET NULL,
      workflow_version_id uuid, run_type text, status text, triggered_by uuid,
      definition_snapshot jsonb, parameters jsonb, run_hash text,
      environment text, trigger_type text, created_at timestamptz NOT NULL DEFAULT now());
    GRANT SELECT, INSERT, UPDATE ON organizations, workflow_defs, workflows, workflow_runs TO wf_api;
    INSERT INTO organizations VALUES ('{ORG}', 'Org');
"""


def _settings() -> Settings:
    return Settings(app_env="dev", supabase_url="https://test.supabase.co", supabase_anon_key="anon-test",
                    supabase_service_role_key="service-role-test", supabase_jwt_secret="jwt-secret-test")


def _postgrest(stack: ExitStack, pg) -> str:
    binary = os.environ.get("GRAVITRE_POSTGREST_BIN")
    if not binary:
        pytest.skip("set GRAVITRE_POSTGREST_BIN for disposable PostgREST")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen([binary], env={
        "PGRST_DB_URI": f"postgresql://postgres@127.0.0.1:{pg.port}/postgres",
        "PGRST_DB_ANON_ROLE": "wf_api", "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port),
    }, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stack.callback(process.wait, 5)
    stack.callback(process.terminate)
    url = f"http://127.0.0.1:{port}"
    with httpx.Client(trust_env=False) as probe:
        for _ in range(100):
            try:
                if probe.get(url).is_success:
                    return url
            except httpx.ConnectError:
                pass
            time.sleep(0.05)
    pytest.fail("loopback PostgREST startup timed out")


@requires_pg
def test_created_workflow_has_a_contract_row_and_accepts_its_first_run(caplog, monkeypatch):
    # PostgREST connects to this disposable cluster over 127.0.0.1, not a Unix socket.
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    with pg_cluster(SCHEMA) as pg, ExitStack() as stack:
        url = _postgrest(stack, pg)
        http = stack.enter_context(httpx.Client(trust_env=False))
        db = stack.enter_context(SyncPostgrestClient(url, http_client=http))
        app.dependency_overrides[get_current_user] = lambda: dict(USER)
        app.dependency_overrides[get_org_context] = lambda: ORG
        app.dependency_overrides[get_environment_context] = lambda: "production"
        app.dependency_overrides[get_settings] = _settings
        app.dependency_overrides[require_capability("create_agents_workflows")] = lambda: (dict(USER), ORG)
        stack.callback(app.dependency_overrides.clear)
        for target in ("app.routers.workflows.get_supabase_client", "app.middleware.entitlements.get_supabase_client"):
            stack.enter_context(patch(target, return_value=db))
        stack.enter_context(patch("app.middleware.entitlements._compute_entitlements",
                                  return_value={"tier": "node", "limits": {"workflows": 5}}))
        stack.enter_context(patch("app.routers.workflows.get_plan_for_org", return_value={"workflows_limit": None}))
        stack.enter_context(patch("app.routers.workflows.write_audit_event"))
        stack.enter_context(patch("app.auth.dependencies._get_cached_service_client", return_value=db))

        with caplog.at_level(logging.WARNING, logger="app.workflows.schema_sync"):
            response = TestClient(app, raise_server_exceptions=False).post(
                "/api/workflows", json={"name": "SLA rescue approval"})
        assert response.status_code == 201, response.text
        workflow_id = response.json()["id"]

        legacy = pg.psql(f"SELECT version FROM workflow_defs WHERE id='{workflow_id}'").stdout.strip()
        assert legacy == "v1.0.0"
        mirror_warnings = [r.getMessage() for r in caplog.records if "legacy->contract failed" in r.getMessage()]
        contract_rows = pg.psql(f"SELECT count(*) FROM workflows WHERE id='{workflow_id}'").stdout.strip()

        run_error = None
        try:
            repository.create_run(db, ORG, USER["user_id"], {"steps": []}, {}, "hash",
                                  workflow_id=workflow_id, environment_name="production")
        except APIError as exc:
            run_error = exc
        runs = pg.psql(f"SELECT count(*) FROM workflow_runs WHERE workflow_id='{workflow_id}'").stdout.strip()

        assert mirror_warnings == []
        assert contract_rows == "1"
        assert run_error is None, (run_error.code, run_error.message)
        assert runs == "1"
