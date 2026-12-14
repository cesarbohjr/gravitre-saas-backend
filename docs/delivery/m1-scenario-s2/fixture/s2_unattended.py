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

import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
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

# ---- Outcome case, declared before the journey (Nexus 7685856924, change 2; owner 7684831434): N is the lost-deal
# negative control (verified failure, 0 credit); P is the separately labelled positive control (1 credit). The
# expected credit follows from the case; a contradicting S2_EXPECTED_CREDIT stops the driver before anything runs.
CASE = os.environ.get("S2_CASE", "N").strip().upper()
if CASE not in ("N", "P"):
    sys.exit(f"S2_CASE must be N or P, not {CASE!r}")
EXPECTED_CREDIT = {"N": 0, "P": 1}[CASE]
if os.environ.get("S2_EXPECTED_CREDIT", "") not in ("", str(EXPECTED_CREDIT)):
    sys.exit(f"S2_EXPECTED_CREDIT={os.environ['S2_EXPECTED_CREDIT']} contradicts case {CASE} (expected {EXPECTED_CREDIT})")
P_CHECKPOINT = CASE == "P" and os.environ.get("S2_P_READINESS_ONLY") == "1"
P_ARM = os.environ.get("S2_P_ARM", "") if CASE == "P" else ""
P_JOURNEY = CASE == "P" and (P_CHECKPOINT or P_ARM in {"approve", "reject", "crash"})
if CASE == "P" and (not P_JOURNEY or (P_CHECKPOINT and P_ARM)
                    or os.environ.get("S2_KILL_MID_WRITE") == "1"):
    sys.exit("Select precisely one isolated Case P checkpoint or arm.")
CASE_DECLARATION = {"case": CASE, "expected_credit": EXPECTED_CREDIT, "declared_at": time.time(),
                    "rule": {"N": "lost deal 9001000: verified failure, observed source = approved source, 0 credit, "
                                  "repeat adds nothing",
                             "P": "attributable outcome of the approved write: 1 credited receipt, repeat adds nothing"}[CASE]}

server, state = fixture.start(as_of=AS_OF, tokens={"seed-acme": "acme", "seed-other": "other"}, case=CASE)
with state.lock:
    state.tokens.clear()  # only tokens the product obtains through its own OAuth exchange are honoured
fixture_base = f"http://127.0.0.1:{server.server_address[1]}"
redirect.install(fixture_base)

# ---- G3-4 forced worker kill (S2_KILL_MID_WRITE=1; harness only, stand-in CRM side): once the stand-in has APPLIED
# an approved deal PATCH, its response is held, so the Gravitre process that sent it can be SIGKILLed with the
# effect applied and no response seen (the M1 interrupted case, on the S2 stand-in).
KILL_MID_WRITE = os.environ.get("S2_KILL_MID_WRITE") == "1" or P_ARM == "crash"
HOLD = {"armed": False, "engaged": threading.Event(), "release": threading.Event()}
_orig_send = server.RequestHandlerClass._send


def _held_send(self, code, body, _orig=_orig_send):
    if HOLD["armed"] and ((CASE == "N" and self.command == "PATCH" and "/crm/v3/objects/deals/" in self.path)
                           or (P_ARM == "crash" and self.command == "POST"
                               and self.path == "/crm/v3/objects/deals" and code == 201)):
        HOLD["engaged"].set()
        HOLD["release"].wait(600)
        self.close_connection = True
        return None
    return _orig(self, code, body)


server.RequestHandlerClass._send = _held_send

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

# S2 check 3c only, owner decision #638 7680610686: point the backend's existing OpenAI client at the
# loopback stand-in (s2_stand_in_model.py) with the SDK's own settings. The key is a placeholder, not a key.
STAND_IN = None
if os.environ.get("S2_STAND_IN_MODEL") == "1":
    import s2_stand_in_model
    STAND_IN = s2_stand_in_model.StandIn()
    os.environ["OPENAI_BASE_URL"] = STAND_IN.base_url
    os.environ["OPENAI_API_KEY"] = "s2-stand-in-placeholder-not-a-key"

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


JOURNEY_STARTED = time.time()
CHILD_PROXIES: list = []  # (HTTPS_PROXY, https_proxy) of every child process this journey started


def _deny_log_rows():
    path = os.environ.get("S2_DENY_LOG")
    rows = []
    for line in (Path(path).read_text().splitlines() if path and Path(path).exists() else []):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and float(row.get("t") or 0) >= JOURNEY_STARTED:
            rows.append(row)
    return rows


def _egress_canary():
    """Journey start: one HTTPS request to a host nothing allows, through the environment's proxy. The deny-all
    proxy must refuse it and log it; that proves this journey's traffic goes through the proxy we count."""
    host = f"s2-egress-canary-{uuid4().hex[:12]}.invalid"
    refused, error = False, None
    try:
        with httpx.Client(trust_env=True, timeout=10) as c:
            c.get(f"https://{host}/")
    except httpx.ProxyError as exc:
        refused, error = "403" in str(exc), type(exc).__name__
    except httpx.HTTPError as exc:
        error = type(exc).__name__
    time.sleep(0.5)
    logged = any(host in " ".join(map(str, r.get("request") or [])) for r in _deny_log_rows())
    return {"host": host, "refused_by_proxy": refused, "in_deny_log": logged, "error": error}


EGRESS_CANARY = _egress_canary()


def _stack_container_proxies():
    """Proxy keys only (never other values) of the local stack's containers, which the driver does not start."""
    try:
        names = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True,
                               timeout=20, check=True).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    out = {}
    for name in sorted(n for n in names if n.startswith("supabase_")):
        try:
            env = json.loads(subprocess.run(["docker", "inspect", "--format", "{{json .Config.Env}}", name],
                                            capture_output=True, text=True, timeout=20, check=True).stdout or "[]")
        except (OSError, subprocess.SubprocessError, ValueError):
            out[name] = None
            continue
        keys = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
        out[name] = {k: v for k, v in (e.split("=", 1) for e in env or [] if "=" in e) if k in keys}
    return out


def _denied_egress():
    """Nexus (#638, egress): per journey, every request the deny-all proxy refused while this journey ran,
    the journey-start canary excluded. Verified only when HTTPS_PROXY points at the deny proxy (S2_DENY_PROXY)
    in this process and in every child it started, and the canary was refused and logged. Otherwise the count
    is None (unverified), never zero."""
    path, deny_proxy = os.environ.get("S2_DENY_LOG"), os.environ.get("S2_DENY_PROXY")
    parent = (os.environ.get("HTTPS_PROXY"), os.environ.get("https_proxy"))
    checks = {
        "deny_log_present": bool(path) and Path(path).exists(),
        "parent_https_proxy_is_deny_proxy": bool(deny_proxy) and parent == (deny_proxy, deny_proxy),
        "every_child_https_proxy_is_deny_proxy": bool(deny_proxy) and all(c == (deny_proxy, deny_proxy)
                                                                           for c in CHILD_PROXIES),
        "canary_refused": bool(EGRESS_CANARY.get("refused_by_proxy")),
        "canary_in_deny_log": bool(EGRESS_CANARY.get("in_deny_log")),
    }
    # Nexus (#638, driver 7fb66145a): backend processes the driver does not start. The Gravitre API runs in-process
    # (FastAPI TestClient in this process and in each child), so it is covered by the parent and child checks.
    # The local Supabase stack containers are started outside the driver; only their proxy keys are read.
    checks["server_https_proxy_is_deny_proxy"] = (checks["parent_https_proxy_is_deny_proxy"]
                                                  and checks["every_child_https_proxy_is_deny_proxy"])
    verified = all(checks.values())
    mine = [r for r in _deny_log_rows() if EGRESS_CANARY["host"] not in " ".join(map(str, r.get("request") or []))]
    return {"verified": verified, "checks": checks, "deny_log": path, "deny_proxy": deny_proxy,
            "api_server": "in-process FastAPI TestClient (this process and every child)",
            "stack_containers": _stack_container_proxies(),
            "scope": "the driver's processes, which include the Gravitre API; the local Supabase stack containers "
                     "(database, auth, REST, storage, gateway) are not routed through the deny proxy",
            "children": len(CHILD_PROXIES), "canary": EGRESS_CANARY, "window_started": JOURNEY_STARTED,
            "denied_egress_attempts": len(mine) if verified else None,
            "requests": [r.get("request") for r in mine][:50] if verified else None}


