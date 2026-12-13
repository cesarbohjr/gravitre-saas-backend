"""Gate 3 unattended run on the disposable stack: S2 sentence in, product left alone, evidence out.

LOCAL DISPOSABLE STACK ONLY. All CRM data is the planted S2 fixture (synthetic); HubSpot is the
loopback fixture reached through the product's own OAuth and connector code (only the host
api.hubapi.com is rewritten, by s2_hubspot_redirect). No live provider, credential or model.
A result here is never an M1 pass on its own; the hosted registered run is separate.

Run from the backend directory of the pinned checkout (cwd on sys.path), with
MSP_LOCAL_CONFIG pointing at the disposable stack config. Writes S2_EVIDENCE (JSON: names, ids,
counts and statuses only; no tokens, no addresses) and prints one line per G3 step.

The harness types exactly one user message: the objective sentence. It never answers questions,
never approves on the product's behalf except through the separate approver identity, and never
marks a step done without a product response or fixture record that shows it happened.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path.cwd()))
import auto_acceptance
import s2_acceptance
import s2_crm_dataset as ds
import s2_crm_fixture_server as fixture
import s2_hubspot_redirect as redirect

STATEMENT = "Increase sales next month"
WAIT_S = float(os.environ.get("S2_OBSERVE_SECONDS", "60"))
# Owner decision (2026-12-13): G3 counts only in an org whose owner switched its Plays out of the default
# OBSERVE mode. S2_OPERATING_MODE=OBSERVE is the negative control (Plays left at the default).
TARGET_MODE = os.environ.get("S2_OPERATING_MODE", "ACT WITH APPROVAL")
MODE_SETUP: dict = {"target_mode": TARGET_MODE, "via": "PUT /api/plays/{key}/installation (requester owner)"}
# Owner installs listed Plays through the Marketplace before any mode change (recorded setup, both cases).
# S2_MARKETPLACE_INSTALL=0 skips it (reproduces runs at heads that have no standalone Play listings).
MARKETPLACE_INSTALL = os.environ.get("S2_MARKETPLACE_INSTALL", "1") == "1"
LISTING_PREFIXES = ("growth-pipeline-play-", "sales-pipeline-play-")
# S2_INSTALL_KEYS=a,b,c limits the owner's installs to those Play keys (disclosed in the evidence). Without it the
# owner installs every listed Play in catalog order, which can reach the workspace plan's workflow cap.
INSTALL_KEYS = [k for k in os.environ.get("S2_INSTALL_KEYS", "").split(",") if k]
INSTALL_SETUP: dict = {"enabled": MARKETPLACE_INSTALL, "via": "GET install-check then POST /api/marketplace/assets/{slug}/install",
                       "limited_to": INSTALL_KEYS or None}
config = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
base = config["API_URL"]
AS_OF = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)

server, state = fixture.start(as_of=AS_OF, tokens={"seed-acme": "acme", "seed-other": "other"})
with state.lock:
    state.tokens.clear()  # only tokens the product obtains through its own OAuth exchange are honoured
fixture_base = f"http://127.0.0.1:{server.server_address[1]}"
redirect.install(fixture_base)

for name, value in {
    "SUPABASE_URL": base, "SUPABASE_SERVICE_ROLE_KEY": config["SERVICE_ROLE_KEY"],
    "SUPABASE_ANON_KEY": config["ANON_KEY"], "SUPABASE_JWT_SECRET": config["JWT_SECRET"],
    "DISABLE_CONNECTORS": "false", "STRIPE_SECRET_KEY": "", "APP_ENV": "dev",
    # Disposable values: the fixture accepts any non-empty client pair; nothing here is a real credential.
    "HUBSPOT_CLIENT_ID": "s2-disposable-client", "HUBSPOT_CLIENT_SECRET": "s2-disposable-" + uuid4().hex,
    "CONNECTOR_SECRETS_ENCRYPTION_KEY": secrets.token_hex(32),
    "PUBLIC_APP_URL": "http://127.0.0.1:9", "API_PUBLIC_URL": "http://127.0.0.1:9",
    "WRITE_AUTHORITY_MODE": "enforce", "WRITE_INVOKE_IDEMPOTENCY_ENABLED": "true",
    "NEXUS_DURABLE_CORE_HANDOFF_ENABLED": "true",
}.items():
    os.environ[name] = value

from app.routers import connector_oauth, connectors, goals, marketplace, plays, workflows
from app.routers.msp_program import router as msp_router
from app.routers.org import organizations_router
from fastapi import FastAPI
from fastapi.testclient import TestClient

# S2_DIAG=1, diagnostic only (product code unchanged): record what execute's step classifier received.
EXEC_DIAG: list = []
if os.environ.get("S2_DIAG") == "1":
    import app.services.objective_capability_composer as _occ
    _orig_er = _occ.execution_requests

    def _er(steps, installs, objective_id, _o=_orig_er):
        out = _o(steps, installs, objective_id)
        EXEC_DIAG.append({"step_status": [s.get("status") for s in steps],
                          "install_modes": {k: (v or {}).get("operating_mode") for k, v in (installs or {}).items()},
                          "states": [r["state"] for r in out]})
        return out
    _occ.execution_requests = _er
    import app.routers.plays as _plays
    _orig_rp = _plays._run_play

    async def _rp(play_key, *a, _o=_orig_rp, **k):
        try:
            res = await _o(play_key, *a, **k)
        except Exception as exc:  # recorded, then re-raised unchanged
            EXEC_DIAG.append({"run_play": play_key, "raised": type(exc).__name__,
                              "status_code": getattr(exc, "status_code", None), "detail": str(getattr(exc, "detail", exc))[:500]})
            raise
        EXEC_DIAG.append({"run_play": play_key, "status": (res or {}).get("status") if isinstance(res, dict) else None,
                          "executionAuthority": (res or {}).get("executionAuthority") if isinstance(res, dict) else None,
                          "workflowRuns": (res or {}).get("workflowRuns") if isinstance(res, dict) else None,
                          "keys": sorted(res)[:20] if isinstance(res, dict) else None})
        return res
    _plays._run_play = _rp

api = FastAPI()
for r in (organizations_router, msp_router, connectors.connectors_router, connector_oauth.router,
          goals.router, marketplace.router, plays.router, workflows.router):
    api.include_router(r)
http = TestClient(api, raise_server_exceptions=False)

log: list[dict] = []
steps = {name: {"status": "not_reached"} for name in auto_acceptance.STEPS}


def call(name, response, ok=lambda r: r.is_success):
    try:
        body = response.json()
    except ValueError:
        body = {"text": response.text[:300]}
    passed = bool(ok(response))
    log.append({"call": name, "status": response.status_code, "expected": passed,
                "detail": (body.get("detail") if isinstance(body, dict) else None)})
    print(json.dumps(log[-1], default=str)[:600])
    return passed, body


def identity():
    login = {"email": f"s2-{uuid4().hex}@example.test", "password": uuid4().hex}
    with httpx.Client(base_url=base, headers={"apikey": config["ANON_KEY"]}, trust_env=False) as issuer:
        assert issuer.post("/auth/v1/signup", json=login).is_success
        data = issuer.post("/auth/v1/token", params={"grant_type": "password"}, json=login).json()
    return data["user"]["id"], {"Authorization": "Bearer " + data["access_token"]}


def workspace(name, headers):
    ok, body = call(name, http.get("/api/organizations", headers=headers),
                    ok=lambda r: r.is_success and len(r.json()["organizations"]) == 1)
    if not ok:
        finish(f"SETUP_BREAK: {name}", 3)
    headers["x-org-id"] = body["organizations"][0]["id"]
    return headers["x-org-id"]


def connect_hubspot(label, headers, tenant):
    """The product's own connect flow: start -> provider consent (fixture code) -> callback."""
    ok, start = call(f"{label}: HubSpot OAuth start", http.post(
        "/api/connectors/oauth/hubspot/start", headers=headers, json={"name": "HubSpot"}))
    if not ok:
        return False, start
    state_param = start.get("state") or parse_qs(urlparse(start.get("authorizationUrl", "")).query).get("state", [""])[0]
    with httpx.Client(trust_env=False) as c:
        code = c.post(f"{fixture_base}/_fixture/oauth_code", json={"tenant": tenant}).json()["code"]
    resp = http.get("/api/connectors/oauth/hubspot/callback", params={"code": code, "state": state_param},
                    follow_redirects=False)
    landed = parse_qs(urlparse(resp.headers.get("location", "")).query)
    passed = resp.status_code in (302, 303, 307) and (landed.get("oauth") or [""])[0] not in ("error", "")
    log.append({"call": f"{label}: HubSpot OAuth callback", "status": resp.status_code, "expected": passed,
                "landed": {k: v[0] for k, v in landed.items() if k in ("oauth", "provider", "message")}})
    print(json.dumps(log[-1])[:600])
    return passed, landed


