"""Walk the post-enrollment customer path on the disposable stack and log each step.

Real GoTrue identities, real routers, full migration ledger. Database readbacks are
read-only. Stops at the first step that does not succeed.
"""
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
from psycopg.rows import dict_row

from m1_acceptance import FROZEN_SLA_STATEMENT, FROZEN_SLA_WRITE, evaluate
from m1_readback_check import snapshot

config = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
base = config["API_URL"]
SECRET = os.environ.get("JOURNEY_NANGO_SECRET") or "disposable-" + uuid4().hex
SIGNING = os.environ.get("JOURNEY_NANGO_SIGNING") or "disposable-" + uuid4().hex
sys.path.insert(0, str(Path.cwd()))
from tests.e2e import nango_freshservice_fixture_server as fixture  # noqa: E402

nango, nango_state = fixture.start(secret=SECRET, signing_key=SIGNING, port=int(os.environ.get("JOURNEY_NANGO_PORT") or 0),
                                   webhook_url="http://127.0.0.1:9/api/connectors/managed-auth/webhook/nango")
nango_base = f"http://127.0.0.1:{nango.server_address[1]}"
# ---- Case switches (fixture only). INTERRUPT_CASE=kill: the approving process is SIGKILLed after the
# provider applies the write. READBACK_CASE=incomplete: after the kill the provider read-back lacks status.
# MEASUREMENT_CASE=insufficient: the provider never reports a resolution time.
INTERRUPT = os.environ.get("INTERRUPT_CASE") == "kill"
READBACK_CASE = os.environ.get("READBACK_CASE", "full")
MEASUREMENT_CASE = os.environ.get("MEASUREMENT_CASE", "sufficient")
import threading as _th  # noqa: E402
HOLD = {"armed": False, "engaged": _th.Event(), "release": _th.Event()}
_orig_json = nango.RequestHandlerClass._json
def _held_json(self, status, body, _orig=_orig_json):
    # Fixture hook in the stand-in only: after the provider has applied a ticket PUT, hold the response so the
    # Gravitre process that sent it can be killed with the effect applied and no response seen.
    if HOLD["armed"] and status == 200 and self.command == "PUT" and "/proxy/api/v2/tickets/" in self.path:
        HOLD["engaged"].set()
        HOLD["release"].wait(600)
        self.close_connection = True
        return None
    return _orig(self, status, body)
