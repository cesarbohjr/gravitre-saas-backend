import os
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.mark.skipif(not os.environ.get("MSP_LOCAL_CONFIG"), reason="needs the disposable registered MSP stack")
def test_owner_creates_first_client(monkeypatch):
    config = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
    base = config["API_URL"]
    assert base == "http://127.0.0.1:54321"
    dsn = urlsplit(config["DB_URL"])
    assert (dsn.hostname, dsn.port, dsn.path) == ("127.0.0.1", 54322, "/postgres")
    for name, value in {"SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": config["SERVICE_ROLE_KEY"],
                        "SUPABASE_ANON_KEY": config["ANON_KEY"], "SUPABASE_JWT_SECRET": config["JWT_SECRET"],
                        "DISABLE_CONNECTORS": "true", "STRIPE_SECRET_KEY": ""}.items():
        monkeypatch.setenv(name, value)
    from app.routers.org import organizations_router
    from app.routers.msp_program import router

    api = FastAPI()
    api.include_router(organizations_router)
    api.include_router(router)
    http = TestClient(api)
    path = "/api/msp/program"

    def identity():
        login = {"email": f"msp-{uuid4().hex}@example.test", "password": uuid4().hex}
        with httpx.Client(base_url=base, headers={"apikey": config["ANON_KEY"]}, trust_env=False) as issuer:
            assert issuer.post("/auth/v1/signup", json=login).is_success
            response = issuer.post("/auth/v1/token", params={"grant_type": "password"}, json=login)
            assert response.is_success
            data = response.json()
        return data["user"]["id"], {"Authorization": "Bearer " + data["access_token"]}

    def workspace(headers):
        response = http.post("/api/organizations", headers=headers, json={"name": "MSP " + uuid4().hex})
        assert response.is_success, response.status_code
        return response.json()["id"]

    with psycopg.connect(config["DB_URL"], autocommit=True) as db:
        assert db.execute("select exists(select 1 from supabase_migrations.schema_migrations where version='20261019120000')").fetchone()[0]
        owner, auth = identity()
        member, member_auth = identity()
        _, rival_auth = identity()
        org = workspace(auth)
        rival = workspace(rival_auth)
        auth["x-org-id"] = org
        member_auth["x-org-id"] = org
        rival_auth["x-org-id"] = rival
        db.execute("insert into organization_members(id,org_id,user_id,role) values(%s,%s,%s,'member')",
                   (uuid4(), org, member))
        assert http.get(path, headers=auth).json()["is_msp"] is False
        assert http.post(path + "/enroll", headers=member_auth).status_code == 403
        assert http.post(path + "/enroll", headers=auth).json()["changed"] is True
        assert http.get(path, headers=auth).json()["is_msp"] is True
        assert db.execute("select account_type from organizations where id=%s", (org,)).fetchone() == ("msp",)
        assert http.post(path + "/enroll", headers=auth).json()["changed"] is False
        assert http.get(path + "/clients", headers=auth).json()["clients"] == []
        body = {"name": "Client " + uuid4().hex, "plan_code": "node"}
        assert http.post(path + "/clients", headers=member_auth, json=body).status_code == 403
        created = http.post(path + "/clients", headers=auth, json=body)
        assert created.status_code == 201, created.status_code
        result = created.json()
        assert result["billing"]["status"] == "not_configured"
        cid, relationship = result["client"]["client_org_id"], result["client"]["id"]
        assert cid not in (org, rival)
        row, = http.get(path + "/clients", headers=auth).json()["clients"]
        assert (row["client_org_id"], row["id"], row["status"]) == (cid, relationship, "active")
        assert db.execute("""select c.id::text,c.client_org_id::text,o.parent_org_id::text
          from msp_clients c join organizations o on o.id=c.client_org_id
          where c.msp_org_id=%s and c.status='active'""",(org,)).fetchall() == [(relationship,cid,org)]
        assert db.execute("select user_id::text,role from organization_members where org_id=%s",(cid,)).fetchall() == [(owner,"owner")]
        assert http.post(path + "/enroll", headers=rival_auth).json()["changed"] is True
        assert http.get(path + "/clients", headers=rival_auth).json()["clients"] == []
        assert db.execute("select billing_source,billed_by_org_id::text from org_billing where org_id=%s",
                          (cid,)).fetchone() == ("msp",org)

        # Suppress only this synthetic tenant's next relationship insert. The
        # registered route still performs the normal child and membership writes.
        failed_name = "Recovery " + uuid4().hex
        from psycopg import sql
        db.execute(sql.SQL("""create function public.fixture_hold_msp_relationship() returns trigger
            language plpgsql as $$ begin
            if new.msp_org_id={}::uuid then return null; end if; return new; end $$""")
            .format(sql.Literal(org)))
        db.execute("""create trigger fixture_hold_msp_relationship before insert on msp_clients
                      for each row execute function public.fixture_hold_msp_relationship()""")
        try:
            failed = http.post(path + "/clients", headers=auth, json={"name": failed_name, "plan_code":"node"})
        finally:
            db.execute("drop trigger fixture_hold_msp_relationship on msp_clients")
            db.execute("drop function public.fixture_hold_msp_relationship()")
        # Observe the durable state before making any assertion about the HTTP outcome.
        children = db.execute("select id::text,parent_org_id from organizations where name=%s", (failed_name,)).fetchall()
        assert len(children) == 1
        child, parent = children[0]
        links = db.execute("select id from msp_clients where client_org_id=%s", (child,)).fetchall()
        members = db.execute("select user_id::text,role from organization_members where org_id=%s", (child,)).fetchall()
        entitlements = db.execute("select billing_source,billed_by_org_id from org_billing where org_id=%s", (child,)).fetchall()
        listed = http.get(path + "/clients", headers=auth).json()["clients"]
        assert failed.status_code == 503
        assert parent is None and not links and members == [(owner,"owner")]
        assert all(source != "msp" and billed_by is None for source,billed_by in entitlements)
        assert [item["client_org_id"] for item in listed] == [cid]

        # A parent-write failure occurs after the relationship has been stored.
        # Prove the shared billing preflight also refuses that durable partial
        # attachment, rather than allowing a later sync to bill it.
        parent_fail_name = "Parent recovery " + uuid4().hex
        db.execute(sql.SQL("""create function public.fixture_hold_msp_parent() returns trigger
            language plpgsql as $$ begin
            if new.name={} and new.parent_org_id is not null then return null; end if;
            return new; end $$""").format(sql.Literal(parent_fail_name)))
        db.execute("""create trigger fixture_hold_msp_parent before update on organizations
                      for each row execute function public.fixture_hold_msp_parent()""")
        try:
            held = http.post(path + "/clients", headers=auth, json={"name": parent_fail_name, "plan_code": "node"})
        finally:
            db.execute("drop trigger fixture_hold_msp_parent on organizations")
            db.execute("drop function fixture_hold_msp_parent()")
        assert held.status_code == 503
        partial, parent = db.execute("select id::text,parent_org_id from organizations where name=%s",
                                     (parent_fail_name,)).fetchone()
        assert parent is None
        assert db.execute("select status from msp_clients where client_org_id=%s and msp_org_id=%s",
                          (partial, org)).fetchall() == [("active",)]
        from app.billing import msp_billing
        from supabase import create_client
        service = create_client(base, config["SERVICE_ROLE_KEY"])
        before = db.execute("select billing_source,billed_by_org_id from org_billing where org_id=%s",
                            (partial,)).fetchall()
        with pytest.raises(msp_billing.WholesaleBillingError, match="linkage could not be verified"):
            msp_billing.desired_quantities(service, org)
        with pytest.raises(msp_billing.WholesaleBillingError):
            msp_billing.propagate_to_clients(service, org)
        assert db.execute("select billing_source,billed_by_org_id from org_billing where org_id=%s",
                          (partial,)).fetchall() == before
        assert all(source != "msp" and billed_by is None for source, billed_by in before)
