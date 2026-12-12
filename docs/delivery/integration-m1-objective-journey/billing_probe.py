import json, os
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
from app.routers import billing
from app.routers.org import organizations_router
api = FastAPI(); api.include_router(organizations_router); api.include_router(billing.router)
http = TestClient(api, raise_server_exceptions=False)
def ident():
    login = {"email": f"int-{uuid4().hex}@example.test", "password": uuid4().hex}
    with httpx.Client(base_url=base, headers={"apikey": config["ANON_KEY"]}, trust_env=False) as c:
        c.post("/auth/v1/signup", json=login); tok = c.post("/auth/v1/token", params={"grant_type": "password"}, json=login).json()["access_token"]
    h = {"Authorization": "Bearer " + tok}
    h["x-org-id"] = http.get("/api/organizations", headers=h).json()["organizations"][0]["id"]
    return h
a, b = ident(), ident()
FALSE_PAID = ("paid", "settled", "succeeded", "active")
for path in ("/api/billing", "/api/billing/status", "/api/billing/invoices"):
    r = http.get(path, headers=a)
    body = r.json() if r.headers.get("content-type","").startswith("application/json") else r.text[:200]
    flat = json.dumps(body).lower()
    print(f"A own {path}: {r.status_code}", json.dumps(body)[:400])
    print("   mentions:", {w: (f'"{w}"' in flat) for w in FALSE_PAID})
    x = http.get(path, headers={**a, "x-org-id": b["x-org-id"]})
    print(f"A -> B's workspace {path}: {x.status_code} {x.text[:160]}")
    n = http.get(path, headers={"x-org-id": b["x-org-id"]})
    print(f"no session {path}: {n.status_code}")
