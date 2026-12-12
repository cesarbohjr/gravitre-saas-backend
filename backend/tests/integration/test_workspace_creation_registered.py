"""Core M1: signed-in workspace creation on the registered Auth/API stack.

Runs against the disposable local Supabase that scripts/ci/qualify-msp-first-client.sh
bootstraps (full repository migration ledger, real GoTrue and PostgREST) and is
skipped without it. Synthetic identities only; nothing leaves 127.0.0.1.

Proves on the real stack:
  * POST /api/organizations creates organization + owner + production environment;
  * an injected failure at the environment write leaves no workspace and no owner;
  * concurrent replays with one Idempotency-Key create exactly one workspace;
  * anon and signed-in callers cannot call the database function through PostgREST;
  * another tenant cannot read the workspace and gets its own on key reuse;
  * sign-up (handle_new_user) and MSP "Create client" still provision as before,
    and MSP clients now have a production environment.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

CONFIG = os.environ.get("MSP_LOCAL_CONFIG")
pytestmark = pytest.mark.skipif(not CONFIG, reason="needs the disposable registered stack (MSP_LOCAL_CONFIG)")


def test_signed_in_workspace_creation_is_atomic_replay_safe_and_isolated(monkeypatch):
    import httpx
    import psycopg
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from psycopg import sql

    config = json.loads(Path(CONFIG).read_text())
    base = config["API_URL"]
    assert urlsplit(base).hostname == "127.0.0.1"
    assert urlsplit(config["DB_URL"]).hostname == "127.0.0.1"
    for name, value in {"SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": config["SERVICE_ROLE_KEY"],
                        "SUPABASE_ANON_KEY": config["ANON_KEY"], "SUPABASE_JWT_SECRET": config["JWT_SECRET"],
                        "DISABLE_CONNECTORS": "true", "STRIPE_SECRET_KEY": ""}.items():
        monkeypatch.setenv(name, value)
    from app.routers.msp_program import router as msp_router
    from app.routers.org import organizations_router

    api = FastAPI()
    api.include_router(organizations_router)
    api.include_router(msp_router)
    http = TestClient(api, raise_server_exceptions=False)

    def identity():
        login = {"email": f"ws-{uuid4().hex}@example.test", "password": uuid4().hex}
        with httpx.Client(base_url=base, headers={"apikey": config["ANON_KEY"]}, trust_env=False) as issuer:
            assert issuer.post("/auth/v1/signup", json=login).is_success
            response = issuer.post("/auth/v1/token", params={"grant_type": "password"}, json=login)
            assert response.is_success
            data = response.json()
        return data["user"]["id"], data["access_token"]

    def workspace_rows(db, org_id):
        members = db.execute("select user_id::text, role from organization_members where org_id=%s", (org_id,)).fetchall()
        envs = db.execute("select name, is_active from environments where org_id=%s", (org_id,)).fetchall()
        return members, envs

    with psycopg.connect(config["DB_URL"], autocommit=True) as db:
        assert db.execute("select exists(select 1 from supabase_migrations.schema_migrations "
                          "where version='20261212100000')").fetchone()[0]
        owner, owner_token = identity()
        rival, rival_token = identity()
        auth = {"Authorization": "Bearer " + owner_token}
        rival_auth = {"Authorization": "Bearer " + rival_token}

        # Sign-up provisioning is unchanged: one personal workspace with owner + production.
        personal = db.execute("select org_id::text from organization_members where user_id=%s", (owner,)).fetchall()
        assert len(personal) == 1
        assert workspace_rows(db, personal[0][0]) == ([(owner, "owner")], [("production", True)])

        # 1. Authorized success, read back directly from the database.
        name = "Atomic " + uuid4().hex
        created = http.post("/api/organizations", headers=auth, json={"name": name})
        assert created.status_code == 200, created.text
        org_id = created.json()["id"]
        assert db.execute("select name, status from organizations where id=%s", (org_id,)).fetchone() == (name, "active")
        assert workspace_rows(db, org_id) == ([(owner, "owner")], [("production", True)])

        # 2. Injected failure at the last write: nothing of the workspace survives.
        failed_name = "Failpoint " + uuid4().hex
        db.execute(sql.SQL("""create function public.fixture_fail_environment() returns trigger
            language plpgsql as $$ begin
              if exists (select 1 from public.organizations where id = new.org_id and name = {}) then
                raise exception 'injected environment failure';
              end if;
              return new; end $$""").format(sql.Literal(failed_name)))
        db.execute("create trigger fixture_fail_environment before insert on environments "
                   "for each row execute function public.fixture_fail_environment()")
        try:
            failed = http.post("/api/organizations", headers=auth, json={"name": failed_name})
        finally:
            db.execute("drop trigger fixture_fail_environment on environments")
            db.execute("drop function public.fixture_fail_environment()")
        assert db.execute("select count(*) from organizations where name=%s", (failed_name,)).fetchone() == (0,)
        assert failed.status_code == 500

        # 3. Concurrent replays with one key create exactly one workspace.
        key, replay_name, responses = str(uuid4()), "Replay " + uuid4().hex, []
        barrier = threading.Barrier(5)

        def replay():
            barrier.wait()
            responses.append(http.post("/api/organizations", headers={**auth, "Idempotency-Key": key},
                                       json={"name": replay_name}))

        threads = [threading.Thread(target=replay) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        assert [r.status_code for r in responses] == [200] * 5
        assert len({r.json()["id"] for r in responses}) == 1
        replay_id = responses[0].json()["id"]
        assert db.execute("select count(*) from organizations where name=%s", (replay_name,)).fetchone() == (1,)
        assert workspace_rows(db, replay_id) == ([(owner, "owner")], [("production", True)])
        reused = http.post("/api/organizations", headers={**auth, "Idempotency-Key": key}, json={"name": "Other " + uuid4().hex})
        assert reused.status_code == 409

        # 4. The function is not reachable through PostgREST for anon or a signed-in user.
        with httpx.Client(base_url=base, trust_env=False) as rest:
            params = {"p_actor": owner, "p_name": "Direct", "p_slug": "direct-" + uuid4().hex[:8], "p_request_key": None}
            for token in (config["ANON_KEY"], owner_token):
                direct = rest.post("/rest/v1/rpc/create_workspace_with_owner", json=params,
                                   headers={"apikey": config["ANON_KEY"], "Authorization": "Bearer " + token})
                assert direct.status_code in (401, 403, 404), direct.status_code
            listed = rest.get("/rest/v1/workspace_creation_requests", params={"select": "*"},
                              headers={"apikey": config["ANON_KEY"], "Authorization": "Bearer " + owner_token})
            assert listed.status_code in (401, 403, 404) or listed.json() == []
        assert db.execute("select count(*) from organizations where name='Direct'").fetchone() == (0,)

        # 5. Cross-tenant: the rival cannot read it, and reusing the key gives the rival its own workspace.
        assert http.get(f"/api/organizations/{org_id}", headers=rival_auth).status_code in (403, 404)
        theirs = http.post("/api/organizations", headers={**rival_auth, "Idempotency-Key": key},
                           json={"name": replay_name + " rival"})
        assert theirs.status_code == 200, theirs.text
        assert theirs.json()["id"] != replay_id
        assert workspace_rows(db, theirs.json()["id"]) == ([(rival, "owner")], [("production", True)])
        assert workspace_rows(db, replay_id) == ([(owner, "owner")], [("production", True)])

        # 6. MSP "Create client" goes through the same route function and now gets production.
        msp = {**auth, "x-org-id": org_id}
        assert http.post("/api/msp/program/enroll", headers=msp).status_code == 200
        client = http.post("/api/msp/program/clients", headers=msp, json={"name": "Client " + uuid4().hex, "plan_code": "node"})
        assert client.status_code == 201, client.text
        cid = client.json()["client"]["client_org_id"]
        assert workspace_rows(db, cid) == ([(owner, "owner")], [("production", True)])
        assert db.execute("select parent_org_id::text from organizations where id=%s", (cid,)).fetchone() == (org_id,)
