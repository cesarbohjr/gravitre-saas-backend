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
SECRET = os.environ.get("JOURNEY_NANGO_SECRET") or "disposable-" + uuid4().hex
SIGNING = os.environ.get("JOURNEY_NANGO_SIGNING") or "disposable-" + uuid4().hex
sys.path.insert(0, str(Path.cwd()))
from tests.e2e import nango_freshservice_fixture_server as fixture  # noqa: E402

nango, nango_state = fixture.start(secret=SECRET, signing_key=SIGNING, port=int(os.environ.get("JOURNEY_NANGO_PORT") or 0),
                                   webhook_url="http://127.0.0.1:9/api/connectors/managed-auth/webhook/nango")
nango_base = f"http://127.0.0.1:{nango.server_address[1]}"
for name, value in {"SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": config["SERVICE_ROLE_KEY"],
                    "SUPABASE_ANON_KEY": config["ANON_KEY"], "SUPABASE_JWT_SECRET": config["JWT_SECRET"],
                    "DISABLE_CONNECTORS": "false" if os.environ.get("JOURNEY_CONNECTORS") == "on" else "true", "STRIPE_SECRET_KEY": "", "APP_ENV": "dev",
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

if os.environ.get("JOURNEY_DIAG") == "1":
    # Diagnostic only: record the exception active when a step is marked failed (product code unchanged).
    import traceback as _tb
    STEP_FAILURES = []
    import app.workflows.execute as _ex, app.workflows.execution_engine_runtime as _rt
    for _mod in (_ex, _rt):
        if hasattr(_mod, "update_step"):
            _orig = _mod.update_step
            def _wrapped(*a, _orig=_orig, **k):
                if str(k.get("status")) == "failed" and sys.exc_info()[0] is not None:
                    STEP_FAILURES.append(_tb.format_exc()[-2500:])
                    print("STEP_FAILURE_TRACE", STEP_FAILURES[-1])
                return _orig(*a, **k)
            _mod.update_step = _wrapped
    import app.workflows.handlers as _h
    _orig_pfs = _h.params_for_step
    def _pfs(kind, cfg, parameters, **k):
        out = _orig_pfs(kind, cfg, parameters, **k)
        if kind == "invoke_tool":
            print("PARAMS_FOR_STEP", json.dumps({"action": (cfg or {}).get("action") or (cfg or {}).get("tool_action"),
                  "cfg_params": (cfg or {}).get("params"), "param_sources": (cfg or {}).get("param_sources"),
                  "connector_id": (cfg or {}).get("connector_id"), "run_parameters": parameters, "resolved": out}, default=str))
        return out
    _h.params_for_step = _pfs

# Serve the same registered app over HTTP so the stand-in's signed webhook reaches the real handler.
import asyncio, socket, threading, time  # noqa: E401,E402
import uvicorn  # noqa: E402
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0)); API_PORT = _s.getsockname()[1]
nango_state.webhook_url = f"http://127.0.0.1:{API_PORT}/api/connectors/managed-auth/webhook/nango"
_server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=API_PORT, log_level="warning"))
threading.Thread(target=lambda: asyncio.run(_server.serve()), daemon=True).start()
while not _server.started:
    time.sleep(0.05)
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


LOGINS = []


def identity():
    login = {"email": f"int-{uuid4().hex}@example.test", "password": uuid4().hex}
    LOGINS.append(login)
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

import re  # noqa: E402
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def operator(path, body):
    return httpx.post(nango_base + path, json=body, timeout=30, trust_env=False)


started = step("2 managed-auth session with subdomain (client owner)", http.post(
    "/api/connectors/managed-auth/freshservice/session", headers=client_auth,
    json={"name": "Service desk", "connectionConfig": {"subdomain": "acme-msp"}}))
cid, token = started["connectorId"], started["sessionToken"]
auth = step("2b end user finishes Nango Connect (stand-in delivers signed webhook)", operator(
    "/_fixture/authorize", {"token": token}), ok=lambda r: r.is_success and r.json().get("delivered") == 200)
conns = step("2c connector list after webhook", http.get("/api/connectors", headers=client_auth))
step("3 pin workspace/client ids (PATCH config)", http.patch(f"/api/connectors/{cid}", headers=client_auth,
     json={"config": {"freshservice_workspace_id": 7, "freshservice_client_id": 9}}))


def ready():
    return http.get("/api/plays/sla-rescue/readiness", headers=client_auth)


