"""Walk the post-enrollment customer path on the disposable stack and log each step.

Real GoTrue identities, real routers, full migration ledger. No DB writes except
read-only readback. Stops at the first step that does not succeed.
"""
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import httpx

config = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
base = config["API_URL"]
for name, value in {"SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": config["SERVICE_ROLE_KEY"],
                    "SUPABASE_ANON_KEY": config["ANON_KEY"], "SUPABASE_JWT_SECRET": config["JWT_SECRET"],
                    "DISABLE_CONNECTORS": "true", "STRIPE_SECRET_KEY": "", "APP_ENV": "dev"}.items():
    os.environ[name] = value

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.routers import connectors, goals, plays, workflows  # noqa: E402
from app.routers.msp_program import router as msp_router  # noqa: E402
from app.routers.org import organizations_router  # noqa: E402

api = FastAPI()
for r in (organizations_router, msp_router, connectors.connectors_router, goals.router, plays.router, workflows.router):
    api.include_router(r)
http = TestClient(api, raise_server_exceptions=False)
log = []


def step(name, response, ok=lambda r: r.is_success):
    try:
        body = response.json()
    except ValueError:
        body = response.text[:500]
    entry = {"step": name, "status": response.status_code, "body": body}
    log.append(entry)
    print(json.dumps(entry, default=str)[:1500])
    if not ok(response):
        Path(os.environ.get("JOURNEY_LOG", "journey.json")).write_text(json.dumps(log, indent=2, default=str))
        print(f"FIRST_BREAK: {name} -> {response.status_code}")
        sys.exit(2)
    return body


def identity():
    login = {"email": f"int-{uuid4().hex}@example.test", "password": uuid4().hex}
    with httpx.Client(base_url=base, headers={"apikey": config["ANON_KEY"]}, trust_env=False) as issuer:
        assert issuer.post("/auth/v1/signup", json=login).is_success
        data = issuer.post("/auth/v1/token", params={"grant_type": "password"}, json=login).json()
    return data["user"]["id"], {"Authorization": "Bearer " + data["access_token"]}


msp_owner, msp_auth = identity()
client_owner, client_auth = identity()
def signup_workspace(name, headers):
    orgs = step(name, http.get("/api/organizations", headers=headers),
                ok=lambda r: r.is_success and len(r.json()["organizations"]) == 1)["organizations"]
    return orgs[0]["id"]


msp_org = signup_workspace("MSP owner's sign-up workspace", msp_auth)
client_org = signup_workspace("client owner's sign-up workspace", client_auth)
msp_auth["x-org-id"] = msp_org
client_auth["x-org-id"] = client_org
step("enroll MSP", http.post("/api/msp/program/enroll", headers=msp_auth))
link = step("MSP requests client link", http.post("/api/msp/program/clients/link", headers=msp_auth,
                                                  json={"client_org_id": client_org, "plan_code": "node"}))
rel = (link.get("client") or link).get("id")
step("client approves full access for the MSP owner", http.post(
    f"/api/msp/program/requests/{rel}/approve", headers=client_auth,
    json={"access_level": "full", "member_user_ids": [msp_owner]}))
reviewer_auth = {"Authorization": msp_auth["Authorization"], "x-org-id": client_org}

statement = "Reduce SLA breaches by 20% this quarter"
plan = step("objective plan preview (client owner)", http.post("/api/goals/objectives/plan", headers=client_auth,
                                                               json={"statement": statement}))
objective = step("create objective", http.post("/api/goals/objectives", headers=client_auth,
                                               json={"statement": statement, "definitionConfirmed": True}))
oid = objective.get("id") or objective.get("objectiveId") or (objective.get("goal") or {}).get("id")
steps = ((objective.get("plan") or {}).get("proposed_steps")) or ((plan.get("plan") or {}).get("steps")) or []
print("PLAN_STEPS", json.dumps(steps, default=str)[:1500])
if not steps:
    conn = step("create Freshservice connection (config only, no secrets)", http.post(
        "/api/connectors", headers=client_auth, json={"name": "Freshservice", "vendor": "freshservice", "config": {}}),
        ok=lambda r: True)
    step("connections list", http.get("/api/connectors", headers=client_auth), ok=lambda r: True)
    step("readiness sla-rescue after connection", http.get("/api/plays/sla-rescue/readiness", headers=client_auth), ok=lambda r: True)
    step("install sla-rescue ACT WITH APPROVAL", http.put("/api/plays/sla-rescue/installation", headers=client_auth,
                                                         json={"playVersion": "1", "operatingMode": "ACT WITH APPROVAL"}))
    step("replan objective after connection", http.post(f"/api/goals/objectives/{oid}/replan", headers=client_auth, json={}), ok=lambda r: True)
    prog = step("objective progress", http.get(f"/api/goals/objectives/{oid}/progress", headers=client_auth), ok=lambda r: True)
    import traceback
    try:
        TestClient(api).post("/api/workflows", headers=client_auth, json={"name": "SLA rescue approval (trace)"})
    except Exception:
        print("WORKFLOW_CREATE_TRACE"); traceback.print_exc(limit=-6)
    wf = step("create workflow (client owner)", http.post("/api/workflows", headers=client_auth,
                                                         json={"name": "SLA rescue approval"}), ok=lambda r: True)
    wid = wf.get("id") if isinstance(wf, dict) else None
    if wid:
        step("bind workflow to sla-rescue", http.post("/api/plays/sla-rescue/workflow-bindings", headers=client_auth,
                                                      json={"workflowId": wid}), ok=lambda r: True)
        step("create workflow version (needed for an active definition)", http.post(
            f"/api/workflows/{wid}/versions", headers=client_auth), ok=lambda r: True)
play_keys = []
for key in play_keys:
    step(f"readiness {key}", http.get(f"/api/plays/{key}/readiness", headers=client_auth), ok=lambda r: True)
    step(f"install {key} ACT WITH APPROVAL", http.put(f"/api/plays/{key}/installation", headers=client_auth,
                                                     json={"playVersion": "1", "operatingMode": "ACT WITH APPROVAL"}))
executed = step("execute objective (client owner)", http.post(f"/api/goals/objectives/{oid}/execute", headers=client_auth,
                                                              json={}),
                ok=lambda r: r.is_success and r.json().get("started"))
Path(os.environ.get("JOURNEY_LOG", "journey.json")).write_text(json.dumps(log, indent=2, default=str))
print("REACHED execute", json.dumps(executed, default=str)[:800])