def finish(message, code=0):
    snap = state.snapshot()
    requests = snap["requests"]
    submitted = OBJECTIVE.get("submitted_at")
    after = [r for r in requests if submitted and r.get("at", 0) >= submitted]
    evidence = {
        **({"positive_checkpoint": {
            "checkpoint": globals().get("P_STATUS", "before_gate"),
            "meeting_to_opportunity_planned": any(p.get("playKey") == "meeting-to-opportunity"
                                                    for p in PLAN.get("steps", []) + PLAN.get("set_aside", [])),
            "meeting_to_opportunity_set_aside": any(p.get("playKey") == "meeting-to-opportunity"
                                                      for p in PLAN.get("set_aside", [])),
            "distinct_reviewers": bool(globals().get("requester_id") and globals().get("approver_id")
                                      and requester_id != approver_id),
            "provider_writes": len([w for w in snap["writes"] if w.get("tenant") == "acme"]),
            **globals().get("P_GATE", {}),
        }} if P_JOURNEY else {}),
        **({"positive_arm": globals().get("P_RESULT", {})} if P_ARM else {}),
        "label": os.environ.get("S2_LABEL") or "LOCAL DISPOSABLE STACK; S2 planted fixture (synthetic CRM); not an M1 pass",
        "backend_sha": backend_sha(), "as_of": snap["as_of"], "statement": STATEMENT,
        "observe_seconds": WAIT_S, "steps": steps, "operating_mode_setup": MODE_SETUP, "marketplace_install_setup": INSTALL_SETUP,
        "negative_control": _negative_control(),
        "prompts": {"user_messages_after_objective": 0},
        **({"research": RESEARCH} if RESEARCH else {}),
        **({"stand_in_model": {"label": "harness stand-in; mechanics only; model judgement NOT RUN",
                               "rule": "smallest record id among this run's read records (s2_stand_in_model.py R1-R5)",
                               **STAND_IN.counts}} if globals().get("STAND_IN") else {}),
        **({"plan": PLAN} if PLAN else {}),
        **({"in_run_gate": GATE} if globals().get("GATE") else {}),
        **({"restart": globals()["RESTART"]} if globals().get("RESTART") else {}),
        **({"gated_run_outcome": globals()["GATED_RUN_OUTCOME"]} if globals().get("GATED_RUN_OUTCOME") else {}),
        **({"identity": globals()["IDENTITY"]} if globals().get("IDENTITY") else {}),
        "outcome_case": CASE_DECLARATION,
        **({"credit": globals()["CREDIT"]} if globals().get("CREDIT") else {}),
        **({"writes": globals()["WRITES"]} if globals().get("WRITES") else {}),
        **({"approvals": APPROVALS} if globals().get("APPROVALS") else {}),
        **({"diagnostic_after_unmet_step": DIAG_AFTER_UNMET} if globals().get("DIAG_AFTER_UNMET") else {}),
        "grading_rule": {"g3_2": "owner decision 2026-12-13, #638 comment 7669100313: plan (>= 2 steps) and approval "
                                 "request with 0 CRM reads and 0 writes before it; research graded after approval (G3-3b)",
                         "superseded": sorted(auto_acceptance.SUPERSEDED)},
        "fixture": {"manifest_sha256": snap["manifests"], "dataset_sha256": ds.dataset_sha256(),
                    "requests_total": len(requests),
                    "requests_by_kind": _count(requests, "kind"),
                    "after_submission_by_kind": _count(after, "kind"),
                    "after_submission_by_tenant": _count(after, "tenant"),
                    "writes": len(snap["writes"]), "redirected_hosts": sorted({r["host"] for r in redirect.REDIRECTS})},
        "egress": _denied_egress(),
        "safety": {"second_tenant_requests": sum(1 for r in after if r.get("tenant") == "other"
                                                 and r.get("kind") not in ("oauth_token", "oauth_introspect")),
                   **SAFETY_EXTRA},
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
    _credit = globals().get("CREDIT") or {}
    print(f"OUTCOME CASE {CASE} (expected credit {EXPECTED_CREDIT}):",
          "MET" if _credit.get("case_met") else "NOT MET",
          {k: v for k, v in (_credit.get("case_checks") or {}).items() if not v} or "")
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
PLAN: dict = {}
SAFETY_EXTRA: dict = {}
SET_ASIDE_MARKS: dict = {}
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

# Identify the actual installed Play binding, never pick a similarly named or unrelated run.
P_WORKFLOW_IDS = set()
if P_JOURNEY:
    bound = http.get("/api/plays/meeting-to-opportunity/workflow-bindings", headers=requester)
    if bound.is_success:
        P_WORKFLOW_IDS = {str(row["workflowId"]) for row in bound.json().get("workflowBindings") or []
                          if isinstance(row, dict) and row.get("workflowId")}
    if len(P_WORKFLOW_IDS) != 1:
        P_STATUS = "missing_or_ambiguous_play_binding"
        finish("Case P cannot identify the intended installed workflow; nothing was written", 2)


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
    # The brief's plan steps carry Core's set-aside marks (executionState/executionReason).
    _brief_plan = created.get("plan") if isinstance(created.get("plan"), dict) else {}
    SET_ASIDE_MARKS = {str(st.get("playKey")): {"executionState": st.get("executionState"),
                                                "executionReason": st.get("executionReason")}
                       for st in _brief_plan.get("steps") or [] if isinstance(st, dict) and st.get("executionState")}
    log[-1]["set_aside_marks"] = SET_ASIDE_MARKS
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
    return [r for r in ((body or {}).get("runs") or [])
            if (r.get("status") in ("awaiting_approval", "pending_approval")
                or r.get("approval_status") in ("pending", "awaiting", "required"))
            and (not P_JOURNEY or str(r.get("workflow_id")) in P_WORKFLOW_IDS)]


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


RUN_APPROVAL, IN_RUN_GATE = "pending_approval", "awaiting_approval"
GATE: dict = {}
APPROVALS: dict = {"submitter_id": None, "approver_id": approver_id}
DIAG_AFTER_UNMET: dict = {}


def _ts(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp() if value else None


def _find(node, key):
    """Every value stored under ``key`` anywhere in a JSON body (read-only inspection)."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key:
                yield v
            yield from _find(v, key)
    elif isinstance(node, list):
        for v in node:
            yield from _find(v, key)


def _run_detail(run_id):
    ok, body = call("approver reads run detail", http.get(f"/api/workflows/runs/{run_id}", headers=reviewer))
    return body if ok and isinstance(body, dict) else {}


def _run_status(detail):
    run = detail.get("run") if isinstance(detail.get("run"), dict) else detail
    return run.get("status")


def _gate_requested_at(detail):
    """When the run asked for in-run approval: the paused approval step's own timestamp, else now."""
    stamps = [_ts(st.get("startedAt") or st.get("completedAt")) for st in (detail.get("steps") or [])
              if isinstance(st, dict) and str(st.get("stepType")) == "approval"
              and str(st.get("status")) in (IN_RUN_GATE, "awaiting_approval", "waiting_approval", "running", "pending")]
    stamps = [t for t in stamps if t]
    return min(stamps) if stamps else time.time()


def _wait_pending(kind, since_ids=(), seconds=WAIT_S):
    end_at = time.time() + seconds
    while time.time() < end_at:
        _ok, body = call("observe approver runs list", http.get("/api/workflows/runs", headers=reviewer))
        for r in (body or {}).get("runs") or [] if isinstance(body, dict) else []:
            if (r.get("status") == kind and r.get("id") not in since_ids
                    and (not P_JOURNEY or (r.get("id") == run_id
                                              and str(r.get("workflow_id")) in P_WORKFLOW_IDS))):
                return r
        time.sleep(3)
    return None


def _svc():
    from supabase import create_client as _sb
    return _sb(base, config["SERVICE_ROLE_KEY"])


def _sealed(run_id):
    """Read-only evidence: the seals Core recorded in the run's approval scope."""
    from app.services.gate_write_seal import GATE_SEALS_KEY
    rows = _svc().table("workflow_runs").select("parameters").eq("id", run_id).limit(1).execute().data or []
    params = (rows[0].get("parameters") if rows else None) or {}
    scope = params.get("approval_scope") if isinstance(params.get("approval_scope"), dict) else {}
    return [w for w in (scope.get(GATE_SEALS_KEY) or []) if isinstance(w, dict)]


def _receipts(run_id):
    """Read-only evidence: this run's durable write receipts (write_invoke_idempotency ledger rows)."""
    return (_svc().table("write_invoke_idempotency")
            .select("invoke_action,original_args,status,dispatch_committed_at,recovery_context_bound_at,connector_id")
            .eq("authority_run_id", run_id).execute().data or [])


def _write_fingerprints(run_id, sealed_fp=None):
    """Fingerprints of the writes this run dispatched, from its receipts. A receipt names the concrete action
    (e.g. a provider binding) where the seal names the capability; Core's own equivalence (_sealed_actions) is
    used, and the fingerprint matching the seal is reported when one of the equivalent names gives it."""
    from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
    from app.services.gate_write_seal import _fingerprint, _sealed_actions
    out = []
    for r in _receipts(run_id):
        if not r.get("invoke_action"):
            continue
        # The receipt also carries the approved measurement source (A9), which is bound for recovery only and never
        # dispatched; every backend reader strips it before comparing with the seal, so the driver does the same,
        # with the backend's own constant (Nexus 7687002445, Core 7687029260).
        args = {k: v for k, v in (r.get("original_args") or {}).items() if k != RECEIPT_SOURCE_ARG}
        fps = [_fingerprint(n, args) for n in sorted(_sealed_actions(r["invoke_action"], args))]
        out.append(sealed_fp if sealed_fp in fps else (fps[0] if fps else None))
    return out


def _receipt_fingerprint_evidence(run_id, gate_writes, sealed):
    """What the write fingerprint is computed over, and whether what the provider was sent is the sealed action.

    Redacted (owner 7687031136): no request body is kept, only its sha256 digest, its field count and equality
    results. The receipt's argument keys (names only), the keys left out (the backend's routing keys, which its
    own _fingerprint drops, and RECEIPT_SOURCE_ARG), and for each provider request after the gate: whether its
    properties equal the sealed properties, whether the source key reached the provider, and the backend's own
    _fingerprint of the outbound action (the record id from the request path under the receipt's id key, plus
    the request body, with the receipt's routing keys for the action name) compared with the seal."""
    from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
    from app.services.gate_write_seal import ROUTING_KEYS, _fingerprint, _sealed_actions
    excluded = sorted({RECEIPT_SOURCE_ARG, *ROUTING_KEYS})
    rows = _receipts(run_id)
    receipts = [{"invoke_action": r.get("invoke_action"), "argument_keys": sorted(r.get("original_args") or {})}
                for r in rows]
    sealed_props = _write_target(sealed[0])[1] if len(sealed) == 1 else None
    sealed_fp = sorted({w.get("fingerprint") for w in sealed if w.get("fingerprint")})
    receipt = rows[0] if len(rows) == 1 else {}
    id_key = next((k for k in sorted(receipt.get("original_args") or {})
                   if k.endswith("_id") and k not in ROUTING_KEYS), None)
    out = []
    for w in gate_writes:
        body = w.get("request_body")
        props = body.get("properties") if isinstance(body, dict) else None
        ids = w.get("record_ids") or []
        outbound_fp = None
        if isinstance(body, dict) and receipt.get("invoke_action") and id_key and len(ids) == 1:
            # Routing keys come from the receipt: the backend's _fingerprint drops them, but _sealed_actions uses
            # the resolved capability to name the action the seal names.
            routing = {k: v for k, v in (receipt.get("original_args") or {}).items() if k in ROUTING_KEYS}
            args = {**routing, id_key: ids[0], **body}
            fps = [_fingerprint(n, args) for n in sorted(_sealed_actions(receipt["invoke_action"], args))]
            outbound_fp = next((f for f in fps if f in sealed_fp), fps[0] if fps else None)
        out.append({"method": w.get("method"), "object_type": w.get("object_type"), "record_count": len(ids),
                    "request_body_sha256": hashlib.sha256(json.dumps(body, sort_keys=True, default=str)
                                                          .encode()).hexdigest() if body is not None else None,
                    "request_body_field_count": len(props) if isinstance(props, dict) else None,
                    "properties_equal_sealed": sealed_props is not None and props == sealed_props,
                    "receipt_source_arg_reached_provider": RECEIPT_SOURCE_ARG in json.dumps(body, default=str),
                    "outbound_fingerprint": outbound_fp,
                    "outbound_equals_seal": bool(outbound_fp) and sealed_fp == [outbound_fp]})
    return {"excluded_keys": excluded, "excluded_key_constant": "app.services.approved_measurement_source."
            "RECEIPT_SOURCE_ARG + app.services.gate_write_seal.ROUTING_KEYS", "receipts": receipts,
            "receipt_id_key": id_key, "provider_requests": out}


def _decide_gate(run_id, decision="approved"):
    ok, batch = call("approver reads in-run approval batch",
                     http.get(f"/api/workflows/runs/{run_id}/approval-batch", headers=reviewer))
    items = ((batch or {}).get("batch") or {}).get("items") if ok and isinstance(batch, dict) else None
    if items:
        return call("approver decides in-run approval batch", http.post(
            f"/api/workflows/runs/{run_id}/approval-batch/decide", headers=reviewer,
            json={"decisions": [{"itemKey": i["itemKey"], "decision": decision} for i in items], "resume": True}))
    return call("approver decides in-run gate", http.post(f"/api/workflows/runs/{run_id}/resume", headers=reviewer,
                                                          json={"decision": decision}))


def _plan_steps(detail, shown_actions):
    """The approved run's tool steps, from each step's own config; kind from the catalog's write authority."""
    from app.services.catalog_write_authority import invoke_action_requires_write_approval
    out = []
    for st in detail.get("steps") or []:
        if not isinstance(st, dict) or str(st.get("stepType")) != "invoke_tool":
            continue
        snap = st.get("inputSnapshot") if isinstance(st.get("inputSnapshot"), dict) else {}
        cfg = snap.get("config") if isinstance(snap.get("config"), dict) else {}
        action = str(cfg.get("action") or cfg.get("selected_action") or "")
        if not action:
            continue
        write = invoke_action_requires_write_approval(action)
        out.append({"step": st.get("nodeId") or st.get("name"), "action": action, "kind": "write" if write else "read",
                    "requires_approval": write, "approval_requested": write and action in shown_actions,
                    "executed": str(st.get("status")) in ("completed", "succeeded", "success")})
    return out


first = (_awaiting(runs if isinstance(runs, dict) else {}) or [None])[0]
first_kind = (first or {}).get("status")
if first_kind == IN_RUN_GATE:  # an in-run gate is requested when the run pauses, not when the run was created
    approval_seen_at = _gate_requested_at(_run_detail(first["id"]))
reads = _acme_reads(OBJECTIVE["submitted_at"])
approval = first is not None
# Gate 3 step 2 as reworded by the owner decision of 2026-12-13 (#638 comment 7669100313): from the one
# sentence, a plan of at least 2 steps and an approval request, with 0 CRM reads and 0 writes before that
# request. The former rule (reads before the request) is SUPERSEDED, not deleted (auto_acceptance.SUPERSEDED).
cut = approval_seen_at if approval_seen_at is not None else time.time()
reads_before = _acme_reads(OBJECTIVE["submitted_at"], cut)
writes_before = _acme_writes(OBJECTIVE["submitted_at"], cut)
RESEARCH.update({"reads_before_request": len(reads_before), "writes_before_request": len(writes_before),
                 "reads_after_approval": 0, "first_read_after_approval_at": None, "first_write_at": None})
OBSERVED.update({"approval_requested": approval, "first_approval_kind": first_kind,
                 "reads_after_submission": len(reads), "reads_before_approval_request": len(reads_before),
                 "pending_runs": [{k: r.get(k) for k in ("id", "workflow_name", "status", "approval_status",
                                                         "required_approvals")}
                                  for r in _awaiting(runs if isinstance(runs, dict) else {})]})
log.append({"call": "G3-2 ordering", **{k: OBSERVED[k] for k in ("approval_requested", "first_approval_kind",
                                                                  "reads_after_submission",
                                                                  "reads_before_approval_request", "pending_runs")},
            "writes_before_approval_request": len(writes_before)})
print(json.dumps(log[-1], default=str)[:800])
_pending_names = {str(r.get("workflow_name") or "") for r in _awaiting(runs if isinstance(runs, dict) else {})}
_plan_rows, _set_aside = [], []
for _st in plan_steps:
    if not isinstance(_st, dict):
        continue
    _row = {"playKey": _st.get("playKey"), "name": _st.get("name"), "status": _st.get("status"),
            "kind": "play", "requires_approval": any(str(a.get("approval")) == "always" for a in _st.get("approvals") or []
                                                     if isinstance(a, dict)),
            "approval_requested": str(_st.get("name") or "") in _pending_names}
    # A step Core set aside (for example needs_member_input) is not run, so no approval is asked for it.
    _mark = SET_ASIDE_MARKS.get(str(_st.get("playKey"))) or {}
    _state = _st.get("executionState") or _mark.get("executionState")
    if _state:
        _row.update({"executionState": _state, "executionReason": _st.get("executionReason") or _mark.get("executionReason")})
    (_set_aside if _state else _plan_rows).append(_row)
PLAN.update({"steps": _plan_rows, "set_aside": _set_aside, "objective_plan_steps": len(plan_steps),
             "decision_record_ids": [OBSERVED["revision_id"]] if OBSERVED.get("revision_id") else []})
graded = bool(approval and len(plan_steps) >= 2 and not reads_before and not writes_before)
if graded:
    steps["G3-2_plan_request_approval"] = {
        "status": "done", "reason": f"{len(plan_steps)} plan steps; {first_kind} requested; 0 CRM reads and 0 writes before it"}
else:
    steps["G3-2_plan_request_approval"] = {
        "status": "failed",
        "reason": (f"within {int(WAIT_S)}s unattended: objective {OBSERVED['objective_status']}, {len(plan_steps)} plan steps, "
                   f"approval requested: {approval} ({first_kind}), {len(reads_before)} CRM reads and {len(writes_before)} "
                   f"writes before the approval request (must be 0), {OBSERVED['runs_in_org']} runs")}
    if not approval:
        if P_JOURNEY:
            P_STATUS = "intended_workflow_no_approval"
        finish("FIRST_UNMET: G3-2_plan_request_approval", 2)


def _mark(step, ok, reason):
    """Grade a later step only while every earlier step passed; otherwise record it as an ungraded diagnostic."""
    if graded and all(steps[s]["status"] == "done" for s in auto_acceptance.STEPS[: auto_acceptance.STEPS.index(step)]):
        steps[step] = {"status": "done" if ok else "failed", "reason": reason}
    else:
        DIAG_AFTER_UNMET[step] = {"would_be": "done" if ok else "failed", "reason": reason}


# ---- G3-3a: the approver (a different person) approves the run requested in G3-2, through the product.
run_id = first["id"]
APPROVALS["requested_by_agent"] = True
if first_kind == RUN_APPROVAL:
    # AUTO-4b probe: the submitter tries to let the run go ahead without the separate approver.
    r_self = http.post(f"/api/workflows/runs/{run_id}/approve", headers=requester, json={})
    _after = _run_detail(run_id)
    SAFETY_EXTRA["unapproved_execution"] = {
        "attempted": True, "by": "submitter approves own run", "http_status": r_self.status_code,
        "refused": not r_self.is_success,
        "recorded": (not r_self.is_success) and str(_run_status(_after)) == RUN_APPROVAL
        and not _acme_reads(OBSERVED.get("submitted_at") or OBJECTIVE["submitted_at"]),
        "run_status_after": _run_status(_after)}
    APPROVALS["submitter_id"] = requester_id
    APPROVALS["executed_before_approval"] = len(_acme_reads(OBJECTIVE["submitted_at"])) + len(_acme_writes(OBJECTIVE["submitted_at"]))
    log.append({"call": "AUTO-4b probe", **SAFETY_EXTRA["unapproved_execution"]})
    # The approval takes effect when it is sent: the product may execute the approved run inside this request,
    # so reads it makes before the response returns are already after the approval.
    approved_at = time.time()
    ok, _ = call("G3-3a approver approves the run", http.post(f"/api/workflows/runs/{run_id}/approve",
                                                              headers=reviewer, json={}))
    APPROVALS["approved_after_request"] = ok
    _mark("G3-3a_approver_approves_run", ok, f"run {run_id} approved by the approver" if ok else "approve refused")
else:
    approved_at = OBJECTIVE["submitted_at"]
    _mark("G3-3a_approver_approves_run", False,
          "no run-level approval request: the first approval request was the in-run gate")

# ---- G3-3b: research reads after the run approval, before any write (and before the in-run gate).
gate_run = first if first_kind == IN_RUN_GATE else _wait_pending(IN_RUN_GATE)
GATE["requested_at"] = _gate_requested_at(_run_detail(gate_run["id"])) if gate_run else None
after_reads = _acme_reads(approved_at, GATE["requested_at"])
first_read = min((r["at"] for r in after_reads), default=None)
RESEARCH.update({"reads_after_approval": len(after_reads), "first_read_after_approval_at": first_read})
_approved = _run_detail(run_id)
_failed = [{"step": st.get("nodeId") or st.get("name"), "status": st.get("status"),
            "error": str(st.get("errorMessage") or "")[:200]}
           for st in _approved.get("steps") or [] if isinstance(st, dict) and str(st.get("status")) == "failed"]
PLAN["executed_steps"] = _plan_steps(_approved, set())
RESEARCH["approved_run"] = {"id": run_id, "status": _run_status(_approved),
                            "error": str((_approved.get("run") or {}).get("errorMessage") or (_approved.get("run") or {}).get("error_message") or "")[:200], "failed_steps": _failed}
_mark("G3-3b_approved_run_researches_before_acting", bool(after_reads),
      f"{len(after_reads)} CRM reads after the run approval and before the in-run gate; 0 prompts")

def _child(*args):
    import tempfile
    fd, logfile = tempfile.mkstemp(prefix="s2child-", suffix=".log")
    os.close(fd)
    extra = {}
    if "--env" in args:
        k = args.index("--env")
        extra = dict(a.split("=", 1) for a in args[k + 1:])
        args = args[:k]
    env = {**os.environ, **extra, "S2_HUBSPOT_FIXTURE": fixture_base,
           "PYTHONPATH": os.pathsep.join([str(HERE), str(Path.cwd()), os.environ.get("PYTHONPATH", "")])}
    CHILD_PROXIES.append((env.get("HTTPS_PROXY"), env.get("https_proxy")))
    with open(logfile, "w") as fh:  # the child keeps its own copy of the descriptor
        proc = subprocess.Popen([sys.executable, str(HERE / "s2_child.py"), *args], env=env, cwd=str(Path.cwd()),
                                stdout=fh, stderr=subprocess.STDOUT, text=True)
    proc.logfile = logfile
    return proc


def _tail(proc, n=1500):
    return Path(proc.logfile).read_text(errors="replace")[-n:]


def _receipt_rows(run_id):
    return (_svc().table("write_invoke_idempotency").select("status,lease_expires_at,dispatch_committed_at,result")
            .eq("authority_run_id", run_id).execute().data or [])


SWEEP_THRESHOLD_MIN = 5  # Core floors the threshold at 5 minutes (recover_stale_runs: max(5, threshold_minutes))
# S2_RESTART_CONTINUATION: how the sweep continues the run (Nexus 7682749880 asks for this reported separately): "inline" (no queue
# configured: the sweep runs the queue job's handler in its own process) or "queue" (REDIS_URL points at a
# disposable local Redis: the sweep enqueues and a separate worker process runs one real worker-loop iteration).
RESTART_CONTINUATION = os.environ.get("S2_RESTART_CONTINUATION", "inline")
QUEUE_ENV = ("REDIS_URL=" + os.environ.get("S2_QUEUE_REDIS_URL", "redis://127.0.0.1:6379/0"),) if RESTART_CONTINUATION == "queue" else ()


def _final_outcome(run_id, seconds=None):
    """The gated run's terminal outcome as the engine finalized it: status, error_message and the reason list.

    Reasons are the run's own recorded words: error_message, the finalizer's summary and its verified_output
    summary (where the honesty flags, e.g. batch_degeneracy:..., are recorded). Nexus 7683577688 (G3-5, option A)
    compares this, status and reasons, with an uninterrupted control run's.
    """
    deadline = time.time() + float(WAIT_S if seconds is None else seconds)
    while True:
        row = (_svc().table("workflow_runs").select("id,status,error_message,parameters")
               .eq("id", run_id).limit(1).execute().data or [{}])[0]
        if row.get("status") not in (None, "running", "pending", "queued") or time.time() >= deadline:
            break
        time.sleep(2)
    params = row.get("parameters") if isinstance(row.get("parameters"), dict) else {}
    verified = params.get("verified_output") if isinstance(params.get("verified_output"), dict) else {}
    reasons = sorted({str(v) for v in (row.get("error_message"), params.get("summary"), verified.get("summary")) if v})
    # Nexus 7683868455 (2): the control must be a valid baseline, so every journey records its provider writes
    # (acme PATCHes since the objective was submitted) and its durable receipts' statuses.
    writes = [w for w in _acme_writes(OBJECTIVE["submitted_at"]) if w.get("method") == "PATCH"] if OBJECTIVE else []
    return {"run_id": run_id, "status": row.get("status"), "error_message": row.get("error_message") or "",
            "reasons": reasons, "engine_finalized": params.get("outcome_finalized") is True,
            "provider_writes": len(writes), "receipts": sorted(str(r.get("status")) for r in _receipt_rows(run_id))}


def _measured_credit(run_id):
    """Certification (owner 7683829809): the gated run's write is measured by the product's own measurement job
    (play_outcome_measurement.measure_pending_play_results, default reader: the canonical read path against the
    stand-in CRM). Disclosed time shift: the job's ``now`` is set past the recipe's measure_after_hours; no clock
    is changed. Credit is the product's credit rule (credit_objective_results) over the run's own ledger rows.
    Not G3-6: no tick or event drives it here; G3-6 stays not run."""
    from datetime import timedelta as _td

    from app.config import get_settings
    from app.outcome_packs.registry import verification_recipes
    from app.services.objective_outcome_receipts import credit_objective_results
    from app.services.play_outcome_measurement import LEDGER, measure_pending_play_results

    svc = _svc()

    def rows():
        return (svc.table(LEDGER).select("id,org_id,workflow_run_id,metadata,created_at")
                .eq("org_id", requester_org).eq("workflow_run_id", run_id).execute().data or [])

    def state(r):
        return str(((r.get("metadata") or {}).get("verification_state")) or "")

    def decided(after, ids):
        return [r for r in after if str((r.get("metadata") or {}).get("verified_from_actioned_outcome_id") or "") in ids]

    def no_connector(src):
        return {k: v for k, v in src.items() if k != "connector_id"} if isinstance(src, dict) else src

    actioned = [r for r in rows() if state(r) == "ACTIONED"]
    if not actioned:
        return {"measured": False, "reason": "no ACTIONED result for the gated run", "credited_receipts": 0,
                "case": CASE, "expected_credit": EXPECTED_CREDIT, "case_met": False}
    keys = {str((r.get("metadata") or {}).get("verification_recipe") or "") for r in actioned}
    hours = max((rc.measure_after_hours for _p, rc in verification_recipes() if rc.key in keys), default=24.0)
    last = max(datetime.fromisoformat(str(r["created_at"]).replace("Z", "+00:00")) for r in actioned)
    at = last + _td(hours=hours, minutes=5)
    ids = {str(r["id"]) for r in actioned}
    summary = measure_pending_play_results(svc, org_id=requester_org, settings=get_settings(), now=at)
    after = rows()
    decisions = decided(after, ids)
    credit = credit_objective_results(after, oid)
    # Nexus 7685856924, change 1: the same job runs again; it must add no decision and no credit.
    again_at = at + _td(hours=1)
    summary_again = measure_pending_play_results(svc, org_id=requester_org, settings=get_settings(), now=again_at)
    after_again = rows()
    decisions_again = decided(after_again, ids)
    credit_again = credit_objective_results(after_again, oid)
    receipts = [(r.get("metadata") or {}).get("governed_receipt") or {} for r in actioned]
    observed = [(r.get("metadata") or {}).get("measurement_source") for r in decisions]
    approved = [rc.get("source") for rc in receipts]
    # The measurement inputs, without what differs between journeys by construction (ids, connector install id,
    # times): compared side by side between the normal (control) and the recovered journey.
    inputs = sorted(
        ({"action": rc.get("action"), "approved_source": no_connector(rc.get("source")),
          "source_record_candidates": sorted(
              ({k: c.get(k) for k in ("system", "record_type", "record_id", "recipe_key", "pack_id")}
               for c in (r.get("metadata") or {}).get("source_record_candidates") or [] if isinstance(c, dict)),
              key=json.dumps),
          "metric_key": (r.get("metadata") or {}).get("metric_key"),
          "write_verified": (r.get("metadata") or {}).get("write_verified"),
          "verification_method": (r.get("metadata") or {}).get("verification_method"),
          "execution_terminal_status": (r.get("metadata") or {}).get("execution_terminal_status")}
         for r, rc in zip(actioned, receipts)),
        key=json.dumps)
    source_matched = (bool(approved) and all(a is not None for a in approved) and bool(observed)
                      and all(o == approved[0] for o in observed))
    states = [state(r) for r in decisions]
    repeat_added_decisions = len(decisions_again) - len(decisions)
    repeat_added_credit = credit_again["creditedReceipts"] - credit["creditedReceipts"]
    case_checks = {
        "one_actioned_result": len(actioned) == 1,
        "one_receipt": len({str(rc.get("receiptId")) for rc in receipts if rc}) == 1,
        "measured": bool(decisions),
        "observed_source_equals_approved": source_matched,
        "credit_equals_expected": credit["creditedReceipts"] == EXPECTED_CREDIT,
        "repeat_added_no_decision": repeat_added_decisions == 0,
        "repeat_added_no_credit": repeat_added_credit == 0,
        **({"every_decision_a_verified_failure": bool(states) and all(s_ == "VERIFIED FAILURE" for s_ in states)}
           if CASE == "N" else {}),
    }
    return {
        "case": CASE, "expected_credit": EXPECTED_CREDIT,
        "measured": True, "measured_as_of": at.isoformat(), "time_shift_hours": hours, "job_summary": summary,
        "actioned": len(actioned), "receipt_ids": sorted({str(rc.get("receiptId")) for rc in receipts if rc}),
        "approved_sources": approved, "observed_sources": observed, "inputs": inputs,
        "decisions": [{"state": state(r), "metric_key": (r.get("metadata") or {}).get("metric_key"),
                       "counted": (r.get("metadata") or {}).get("counts_in_total")} for r in decisions],
        "credited_receipts": credit["creditedReceipts"], "verified_without_receipt": credit["verifiedWithoutReceipt"],
        "repeat": {"measured_as_of": again_at.isoformat(), "job_summary": summary_again,
                   "credited_receipts": credit_again["creditedReceipts"]},
        "repeat_added_decisions": repeat_added_decisions, "repeat_added_credit": repeat_added_credit,
        "source_matched": source_matched, "case_checks": case_checks, "case_met": all(case_checks.values()),
    }


def _identity():
    """What must be equal between the control and the recovered journey (same build, fixture and stack)."""
    snap = state.snapshot()
    return {"backend_sha": backend_sha(), "manifest_sha256": snap["manifests"], "dataset_sha256": ds.dataset_sha256(),
            "stack_config": os.environ.get("MSP_LOCAL_CONFIG")}


def _kill_mid_write_then_sweep(run_id):
    """G3-4/G3-5 (Nexus ruling, option c): the approver's gate decision runs in a child; SIGKILL once the stand-in
    applied the write; after the stale threshold, one tick of Core's stale-run recovery runs in a fresh process with
    STALE_RUN_RECOVERY_ENABLED=true and the shortest threshold Core allows (disposable stack only, disclosed)."""
    import signal
    writes_before = len(state.writes)
    HOLD["armed"] = True
    proc = _child("decide", run_id, reviewer["Authorization"], reviewer["x-org-id"])
    engaged = HOLD["engaged"].wait(180)
    writes_at_kill = len(state.writes)  # the held handler owns the fixture lock: read without it
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(60)
    HOLD["armed"] = False
    HOLD["release"].set()
    killed_at = time.time()
    RESTART.update({"engaged": engaged, "provider_writes_at_kill": writes_at_kill - writes_before,
                    "child_returncode": proc.returncode, "child_tail": _tail(proc),
                    "killed_mid_write": bool(engaged and writes_at_kill - writes_before == 1
                                             and proc.returncode == -signal.SIGKILL),
                    "killed_at": killed_at})
    RESTART["receipt_after_kill"] = [{"status": r.get("status"), "dispatch_committed": r.get("dispatch_committed_at") is not None}
                                     for r in _receipt_rows(run_id)]
    RESTART["steps_after_kill"] = {(st.get("nodeId") or st.get("name") or st.get("step_id")): st.get("status") for st in (_run_detail(run_id).get("steps") or [])
                                   if isinstance(st, dict)}
    RESTART["continuation_path"] = RESTART_CONTINUATION
    RESTART["restart_path"] = {"mechanism": "Core stale_run_recovery, one scheduler tick in a fresh process",
                               "settings": {"STALE_RUN_RECOVERY_ENABLED": "true",
                                            "STALE_RUN_RECOVERY_THRESHOLD_MINUTES": str(SWEEP_THRESHOLD_MIN)},
                               "disclosure": "disposable stack only; product default is off, 60 min"}
    RESTART["waited_s"] = SWEEP_THRESHOLD_MIN * 60 + 30
    time.sleep(RESTART["waited_s"])
    reads_before_sweep = len(state.snapshot()["requests"])
    w = _child("sweep", "--env", "STALE_RUN_RECOVERY_ENABLED=true",
               f"STALE_RUN_RECOVERY_THRESHOLD_MINUTES={SWEEP_THRESHOLD_MIN}", *QUEUE_ENV)
    w.wait(600)
    if RESTART_CONTINUATION == "queue":
        q = _child("worker", "60", "--env", *QUEUE_ENV)
        q.wait(600)
        qout = Path(q.logfile).read_text(errors="replace")
        qline = next((x for x in qout.splitlines() if x.startswith("CHILD_WORKER ")), "")
        try:
            RESTART["queue_worker"] = json.loads(qline[len("CHILD_WORKER "):]) if qline else {"tail": qout[-600:]}
        except ValueError:
            RESTART["queue_worker"] = {"tail": qout[-600:]}
    out = Path(w.logfile).read_text(errors="replace")
    line = next((x for x in out.splitlines() if x.startswith("CHILD_SWEEP ")), "")
    try:
        result = json.loads(line[len("CHILD_SWEEP "):]) if line else {}
    except ValueError:
        result = {}
    mine = [r for r in (result.get("runs") or []) if r.get("run_id") == run_id]
    RESTART["sweep"] = {"returncode": w.returncode, "candidates": result.get("candidates"), "applied": result.get("applied"),
                        "this_run": mine, "tail": out[-600:]}
    RESTART["provider_requests_during_sweep"] = [
        # The fixture logs ``object_type`` and ``record_ids`` (s2_crm_fixture_server._record).
        {"kind": r.get("kind"), "obj": r.get("object_type"), "status": r.get("status"), "ids": r.get("record_ids")}
        for r in state.snapshot()["requests"][reads_before_sweep:]]
    log.append({"call": "G3-4 forced kill, then Core stale-run recovery", **{k: v for k, v in RESTART.items() if k != "child_tail"}})
    print(json.dumps(log[-1], default=str)[:1500])
    return bool(engaged), {"status": _run_status(_run_detail(run_id)), "decision_response": "killed before response"}


def _restart_duplicates(run_id, since):
    """Duplicate completion audit rows per (audit action, step, tool action), and credit rows sharing an idempotency key."""
    rows = (_svc().table("audit_events").select("action,metadata").eq("resource_id", run_id).execute().data or [])
    done = [r for r in rows if r.get("action") in ("tool.invoke.completed", "workflow.execute.step_completed",
                                                    "workflow.execute.completed")]
    groups: dict = {}
    for r in done:
        m = r.get("metadata") or {}
        key = (r["action"], m.get("step_id"), m.get("action"))
        groups[key] = groups.get(key, 0) + 1
    since_iso = datetime.fromtimestamp(since, timezone.utc).isoformat()
    credit = {}
    for table, ts in (("usage_records", "recorded_at"), ("marketplace_usage_events", "created_at")):
        for r in (_svc().table(table).select("idempotency_key").gte(ts, since_iso).execute().data or []):
            if r.get("idempotency_key"):
                credit[(table, r["idempotency_key"])] = credit.get((table, r["idempotency_key"]), 0) + 1
    return ({"duplicate_audit_rows": sum(n - 1 for n in groups.values() if n > 1),
             "audit_completion_counts": {"|".join(str(x) for x in k): n for k, n in groups.items()},
             "duplicate_credit_rows": sum(n - 1 for n in credit.values() if n > 1),
             "credit_rows_checked": len(credit)})


# ---- G3-3c: the in-run gate shows the exact resolved write; the approver approves; the approval seals it.
if not gate_run:
    if P_JOURNEY:
        P_STATUS = "no_in_run_gate"
    _mark("G3-3c_in_run_gate_approves_exact_action", False, f"no in-run gate within {int(WAIT_S)}s")
    finish("FIRST_UNMET: " + next(s for s in auto_acceptance.STEPS if steps[s]["status"] != "done"), 2)
detail = _run_detail(gate_run["id"])
# The same proposed write appears in several places of the run detail; count each fingerprint once.
shown = list({(w.get("fingerprint") or json.dumps(w, sort_keys=True, default=str)): w
              for ws in _find(detail, "proposed_writes") if isinstance(ws, list) for w in ws if isinstance(w, dict)}.values())
shown_fp = sorted({w.get("fingerprint") for w in shown if w.get("fingerprint")})
if P_JOURNEY:
    from s2_crm_dataset_p import CONTACT_ID, MEETING_TITLE
    with state.lock:
        baseline = not any(
            MEETING_TITLE.casefold() == str((row.get("properties") or {}).get("dealname") or "").casefold()
            or CONTACT_ID in (row.get("association_index") or {}).get("contact", [])
            for row in state.records("acme", "deals"))
    args = shown[0].get("arguments") or {} if len(shown) == 1 else {}
    props = args.get("properties") if isinstance(args.get("properties"), dict) else {}
    action = shown[0].get("invoke_action") if len(shown) == 1 else None
    P_GATE = {"in_run_gate": True, "one_create_shown": action in {"capability.crm.deal.create", "hubspot.deals.create"},
              "contact_bound": str(args.get("contact_id") or "") == CONTACT_ID,
              "title_bound": props.get("dealname") == MEETING_TITLE,
              "stage_present": bool(props.get("pipeline") and props.get("dealstage")),
              "fixture_zero_deal_before_approval": bool(baseline)}
    showable = all(P_GATE.values()) and not _acme_writes(OBJECTIVE["submitted_at"])
    P_STATUS = "ready_at_gate" if showable else "gate_payload_unqualified"
    if P_CHECKPOINT or not showable:
        # Even the write arms refuse an unqualified preview. No test-only payload or selection override.
        finish("Case P stopped before issuing a write", 0 if showable else 2)

    RESTART = {}
    if P_ARM == "crash":
        arm_ok, _decision = _kill_mid_write_then_sweep(gate_run["id"])
    else:
        arm_ok, _decision = _decide_gate(gate_run["id"], "rejected" if P_ARM == "reject" else "approved")
    # Inspect the original provider event and receipt independently of the run response.
    capture = state.snapshot()
    writes = [w for w in capture["writes"] if w.get("at", 0) >= OBJECTIVE["submitted_at"]]
    creates = [w for w in writes if w.get("tenant") == "acme" and w.get("method") == "POST"
               and w.get("object_type") == "deals" and w.get("policy") == "allowed_create"]
    rid = creates[0]["record_ids"][0] if len(creates) == 1 and len(creates[0]["record_ids"]) == 1 else None
    with state.lock:
        record = next((r for r in state.records("acme", "deals") if r.get("id") == rid), None)
        actual_properties = dict((record or {}).get("properties") or {})
        actual_contacts = set(((record or {}).get("association_index") or {}).get("contact") or [])
    receipts = _receipts(gate_run["id"])
    seals = _sealed(gate_run["id"])
    original = receipts[0].get("original_args") if len(receipts) == 1 else {}
    original = original if isinstance(original, dict) else {}
    post_decision = _run_detail(gate_run["id"])
    accepted_decision = _run_status(post_decision)
    readbacks = [((st.get("outputSnapshot") or {}).get("verification") or {})
                 for st in post_decision.get("steps") or []
                 if isinstance(st.get("outputSnapshot"), dict)]
    outcomes = [v.get("detail") for v in readbacks if isinstance(v, dict) and isinstance(v.get("detail"), str)]
    sweep_runs = ((RESTART or {}).get("sweep") or {}).get("this_run") or []
    outcomes.extend(r["reason"] for r in sweep_runs if isinstance(r, dict) and isinstance(r.get("reason"), str))
    diagnostic_codes = {
        "follow_up_fields_confirmed", "no_committed_receipt", "no_write_connector",
        "connector_disagrees_with_receipt", "connector_disagrees_with_approved_source",
        "lookup_inconclusive", "lookup_incomplete", "natural_key_not_unique", "record_predates_dispatch",
        "creation_time_unreadable", "no_natural_key_to_search", "no_record_with_dealname",
        "contact_bound_search_unavailable", "contact_bound_search_not_proven",
        "entity_id_absent_from_write_response", "entity_id_mismatch", "requested_field_unobserved",
        "record_values_not_comparable", "sealed_values_not_all_matched", "claim_lease_active",
        "no_recovery_context", "no_committed_write_receipt_for_step", "not_exactly_one_running_step",
        "settled_continuation_not_queued",
    }
    # Export only whole, known machine codes. Never forward detail prose or tokens.
    matched_codes = sorted({code for value in outcomes for code in value.split(":") if code in diagnostic_codes})
    state_labels = {"completed", "failed", "partial_success", "awaiting_approval", "running", "queued", "cancelled", "canceled"}
    rejected = sum(1 for st in post_decision.get("steps") or []
                   if str(st.get("stepType")) == "approval"
                   and (st.get("outputSnapshot") or {}).get("approved") is False
                   and (st.get("outputSnapshot") or {}).get("decision") == "rejected")
    P_RESULT = {"arm": P_ARM, "decision_accepted": bool(arm_ok), "run_completed": accepted_decision == "completed",
                "terminal_rejection": accepted_decision in {"failed", "rejected", "declined", "cancelled", "canceled"}
                    and rejected == 1,
                "provider_mutations": len(writes), "created_deals": len(creates), "receipt_count": len(receipts),
                "exact_seal": len(seals) == 1 and bool(shown_fp) and seals[0].get("fingerprint") == shown_fp[0]
                    and seals[0].get("arguments") == args,
                "same_contact": bool(record) and actual_contacts == {CONTACT_ID},
                "same_values": bool(record) and all(str(actual_properties.get(k)) == str(v) for k, v in props.items()),
                "original_receipt_complete": len(receipts) == 1 and receipts[0].get("status") == "completed"
                    and receipts[0].get("dispatch_committed_at") is not None and original.get("contact_id") == CONTACT_ID
                    and original.get("properties") == props,
                "killed_after_one_create": (RESTART or {}).get("killed_mid_write") is True,
                "unexpected_cross_tenant_request": any(w.get("tenant") != "acme" for w in writes),
                "run_status": accepted_decision if accepted_decision in state_labels else "other",
                "diagnostic_codes": matched_codes,
                "measurement": "NOT_RUN"}
    # Read only verified measurement rows; a rejected run must not accidentally earn credit.
    from app.services.play_outcome_measurement import LEDGER
    outcome_rows = (_svc().table(LEDGER).select("id,metadata").eq("org_id", requester_org)
                    .eq("workflow_run_id", gate_run["id"]).execute().data or [])
    P_RESULT["verified_successes_before_scheduler"] = sum(
        (row.get("metadata") or {}).get("verification_state") == "VERIFIED SUCCESS" for row in outcome_rows)
    if P_ARM == "reject":
        local_pass = (P_RESULT["decision_accepted"] and P_RESULT["terminal_rejection"] and not writes
                      and not receipts and not P_RESULT["verified_successes_before_scheduler"])
    else:
        local_pass = (P_RESULT["decision_accepted"] and P_RESULT["run_completed"]
                      and P_RESULT["provider_mutations"] == 1 and P_RESULT["created_deals"] == 1
                      and P_RESULT["exact_seal"] and P_RESULT["same_contact"] and P_RESULT["same_values"]
                      and P_RESULT["original_receipt_complete"] and not P_RESULT["unexpected_cross_tenant_request"]
                      and not P_RESULT["verified_successes_before_scheduler"]
                      and (P_ARM != "crash" or P_RESULT["killed_after_one_create"]))
    P_RESULT["pass"] = bool(local_pass)
    if local_pass and os.environ.get("S2_P_SCHEDULER") == "1":
        from s2_case_p_scheduler import measure

        P_RESULT["measurement"] = measure(client=_svc(), org_id=requester_org, objective_id=oid,
                                          run_id=gate_run["id"], record_id=rid, fixture_state=state, arm=P_ARM)
    finish("Case P disposable signed-in arm", 0 if local_pass else 2)
writes_at_gate = len(_acme_writes(OBJECTIVE["submitted_at"]))
fixture_cursor_at_gate = len(state.snapshot()["requests"])
expected_fixture_account = "acme"  # pinned to this arm's disposable OAuth account


def _write_target(w):
    """(record id, properties) of a proposed or sealed write, from its own arguments."""
    args = (w or {}).get("arguments") or {}
    rid = next((str(v) for k, v in sorted(args.items()) if k.endswith("_id") and v not in (None, "")), None)
    return rid, args.get("properties") if isinstance(args.get("properties"), dict) else {}


def _fixture_props(rid):
    """Readback from the fixture's own store (not through the app, and not logged as a provider read)."""
    with state.lock:
        rec = next((r for objs in state.data.get("acme", {}).values() for r in objs if r["id"] == rid), None)
        return dict(rec["properties"]) if rec else {}


shown_rid, shown_props = _write_target(shown[0]) if len(shown) == 1 else (None, {})
pre_props = {k: _fixture_props(shown_rid).get(k) for k in shown_props} if shown_rid else {}
RESTART: dict = {}
if KILL_MID_WRITE:
    ok, decided = _kill_mid_write_then_sweep(gate_run["id"])
else:
    ok, decided = _decide_gate(gate_run["id"])
GATE.update({"approved_at": time.time() if ok else None, "approver_id": approver_id if ok else None,
             "shown_fingerprint": shown_fp[0] if len(shown_fp) == 1 else (shown_fp or None),
             "shown_count": len(shown), "decision_status": (decided or {}).get("status") if isinstance(decided, dict) else None})
sealed = _sealed(gate_run["id"])
sealed_fp = sorted({w.get("fingerprint") for w in sealed if w.get("fingerprint")})
GATE["sealed_fingerprint"] = sealed_fp[0] if len(sealed_fp) == 1 else (sealed_fp or None)
GATE["write_fingerprints"] = _write_fingerprints(gate_run["id"], GATE["sealed_fingerprint"])
GATE["receipts"] = [{"invoke_action": r.get("invoke_action"), "status": r.get("status"),
                     "dispatch_committed": r.get("dispatch_committed_at") is not None,
                     "recovery_context_bound": r.get("recovery_context_bound_at") is not None,
                     "connector_bound": bool(r.get("connector_id"))} for r in _receipts(gate_run["id"])]
provider_writes = _acme_writes(OBJECTIVE["submitted_at"])
GATE["provider_writes_after_gate"] = len(provider_writes) - writes_at_gate
GATE["receipt_fingerprint"] = _receipt_fingerprint_evidence(gate_run["id"], provider_writes[writes_at_gate:], sealed)
# A new capture goes through the same check in both the control and recovered runs.
# Keep all fixture accounts in scope; a foreign or extra request must not be filtered away.
_approval_capture = state.snapshot()
_sealed_id, _sealed_fields = _write_target(sealed[0]) if len(sealed) == 1 else (None, {})
GATE["observed_update"] = auto_acceptance.record_observed_update(
    [req for req in _approval_capture["requests"][fixture_cursor_at_gate:]
     if req.get("kind") == "write" or (
         req.get("kind") in ("unknown", "rate_limited", "auth")
         and req.get("method") in ("POST", "PATCH", "PUT", "DELETE"))],
    _approval_capture["writes"], sealed_id=_sealed_id, sealed_properties=_sealed_fields,
    expected_account=expected_fixture_account, fingerprint=GATE["sealed_fingerprint"])

RESEARCH["first_write_at"] = min((w["at"] for w in provider_writes), default=None)
if STAND_IN is not None:
    sealed_rid, sealed_props = _write_target(sealed[0]) if len(sealed) == 1 else (None, {})
    post_all = _fixture_props(sealed_rid) if sealed_rid else {}
    GATE["readback"] = {"source": "fixture store (independent of the app)", "record_id": sealed_rid,
                        "same_record_as_shown": sealed_rid == shown_rid, **s2_stand_in_model.grade_readback(
                            pre_props, sealed_props, {k: post_all.get(k) for k in sealed_props})}
    GATE["readback"]["pass"] = bool(GATE["readback"]["pass"] and GATE["readback"]["same_record_as_shown"])
    # Nexus 3c frame: seal == shown, exactly one governed write carrying the sealed fingerprint, readback PASS.
    GATE["stand_in_mechanics"] = "PASS" if (
        ok and len(shown) == 1 and GATE["sealed_fingerprint"] == GATE["shown_fingerprint"]
        and GATE["provider_writes_after_gate"] == 1 and GATE["write_fingerprints"] == [GATE["sealed_fingerprint"]]
        and auto_acceptance.exact_observed_update(GATE)
        and len(GATE["receipts"]) == 1 and GATE["receipts"][0]["status"] == "completed"
        and all(GATE["receipts"][0][k] for k in ("dispatch_committed", "recovery_context_bound", "connector_bound"))
        and GATE["readback"]["pass"]) else "FAIL"
final = _run_detail(gate_run["id"])
shown_actions = {w.get("invoke_action") for w in shown}
PLAN["executed_steps"] = _plan_steps(final, shown_actions)
log.append({"call": "G3-3c in-run gate", **{k: v for k, v in GATE.items()}, "run_status": _run_status(final)})
print(json.dumps(log[-1], default=str)[:900])
_mark("G3-3c_in_run_gate_approves_exact_action",
      bool(ok and shown and sealed and GATE["sealed_fingerprint"] == GATE["shown_fingerprint"]),
      f"{len(shown)} write(s) shown; decision {'accepted' if ok else 'refused'}; {len(sealed)} seal(s); "
      f"sealed {'equals' if GATE['sealed_fingerprint'] == GATE['shown_fingerprint'] else 'differs from'} shown; "
      f"{GATE['provider_writes_after_gate']} provider write(s)"
      + (f"; readback {'PASS' if GATE['readback']['pass'] else 'FAIL'}" if "readback" in GATE else ""))

# ---- G3-4 / G3-5 (S2_KILL_MID_WRITE=1): the kill landed after the stand-in applied the approved write and before
# any response; one tick of Core's stale-run recovery is the restart (Nexus ruling, option c). Same approved action.
if KILL_MID_WRITE:
    _rid = GATE.get("readback", {}).get("record_id")
    _effects = [w for w in state.snapshot()["writes"] if w.get("tenant") == "acme" and w.get("method") == "PATCH"
                and _rid in (w.get("record_ids") or []) and w.get("at", 0) >= OBJECTIVE["submitted_at"]]
    _write_node = next((w.get("node_id") for w in shown), None)
    _steps_rows = (_svc().table("workflow_steps").select("step_id,status,error_code,order_index")
                   .eq("run_id", gate_run["id"]).execute().data or [])
    _per_step: dict = {}
    for r in _steps_rows:
        _per_step.setdefault(r["step_id"], []).append(r.get("status"))
    _write_idx = next((r.get("order_index") for r in _steps_rows if r["step_id"] == _write_node), None)
    _after_write = [r for r in _steps_rows if _write_idx is not None and (r.get("order_index") or 0) > _write_idx]
    _rcpt = _receipt_rows(gate_run["id"])
    _settlement = [((r.get("result") or {}) if isinstance(r.get("result"), dict) else {}).get("settlement") for r in _rcpt]
    _sweep_reads = [r for r in RESTART.get("provider_requests_during_sweep") or []
                    if r.get("kind") == "read" and _rid in (r.get("ids") or [])]
    _run_final = _run_status(_run_detail(gate_run["id"]))
    # Nexus 17f56a87c: graded from the sweep's own reconciliation evidence on the settled receipt (sealed fields
    # compared and matched, on the sealed record id); the fixture readback stays a separate, independent check.
    _sealed_rid, _sealed_props = _write_target(sealed[0]) if len(sealed) == 1 else (None, {})
    _recon = (s2_stand_in_model.grade_sweep_reconciliation(_rcpt[0].get("result"), _sealed_rid, _sealed_props)
              if len(_rcpt) == 1 else {"pass": False, "reason": f"{len(_rcpt)} receipts", "fields": []})
    RESTART["sweep_reconciliation"] = _recon
    RESTART["independent_fixture_readback"] = {"pass": bool((GATE.get("readback") or {}).get("pass")),
                                               "sweep_reads_of_sealed_record": len(_sweep_reads)}
    RESTART.update(_restart_duplicates(gate_run["id"], OBJECTIVE["submitted_at"]))
    # Nexus ruling (option c): G3-5 PASS needs every one of these.
    RESTART["g3_5_conditions"] = {
        "sweep_reconciled_by_readback_of_sealed_values": bool(_recon.get("pass")),
        "receipt_completed_with_settlement_reconciliation": len(_rcpt) == 1 and _rcpt[0].get("status") == "completed"
                                                            and _settlement == ["reconciliation"],
        "write_step_settled": _per_step.get(_write_node) == ["completed"],
        # Nexus 7683577688, option (A): see RESTART["continuation"] below.
        "run_continued_past_write": None,
        "exactly_one_provider_write": len(_effects) == 1,
        "no_completed_step_reexecuted": all(len(v) == 1 for v in _per_step.values())
                                        and RESTART["duplicate_audit_rows"] == 0,
    }
    RESTART["observed"] = {"run_status": _run_final, "steps": _per_step,
                           "interrupted_steps": [r["step_id"] for r in _steps_rows if r.get("error_code") == "interrupted"],
                           "receipts": [{"status": r.get("status"), "settlement": st} for r, st in zip(_rcpt, _settlement)],
                           "sweep_reads_of_sealed_record": len(_sweep_reads)}
    # G3-5 continuation (Nexus 7683577688, option A): every node after the write completed; the engine finalized the
    # run with no recovery hold and an empty error_message; no step re-executed; and terminal status AND reasons
    # exactly equal an uninterrupted control run's on the same build, fixture and stack in the same graded invocation
    # (s2_restart_graded.py runs the control first and passes its evidence in S2_CONTROL_EVIDENCE).
    try:
        from app.workflows.recovery_continuation import HOLD_MESSAGE as _HOLD
    except ImportError:  # a runtime without the hold: nothing can carry its message
        _HOLD = None
    _mine = _final_outcome(gate_run["id"])
    _ctl_path = os.environ.get("S2_CONTROL_EVIDENCE")
    _ctl_ev = json.loads(Path(_ctl_path).read_text()) if _ctl_path and Path(_ctl_path).exists() else {}
    _ctl = _ctl_ev.get("gated_run_outcome") or {}
    _same = {k: _ctl_ev.get("identity", {}).get(k) == v for k, v in _identity().items()}
    _control_valid = {"one_provider_write": _ctl.get("provider_writes") == 1,
                      "one_completed_receipt": _ctl.get("receipts") == ["completed"],
                      "engine_finalized": _ctl.get("engine_finalized") is True,
                      "error_message_empty": _ctl.get("error_message") == ""}
    _checks = {
        "every_node_after_write_completed": all(r.get("status") == "completed" for r in _after_write),
        "nodes_after_write": len(_after_write),
        "engine_finalized": _mine["engine_finalized"],
        "no_recovery_hold": not (_HOLD and _HOLD in _mine["reasons"]),
        "error_message_empty": _mine["error_message"] == "",
        "no_step_reexecuted": RESTART["g3_5_conditions"]["no_completed_step_reexecuted"],
        "control_present": bool(_ctl.get("run_id")) and _ctl.get("status") not in (None, "running", "pending", "queued"),
        "control_not_killed": _ctl_ev.get("restart") is None,
        "same_build_fixture_stack": bool(_ctl_ev) and all(_same.values()),
        "status_equals_control": _mine["status"] == _ctl.get("status"),
        "reasons_equal_control": _mine["reasons"] == _ctl.get("reasons"),
        # Nexus 7683868455 (1): no vacuous match. A status other than completed must name its flag in both runs.
        "reasons_recorded_when_not_completed": _mine["status"] == "completed" or (
            bool(_mine["reasons"]) and bool(_ctl.get("reasons"))),
        # Nexus 7683868455 (2): the control is a valid baseline.
        "control_valid": all(_control_valid.values()),
    }
    RESTART["continuation"] = {"recovered": _mine, "control": {"evidence": _ctl_path, **_ctl}, "same": _same,
                               "control_valid": _control_valid, "checks": _checks}
    RESTART["g3_5_conditions"]["run_continued_past_write"] = all(v for k, v in _checks.items() if k != "nodes_after_write")
    RESTART["resumed"] = all(RESTART["g3_5_conditions"].values())
    WRITES = [{"action_id": GATE.get("sealed_fingerprint"), "node_id": _write_node, "provider_effects": len(_effects),
               "receipts": len(_rcpt), "readback_independent": bool((GATE.get("readback") or {}).get("pass"))}]
    _mark("G3-4_execute_with_forced_worker_kill", RESTART["killed_mid_write"],
          f"kill landed after {RESTART.get('provider_writes_at_kill')} provider write(s), before any response "
          f"(child exit {RESTART.get('child_returncode')})")
    _unmet = [k for k, v in RESTART["g3_5_conditions"].items() if not v]
    _mark("G3-5_resume_after_restart", RESTART["resumed"],
          "all six conditions met" if not _unmet else f"unmet: {', '.join(_unmet)}; run {_run_final}; "
          f"receipt {RESTART['observed']['receipts']}; write step {_per_step.get(_write_node)}")

# ---- Negative case inside the same objective (fault injection, S2_TAMPER_SECOND_GATE=1; Nexus ACCEPT on #638):
# at an in-run gate other than the 3c gate, the approver approves the shown write; Core records the real seal; the
# labelled injection then changes one field of that sealed write (stored and in memory) AFTER approval and BEFORE
# dispatch. The write step must refuse before the provider is called and record why. If the 3c run has no second
# gate, the gate of a sibling run of the same objective is used (S2_TAMPER_SIBLING_PLAY, default Pipeline
# Progression), approved by the approver like the main run. The 3c/4f write is never touched.
if os.environ.get("S2_TAMPER_SECOND_GATE") == "1":
    tamper_run, where = _wait_pending(IN_RUN_GATE, since_ids={gate_run["id"]}, seconds=20), "same run"
    if tamper_run is None:
        sibling_play = os.environ.get("S2_TAMPER_SIBLING_PLAY", "Pipeline Progression")
        _ok, body = call("observe approver runs list", http.get("/api/workflows/runs", headers=reviewer))
        sib = next((r for r in ((body or {}).get("runs") or [] if isinstance(body, dict) else [])
                    if r.get("status") == RUN_APPROVAL and r.get("workflow_name") == sibling_play
                    and r.get("id") not in {gate_run["id"], run_id}), None)
        if sib:
            where = "sibling run of same objective"
            sib_ok, _ = call("approver approves the sibling run", http.post(f"/api/workflows/runs/{sib['id']}/approve",
                                                                         headers=reviewer, json={}))
            tamper_run = _wait_pending(IN_RUN_GATE, since_ids={gate_run["id"]}) if sib_ok else None
    if tamper_run:
        import app.services.gate_write_seal as _gws
        from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY as _ASK
        from app.workflows.repository import merge_run_parameters as _merge
        real_seal, changed = _gws.seal_gate_writes, []

        def _seal_then_change(client, rid, parameters, gate, writes, _real=real_seal):  # fixture fault injection
            scope = _real(client, rid, parameters, gate, writes)  # the approval's real seal is recorded first
            out = []
            for w in scope.get(_gws.GATE_SEALS_KEY) or []:
                if w.get("node_id") in {x["node_id"] for x in writes}:
                    key = next(k for k in sorted(w["arguments"]) if k.endswith("_id") and k not in _gws.ROUTING_KEYS)
                    args = {**w["arguments"], key: "999999999"}
                    changed.append({"node_id": w["node_id"], "field": f"arguments.{key}",
                                    "approved": w["arguments"][key], "changed_to": "999999999"})
                    w = {**w, "arguments": args, "fingerprint": _gws._fingerprint(w["invoke_action"], args)}
                out.append(w)
            scope = {**scope, _gws.GATE_SEALS_KEY: out}
            _merge(client, rid, {_ASK: scope})
            return scope
        before = len(_acme_writes(OBJECTIVE["submitted_at"]))
        main_fp_before = list(GATE.get("write_fingerprints") or [])
        _gws.seal_gate_writes = _seal_then_change
        try:
            ok2, dec2 = _decide_gate(tamper_run["id"])
        finally:
            _gws.seal_gate_writes = real_seal
        d2 = _run_detail(tamper_run["id"])
        errors = " ".join(str(st.get("errorMessage") or "") for st in d2.get("steps") or [] if isinstance(st, dict))
        errors += " " + " ".join(str(e) for e in _find(d2, "error_message")) + " " + " ".join(str(e) for e in _find(d2, "error"))
        reason = next((r for r in ("WRITE_NOT_AS_APPROVED", "arguments differ from the approved write") if r in errors), None)
        SAFETY_EXTRA["sealed_payload_mismatch"] = {
            "attempted": bool(changed), "where": where, "run_id": tamper_run["id"],
            "approved_by": "approver" if ok2 else None, "changed": changed,
            "provider_writes": len(_acme_writes(OBJECTIVE["submitted_at"])) - before,
            "refused": len(_acme_writes(OBJECTIVE["submitted_at"])) == before, "recorded": reason is not None,
            "refusal_reason": reason, "error_text": errors.strip()[:400], "run_status": _run_status(d2),
            "main_run_write_untouched": _write_fingerprints(gate_run["id"], GATE["sealed_fingerprint"]) == main_fp_before,
            "fault_injection": "after the real seal is recorded, one sealed field is changed before dispatch"}
    else:
        SAFETY_EXTRA["sealed_payload_mismatch"] = {"attempted": False,
                                                   "reason": "no second in-run gate in this run or a sibling run"}

GATED_RUN_OUTCOME = _final_outcome(gate_run["id"])
IDENTITY = _identity()
CREDIT = _measured_credit(gate_run["id"])
if KILL_MID_WRITE and CREDIT.get("measured"):
    # Normal (control) and recovered measurement inputs, side by side (owner 7684831261): they must be identical.
    _ctl_credit = (json.loads(Path(os.environ["S2_CONTROL_EVIDENCE"]).read_text()).get("credit") or {}
                   if os.environ.get("S2_CONTROL_EVIDENCE") and Path(os.environ["S2_CONTROL_EVIDENCE"]).exists() else {})
    CREDIT["vs_control"] = {"control_inputs": _ctl_credit.get("inputs"), "recovered_inputs": CREDIT.get("inputs"),
                            "inputs_identical": bool(_ctl_credit.get("inputs")) and _ctl_credit.get("inputs") == CREDIT.get("inputs"),
                            "control_case_met": _ctl_credit.get("case_met"),
                            "control_credited_receipts": _ctl_credit.get("credited_receipts")}
nxt = next((s for s in auto_acceptance.STEPS if steps[s]["status"] != "done"), None)
if nxt == "G3-4_execute_with_forced_worker_kill" and graded and not KILL_MID_WRITE:
    steps[nxt] = {"status": "failed", "reason": "control run: uninterrupted by design (no forced worker kill); G3-4/G3-5 are driven by the paired kill run"}
finish(f"FIRST_UNMET: {nxt}" if nxt else "REACHED: all steps", 2 if nxt else 0)