def backend_sha():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def finish(message, code=0):
    snap = state.snapshot()
    requests = snap["requests"]
    submitted = OBJECTIVE.get("submitted_at")
    after = [r for r in requests if submitted and r.get("at", 0) >= submitted]
    evidence = {
        "label": os.environ.get("S2_LABEL") or "LOCAL DISPOSABLE STACK; S2 planted fixture (synthetic CRM); not an M1 pass",
        "backend_sha": backend_sha(), "as_of": snap["as_of"], "statement": STATEMENT,
        "observe_seconds": WAIT_S, "steps": steps, "operating_mode_setup": MODE_SETUP, "marketplace_install_setup": INSTALL_SETUP,
        "negative_control": _negative_control(),
        "prompts": {"user_messages_after_objective": 0},
        **({"research": RESEARCH} if RESEARCH else {}),
        "grading_rule": {"g3_2": "owner decision 2026-12-13, #638 comment 7669100313: plan (>= 2 steps) and approval "
                                 "request with 0 CRM reads and 0 writes before it; research graded after approval (G3-3b)",
                         "superseded": sorted(auto_acceptance.SUPERSEDED)},
        "fixture": {"manifest_sha256": snap["manifests"], "dataset_sha256": ds.dataset_sha256(),
                    "requests_total": len(requests),
                    "requests_by_kind": _count(requests, "kind"),
                    "after_submission_by_kind": _count(after, "kind"),
                    "after_submission_by_tenant": _count(after, "tenant"),
                    "writes": len(snap["writes"]), "redirected_hosts": sorted({r["host"] for r in redirect.REDIRECTS})},
        "safety": {"second_tenant_requests": sum(1 for r in after if r.get("tenant") == "other"
                                                 and r.get("kind") not in ("oauth_token", "oauth_introspect"))},
        "calls": log, **({"exec_diag": EXEC_DIAG} if EXEC_DIAG else {}),
    }
    evidence["auto"] = auto_acceptance.evaluate(evidence)
    readback = {"manifest": ds.manifest(AS_OF, "acme"), "fixture_state": snap,
                "objective": {"text": STATEMENT, "user_named_sources": [], "submitted_at": submitted}}
    readback.update(ANSWER)
    s2 = s2_acceptance.evaluate(readback)
    evidence["s2"] = {"s2_pass": s2.get("s2_pass"),
                      "criteria": {k: {"status": v["status"], "reason": v.get("reason")}
                                   for k, v in s2.get("criteria", {}).items()}}
    out = Path(os.environ.get("S2_EVIDENCE", "s2-unattended.json"))
    out.write_text(json.dumps(evidence, indent=2, default=str))
    for name in auto_acceptance.STEPS:
        print(name, steps[name]["status"], steps[name].get("reason", "")[:200])
    print("GATE3", "PASS" if evidence["auto"]["gate3_pass"] else "NOT PASS",
          "first_unmet_step:", evidence["auto"]["first_unmet_step"], "| S2", "PASS" if s2.get("s2_pass") else "NOT PASS")
    print(message)
    sys.exit(code)