r = ready()
if r.json()["readiness"]["dependency_status"] != "AVAILABLE":
    log.append({"note": "readiness not AVAILABLE on first read; waiting 21 s for the documented 20 s auth cache"})
    time.sleep(21)
    r = ready()
step("4 Play readiness sla-rescue AVAILABLE", r, ok=lambda x: x.json()["readiness"]["dependency_status"] == "AVAILABLE")
step("5 Marketplace install-check", http.get("/api/marketplace/assets/msp3-play-sla-rescue/install-check",
     headers=client_auth), ok=lambda x: x.is_success and x.json()["canInstall"])
REINSTALL = os.environ.get("REINSTALL_CASE") == "1"
from supabase import create_client as _sb  # noqa: E402
from app.workflows.policy import resolve_policy  # noqa: E402
from app.workflows.repository import get_workflow_def  # noqa: E402
from app.plays.workflow_bindings import play_binding_for_workflow  # noqa: E402
try:
    from app.plays.workflow_bindings import stored_play_binding  # noqa: E402  (what execution reads, Core af99a999)
except ImportError:
    stored_play_binding = None
svc = _sb(base, config["SERVICE_ROLE_KEY"])


def execution_view(org):
    """Policy and Play link exactly as Play execution reads them (repository + policy functions)."""
    out = {}
    for row in svc.table("workflow_defs").select("id,name").eq("org_id", org).execute().data or []:
        wf = get_workflow_def(svc, org, row["id"])
        out[row["id"]] = {"name": row["name"], "required_approvals": resolve_policy(svc, org, row["id"], "execute")[0],
                          "play_link": ((stored_play_binding(svc, org, row["id"], expected_play_key="sla-rescue")
                                         if stored_play_binding else play_binding_for_workflow(wf or {}, expected_play_key="sla-rescue"))
                                        or {}).get("key"),
                          "contract_mirror_play_link": (play_binding_for_workflow(wf or {}, expected_play_key="sla-rescue") or {}).get("key")}
    return out


if REINSTALL:
    import app.marketplace.service as _mkt  # noqa: E402
    _real_record = _mkt._record_install
    def _interrupt(*a, **k):  # fault injection (fixture): the install stops after the workflow and Play link are written
        raise RuntimeError("fixture: install interrupted before the install record")
    step("5a0 customer creates an unrelated workflow (canvas route)", http.post(
        "/api/workflows", headers=client_auth, json={"name": "Unrelated intake triage"}))
    policy_rows = lambda: svc.table("approval_policies").select("workflow_id,required_approvals,run_types").eq(
        "org_id", client_org).execute().data or []
    before = execution_view(client_org)
    before_rows = policy_rows()
    _mkt._record_install = _interrupt
    step("5a interrupted install (fault injected before the install record)", http.post(
        "/api/marketplace/assets/msp3-play-sla-rescue/install", headers=client_auth, json={}),
        ok=lambda r: r.status_code >= 400, stop=False)
    _mkt._record_install = _real_record
    mid_bind = http.get("/api/plays/sla-rescue/workflow-bindings", headers=client_auth).json()
    mid = execution_view(client_org)
    log.append({"after_interrupt": {"bindings": [b["workflowId"] for b in mid_bind.get("workflowBindings", [])], "execution_view": mid}})
    print("AFTER_INTERRUPT", log[-1]["after_interrupt"])
inst = step("5b Marketplace install SLA Rescue (client owner, Node)" + (" — retry after interruption" if REINSTALL else ""),
            http.post("/api/marketplace/assets/msp3-play-sla-rescue/install", headers=client_auth, json={}))