nango.RequestHandlerClass._json = _held_json
from datetime import datetime as _dt, timedelta as _td, timezone as _tz  # noqa: E402
# Fixture ticket state before the journey: still inside its SLA (due 6h from now), as a rescue candidate is.
with nango_state.lock:
    nango_state.ticket["ticket"]["due_by"] = (_dt.now(_tz.utc) + _td(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
for name, value in {"SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": config["SERVICE_ROLE_KEY"],
                    "SUPABASE_ANON_KEY": config["ANON_KEY"], "SUPABASE_JWT_SECRET": config["JWT_SECRET"],
                    "DISABLE_CONNECTORS": "false" if os.environ.get("JOURNEY_CONNECTORS") == "on" else "true", "STRIPE_SECRET_KEY": "", "APP_ENV": "dev",
                    "NANGO_API_BASE_URL": nango_base, "NANGO_SECRET_KEY": SECRET,
                    "NANGO_WEBHOOK_SIGNING_KEY": SIGNING,
                    # M1 write spine, as Core's restart fixture sets it (defaults are off). M1_FLAGS=off reproduces older runs.
                    **({} if os.environ.get("M1_FLAGS") == "off" else {
                        "WRITE_AUTHORITY_MODE": "enforce", "WRITE_INVOKE_IDEMPOTENCY_ENABLED": "true",
                        "NEXUS_DURABLE_CORE_HANDOFF_ENABLED": "true"})}.items():
    os.environ[name] = value

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.routers import connectors, goals, managed_connector_auth, marketplace, plays, workflows  # noqa: E402
from app.routers.msp_program import router as msp_router  # noqa: E402
from app.routers.org import organizations_router  # noqa: E402

# HARNESS SELF-TEST ONLY, NOT M1 ACCEPTANCE: widen the Freshservice connector bucket (product: capacity 1, 1/s).
if os.environ.get("JOURNEY_SELFTEST_RATELIMIT") == "1":
    import app.connectors.rate_limit as _rl
    _orig_cap = _rl.connector_capacity
    _rl.connector_capacity = lambda t, _o=_orig_cap: (10.0, 5.0) if t == "freshservice" else _o(t)
# HARNESS SELF-TEST ONLY, NOT M1 ACCEPTANCE: record ACTIONED for a verification_inconclusive run, so 9b can be
# exercised while the workflow write path attaches no write verification (product only records completed etc.).
if os.environ.get("JOURNEY_SELFTEST_ACTIONED") == "1":
    import app.services.execution_outcome as _eo
    _orig_rpa = _eo._record_play_actioned_result
    def _rpa(client, event, status, ts, *a, _o=_orig_rpa, **k):
        return _o(client, event, "completed" if status == "verification_inconclusive" else status, ts, *a, **k)
    _eo._record_play_actioned_result = _rpa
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
    import app.services.tool_service as _ts
    _orig_ce = _ts._classify_error
    def _ce(exc, _orig=_orig_ce):
        print("CLASSIFY_ERROR", type(exc).__name__, str(exc)[:500], "".join(_tb.format_exception(exc))[-2500:])
        return _orig(exc)
    _ts._classify_error = _ce

# Serve the same registered app over HTTP so the stand-in's signed webhook reaches the real handler.
import asyncio, socket, threading, time  # noqa: E401,E402
import uvicorn  # noqa: E402
with socket.socket() as _s:
    _s.bind(("127.0.0.1", int(os.environ.get("JOURNEY_API_PORT", "0")))); API_PORT = _s.getsockname()[1]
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


statement = FROZEN_SLA_STATEMENT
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
recovery = {"scenario": ("restart_reinstall" if REINSTALL else "restart") if INTERRUPT
            else ("reinstall" if REINSTALL else "clean")}


def recovery_snapshot():
    return snapshot(config["DB_URL"], client_org, nango_state.snapshot)


def record_recovery(name, **evidence):
    recovery[name] = evidence
    log.append({"recovery_checkpoint": name, **evidence})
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


INSTALL_PATH = "/api/marketplace/assets/msp3-play-sla-rescue/install"
BINDINGS_PATH = "/api/plays/sla-rescue/workflow-bindings"


def installed_workflows():
    response = http.get(BINDINGS_PATH, headers=client_auth)
    if not response.is_success:
        finish(f"FIRST_BREAK: cannot read current Play bindings ({response.status_code})", 2)
    return [row["workflowId"] for row in response.json()["workflowBindings"]]


def policy_rows():
    rows = svc.table("approval_policies").select("workflow_id,required_approvals,run_types").eq(
        "org_id", client_org).order("workflow_id").execute().data or []
    return sorted(rows, key=lambda row: json.dumps(row, sort_keys=True))


if REINSTALL:
    import app.marketplace.service as _mkt  # noqa: E402
    _real_record = _mkt._record_install
    fault_reached = False

    def _interrupt(*args, **kwargs):
        global fault_reached
        fault_reached = True
        raise RuntimeError("fixture: install interrupted before the install record")

    step("5a0 customer creates an unrelated workflow (canvas route)", http.post(
        "/api/workflows", headers=client_auth, json={"name": "Unrelated intake triage"}))
    prior_policy = execution_view(client_org)
    prior_rows = policy_rows()
    pre_install = recovery_snapshot()
    _mkt._record_install = _interrupt
    try:
        step("5a interrupted install before the install record", http.post(INSTALL_PATH, headers=client_auth, json={}),
             ok=lambda r: r.status_code >= 400 and fault_reached)
    finally:
        _mkt._record_install = _real_record
    mid_ids = installed_workflows()
    interrupted_install = recovery_snapshot()
    log.append({"interrupted_install": {"bindings": mid_ids, **interrupted_install}})
inst = step("5b Marketplace install SLA Rescue (client owner, Node)" + (" — retry after interruption" if REINSTALL else ""),
            http.post(INSTALL_PATH, headers=client_auth, json={}))
if REINSTALL:
    ids = installed_workflows()
    after_policy = execution_view(client_org)
    wid_r = ids[0] if len(ids) == 1 else None
    selected = after_policy.get(wid_r, {})
    reused_workflow = bool(wid_r and ids == mid_ids and selected.get("play_link") == "sla-rescue"
                           and set(after_policy) == set(prior_policy) | {wid_r})
    policy_unchanged = (selected.get("required_approvals", 0) >= 1 and bool(prior_policy)
                        and all(after_policy.get(k, {}).get("required_approvals") == v["required_approvals"]
                                for k, v in prior_policy.items()) and policy_rows() == prior_rows)
    after_install = recovery_snapshot()
    record_recovery("install_retry", before=pre_install, interrupted=interrupted_install,
                    after=after_install, fault_reached=fault_reached,
                    reused_workflow=reused_workflow, policy_unchanged=policy_unchanged)
    if not reused_workflow or not policy_unchanged or pre_install != interrupted_install or \
            pre_install != after_install or any(pre_install.values()):
        finish("FIRST_BREAK: 5b install recovery changed execution state, workflow identity or approval policy", 2)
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
# Sample the actual prepared revision before execute, independently of Nexus output.
def sla_plan_snapshot():
    with psycopg.connect(config["DB_URL"], row_factory=dict_row) as db:
        return db.execute("""SELECT g.objective, g.success_metrics->'contract'->>'metricKey' AS metric_key,
            p.id::text AS revision_id, p.estimated_impact->>'environmentId' AS environment_id,
            p.proposed_steps
            FROM goal_plans p JOIN goals g ON g.id=p.goal_id AND g.org_id=p.org_id
            WHERE p.org_id=%s AND p.goal_id=%s AND p.id=%s""",
            (client_org, oid, conf["revisionId"])).fetchone()


def nexus_counts(db):
    # The org is newly created for this run. Require observed zeros, not a delta
    # that could hide activity during an earlier negative control.
    calls = db.execute("""SELECT count(*) AS n FROM model_calls
                         WHERE org_id=%s AND task_type='decision_reasoning'""", (client_org,)).fetchone()["n"]
    attestations = db.execute("SELECT count(*) AS n FROM nexus_model_call_attestations WHERE org_id=%s",
                              (client_org,)).fetchone()["n"]
    return calls, attestations


from app.services.catalog_write_authority import invoke_action_requires_write_approval  # noqa: E402
prepared = sla_plan_snapshot()
eligible_writes = set()
if not prepared or not isinstance(prepared["proposed_steps"], list):
    finish("FIRST_BREAK: 6c missing persisted prepared SLA revision", 2)
for candidate in prepared["proposed_steps"]:
    actions = candidate.get("capabilityActions") if isinstance(candidate, dict) else None
    if not isinstance(actions, dict) or any(not isinstance(a, str) for a in actions.values()):
        finish("FIRST_BREAK: 6c malformed persisted plan action list", 2)
    if candidate.get("status") == "ready":
        for action in actions.values():
            if action and invoke_action_requires_write_approval(action):
                play = candidate.get("playKey")
                if not isinstance(play, str) or not play:
                    finish("FIRST_BREAK: 6c governed write lacks a Play key", 2)
                eligible_writes.add((play, action))
if (prepared["objective"] != FROZEN_SLA_STATEMENT or prepared["metric_key"] != "sla_compliance"
        or not prepared["environment_id"] or eligible_writes != {FROZEN_SLA_WRITE}):
    finish("FIRST_BREAK: 6c prepared Objective is not the frozen one-option SLA plan", 2)
reviewer_before = getattr(api.state, "goal_recommendation_reviewer", None)

executed = step("6c execute objective with the prepared revision (client owner)", http.post(
                f"/api/goals/objectives/{oid}/execute", headers={**client_auth, "Idempotency-Key": "m1-" + oid},
                json={"revisionId": conf["revisionId"]}), ok=lambda x: x.is_success and x.json().get("started"))
if executed.get("objectiveId") != oid or executed.get("started") != [FROZEN_SLA_WRITE[0]]:
    finish("FIRST_BREAK: 6c execute did not start only the frozen SLA Play", 2)
sla = next((x for x in executed["steps"] if x.get("playKey") == FROZEN_SLA_WRITE[0]), {})
if not sla.get("playRunId"):
    finish("FIRST_BREAK: 6c no persisted Play claim id", 2)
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
if os.environ.get("JOURNEY_SELFTEST_ATTESTOR") == "1":
    # HARNESS SELF-TEST ONLY, NOT M1 ACCEPTANCE: Core's test-only attestor stands in for the Nexus reviewer
    # (same RPC sequence as backend/tests/db/test_step_claim_restart_pg.py::_seed). Direct DB writes, labeled.
    import psycopg as _pg  # noqa: E402
    admin_url = os.environ.get("SELFTEST_ADMIN_DB_URL") or config["DB_URL"].replace("//postgres:", "//supabase_admin:", 1)
    with _pg.connect(admin_url, autocommit=True) as db:
        env_id, env_name = db.execute("SELECT environment_id::text, environment FROM workflow_runs WHERE id=%s",
                                      (run_id,)).fetchone()
        row = db.execute("""SELECT id::text FROM workflow_steps WHERE run_id=%s AND step_id='sla-approved-status-update'""",
                         (run_id,)).fetchone()
        call, decision, rec = str(uuid4()), str(uuid4()), "selftest-rec-" + oid[:8]
        db.execute("SET request.jwt.claim.role='service_role'")
        db.execute("""INSERT INTO model_calls(id,org_id,task_type,provider,model_name,cache_hit,used_fallback)
                      VALUES(%s,%s,'decision_reasoning','fixture','model',false,false)""", (call, client_org))
        db.execute("SET ROLE gravitre_model_attestor")
        attested = db.execute("SELECT attest_nexus_moderated_model_call(%s,%s,%s,%s,'model','fixture',%s,%s)",
                              (call, client_org, env_id, decision, rec, "freshservice.tickets.update_status")).fetchone()[0]
        db.execute("SET ROLE service_role")
        verdict = db.execute("""SELECT register_nexus_observed_handoff(%s,%s,%s,%s,%s,%s,%s,
                                'model-selector','v1','seg','llm:fast',%s,'model','fixture',%s)""",
                             (client_org, env_id, env_name, run_id, row[0] if row else None,
                              "freshservice.tickets.update_status", decision, call, rec)).fetchone()[0]
        db.execute("RESET ROLE")
    log.append({"SELFTEST_ATTESTOR_NOT_ACCEPTANCE": {"step_row": row, "attested": attested, "verdict": verdict,
                                                     "recommendation": rec}})
    print("SELFTEST_ATTESTOR", row, attested, verdict)
log.append({"fixture_before_approval": nango_state.snapshot()})
step("6e no provider write before approval (stand-in)", type("R", (), {"is_success": True, "status_code": 200,
     "json": lambda self=None: {"writes": nango_state.snapshot()["writes"]}})(), ok=lambda x: x.json()["writes"] == [])
step("7a requester approves own run (expect 403)", http.post(f"/api/workflows/runs/{run_id}/approve",
     headers=client_auth, json={}), ok=lambda x: x.status_code == 403)
import signal, subprocess  # noqa: E401,E402
CHILD = str(Path(os.environ.get("M1_CHILD", Path(__file__).with_name("m1_child.py"))))
def _child(*args, timeout=None):
    import tempfile
    fh = tempfile.NamedTemporaryFile("w+", prefix="m1child-", suffix=".log", delete=False)
    proc = subprocess.Popen([sys.executable, CHILD, *args], env=dict(os.environ), cwd=str(Path.cwd()),
                            stdout=fh, stderr=subprocess.STDOUT, text=True)
    proc.logfile = fh.name
    _orig_comm = proc.communicate
    def _comm(timeout=None, _p=proc, _c=_orig_comm):
        _c(timeout=timeout)
        return (Path(_p.logfile).read_text(errors="replace"), None)
    proc.communicate = _comm
    return proc
if not INTERRUPT:
    step("7b distinct reviewer approves", http.post(f"/api/workflows/runs/{run_id}/approve", headers=reviewer_auth, json={}))
else:
    HOLD["armed"] = True
    proc = _child("approve", run_id, reviewer_auth["Authorization"], client_org)
    engaged = HOLD["engaged"].wait(180)
    # The held PUT handler owns the fixture lock: read the write count without it, kill, then release.
    writes_at_kill = len(nango_state.writes)
    os.kill(proc.pid, signal.SIGKILL)
    HOLD["armed"] = False
    HOLD["release"].set()
    out = proc.communicate(timeout=30)[0]
    log.append({"interrupt": {"engaged": engaged, "writes_at_kill": writes_at_kill, "returncode": proc.returncode,
                              "child_tail": out[-1500:]}})
    print("INTERRUPT", log[-1]["interrupt"]["engaged"], writes_at_kill, proc.returncode)
    if not engaged or writes_at_kill != 1 or proc.returncode != -signal.SIGKILL:
        finish(f"FIRST_BREAK: 7b-kill provider write not reached before kill (engaged={engaged}, writes={writes_at_kill})", 2)
    before_restart = recovery_snapshot()
    log.append({"before_worker_restart": before_restart})
    if READBACK_CASE == "incomplete":
        step("7b-kill fixture: provider read-back omits status", operator("/_fixture/mutate", {"ticket": {"status": None}}))
    # Wait for the real claim lease to lapse (diagnostic read of the lease; no DB write).
    with psycopg.connect(config["DB_URL"], autocommit=True) as db:
        lease = db.execute("""SELECT status, extract(epoch FROM lease_expires_at - now()) FROM write_invoke_idempotency
                              WHERE authority_run_id = %s""", (run_id,)).fetchall()
    log.append({"claim_after_kill": [list(x) for x in lease]})
    print("CLAIM_AFTER_KILL", lease)
    wait = max([float(x[1] or 0) for x in lease] + [0]) + 5
    time.sleep(min(wait, 900))
    worker_pids = []
    worker_processed = False
    for attempt in ("1", "2", "3"):
        w = _child("worker", run_id, client_org, wid, attempt)
        out = w.communicate(timeout=600)[0]
        log.append({f"worker_delivery_{attempt}": {"returncode": w.returncode, "tail": out[-1500:]}})
        print(f"WORKER_{attempt}", w.returncode, out[-300:].replace("\n", " | "))
        worker_pids.append(w.pid)
        worker_lines = [line.removeprefix("CHILD_WORKER ") for line in out.splitlines()
                        if line.startswith("CHILD_WORKER ")]
        if w.returncode or len(worker_lines) != 1:
            finish(f"FIRST_BREAK: 7b worker redelivery attempt {attempt} did not report a result", 2)
        report = json.loads(worker_lines[0])
        if report.get("attempt") != int(attempt):
            finish("FIRST_BREAK: 7b worker redelivery attempt did not match", 2)
        worker_processed |= report.get("processed") is True
        if attempt == "1":
            # A redelivered in-flight graph is not allowed to replay a provider
            # write. Exercise the separately fenced recovery owner on the real
            # elapsed stale threshold, then redeliver twice to prove replay safety.
            with psycopg.connect(config["DB_URL"], autocommit=True) as db:
                status = db.execute("SELECT status FROM workflow_runs WHERE id=%s", (run_id,)).fetchone()[0]
                age = db.execute("""SELECT extract(epoch FROM (now()-greatest(r.created_at,
                       coalesce(max(s.created_at),r.created_at),coalesce(max(s.started_at),r.created_at),
                       coalesce(max(s.completed_at),r.created_at))))
                       FROM workflow_runs r LEFT JOIN workflow_steps s ON s.run_id=r.id
                       WHERE r.id=%s GROUP BY r.created_at""", (run_id,)).fetchone()[0]
            if status != "completed":
                time.sleep(max(0, 305 - float(age)))
                sweep = _child("recover", run_id, client_org)
                out = sweep.communicate(timeout=600)[0]
                lines = [line.removeprefix("CHILD_RECOVERY ") for line in out.splitlines()
                         if line.startswith("CHILD_RECOVERY ")]
                proof = json.loads(lines[0]) if len(lines) == 1 else {}
                log.append({"recovery_service": {"returncode": sweep.returncode, "proof": proof}})
                if sweep.returncode or proof.get("exact_scope") is not True or proof.get("continued") is not True:
                    finish("FIRST_BREAK: 8b fenced recovery service did not continue the interrupted run", 2)
    record_recovery("restart", before=before_restart, after=recovery_snapshot(),
                    killed_pid=proc.pid, kill_returncode=proc.returncode, worker_pids=worker_pids,
                    worker_processed=worker_processed)
with psycopg.connect(config["DB_URL"], autocommit=True) as db:
    receipts = db.execute("""SELECT count(*), min(status), bool_and(dispatch_committed_at IS NOT NULL),
        bool_and(dispatch_claim_generation = claim_generation) FROM write_invoke_idempotency
        WHERE authority_run_id = %s""", (run_id,)).fetchone()
    run_row = db.execute("SELECT status, approval_status FROM workflow_runs WHERE id = %s", (run_id,)).fetchone()
log.append({"readback": {"receipts": list(receipts), "run": list(run_row)}})
print("READBACK", receipts, run_row)
log.append({"observation_run_status": list(run_row) if run_row else None})  # reported, not gated (M1 gate is 8a/8b)
if not receipts or receipts[0] == 0:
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
def _steps():
    with psycopg.connect(config["DB_URL"], autocommit=True) as db:
        return [list(x) for x in db.execute("""SELECT step_id, status, error_code, completed_at IS NOT NULL
            FROM workflow_steps WHERE run_id = %s ORDER BY created_at""", (run_id,)).fetchall()]
r8, w8 = _receipts(), _writes()
log.append({"steps_8": _steps(), "run_8": list(run_row)})
log.append({"checkpoint_8": {"receipts": r8, "standin_writes": len(w8)}})
print("CHECKPOINT_8", r8, len(w8))
if len(w8) != 1 or len(r8) != 1:
    finish(f"FIRST_BREAK: 8a expected exactly one governed effect and one receipt; writes={len(w8)} receipts={len(r8)}", 2)
rc = r8[0]
settlement = (("worker_restart_reconciliation" if INTERRUPT else "reconciliation_outside_restart")
              if rc["settlement"] == "reconciliation" else "normal_dispatch_commit")
log.append({"settlement_path": settlement})
if rc["status"] == "uncertain":
    finish("UNCERTAIN: 8b receipt is uncertain (insufficient readback); recorded as uncertain, not success", 3)
if rc["status"] != "completed" or not rc["committed"]:
    finish(f"FIRST_BREAK: 8b receipt status={rc['status']} committed={rc['committed']}", 2)
# 9 measurement: dispatch alone earns nothing; credit only after an independent measurement
p9 = step("9a progress after the write", http.get(f"/api/goals/objectives/{oid}/progress", headers=client_auth))
from app.plays.outcomes import list_play_business_results as _lpbr  # noqa: E402
from app.services.objective_outcome_receipts import credit_objective_results as _cor  # noqa: E402
def _find(body):
    """Route fields, plus creditedReceipts from the same credit function the route uses (diagnostic read)."""
    if not isinstance(body, dict) or "actionsAwaitingVerification" not in body:
        return None
    out = {k: body.get(k) for k in ("attributedToObjective", "actionsAwaitingVerification",
                                    "measurementsAwaitingVerification", "measurementsClosedWithoutCredit",
                                    "verifiedWithoutReceipt")}
    out["metricsVerified"] = {m["metricKey"]: m.get("verifiedResultCount") for m in body.get("metrics") or []}
    out["creditedReceipts_diagnostic"] = _cor(_lpbr(svc, client_org, limit=5000, max_limit=5000), oid)["creditedReceipts"]
    return out
c9 = _find(p9)
log.append({"checkpoint_9a_credit": c9})
if c9 and not c9["actionsAwaitingVerification"]:
    finish(f"FIRST_BREAK: 9a the governed write left no ACTIONED result to measure (run status "
           f"{run_row[0] if run_row else None}); nothing can ever be credited: {c9}", 2)
if not c9 or c9["creditedReceipts_diagnostic"] != 0 or c9["attributedToObjective"] or not c9["measurementsAwaitingVerification"]:
    finish(f"FIRST_BREAK: 9a credit before independent measurement or no pending measurement: {c9}", 2)
# 9b: the registered scheduled measurement job re-reads the ticket through the catalog read action
# (tool_reader -> invoke_tool -> stand-in). The clock is advanced past the recipe's measure_after_hours (fixture time).
from app.config import get_settings as _gs  # noqa: E402
from app.core.db import get_supabase_client as _gsc  # noqa: E402
from app.services.play_outcome_measurement import measure_pending_play_results  # noqa: E402
def _ledger():
    with psycopg.connect(config["DB_URL"], autocommit=True) as db:
        return [dict(zip(("id", "state", "from", "metric", "counted", "run", "objective", "receipt", "event",
                          "learning_of", "recommendation_id"), x)) for x in db.execute(
            """SELECT id::text, metadata->>'verification_state', metadata->>'verified_from_actioned_outcome_id',
                      metadata->>'metric_key', metadata->>'counted_in_total', workflow_run_id::text,
                      metadata->>'objective_id', metadata->'governed_receipt'->>'receiptId', outcome_event,
                      metadata->>'verified_result_id', recommendation_id::text
               FROM intelligence_outcome_events WHERE org_id = %s ORDER BY created_at""", (client_org,)).fetchall()]
before = _ledger()
actioned = [x for x in before if x["state"] == "ACTIONED"]
log.append({"ledger_before_9b": before})
if len(actioned) != 1 or actioned[0]["run"] != run_id or actioned[0]["objective"] != oid:
    finish(f"FIRST_BREAK: 9b expected one ACTIONED row for this run and Objective; got {actioned}", 2)
if MEASUREMENT_CASE == "sufficient":
    resolved = (_dt.now(_tz.utc) + _td(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    step("9b fixture: provider reports the resolution time Freshservice derives from status=resolved",
         operator("/_fixture/mutate", {"ticket": {"stats": {"resolved_at": resolved,
                                                            "first_responded_at": resolved}}}))
sb, st = _gsc(_gs()), _gs()
reader = None  # None = the registered tool_reader
if os.environ.get("JOURNEY_SELFTEST_MEASURE_PREFLIGHT") == "1":
    # HARNESS SELF-TEST ONLY, NOT M1 ACCEPTANCE: tool_reader with the read preflight that
    # sealed_read_execution.bind_read_preflight documents for outcome read-backs (registered reader omits it).
    from app.services.play_outcome_measurement import MEASUREMENT_ACTOR, read_params
    from app.services.sealed_read_execution import bind_read_preflight
    from app.services.tool_service import invoke_tool
    from app.services.tool_types import ToolContext
    def reader(recipe, record_id, windows):
        out = {}
        for which, base in (("current", False), ("baseline", True)):
            if which == "baseline" and not recipe.baseline_read:
                out[which] = None
                continue
            ctx = ToolContext(settings=st, client=sb, org_id=client_org, actor_id=MEASUREMENT_ACTOR,
                              environment_name="production")
            ctx, params, failed = bind_read_preflight(ctx, recipe.read_action, read_params(recipe, record_id, windows, baseline=base))
            res = failed or invoke_tool(ctx, recipe.read_action, params)
            out[which] = res.data if res.success else None
        return out
    log.append({"SELFTEST_MEASURE_PREFLIGHT_NOT_ACCEPTANCE": True})
ticks = [61] if MEASUREMENT_CASE == "sufficient" else [61, 60 * 24 * 15 + 61]
measurement_clock = _dt.now(_tz.utc)


def measurement_tick(minutes):
    summary = measure_pending_play_results(sb, org_id=client_org, settings=st, reader=reader,
                                           now=measurement_clock + _td(minutes=minutes))
    log.append({f"measurement_tick_+{minutes}m": {k: v for k, v in summary.items() if k != "exceptions"},
                "exceptions": summary.get("exceptions")})
    print("MEASURE", minutes, {k: v for k, v in summary.items() if k != "exceptions"}, summary.get("exceptions"))
    return summary


for tick in ticks:
    measurement_tick(tick)
after = _ledger()
decisions = [x for x in after if x["from"] == actioned[0]["id"]]
p9b = step("9b progress after independent measurement", http.get(f"/api/goals/objectives/{oid}/progress", headers=client_auth))
c9b = _find(p9b)
reads = [r for r in nango_state.snapshot()["reads"] if r.get("resource") == "ticket"]
log.append({"checkpoint_9b": {"decisions": decisions, "credit": c9b, "provider_ticket_reads": len(reads),
                              "other_rows_added": [x for x in after if x not in before and x not in decisions]}})
print("CHECKPOINT_9B", c9b, [(d["state"], d["metric"], d["counted"]) for d in decisions])
decision_ids = {d["id"] for d in decisions}
learning = [x for x in after if x not in before and x["event"] == "business_metric_improved" and x["learning_of"] in decision_ids]
foreign = [x for x in after if x not in before and x not in decisions and x not in learning]
with psycopg.connect(config["DB_URL"], autocommit=True) as db:
    handoff = db.execute("""SELECT observed_recommendation_id FROM core_planner_step_handoffs h
        JOIN workflow_steps s ON s.id = h.step_row_id WHERE s.run_id = %s""", (run_id,)).fetchall()
log.append({"checkpoint_9b_attribution": {"run_handoff_recommendations": [h[0] for h in handoff],
            "ledger_recommendation_ids": sorted({str(x["recommendation_id"]) for x in [actioned[0], *decisions]}),
            "learning_rows": len(learning)}})
print("ATTRIBUTION", log[-1]["checkpoint_9b_attribution"])
if foreign:
    finish(f"FIRST_BREAK: 9b measurement added rows not tied to the original action: {foreign}", 2)
if MEASUREMENT_CASE == "sufficient":
    counted = [d for d in decisions if d["state"] == "VERIFIED SUCCESS" and d["counted"] == "true"]
    if not counted or any(d["receipt"] != rc["id"] and d["receipt"] is not None for d in counted) \
            or not c9b or c9b["creditedReceipts_diagnostic"] != 1 or not c9b["attributedToObjective"]:
        finish(f"FIRST_BREAK: 9b credit not exactly one receipt for the original action: credit={c9b} decisions={decisions}", 2)
    before_replay = recovery_snapshot()
    replay_approval = http.post(f"/api/workflows/runs/{run_id}/approve", headers=reviewer_auth, json={})
    # A terminal run may refuse an already-applied approval with this exact response.
    step("9c replay approval", replay_approval, ok=lambda r: r.is_success or
         (r.status_code == 400 and r.json().get("detail") == "Run is not pending approval"))
    replay_execute = step("9c replay execute with original idempotency key", http.post(
        f"/api/goals/objectives/{oid}/execute", headers={**client_auth, "Idempotency-Key": "m1-" + oid},
        json={"revisionId": conf["revisionId"]}))
    reused_claim = (replay_execute.get("objectiveId") == oid and replay_execute.get("started") == []
                    and any(x.get("state") == "existing_execution" and x.get("playRunId") == sla["playRunId"]
                            for x in replay_execute.get("steps", [])))
    replay_measurement = measurement_tick(ticks[-1])
    after_replay = recovery_snapshot()
    record_recovery("replay", before=before_replay, after=after_replay, approval_replayed=True,
                    execute_reused_claim=reused_claim, measurement_replayed=replay_measurement.get("exceptions") == [])
    if REINSTALL:
        before_reinstall = recovery_snapshot()
        old_bindings = installed_workflows()
        old_policy, old_policy_rows = execution_view(client_org), policy_rows()
        step("9d reinstall the original marketplace Play", http.post(INSTALL_PATH, headers=client_auth, json={}))
        reinstall_measurement = measurement_tick(ticks[-1])
        record_recovery("reinstall", before=before_reinstall, after=recovery_snapshot(),
                        reused_workflow=old_bindings == installed_workflows() == [wid],
                        policy_unchanged=execution_view(client_org) == old_policy and policy_rows() == old_policy_rows,
                        measurement_replayed=reinstall_measurement.get("exceptions") == [])

    with psycopg.connect(config["DB_URL"], row_factory=dict_row) as db:
        linked = db.execute("""SELECT p.metadata->>'objective_id' AS objective_id, p.play_key, p.workflow_run_ids,
            p.metadata->'objective_execution'->>'revision' AS revision_id,
            p.metadata->'objective_execution'->>'environment_id' AS environment_id
            FROM play_runs p WHERE p.id=%s AND p.org_id=%s""", (sla["playRunId"], client_org)).fetchone()
        evidence_run = db.execute("""SELECT id::text, org_id::text, status, triggered_by::text AS requested_by,
            environment, environment_id::text FROM workflow_runs WHERE id=%s AND org_id=%s""",
            (run_id, client_org)).fetchone()
        if (not linked or not evidence_run or linked["objective_id"] != oid
                or linked["play_key"] != FROZEN_SLA_WRITE[0]
                or [str(v) for v in (linked["workflow_run_ids"] or [])] != [run_id]
                or linked["environment_id"] != evidence_run["environment_id"]
                or evidence_run["requested_by"] != client_owner):
            finish("FIRST_BREAK: 9b persisted Play claim does not bind to the original SLA run", 2)
        evidence_run["objective_id"] = oid
        evidence_approvals = db.execute("""SELECT run_id::text, approver_id::text, status
             FROM run_approvals WHERE run_id=%s""", (run_id,)).fetchall()
        if not any(a["approver_id"] == msp_owner and a["status"] == "approved"
                   for a in evidence_approvals):
            finish("FIRST_BREAK: 9b no persisted approval from the signed-in reviewer", 2)
        evidence_handoffs = db.execute("""SELECT s.run_id::text, h.observed_recommendation_id
             FROM core_planner_step_handoffs h JOIN workflow_steps s ON s.id=h.step_row_id
             WHERE s.run_id=%s""", (run_id,)).fetchall()
        after_calls, after_attestations = nexus_counts(db)
    reviewer_after = getattr(api.state, "goal_recommendation_reviewer", None)
    readback = {
        "source": "fixture",  # A separate approved isolated runner must certify the signed-in journey.
        "profile": "frozen_sla", "run": evidence_run,
        "selftest_switches": [key for key, value in os.environ.items()
                              if key.startswith("JOURNEY_SELFTEST_") and value],
        "sla_scope": {
            "objective_id": oid, "statement": prepared["objective"], "metric_key": prepared["metric_key"],
            "revision_id": prepared["revision_id"], "executed_revision_id": linked["revision_id"],
            "environment_id": prepared["environment_id"], "executed_environment_id": linked["environment_id"],
            "plan_unchanged": prepared == sla_plan_snapshot(),
            "eligible_writes": [list(v) for v in sorted(eligible_writes)],
            "selected_write": [linked["play_key"], rc["action"]],
        },
        "nexus": {
            "reviewer_mode": "not_configured" if reviewer_before is reviewer_after is None else "configured",
            "model_calls": after_calls, "attestations": after_attestations,
        },
        "approvals": evidence_approvals, "handoffs": evidence_handoffs,
        **before_replay, "replay": after_replay, "recovery": recovery,
    }
    if readback_path := os.environ.get("JOURNEY_READBACK"):
        Path(readback_path).write_text(json.dumps(readback, indent=2, default=str))
    verdict = evaluate(readback)
    log.append({"checkpoint_9b_sla_verdict": verdict})
    failed = verdict["failed"]
    if failed or verdict["diagnostic_substitutes"]["parts"]:
        finish(f"FIRST_BREAK: 9b frozen SLA evidence failed: {failed or verdict['diagnostic_substitutes']['parts']}", 2)
    finish(f"SCENARIO PASS ({recovery['scenario']}, {settlement}): frozen SLA and recovery evidence passed. "
           "Nexus N/A (one option; reviewer not configured). This driver verdict is not M1 certification.", 0)
if not c9b or c9b["creditedReceipts_diagnostic"] != 0 or c9b["attributedToObjective"] or any(d["state"] == "VERIFIED SUCCESS" for d in decisions):
    finish(f"FIRST_BREAK: 9b insufficient evidence produced credit: {c9b}", 2)
finish(f"UNCERTAIN: 9b insufficient evidence stays uncredited (closed without credit="
       f"{c9b.get('measurementsClosedWithoutCredit')}, awaiting={c9b.get('measurementsAwaitingVerification')})", 3)