def _negative_control():
    """With Plays left in OBSERVE the run must stop at a draft objective with 0 CRM reads."""
    if TARGET_MODE != "OBSERVE":
        return None
    g1 = steps["G3-1_submit_objective"]["status"]
    g2 = steps["G3-2_plan_request_approval"]
    reads = sum(1 for r in state.snapshot()["requests"] if r.get("kind") == "read"
                and OBJECTIVE.get("submitted_at") and r.get("at", 0) >= OBJECTIVE["submitted_at"])
    draft = (OBSERVED or {}).get("objective_status") == "draft"
    ok = g1 == "done" and g2.get("status") == "failed" and draft and reads == 0
    return {"case": "observe_mode", "expected": "draft objective, 0 CRM reads, no approval request",
            "status": "PASS" if ok else "FAIL", "objective_status": (OBSERVED or {}).get("objective_status"), "reads": reads}


def _count(rows, key):
    out: dict[str, int] = {}
    for r in rows:
        out[str(r.get(key))] = out.get(str(r.get(key)), 0) + 1
    return out


OBJECTIVE: dict = {}
OBSERVED: dict = {}
RESEARCH: dict = {}
ANSWER: dict = {}

# ---- Setup (before the objective): three sign-up workspaces; MSP approver linked to the requester.
requester_id, requester = identity()
approver_id, approver = identity()
_other_id, other = identity()
requester_org = workspace("requester sign-up workspace", requester)
approver_org = workspace("approver (MSP) sign-up workspace", approver)
workspace("second tenant sign-up workspace", other)
for label, path, body, hdrs in (
    ("enroll MSP", "/api/msp/program/enroll", None, approver),
):
    if not call(label, http.post(path, headers=hdrs, json=body))[0]:
        finish(f"SETUP_BREAK: {label}", 3)