if REINSTALL:
    post_bind = http.get("/api/plays/sla-rescue/workflow-bindings", headers=client_auth).json()
    ids = [b["workflowId"] for b in post_bind.get("workflowBindings", [])]
    after = execution_view(client_org)
    mid_ids = log[-2]["after_interrupt"]["bindings"] if "after_interrupt" in log[-2] else []
    log.append({"after_retry": {"bindings": ids, "execution_view": after, "before": before}})
    print("AFTER_RETRY", log[-1]["after_retry"])
    def gate(name, ok, detail):
        log.append({"step": name, "status": None, "expected": bool(ok), "body": detail})
        print(("PASS " if ok else "FAIL ") + name, json.dumps(detail, default=str)[:400])
    gate("R1 one Play workflow after retry, identity reused from the interrupted attempt",
         len(ids) == 1 and ids == mid_ids, {"interrupted": mid_ids, "retry": ids})
    wid_r = ids[0] if ids else None
    gate("R2 effective approval requirement >= 1 (policy function execution uses)",
         wid_r and after.get(wid_r, {}).get("required_approvals", 0) >= 1,
         {"after_interrupt": mid.get(wid_r, {}).get("required_approvals"), "after_retry": after.get(wid_r, {}).get("required_approvals")})
    gate("R3 Play link readable through the function execution uses",
         wid_r and after.get(wid_r, {}).get("play_link") == "sla-rescue", {"play_link": after.get(wid_r, {}).get("play_link")})
    gate("R4 other workflows' effective policies unchanged",
         bool(before) and all(after.get(k, {}).get("required_approvals") == v["required_approvals"] for k, v in before.items()),
         {"before": {k: v["required_approvals"] for k, v in before.items()},
          "after": {k: after.get(k, {}).get("required_approvals") for k in before}})
    rows_after = policy_rows()
    gate("R5 install wrote no approval policy row (diagnostic read)",
         sorted(map(str, rows_after)) == sorted(map(str, before_rows)), {"before": before_rows, "after": rows_after})
step("5c Play workflow bindings", http.get("/api/plays/sla-rescue/workflow-bindings", headers=client_auth),
     ok=lambda x: x.is_success and x.json()["count"] >= 1)
bindings = log[-1]["body"]["workflowBindings"]
wid = bindings[0]["workflowId"]
if os.environ.get("JOURNEY_CANVAS_SESSION"):
    # Setup only for Front's canvas spec: hand over the client owner's synthetic login and the installed Play.
    orgs = http.get("/api/organizations", headers=client_auth).json()["organizations"]
    org_name = next(o["name"] for o in orgs if o["id"] == client_org)
    Path(os.environ["JOURNEY_CANVAS_SESSION"]).write_text(json.dumps({
        "email": LOGINS[1]["email"], "password": LOGINS[1]["password"], "orgId": client_org, "orgName": org_name,
        "workflowId": wid, "playKey": "sla-rescue", "declaredInputs": ["TARGET_STATUS", "TICKET_ID"]}))
    print("CANVAS_SESSION_WRITTEN", wid, flush=True)
    # Keep this stand-in (which holds the connection) serving for the separately started backend.
    import signal
    signal.pause()
EXPECTED_SOURCES = {"$TICKET_ID", "$TARGET_STATUS"}


def stored_sources(body):
    found = set()
    def walk(o):
        if isinstance(o, dict):
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
        elif isinstance(o, str) and o in EXPECTED_SOURCES:
            found.add(o)
    walk(body)
    return found


for label, path in (("5e stored workflow keeps $TICKET_ID/$TARGET_STATUS (GET workflow)", f"/api/workflows/{wid}"),
                    ("5f builder graph keeps $TICKET_ID/$TARGET_STATUS (GET builder)", f"/api/workflows/{wid}/builder"),
                    ("5g active version keeps $TICKET_ID/$TARGET_STATUS (GET active)", f"/api/workflows/{wid}/active")):
    resp = http.get(path, headers=client_auth)
    step(label, resp, ok=lambda x: x.is_success and stored_sources(x.json()) == EXPECTED_SOURCES, stop=False)
    log[-1]["sources_found"] = sorted(stored_sources(resp.json())) if resp.is_success else None
    print("SOURCES", label, log[-1]["sources_found"])
graph = http.get(f"/api/workflows/{wid}/builder", headers=client_auth).json()
resave = http.put(f"/api/workflows/{wid}/builder", headers=client_auth,
                  json={"nodes": graph["nodes"], "edges": graph["edges"]})
step("5h canvas re-save of the installed Play, unchanged (client owner)", resave, stop=False)
after = http.get(f"/api/workflows/{wid}/builder", headers=client_auth).json()
log.append({"after_resave_sources": sorted(stored_sources(after)), "unchanged_graph": after == graph})
print("AFTER_RESAVE", sorted(stored_sources(after)), "graph unchanged:", after == graph)
step("5d ACT WITH APPROVAL", http.put("/api/plays/sla-rescue/installation", headers=client_auth,
     json={"playVersion": "1", "operatingMode": "ACT WITH APPROVAL"}))
