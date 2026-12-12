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
SECRET, SIGNING = "disposable-" + uuid4().hex, "disposable-" + uuid4().hex
sys.path.insert(0, str(Path.cwd()))
from tests.e2e import nango_freshservice_fixture_server as fixture  # noqa: E402

nango, nango_state = fixture.start(secret=SECRET, signing_key=SIGNING,
                                   webhook_url="http://127.0.0.1:9/api/connectors/managed-auth/webhook/nango")
nango_base = f"http://127.0.0.1:{nango.server_address[1]}"
for name, value in {"SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": config["SERVICE_ROLE_KEY"],
                    "SUPABASE_ANON_KEY": config["ANON_KEY"], "SUPABASE_JWT_SECRET": config["JWT_SECRET"],
                    "DISABLE_CONNECTORS": "true", "STRIPE_SECRET_KEY": "", "APP_ENV": "dev",
                    "NANGO_API_BASE_URL": nango_base, "NANGO_SECRET_KEY": SECRET,
                    "NANGO_WEBHOOK_SIGNING_KEY": SIGNING}.items():
    os.environ[name] = value

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.routers import connectors, goals, managed_connector_auth, marketplace, plays, workflows  # noqa: E402
from app.routers.msp_program import router as msp_router  # noqa: E402
from app.routers.org import organizations_router  # noqa: E402

api = FastAPI()
for r in (organizations_router, msp_router, connectors.connectors_router, managed_connector_auth.router,
          goals.router, plays.router, workflows.router, marketplace.router):
    api.include_router(r)
http = TestClient(api, raise_server_exceptions=False)
log = []
first_break = None


def step(name, response, ok=lambda r: r.is_success, stop=True):
    global first_break
    try:
        body = response.json()
    except ValueError:
        body = response.text[:500]
    passed = bool(ok(response))
    log.append({"step": name, "status": response.status_code, "expected": passed, "body": body})
    print(json.dumps(log[-1], default=str)[:900])
    if not passed and stop:
        finish(f"FIRST_BREAK: {name} -> {response.status_code}", 2)
    return body


def finish(message, code=0):
    log.append({"fixture_state": nango_state.snapshot()})
    Path(os.environ.get("JOURNEY_LOG", "journey-m1.json")).write_text(json.dumps(log, indent=2, default=str))
    print(message)
    print("FIXTURE", json.dumps(nango_state.snapshot(), default=str)[:600])
    sys.exit(code)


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
objective = step("1b create objective (client owner)", http.post("/api/goals/objectives", headers=client_auth,
                 json={"statement": statement, "definitionConfirmed": True}))
oid = objective.get("objectiveId")
assert oid
# Step 2 (customer path): connect Freshservice through the supported managed-auth session route.
session = step("2 connect Freshservice: managed-auth session (client owner)", http.post(
    "/api/connectors/managed-auth/freshservice/session", headers=client_auth, json={"name": "Service desk"}), stop=False)
if log[-1]["expected"]:
    finish("REACHED step 2 session; continue with Nango Connect", 0)
first_break = log[-1]
# Diagnostic only (not the customer path): the fail-closed behaviour around the blocker.
step("D1 config-only Freshservice row via /api/connectors (diagnostic)", http.post(
    "/api/connectors", headers=client_auth, json={"name": "Freshservice", "vendor": "freshservice", "config": {}}),
    ok=lambda r: True, stop=False)
step("D2 Play readiness sla-rescue must not report AVAILABLE", http.get("/api/plays/sla-rescue/readiness", headers=client_auth),
     ok=lambda r: r.is_success and r.json()["readiness"]["dependency_status"] != "AVAILABLE", stop=False)
step("D3 ACT WITH APPROVAL install must be refused", http.put("/api/plays/sla-rescue/installation", headers=client_auth,
     json={"playVersion": "1", "operatingMode": "ACT WITH APPROVAL"}), ok=lambda r: r.status_code >= 400, stop=False)
step("D4 Marketplace install-check: connector blocker only", http.get(
    "/api/marketplace/assets/msp3-play-sla-rescue/install-check", headers=client_auth),
    ok=lambda r: r.is_success and not r.json()["canInstall"] and r.json()["installReadyErrors"] == [], stop=False)
step("D5 execute objective starts nothing", http.post(f"/api/goals/objectives/{oid}/execute", headers=client_auth, json={}),
     ok=lambda r: r.is_success and r.json().get("started") == [], stop=False)
bad = [e["step"] for e in log if isinstance(e, dict) and e.get("step", "").startswith("D") and not e["expected"]]
finish(f"FIRST_BREAK: {first_break['step']} -> {first_break['status']}; diagnostics unexpected: {bad}", 2)