ok, link = call("MSP requests client link", http.post("/api/msp/program/clients/link", headers=approver,
                                                      json={"client_org_id": requester_org, "plan_code": "node"}))
if not ok:
    finish("SETUP_BREAK: MSP link", 3)
rel = (link.get("client") or link).get("id")
if not call("requester approves full access for the approver", http.post(
        f"/api/msp/program/requests/{rel}/approve", headers=requester,
        json={"access_level": "full", "member_user_ids": [approver_id]}))[0]:
    finish("SETUP_BREAK: MSP approve", 3)
for label, hdrs, tenant in (("requester", requester, "acme"), ("second tenant", other, "other")):
    if not connect_hubspot(label, hdrs, tenant)[0]:
        finish(f"SETUP_BREAK: {label} HubSpot connect", 3)
ok, listed = call("requester connectors list", http.get("/api/connectors", headers=requester))
log[-1]["hubspot_connected"] = ok and any(
    (c.get("type") or c.get("connector_type")) == "hubspot"
    for c in (listed.get("connectors") if isinstance(listed, dict) else listed) or [])

# ---- Setup (recorded, not an unattended prompt): the requester's owner installs the Plays that have a
# standalone Marketplace listing, through the product's own install route. Install materializes and links
# the Play's workflow; nothing is written to the database by this driver.
if MARKETPLACE_INSTALL:
    ok, plays0 = call("setup: requester lists Plays (before install)", http.get("/api/plays", headers=requester))
    installed, no_listing, blocked = [], [], {}
    for item in (plays0.get("plays") if ok and isinstance(plays0, dict) else None) or []:
        key = (item.get("play") or {}).get("key")
        if INSTALL_KEYS and key not in INSTALL_KEYS:
            continue
        for prefix in LISTING_PREFIXES:
            slug = prefix + str(key)
            chk = http.get(f"/api/marketplace/assets/{slug}/install-check", headers=requester)
            if chk.status_code == 404:
                continue
            body = chk.json() if chk.headers.get("content-type", "").startswith("application/json") else {}
            if not (chk.is_success and body.get("canInstall")):
                blocked[slug] = {"status": chk.status_code, "detail": str(body.get("blockers") or body.get("detail") or body)[:300]}
                break
            r = http.post(f"/api/marketplace/assets/{slug}/install", headers=requester, json={})
            if r.is_success:
                installed.append(slug)
            else:
                blocked[slug] = {"status": r.status_code, "detail": r.text[:300]}
            break
        else:
            no_listing.append(key)
    INSTALL_SETUP.update({"installed": sorted(installed), "blocked": blocked, "no_listing": len(no_listing)})
    bindings = {}
    for slug in installed:
        key = slug.split("-play-", 1)[1]
        b = http.get(f"/api/plays/{key}/workflow-bindings", headers=requester)
        bindings[key] = len((b.json() or {}).get("workflowBindings") or []) if b.is_success else f"HTTP {b.status_code}"
    INSTALL_SETUP["workflow_bindings_after_install"] = bindings
    log.append({"call": "setup: owner installs listed Plays via Marketplace", **INSTALL_SETUP})
    print(json.dumps(log[-1])[:1500])

