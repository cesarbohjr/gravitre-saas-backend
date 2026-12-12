import json, os, sys
from pathlib import Path
from uuid import uuid4
import httpx
config = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
base = config["API_URL"]
for k, v in {"SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": config["SERVICE_ROLE_KEY"], "SUPABASE_ANON_KEY": config["ANON_KEY"],
             "SUPABASE_JWT_SECRET": config["JWT_SECRET"], "DISABLE_CONNECTORS": "true", "STRIPE_SECRET_KEY": "", "APP_ENV": "dev"}.items():
    os.environ[k] = v
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routers import goals
from app.routers.org import organizations_router
api = FastAPI(); api.include_router(organizations_router); api.include_router(goals.router)
http = TestClient(api, raise_server_exceptions=False)
login = {"email": f"int-{uuid4().hex}@example.test", "password": uuid4().hex}
with httpx.Client(base_url=base, headers={"apikey": config["ANON_KEY"]}, trust_env=False) as c:
    c.post("/auth/v1/signup", json=login); tok = c.post("/auth/v1/token", params={"grant_type": "password"}, json=login).json()["access_token"]
h = {"Authorization": "Bearer " + tok}
h["x-org-id"] = http.get("/api/organizations", headers=h).json()["organizations"][0]["id"]
obj = http.post("/api/goals/objectives", headers=h, json={"statement": "Reduce SLA breaches by 20% this quarter", "definitionConfirmed": True})
oid = obj.json()["objectiveId"]
import psycopg
with psycopg.connect(config["DB_URL"]) as db:
    plan_ids = [str(r[0]) for r in db.execute("select id from goal_plans where goal_id=%s order by created_at desc", (oid,)).fetchall()]
responses = {
    "POST /objectives": obj,
    "GET /goals/{id}": http.get(f"/api/goals/{oid}", headers=h),
    "GET /objectives/{id}/progress": http.get(f"/api/goals/objectives/{oid}/progress", headers=h),
    "GET /goals (list)": http.get("/api/goals", headers=h),
    "POST /objectives/{id}/replan": http.post(f"/api/goals/objectives/{oid}/replan", headers=h, json={}),
}
with psycopg.connect(config["DB_URL"]) as db:
    plan_ids = [str(r[0]) for r in db.execute("select id from goal_plans where goal_id=%s order by created_at desc", (oid,)).fetchall()]
print("plans in DB (readback only):", len(plan_ids))
for name, r in responses.items():
    text = r.text
    print(f"{name}: {r.status_code}; contains current plan id: {plan_ids[0] in text if plan_ids else None}; any plan id: {any(p in text for p in plan_ids)}")