replan = step("6 replan objective", http.post(f"/api/goals/objectives/{oid}/replan", headers=client_auth, json={}))
progress = step("6a objective progress", http.get(f"/api/goals/objectives/{oid}/progress", headers=client_auth))
seen = {}
for label, body in (("create", objective), ("replan", replan), ("progress", progress)):
    def walk(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{path}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")
        elif isinstance(o, str) and UUID_RE.fullmatch(o) and re.search(r"revision|plan", path, re.I):
            seen.setdefault(o, f"{label}{path}")
    walk(body)
log.append({"revision_candidates": seen})
print("REVISION_CANDIDATES", seen)
if not seen:
    finish("FIRST_BREAK: 6 no registered response exposes the Objective revision id needed by inputs/confirm", 2)
rev = progress.get("revisionId")
log.append({"revisions": {"create": objective.get("revisionId"), "replan": replan.get("revisionId"), "progress": rev}})
print("REVISIONS", log[-1]["revisions"])
if not rev or rev != replan.get("revisionId"):
    finish("FIRST_BREAK: 6 progress does not return the current (replanned) revision", 2)


def confirm(revision):
    return http.post(f"/api/goals/objectives/{oid}/inputs/confirm", headers=client_auth,
                     json={"revisionId": revision, "playKey": "sla-rescue", "action": "freshservice.tickets.update_status",
                           "connectorId": cid, "ticketId": 4242, "targetStatus": 4, "confirmed": True})


if objective.get("revisionId") and objective["revisionId"] != rev:
    step("6b0 confirm with the stale pre-replan revision (expect refusal)", confirm(objective["revisionId"]),
         ok=lambda x: x.status_code >= 400 or x.json().get("status") == "clarification_required")
conf = step("6b confirm Objective inputs with the current revision (client owner)", confirm(rev),
            ok=lambda x: x.is_success and x.json().get("status") != "clarification_required")
step("6b1 progress after confirmation", http.get(f"/api/goals/objectives/{oid}/progress", headers=client_auth))
step("6c0 execute without the prepared revision (expect no start)", http.post(
     f"/api/goals/objectives/{oid}/execute", headers=client_auth, json={}),
     ok=lambda x: x.is_success and not x.json().get("started"))
step("6c1 execute with the stale pre-confirmation revision (expect 409)", http.post(
     f"/api/goals/objectives/{oid}/execute", headers=client_auth, json={"revisionId": rev}),
     ok=lambda x: x.status_code == 409)
executed = step("6c execute objective with the prepared revision (client owner)", http.post(
                f"/api/goals/objectives/{oid}/execute", headers={**client_auth, "Idempotency-Key": "m1-" + oid},
                json={"revisionId": conf["revisionId"]}), ok=lambda x: x.is_success and x.json().get("started"))
sla = next(x for x in executed["steps"] if x.get("playKey") == "sla-rescue")
log.append({"execute_sla_step": sla})
def _awaiting(body):
    return [r for r in (body.get("runs") or []) if r.get("status") in ("awaiting_approval", "pending_approval")
            or r.get("approval_status") in ("pending", "awaiting", "required")]
runs = step("6d reviewer finds the run awaiting approval (runs list)", http.get(
    "/api/workflows/runs", headers=reviewer_auth, params={"workflow_id": wid}),
    ok=lambda x: x.is_success and len(_awaiting(x.json())) == 1)
log.append({"runs_seen": [{k: r.get(k) for k in ("id", "status", "approval_status", "required_approvals", "environment")}
                          for r in runs.get("runs") or []]})
print("RUNS_SEEN", log[-1]["runs_seen"])
pending_runs = _awaiting(runs)
run_id = pending_runs[0]["id"]
log.append({"fixture_before_approval": nango_state.snapshot()})
step("6e no provider write before approval (stand-in)", type("R", (), {"is_success": True, "status_code": 200,
     "json": lambda self=None: {"writes": nango_state.snapshot()["writes"]}})(), ok=lambda x: x.json()["writes"] == [])
step("7a requester approves own run (expect 403)", http.post(f"/api/workflows/runs/{run_id}/approve",
     headers=client_auth, json={}), ok=lambda x: x.status_code == 403)
step("7b distinct reviewer approves", http.post(f"/api/workflows/runs/{run_id}/approve", headers=reviewer_auth, json={}))
step("7c replay approval", http.post(f"/api/workflows/runs/{run_id}/approve", headers=reviewer_auth, json={}),
     ok=lambda x: True)
import psycopg  # noqa: E402
with psycopg.connect(config["DB_URL"], autocommit=True) as db:
    receipts = db.execute("""SELECT count(*), min(status), bool_and(dispatch_committed_at IS NOT NULL),
        bool_and(dispatch_claim_generation = claim_generation) FROM write_invoke_idempotency
        WHERE authority_run_id = %s""", (run_id,)).fetchone()
    run_row = db.execute("SELECT status, approval_status FROM workflow_runs WHERE id = %s", (run_id,)).fetchone()
log.append({"readback": {"receipts": list(receipts), "run": list(run_row)}})
print("READBACK", receipts, run_row)
if run_row and run_row[0] != "completed" or not receipts or receipts[0] == 0:
    finish(f"FIRST_BREAK: 8 approved run ended {run_row} with {receipts[0] if receipts else 0} write receipts; "
           f"stand-in writes={len(nango_state.snapshot()['writes'])}", 2)
# ---- 8+ checkpoints (7658201223 / 7659064930). All reads are labeled diagnostic; gates use them only to report.
def _receipts():
    with psycopg.connect(config["DB_URL"], autocommit=True) as db:
        return [dict(zip(("id", "key", "status", "action", "settlement", "committed"), r)) for r in db.execute(
            """SELECT id::text, idempotency_key, status, invoke_action, result->>'settlement',
                      dispatch_committed_at IS NOT NULL FROM write_invoke_idempotency
               WHERE authority_run_id = %s ORDER BY created_at""", (run_id,)).fetchall()]
def _writes():
    return [w for w in nango_state.snapshot()["writes"]]
r8, w8 = _receipts(), _writes()
log.append({"checkpoint_8": {"receipts": r8, "standin_writes": len(w8)}})
print("CHECKPOINT_8", r8, len(w8))
if len(w8) != 1 or len(r8) != 1:
    finish(f"FIRST_BREAK: 8a expected exactly one governed effect and one receipt; writes={len(w8)} receipts={len(r8)}", 2)
rc = r8[0]
settlement = "manual_or_restart_reconciliation" if rc["settlement"] == "reconciliation" else "normal_worker_commit"
log.append({"settlement_path": settlement})
if rc["status"] == "uncertain":
    finish("UNCERTAIN: 8b receipt is uncertain (insufficient readback); recorded as uncertain, not success", 3)
if rc["status"] != "completed" or not rc["committed"]:
    finish(f"FIRST_BREAK: 8b receipt status={rc['status']} committed={rc['committed']}", 2)
# 8c replay: same approval and same execute idempotency key again; nothing new may happen
step("8c replay approval after write", http.post(f"/api/workflows/runs/{run_id}/approve", headers=reviewer_auth,
     json={}), ok=lambda x: True, stop=False)
step("8c replay execute with the same Idempotency-Key", http.post(
     f"/api/goals/objectives/{oid}/execute", headers={**client_auth, "Idempotency-Key": "m1-" + oid},
     json={"revisionId": conf["revisionId"]}), ok=lambda x: True, stop=False)
r8c, w8c = _receipts(), _writes()
log.append({"checkpoint_8c": {"receipts": r8c, "standin_writes": len(w8c)}})
if len(w8c) != 1 or [x["id"] for x in r8c] != [rc["id"]]:
    finish(f"FIRST_BREAK: 8c replay added effects/receipts; writes={len(w8c)} receipts={len(r8c)}", 2)
# 9 measurement: dispatch alone earns nothing; credit only after an independent measurement
p9 = step("9a progress after the write", http.get(f"/api/goals/objectives/{oid}/progress", headers=client_auth))
credit_keys = ("creditedReceipts", "measurementsAwaitingVerification", "measurementsClosedWithoutCredit",
               "verifiedWithoutReceipt", "attributedToObjective")
def _find(o):
    if isinstance(o, dict):
        if "creditedReceipts" in o:
            return {k: o.get(k) for k in credit_keys}
        for v in o.values():
            f = _find(v)
            if f: return f
    if isinstance(o, list):
        for v in o:
            f = _find(v)
            if f: return f
    return None
c9 = _find(p9)
log.append({"checkpoint_9a_credit": c9})
if not c9 or c9["creditedReceipts"] != 0 or not c9["measurementsAwaitingVerification"]:
    finish(f"FIRST_BREAK: 9a credit before independent measurement or no pending measurement: {c9}", 2)
finish(f"REACHED 9a: one effect, one receipt ({settlement}), replay inert, measurement pending; "
       "independent measurement (9b) is a separate owner-run step", 0)