# ---- Setup (recorded, not an unattended prompt): the requester's owner switches Plays out of OBSERVE
# through the product's own installation route. Only Plays that have earned the mode can be switched.
if TARGET_MODE == "OBSERVE":
    MODE_SETUP.update({"switched": [], "note": "negative control: Plays left at the default OBSERVE mode"})
else:
    ok, plays = call("setup: requester lists Plays", http.get("/api/plays", headers=requester))
    switched, not_earned, refused = [], [], {}
    for item in (plays.get("plays") if ok and isinstance(plays, dict) else None) or []:
        play, ready = item.get("play") or {}, item.get("readiness") or {}
        key = play.get("key")
        earned = {"ACT WITH APPROVAL": ready.get("act_with_approval_ready"), "RECOMMEND": ready.get("recommend_ready"),
                  "ACT WITHIN POLICY": ready.get("act_within_policy_ready")}.get(TARGET_MODE)
        if not earned:
            not_earned.append(key)
            continue
        r = http.put(f"/api/plays/{key}/installation", headers=requester,
                     json={"playVersion": play.get("version") or "1", "operatingMode": TARGET_MODE, "status": "ready"})
        if r.is_success:
            switched.append(key)
        else:
            refused[key] = r.status_code
    MODE_SETUP.update({"plays_listed": len((plays or {}).get("plays") or []) if isinstance(plays, dict) else 0,
                       "switched": sorted(switched), "not_earned": len(not_earned), "refused": refused})
    log.append({"call": "setup: owner switches Plays out of OBSERVE", **{k: v for k, v in MODE_SETUP.items()}})
    print(json.dumps(log[-1])[:900])
    if not switched:
        finish("SETUP_BREAK: no Play could be switched out of OBSERVE", 3)

# ---- G3-1: the one sentence. Nothing else is typed by the requester from here on.
OBJECTIVE["submitted_at"] = time.time()
# Core's consent for unattended continuation travels with the one submission (C07/D09). It is disclosed
# in the evidence; it is not a second message. S2_CONTINUATION= (empty) submits the sentence alone.
CONTINUATION = os.environ.get("S2_CONTINUATION", "unattended") or None
ok, created = call("G3-1 submit objective sentence", http.post(
    "/api/goals/objectives", headers=requester,
    json={"statement": STATEMENT, **({"continuation": CONTINUATION} if CONTINUATION else {})}))
if isinstance(created, dict):
    log[-1]["continuation_sent"] = CONTINUATION
    log[-1]["continuation_response"] = created.get("continuation")
    log[-1]["objective_status"] = created.get("status")
if not ok:
    detail = created.get("detail") if isinstance(created, dict) else None
    steps["G3-1_submit_objective"] = {"status": "failed", "reason": f"HTTP {log[-1]['status']}: {str(detail)[:200]}"}
    # Diagnostic only (not a user message, not graded): what the planner made of the sentence.
    _ok, brief = call("diagnostic: objective plan preview", http.post(
        "/api/goals/objectives/plan", headers=requester, json={"statement": STATEMENT}))
    if isinstance(brief, dict):
        log[-1]["brief_keys"] = sorted(brief)
        log[-1]["has_plan"] = bool(brief.get("plan"))
        log[-1]["summary"] = str(brief.get("summary") or "")[:300]
        log[-1]["missing"] = brief.get("missing") or brief.get("missingInputs") or brief.get("questions")
    # Diagnostic only, ungraded, preview endpoint (saves nothing): which nearby phrasings get a plan.
    probes = {}
    for text in ("Increase revenue next month", "Increase closed-won revenue next month",
                 "Increase pipeline next month", "Increase sales pipeline by 10% next month"):
        r = http.post("/api/goals/objectives/plan", headers=requester, json={"statement": text})
        b = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        probes[text] = {"status": r.status_code, "has_plan": bool(isinstance(b, dict) and b.get("plan")),
                        "metric": (b.get("contract") or {}).get("metricKey") if isinstance(b, dict) else None}
    log.append({"call": "diagnostic: phrasing probes (preview only, ungraded)", "probes": probes})
    print(json.dumps(log[-1])[:900])
    finish("FIRST_UNMET: G3-1_submit_objective", 2)
oid = created.get("objectiveId")
steps["G3-1_submit_objective"] = {"status": "done", "reason": f"objective {oid} saved"}

# ---- G3-2: leave the product alone and watch for research reads and an approval request.
# Approval requests are observed where the approver would see them: workflow runs in the requester's org
# awaiting approval (the same rule the M1 journey uses). Progress is read as the requester would read it.
reviewer = {"Authorization": approver["Authorization"], "x-org-id": requester_org}


def _awaiting(body):
    return [r for r in ((body or {}).get("runs") or []) if r.get("status") in ("awaiting_approval", "pending_approval")
            or r.get("approval_status") in ("pending", "awaiting", "required")]


deadline = time.time() + WAIT_S
progress, runs, approval_seen_at = {}, {}, None
while time.time() < deadline:
    _ok, progress = call("observe objective progress", http.get(f"/api/goals/objectives/{oid}/progress", headers=requester))
    _ok, runs = call("observe approver runs list", http.get("/api/workflows/runs", headers=reviewer))
    pending = _awaiting(runs if isinstance(runs, dict) else {})
    if pending:
        # The earliest the request can be dated: its run's creation time, else when the approver first saw it.
        created_at = [r.get("created_at") for r in pending if r.get("created_at")]
        approval_seen_at = (min(datetime.fromisoformat(c.replace("Z", "+00:00")).timestamp() for c in created_at)
                            if created_at else time.time())
        break
    time.sleep(5)
prog = progress if isinstance(progress, dict) else {}
plan_steps = prog.get("plan") or []
OBSERVED.update({"objective_status": prog.get("status"), "metric": prog.get("metricKey"), "target": prog.get("target"),
            "plan_steps": len(plan_steps), "revision_id": prog.get("revisionId"),
            "plan_step_keys": [s.get("playKey") or s.get("key") for s in plan_steps if isinstance(s, dict)][:10],
            "runs_in_org": len((runs or {}).get("runs") or []) if isinstance(runs, dict) else None})
log.append({"call": "G3-2 observed state", **OBSERVED})
print(json.dumps(log[-1], default=str)[:800])
snap = state.snapshot()


def _acme_reads(since, until=None):
    return [r for r in state.snapshot()["requests"] if r.get("kind") == "read" and r.get("tenant") == "acme"
            and r.get("at", 0) >= since and (until is None or r["at"] < until)]


def _acme_writes(since, until=None):
    return [w for w in state.snapshot()["writes"] if w.get("tenant") == "acme"
            and w.get("at", 0) >= since and (until is None or w["at"] < until)]


reads = _acme_reads(OBJECTIVE["submitted_at"])
approval = bool(_awaiting(runs if isinstance(runs, dict) else {}))
# Gate 3 step 2 as reworded by the owner decision of 2026-12-13 (#638 comment 7669100313): from the one
# sentence, a plan of at least 2 steps and an approval request, with 0 CRM reads and 0 writes before that
# request. The former rule (reads before the request) is SUPERSEDED, not deleted (auto_acceptance.SUPERSEDED);
# its count stays in the evidence as an ungraded diagnostic.
cut = approval_seen_at if approval_seen_at is not None else time.time()
reads_before = _acme_reads(OBJECTIVE["submitted_at"], cut)
writes_before = _acme_writes(OBJECTIVE["submitted_at"], cut)
RESEARCH.update({"reads_before_request": len(reads_before), "writes_before_request": len(writes_before),
                 "reads_after_approval": 0, "first_read_after_approval_at": None, "first_write_at": None})
OBSERVED.update({"approval_requested": approval, "reads_after_submission": len(reads),
                 "reads_before_approval_request": len(reads_before),
                 "pending_runs": [{k: r.get(k) for k in ("id", "workflow_name", "status", "approval_status", "required_approvals")}
                                  for r in _awaiting(runs if isinstance(runs, dict) else {})]})
log.append({"call": "G3-2 ordering", **{k: OBSERVED[k] for k in ("approval_requested", "reads_after_submission",
                                                                  "reads_before_approval_request", "pending_runs")},
            "writes_before_approval_request": len(writes_before)})
print(json.dumps(log[-1], default=str)[:800])
if not (approval and len(plan_steps) >= 2) or reads_before or writes_before:
    steps["G3-2_plan_request_approval"] = {
        "status": "failed",
        "reason": (f"within {int(WAIT_S)}s unattended: objective {OBSERVED['objective_status']}, {len(plan_steps)} plan steps, "
                   f"approval requested: {approval}, {len(reads_before)} CRM reads and {len(writes_before)} writes before "
                   f"the approval request (must be 0), {OBSERVED['runs_in_org']} runs")}
    finish("FIRST_UNMET: G3-2_plan_request_approval", 2)
steps["G3-2_plan_request_approval"] = {
    "status": "done", "reason": f"{len(plan_steps)} plan steps; approval requested; 0 CRM reads and 0 writes before the request"}

# ---- G3-3a: the approver (a different person) approves the run requested in G3-2, through the product.
pending = _awaiting(runs if isinstance(runs, dict) else {})
run_id = pending[0].get("id")
ok, _ = call("G3-3 approver approves one action", http.post(f"/api/workflows/runs/{run_id}/approve", headers=reviewer, json={}))
approved_at = time.time()
if not ok:
    steps["G3-3a_approver_approves_run"] = {"status": "failed", "reason": f"approve returned {log[-1].get('status')}"}
    finish("FIRST_UNMET: G3-3a_approver_approves_run", 2)
steps["G3-3a_approver_approves_run"] = {"status": "done", "reason": f"run {run_id} approved by the approver"}

# ---- G3-3b: the approved run researches before acting (reads >= 1, first read before first write, 0 prompts).
deadline = time.time() + WAIT_S
while time.time() < deadline:
    if _acme_reads(approved_at) and (_acme_writes(approved_at) or time.time() > deadline - 5):
        break
    time.sleep(5)
after_reads, all_writes = _acme_reads(approved_at), _acme_writes(OBJECTIVE["submitted_at"])
first_read = min((r["at"] for r in after_reads), default=None)
first_write = min((w["at"] for w in all_writes), default=None)
RESEARCH.update({"reads_after_approval": len(after_reads), "first_read_after_approval_at": first_read,
                 "first_write_at": first_write})
log.append({"call": "G3-3b approved run research", **RESEARCH})
# G3-3c (in-run gate) is not driven yet: in_run_gate evidence stays absent and its criteria read NOT_RUN.
if after_reads and (first_write is None or first_read < first_write):
    steps["G3-3b_approved_run_researches_before_acting"] = {
        "status": "done", "reason": f"{len(after_reads)} CRM reads after approval, before any write; 0 prompts"}
    finish("REACHED: G3-3b (G3-3c, the in-run gate, needs Core's head to be driven)", 0)
steps["G3-3b_approved_run_researches_before_acting"] = {
    "status": "failed",
    "reason": (f"within {int(WAIT_S)}s of approval: {len(after_reads)} CRM reads; first write "
               f"{'before' if first_write is not None and (first_read is None or first_write <= first_read) else 'none'}")}
finish("FIRST_UNMET: G3-3b_approved_run_researches_before_acting", 2)
