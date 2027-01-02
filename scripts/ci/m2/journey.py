"""M2 slice 1: one saved Goal from Voice, one Web approval, one crash, one effect.

Real: Auth sign-in and sessions, app.main:app in its own process, the signed Voice
socket and pipeline, planner loop, write gate, Goal start, approvals, idempotency
receipt, the recovery scheduler, the Next.js app and Chromium.
Stand-ins: speech recognition, speech synthesis, the language model, Nango/Freshservice.

    journey.py revoked       access is removed while the action waits, with Web, Chat and Voice open; and a control
    journey.py recovery      the integrated journey, killed after the provider applied the write
    journey.py reconnect     Voice drops while the Goal waits for approval, comes back, then Web approves
    journey.py joined        ask by Voice, correct it, lose the connection, come back, type, approve in Web, wait for a slow app,
                             and read the same finished run everywhere
    journey.py normal N      N uninterrupted runs for the timing baseline (approval over the same route)

    journey.py unavailable   the connector is down, or its access was revoked, when the approved action runs; and a control
    journey.py timeout       the connector stops answering after, or without, applying the approved write; and someone
                             else makes the same change meanwhile
    journey.py partial       a workflow's first change is made and the connector is lost before its second; the failed
                             step is then retried in Web; and a control
    journey.py goal-partial  a saved Goal's approved change is made and the connector is lost before the next step; the server
                             restarts; the failed step is then retried in Web. Its Play is test-only (two_step_play.py)
    journey.py outsider      a stranger, and the reviewer working in another workspace, ask for the same Goal, run and approval

    journey.py customer      a new workspace, on the website: connect the service desk, set a measured goal, review its options,
                             choose the ticket, start, approve; then the result is measured and every surface reads it

    journey.py load N       M3 baseline, not a capacity test: N Goals in quiet workspaces on their own, then N beside one busy
                             workspace. Meanwhile a stranger and a cancelled Goal run are refused, and charges are counted

    journey.py offboarding   an owner deletes a workspace that did real work; what is left; and a restored backup

    journey.py rollback      the server stops mid-work, the previous build takes over on the same data and queue, and this one comes back

    journey.py events        signed events reach a busy workflow; it is saved, restored, promoted and switched off while they wait

    journey.py hands-on      three decisions, and the stack stays open for a person with a screen reader (hands-on.sh)

    journey.py seed          put the product's own SLA Rescue catalog entry in the disposable database

Apart from that seed, database access here is read-only. Nothing in the product is patched except the two
speech providers (server.py) and, for goal-partial only, which steps the catalog's SLA Rescue has.
"""
from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import pwd
import random
import re
import shutil
import signal
import socket
import statistics
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg
import websockets
from psycopg.rows import dict_row
from websockets.sync.client import connect as open_socket

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CONFIG = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
OUT = Path(os.environ["M2_OUT"]).resolve()
API_PORT = int(os.environ.get("M2_API_PORT", "8000"))
MODEL_PORT, NANGO_PORT = 18557, 18555
API = f"http://127.0.0.1:{API_PORT}"
SERVERS = [API]  # launch.py adds a second; each request then goes to one of them by chance (the same chance every run).
CHANCE = random.Random(14)
SENT_TO: dict[str, int] = {}
PAGES: list[str] = []  # Set by launch.py while pages have a server of their own: the reads it answers go there, everything else to SERVERS.
IS_PAGE = re.compile(re.search(r'^PAGES = re\.compile\(r"(.+)"\)$', (ROOT / "backend/app/core/pages_only.py").read_text(), re.M)[1])  # The product's own list.
SOURCE_KEY = base64.b64encode(os.urandom(32)).decode()
STUB, NANGO = f"http://127.0.0.1:{MODEL_PORT}", f"http://127.0.0.1:{NANGO_PORT}"
SPEECH, CLOCK = OUT / "speech.jsonl", OUT / "clock"
STATEMENT = "Reduce SLA breaches by 20% this quarter"
SAID = "reduce SLA breaches by 20% this quarter"
START = f"Start my goal: {SAID}"
ASK = f"How is my goal {SAID} doing?"
WORKFLOW = "Close out ticket"
HOW = f"How did my workflow {WORKFLOW} go?"
OWN_GOAL = "Reduce ticket resolution time by 15% this quarter"
LEVEL = "Raise SLA compliance to 95%"
PARTLY = "Part of this run was done before it stopped."
OUTCOME = "latest run was approved and has finished"
TWO_STEP = "goal-partial"  # The case that runs the test-only two-step Play.
PLAY, WRITE = "sla-rescue", "freshservice.tickets.update_status"
RECOVERY_THRESHOLD_MINUTES, RECOVERY_INTERVAL_S = 5, 60
http = httpx.Client(timeout=180, trust_env=False)
EVIDENCE: dict = {"checks": {}, "timing": {}}
WHERE = {"environment": "production"}  # What is picked in the app. Every request says it, and a Voice connection says it when it opens.


def as_user(variable: str, *files: Path) -> dict:
    """In CI each process runs as its own firewalled user (run.sh); elsewhere this adds nothing."""
    user = os.environ.get(variable)
    if not user:
        return {}
    group = pwd.getpwnam(user).pw_gid
    for file in files:
        shutil.chown(file, user, group)
    return {"user": user, "group": group, "extra_groups": [], "umask": 0o007}


def check(name: str, passed: bool, detail=None) -> None:
    EVIDENCE["checks"][name] = {"result": "PASS" if passed else "FAIL", "detail": detail}
    print(("PASS " if passed else "FAIL ") + name, "" if passed else json.dumps(detail, default=str)[:1500], flush=True)
    save()
    if not passed:
        raise SystemExit(f"FIRST_BREAK: {name}")


def save() -> None:
    (OUT / "evidence.json").write_text(json.dumps(EVIDENCE, indent=2, default=str))


def rows(query: str, *params) -> list[dict]:
    with psycopg.connect(CONFIG["DB_URL"], row_factory=dict_row, options="-c default_transaction_read_only=on") as db:
        return db.execute(query, params).fetchall()


def call(method: str, path: str, who: dict, *, org: str | None = None, body=None, ok=(200, 201), headers=None):
    head = {"Authorization": "Bearer " + who["token"], **({"x-org-id": org} if org else {}), "x-environment": WHERE["environment"], **(headers or {})}
    response = http.request(method, server(method, path) + path, headers=head, json=body)
    if ok and response.status_code not in ok:
        raise SystemExit(f"FIRST_BREAK: {method} {path} -> {response.status_code} {response.text[:600]}")
    return response


def server(method: str = "", path: str = "") -> str:
    """Who answers this one. Not in strict turn: with four quiet workspaces, each would always meet the same server."""
    to = PAGES[0] if PAGES and method == "GET" and IS_PAGE.fullmatch(path.split("?")[0]) else CHANCE.choice(SERVERS)
    SENT_TO[to] = SENT_TO.get(to, 0) + 1
    return to


# ---------------------------------------------------------------- processes
class Stack:
    def __init__(self) -> None:
        self.secret, self.signing = "disposable-" + uuid4().hex, "disposable-" + uuid4().hex
        self.api: subprocess.Popen | None = None
        self.second: subprocess.Popen | None = None
        self.pages: subprocess.Popen | None = None
        config = OUT / "stubs.json"
        config.write_text(json.dumps({"secret": self.secret, "signing": self.signing, "nango_port": NANGO_PORT,
                                      "model_port": MODEL_PORT,
                                      "webhook": f"{API}/api/connectors/managed-auth/webhook/nango"}))
        config.chmod(0o600)
        self.stubs = subprocess.Popen([sys.executable, str(HERE / "stubs.py"), str(config)], cwd=ROOT / "backend",
                                      env={**self.base_env(), "PYTHONPATH": str(ROOT / "backend")},
                                      stdout=(OUT / "stubs.log").open("a"), stderr=subprocess.STDOUT,
                                      **as_user("M2_API_USER", config))
        self.wait(f"{STUB}/_m2/state", self.stubs)

    @staticmethod
    def base_env() -> dict:
        return {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"), "PYTHONDONTWRITEBYTECODE": "1",
                "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1",
                "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}

    @staticmethod
    def wait(url: str, proc: subprocess.Popen, seconds: int = 180) -> None:
        for _ in range(seconds * 4):
            if proc.poll() is not None:
                raise SystemExit(f"FIRST_BREAK: process exited {proc.returncode} before {url}")
            try:
                if http.get(url, timeout=2).status_code < 500:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        raise SystemExit(f"FIRST_BREAK: {url} did not start")

    def start(self, tree: Path = ROOT, **changed: str) -> None:
        """The API from this commit, or from another build's files (rollback.py)."""
        self.env = env = {**self.base_env(), "PYTHONPATH": str(tree / "backend"), "APP_ENV": "dev",
               "SUPABASE_URL": CONFIG["API_URL"], "SUPABASE_ANON_KEY": CONFIG["ANON_KEY"],
               "SUPABASE_SERVICE_ROLE_KEY": CONFIG["SERVICE_ROLE_KEY"], "SUPABASE_JWT_SECRET": CONFIG["JWT_SECRET"],
               "PUBLIC_APP_URL": "http://localhost:3000", "STRIPE_SECRET_KEY": "", "BILLING_RECONCILIATION_ENABLED": "false",
               "USAGE_SYNC_INTERVAL_SECONDS": "0",
               # Off unless set, and still to be turned on for a release: a run's usage and extra cost are saved together or not at all.
               **({"USAGE_ATOMIC_ENABLED": "true"} if sys.argv[1] in ("restart", "launch", "rollback", "rollback-staging") else {}),
               # The durable queue a release needs, on this machine; without it a run is worked where it was asked for.
               **({"REDIS_URL": "redis://127.0.0.1:6399/0", "WORKFLOW_QUEUE_FAIL_CLOSED": "true"} if sys.argv[1] in ("launch", "rollback", "rollback-staging", "servers") else {}),
               # So the process that indexes can tell the server that documents changed. Runs stay as they are in this phase.
               **({"REDIS_URL": "redis://127.0.0.1:6399/0", "WORKFLOW_QUEUE_ENABLED": "false"} if sys.argv[1] == "events" else {}),
               # Queued runs in a process of their own, so they don't share one core with people's pages.
               **({"WORKFLOW_WORKER_PROCESS_ISOLATION_ENABLED": "true"} if sys.argv[1] in ("launch", "servers") else {}),
               **({"M2_WATCH_LOOP": "1", "M2_STAGES": str(OUT / "stages.jsonl"), "M2_LOOK": os.environ.get("M2_LOOK", "")} if sys.argv[1] == "launch" and float(sys.argv[2]) < 60 else {}),
               **({"LOG_FORMAT": "json",  # Each line then names its request.
                   "ECO002_ROUTING_LATENCY_TRACE": "1", "ECO003_CONTEXT_LATENCY_TRACE": "1",
                   # Not a setting production reports. With it, and only once an embedding request has failed, documents are searched by
                   # word; without it they aren't searched at all. The documents' vectors don't fit this provider, so it's never called.
                   "VOYAGE_EMBEDDING_ENABLED": "true", "VOYAGE_API_KEY": "placeholder-never-sent"} if sys.argv[1] == "speed" else {}),
               # The Chat settings production's own health page reported on 2026-12-29, except those that need an outside service.
               **({"UNIFIED_TURN_LIVE_ENABLED": "true", "UNIFIED_TURN_SHADOW_ENABLED": "true", "UNIFIED_TURN_EMBEDDING_TOOL_RETRIEVAL": "true",
                   "UNIFIED_TURN_EMBED_MIN_CATALOG_TOOLS": "40", "UNIFIED_TURN_TASK_MODEL_TIER": "low",
                   "CONVERGENCE_P1_SINGLE_SELECTION_V1": "true"} if os.environ.get("M2_CHAT") == "live" else {}),
               # So a source with connection details can be saved; a key of this run's own.
               **({"ENCRYPTION_KEY": SOURCE_KEY} if sys.argv[1] in ("launch", "servers") else {}),
               **({"CONNECTOR_SECRETS_ENCRYPTION_KEY": SOURCE_KEY} if sys.argv[1] in ("events", "rollback-staging") else {}),  # So a webhook can have its secret.
               **({"M2_HUBSPOT": f"{STUB}/hubspot", "HUBSPOT_CLIENT_ID": "synthetic", "HUBSPOT_CLIENT_SECRET": "synthetic", "WEB_RESEARCH_PROVIDER": "tavily", "TAVILY_API_KEY": "synthetic",
                   "SALESFORCE_CLIENT_ID": "synthetic", "SALESFORCE_CLIENT_SECRET": "synthetic", "GOOGLE_ADS_DEVELOPER_TOKEN": "synthetic", "GOOGLE_OAUTH_CLIENT_ID": "synthetic", "GOOGLE_OAUTH_CLIENT_SECRET": "synthetic",
                   "OUTCOME_LEARNING_HANDLER_ENABLED": "true",  # Off by default. Each workspace must also agree, so here only the one that does learns.
                   "CONFLUENCE_CLIENT_ID": "synthetic", "CONFLUENCE_CLIENT_SECRET": "synthetic",
                   # Off and on trial by default. On here only, to see a deletion in the app reach search.
                   "SOURCE_DELETION_PROPAGATION_ENABLED": "true", "SOURCE_PURGE_DRY_RUN": "false",
                   "INTELLIGENCE_OVERVIEW_SWEEP_WORKER_ENABLED": "1"} if sys.argv[1] == "events" else {}),
               # So an operator's notice comes in seconds. No address is set, so nothing is emailed.
               **({"OPERATOR_ALERT_INTERVAL_SECONDS": "5"} if sys.argv[1] == "servers" else {}),
               "TIKTOKEN_CACHE_DIR": os.environ.get("TIKTOKEN_CACHE_DIR", ""),
               # The model SDK's own settings; the key is a placeholder the loopback stand-in ignores.
               "OPENAI_API_KEY": "sk-placeholder-not-a-key", "OPENAI_BASE_URL": f"{STUB}/v1",
               "NANGO_API_BASE_URL": NANGO, "NANGO_SECRET_KEY": self.secret, "NANGO_WEBHOOK_SIGNING_KEY": self.signing,
               "WRITE_AUTHORITY_MODE": "enforce", "WRITE_INVOKE_IDEMPOTENCY_ENABLED": "true",
               "NEXUS_DURABLE_CORE_HANDOFF_ENABLED": "true",
               "STALE_RUN_RECOVERY_ENABLED": "true",
               "STALE_RUN_RECOVERY_INTERVAL_SECONDS": str(RECOVERY_INTERVAL_S),
               "STALE_RUN_RECOVERY_THRESHOLD_MINUTES": str(RECOVERY_THRESHOLD_MINUTES),
               "VOICE_PIPECAT_ENABLED": "true",
               "M2_SPEECH_LOG": str(SPEECH), "M2_STUB_URL": STUB, "M2_CLOCK": str(CLOCK),
               # What Voice says first is off unless the browser reports what it played.
               **({"M2_OPENING": "1", "VOICE_PLAYBACK_GROUNDED_HISTORY_V1": "true"} if sys.argv[1] in ("opening", "overtalk", "matched") else {}),
               **({"M2_EARS": "http://127.0.0.1:18559"} if sys.argv[1] == "recorded" else {}),
               **({"M2_TAKE_TURNS": "1"} if sys.argv[1] == "overtalk" else {}),
               **({"M2_TWO_STEP_PLAY": "1"} if sys.argv[1] == TWO_STEP else {}), **changed}
        self.api = subprocess.Popen([sys.executable, str(HERE / "server.py"), str(API_PORT)], cwd=tree / "backend",
                                    env=env, stdout=(OUT / "api.log").open("a"), stderr=subprocess.STDOUT,
                                    **as_user("M2_API_USER"))
        self.wait(f"{API}/health", self.api)
        EVIDENCE["settings"] = {k: v for k, v in http.get(f"{API}/health").json().items() if k.startswith(("unified_", "convergence_", "internet_"))}
        if "REDIS_URL" in env and env.get("WORKFLOW_QUEUE_ENABLED") != "false":  # Without this the server quietly does queued runs in the request, and nothing here tests the queue.
            import redis

            with redis.from_url(env["REDIS_URL"], decode_responses=True) as line:
                me = line.client_id()
                until("the server to use the queue", 60, lambda: [c for c in line.client_list() if int(c["id"]) != me and c["cmd"].split("|")[0] in ("eval", "time", "zrangebyscore")])

    def start_second(self, **changed: str) -> str:
        """Another server of the same build beside the first, on the same database and queue. Returns its address."""
        port = API_PORT + 1
        self.second = subprocess.Popen([sys.executable, str(HERE / "server.py"), str(port)], cwd=ROOT / "backend", env={**self.env, **changed},
                                       stdout=(OUT / "api2.log").open("a"), stderr=subprocess.STDOUT, **as_user("M2_API_USER"))
        self.wait(f"http://127.0.0.1:{port}/health", self.second)
        return f"http://127.0.0.1:{port}"

    def start_pages(self, **changed: str) -> str:
        """The process that only answers page reads (app/core/pages_only.py), beside the first."""
        port = API_PORT + 2
        self.pages = subprocess.Popen([sys.executable, str(HERE / "server.py"), str(port)], cwd=ROOT / "backend",
                                      env={**self.env, "GRAVITRE_SERVES": "pages", "USAGE_ATOMIC_ENABLED": "true", **changed},
                                      stdout=(OUT / "api3.log").open("a"), stderr=subprocess.STDOUT, **as_user("M2_API_USER"))
        self.wait(f"http://127.0.0.1:{port}/health", self.pages)
        return f"http://127.0.0.1:{port}"

    def pages_did(self) -> dict:
        """What the page process is and did, from the machine and its own log."""
        log = (OUT / "api3.log").read_text(errors="replace")
        children = [Path(f"/proc/{c}/cmdline").read_text().replace("\0", " ")[:200] for t in Path(f"/proc/{self.pages.pid}/task").iterdir()
                    for c in (t / "children").read_text().split()]
        return {"running": self.pages.poll() is None, "programs_it_started": children, "said_jobs_are_off": "background jobs are off in this process" in log,
                "changes_it_refused": re.findall(r"pages_only refused a change: (.+)", log)[:20], "asked_wrongly": len(re.findall(r'" 421', log)),
                "memory_mb": {name: round(int(re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{proc.pid}/status").read_text())[1]) / 1024)
                              for name, proc in (("main", self.api), ("pages", self.pages))}}

    def measure(self, org: str, minutes: int) -> dict:
        """The product's own delayed re-read of the changed ticket, with only the clock moved."""
        ran = subprocess.run([sys.executable, str(HERE / "measure_later.py"), org, str(minutes)], cwd=ROOT / "backend",
                             env=self.env, capture_output=True, text=True, timeout=120, **as_user("M2_API_USER"))
        (OUT / "measure.log").write_text(ran.stdout + ran.stderr)
        line = next((x for x in ran.stdout.splitlines() if x.startswith("MEASURED ")), None)
        if line is None:
            raise SystemExit(f"FIRST_BREAK: measurement exited {ran.returncode} {ran.stderr[-600:]}")
        CLOCK.write_text(str(minutes))  # From here on, Goal progress is read as of the time it was measured at.
        CLOCK.chmod(0o644)
        return json.loads(line.removeprefix("MEASURED "))

    def kill(self) -> int:
        self.api.send_signal(signal.SIGKILL)
        return self.api.wait(30)

    def close(self) -> None:
        for proc in (self.pages, self.second, self.api, self.stubs):
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(20)
                except subprocess.TimeoutExpired:
                    proc.kill()


def fixture() -> dict:
    return http.get(f"{NANGO}/_fixture/state").json()


# ---------------------------------------------------------------- people and the saved Goal
def person(label: str) -> dict:
    login = {"email": f"m2-{label}-{uuid4().hex}@example.test", "password": uuid4().hex}
    with httpx.Client(base_url=CONFIG["API_URL"], headers={"apikey": CONFIG["ANON_KEY"]}, trust_env=False) as issuer:
        assert issuer.post("/auth/v1/signup", json=login).is_success
        data = issuer.post("/auth/v1/token", params={"grant_type": "password"}, json=login).json()
    return {**login, "id": data["user"]["id"], "token": data["access_token"]}


def signed_in_again(who: dict) -> dict:
    """The same person with a new session of their own."""
    login = {k: who[k] for k in ("email", "password")}
    with httpx.Client(base_url=CONFIG["API_URL"], headers={"apikey": CONFIG["ANON_KEY"]}, trust_env=False) as issuer:
        return {**who, "token": issuer.post("/auth/v1/token", params={"grant_type": "password"}, json=login).json()["access_token"]}


def workspace(who: dict) -> dict:
    orgs = call("GET", "/api/organizations", who).json()["organizations"]
    assert len(orgs) == 1
    return orgs[0]


def prepare_plan(goal: str, oid: str, connector: str, requester: dict) -> str:
    """What "Re-check plan" and confirming the ticket do on the Goal's page. Returns the plan revision that can be started."""
    call("POST", f"/api/goals/objectives/{goal}/replan", requester, org=oid, body={})
    revision = call("GET", f"/api/goals/objectives/{goal}/progress", requester, org=oid).json()["revisionId"]
    for _ in range(6):  # Many workspaces set up at once share the service desk's pace limit: wait as long as it says.
        answer = call("POST", f"/api/goals/objectives/{goal}/inputs/confirm", requester, org=oid, ok=(200, 201, 429), body={
            "revisionId": revision, "playKey": PLAY, "action": WRITE, "connectorId": connector, "ticketId": 4242,
            "targetStatus": 4, "confirmed": True})
        if answer.status_code != 429:
            break
        time.sleep(float(answer.headers["Retry-After"]))
    prepared = answer.json()
    assert prepared.get("revisionId") and prepared.get("status") != "clarification_required", prepared
    return prepared["revisionId"]


def saved_goal(before=None) -> dict:
    """The M1 journey's setup over registered routes: a client owner and a separate MSP reviewer."""
    requester, reviewer = person("requester"), person("reviewer")
    msp, org = workspace(reviewer), workspace(requester)
    oid = org["id"]
    call("POST", "/api/msp/program/enroll", reviewer, org=msp["id"])
    link = call("POST", "/api/msp/program/clients/link", reviewer, org=msp["id"],
                body={"client_org_id": oid, "plan_code": "node"}).json()
    call("POST", f"/api/msp/program/requests/{(link.get('client') or link)['id']}/approve", requester, org=oid,
         body={"access_level": "full", "member_user_ids": [reviewer["id"]]})
    if before:
        before(requester, oid)
    goal = call("POST", "/api/goals/objectives", requester, org=oid,
                body={"statement": STATEMENT, "definitionConfirmed": True}).json()["objectiveId"]
    session = call("POST", "/api/connectors/managed-auth/freshservice/session", requester, org=oid,
                   body={"name": "Service desk", "connectionConfig": {"subdomain": "acme-msp"}}).json()
    linked = http.post(f"{NANGO}/_fixture/authorize", json={"token": session["sessionToken"]}).json()
    assert linked["delivered"] == 200, linked
    connector = session["connectorId"]
    call("PATCH", f"/api/connectors/{connector}", requester, org=oid,
         body={"config": {"freshservice_workspace_id": 7, "freshservice_client_id": 9}})
    for _ in range(12):  # the product caches connector authorization for 20 seconds
        ready = call("GET", f"/api/plays/{PLAY}/readiness", requester, org=oid).json()["readiness"]
        if ready["dependency_status"] == "AVAILABLE":
            break
        time.sleep(3)
    assert ready["dependency_status"] == "AVAILABLE", ready
    call("POST", "/api/marketplace/assets/msp3-play-sla-rescue/install", requester, org=oid, body={})
    call("PUT", f"/api/plays/{PLAY}/installation", requester, org=oid,
         body={"playVersion": "1", "operatingMode": "ACT WITH APPROVAL"})
    revision = prepare_plan(goal, oid, connector, requester)
    for who in (requester, reviewer):
        call("POST", "/api/onboarding/skip", who, org=oid, ok=None)
    return {"goal": goal, "revision": revision, "org": oid, "orgName": org.get("name") or "Client",
            "requester": requester, "reviewer": reviewer, "connector": connector,
            "connection": linked["connection_id"], "conversation": str(uuid4())}


# ---------------------------------------------------------------- voice
PCM = base64.b64encode(struct.pack("<320h", *(round(4000 * math.sin(math.pi * i / 16)) for i in range(320)))).decode()


def voice_url(case: dict, conversation: str) -> str:
    return f"ws://127.0.0.1:{API_PORT}/api/voice/pipecat/ws?org_id={case['org']}&conversation_id={conversation}&environment={WHERE['environment']}"


def heard(since: float, conversation: str) -> list[dict]:
    if not SPEECH.exists():
        return []
    events = [json.loads(line) for line in SPEECH.read_text().splitlines()]
    return [e for e in events if e["at"] >= since and e.get("conversation") == conversation]


async def _speak(case: dict, text: str, *, wait: float, drop_when=None, first=None, between=None) -> dict:
    """``first`` is said before ``text`` on the same connection: a "Yes" answers only a question heard there."""
    conversation, began = case["conversation"], time.time()
    http.post(f"{STUB}/_m2/say", json={"conversation": conversation, "text": first or text})
    earlier: dict = {}
    messages: list[dict] = []
    dropped_at = None
    async with websockets.connect(voice_url(case, conversation), additional_headers={"Authorization": "Bearer " + case["requester"]["token"]},
                                  max_size=None, proxy=None) as ws:
        ready = json.loads(await asyncio.wait_for(ws.recv(), 60))
        assert ready["type"] == "session.ready", ready

        async def listen():
            async for raw in ws:
                if isinstance(raw, str):
                    message = json.loads(raw)
                    messages.append({"at": time.time(), "type": message.get("type"),
                                     **{k: message[k] for k in ("text", "delta", "error", "conversation_id") if k in message}})

        async def microphone():  # real time, 20 ms frames, like the browser client
            while True:
                await ws.send(json.dumps({"type": "audio", "pcm16_b64": PCM}))
                await asyncio.sleep(0.02)

        async def quiet() -> bool:
            """The answer has ended and its last words have played out."""
            ended = [m["at"] for m in messages if m["type"] == "assistant_turn.complete"]
            audio = [e["at"] for e in heard(began, conversation) if e["event"] == "first_audio_frame_ready"]
            return bool(ended and audio) and time.time() - max(ended[-1], audio[-1]) > 2.5

        tasks = [asyncio.create_task(listen()), asyncio.create_task(microphone())]
        try:
            if first:
                deadline = time.time() + wait
                while time.time() < deadline and not await quiet():
                    await asyncio.sleep(0.1)
                earlier = {"asked": one_answer(messages, heard(began, conversation)), "between": await asyncio.to_thread(between) if between else None}
                messages.clear()
                began = time.time()
                http.post(f"{STUB}/_m2/say", json={"conversation": f"{conversation}:next", "text": text})
            deadline = time.time() + wait
            while time.time() < deadline:
                await asyncio.sleep(0.1)
                if drop_when and await asyncio.to_thread(drop_when):
                    dropped_at = time.time()
                    ws.transport.abort()  # the network goes away: no close message, nothing more is heard
                    break
                if await quiet():
                    break
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    events = heard(began, conversation)
    accepted = next((e["at"] for e in events if e["event"] == "request_accepted"), None)
    audio = [e for e in events if e["event"] == "first_audio_frame_ready"]
    # The acknowledgement ("One moment.") is spoken first; the outcome is the sentence that says it.
    outcome = next((e["at"] for e in audio if OUTCOME in e["text"]), None)
    return {**earlier, **one_answer(messages, events), "said": text, "opened_at": began, "conversation": ready.get("conversation_id"), "dropped_at": dropped_at,
            "accepted_at": accepted, "first_audio_at": audio[0]["at"] if audio else None,
            "outcome_audio_at": outcome}


def one_answer(messages: list[dict], events: list[dict]) -> dict:
    """What one answer said."""
    return {"spoken": " ".join(e["text"] for e in events if e["event"] == "first_audio_frame_ready"),
            # What this socket itself delivered. "spoken" is the server's log for the whole conversation, so after a
            # drop it can also hold words the lost connection was still producing.
            "delivered": "".join(m.get("delta", "") for m in messages if m["type"] == "assistant_text"),
            "audio_messages": sum(m["type"] == "audio" for m in messages), "errors": [m for m in messages if m["type"] == "error"],
            "messages": [m["type"] for m in messages if m["type"] != "audio"]}


def speak(case: dict, text: str, *, wait: float = 60, drop_when=None, first=None, between=None) -> dict:
    turn = asyncio.run(_speak(case, text, wait=wait, drop_when=drop_when, first=first, between=between))
    print("VOICE", json.dumps({k: turn[k] for k in ("said", "spoken", "errors", "messages")})[:900], flush=True)
    return turn


# ---------------------------------------------------------------- readback
def runs_of(case: dict) -> list[dict]:
    return rows("""SELECT p.id::text AS play_run_id, r.id::text AS run_id, r.status, r.approval_status,
                   extract(epoch FROM r.created_at)::float AS created_at,
                   extract(epoch FROM r.completed_at)::float AS completed_at
                   FROM play_runs p JOIN workflow_runs r ON r.id = ANY(p.workflow_run_ids)
                   WHERE p.org_id=%s ORDER BY r.created_at""", case["org"])


def receipts_of(case: dict) -> list[dict]:
    return rows("""SELECT id::text, authority_run_id::text AS run_id, status, invoke_action, result->>'settlement' AS settlement,
                   dispatch_committed_at IS NOT NULL AS committed FROM write_invoke_idempotency WHERE org_id=%s""", case["org"])


def use_up_the_allowance(case: dict) -> None:
    """Earlier runs this month (the allowance is counted per environment), so the run under test costs extra and both kinds of charge can be counted."""
    with psycopg.connect(CONFIG["DB_URL"]) as db:
        db.execute("""INSERT INTO usage_tracking (org_id, environment, metric_type, quantity, period_start, period_end, idempotency_key)
                      SELECT %s, %s, 'workflow_runs', 1000000, d, (d + interval '1 month - 1 day')::date, 'm3-earlier-runs'
                      FROM (SELECT date_trunc('month', now() AT TIME ZONE 'UTC')::date AS d) m""", (case["org"], WHERE["environment"]))


def charges_of(case: dict) -> dict:
    """What this workspace was charged for runs, apart from the earlier ones: each table counted on its own."""
    return {table: rows(f"""SELECT quantity, idempotency_key AS key FROM {table} WHERE org_id=%s
                            AND metric_type='workflow_runs' AND idempotency_key IS DISTINCT FROM 'm3-earlier-runs'""", case["org"])
            for table in ("usage_tracking", "overage_usage")}


def approvals_of(case: dict) -> list[dict]:
    return rows("SELECT to_jsonb(a.*) AS row FROM run_approvals a JOIN workflow_runs r ON r.id=a.run_id WHERE r.org_id=%s",
                case["org"])


def writes_of(case: dict) -> list[dict]:
    return [w for w in fixture()["writes"] if case["connection"] in (None, w["connection_id"])]


def first_step_started(run: str) -> float | None:
    return rows("SELECT extract(epoch FROM min(started_at))::float AS at FROM workflow_steps WHERE run_id=%s", run)[0]["at"]


def start_from_voice(case: dict) -> dict:
    confirmed = speak(case, "Yes", first=START, between=lambda: runs_of(case))
    return {"asked": confirmed["asked"], "runs_before_yes": confirmed["between"], "confirmed": confirmed, "runs": runs_of(case)}


def until(what: str, seconds: float, test, every: float = 0.25):
    end = time.time() + seconds
    while time.time() < end:
        value = test()
        if value:
            return value
        time.sleep(every)
    raise SystemExit(f"FIRST_BREAK: timed out waiting for {what}")


def reset_ticket() -> None:
    due = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 6 * 3600))
    http.post(f"{NANGO}/_fixture/mutate", json={"ticket": {"status": 2, "due_by": due}})


def browser(case: dict, phase: str, run: str, *, background: bool = False):
    config = OUT / f"browser-{phase}.json"
    config.write_text(json.dumps({"phase": phase, "run": run, "goal": case["goal"], "org": case["org"],
                                  "orgName": case["orgName"], "statement": case.get("statement", STATEMENT), "change": case.get("change", "none"),
                                  "ask": HOW if phase == "run" else case.get("ask", ASK), **({"source": case["source"], "scope": case["scope"]} if case.get("source") else {}), "provider": NANGO, "start": START, "out": str(OUT / f"web-{phase}.json"),
                                  "reviewer": {k: case["reviewer"][k] for k in ("email", "password")},
                                  "requester": {k: case["requester"][k] for k in ("email", "password")},
                                  **({"outsider": {k: case["outsider"][k] for k in ("email", "password")}, "ownGoal": case["ownGoal"],
                                      "ownOrg": case["ownOrg"], "otherOrg": case["otherOrg"]} if phase == "outsider" else {}),
                                  **({"outsider": {k: case["outsider"][k] for k in ("email", "password")},
                                      "conversation": case["conversation"]} if phase == "talk" else {"conversation": case["conversation"], "useful": case.get("useful", "")} if phase in ("overtalk", "matched") else {})}))
    config.chmod(0o600)
    for made in ("json", "ready", "go"):
        (OUT / f"web-{phase}.{made}").unlink(missing_ok=True)
    proc = subprocess.Popen(["node", "node_modules/@playwright/test/cli.js", "test", "-c", "playwright.m2-local.config.ts",
                             "--output", str(OUT / "playwright")], cwd=ROOT,
                            env={**os.environ, "M2_BROWSER": str(config), **({"M2_TALK": "1"} if phase in ("talk", "opening", "overtalk", "matched") else {})},
                            stdout=(OUT / f"browser-{phase}.log").open("w"), stderr=subprocess.STDOUT,
                            **as_user("M2_BROWSER_USER", config))
    if background:
        return proc
    code = proc.wait(600)
    config.unlink()
    if code:
        print((OUT / f"browser-{phase}.log").read_text()[-3000:])
        raise SystemExit(f"FIRST_BREAK: browser {phase} exited {code}")
    return json.loads((OUT / f"web-{phase}.json").read_text())


# ---------------------------------------------------------------- the integrated journey
def recovery(stack: Stack) -> None:
    case = saved_goal()
    use_up_the_allowance(case)
    reset_ticket()
    EVIDENCE["ids"] = {k: case[k] for k in ("goal", "revision", "org")}
    voice = start_from_voice(case)
    check("voice_asks_before_starting", not voice["runs_before_yes"] and "start the goal" in voice["asked"]["spoken"].lower(),
          voice["asked"])
    check("voice_start_creates_one_waiting_run", len(voice["runs"]) == 1 and voice["runs"][0]["status"] == "pending_approval",
          voice)
    run = voice["runs"][0]["run_id"]
    EVIDENCE["ids"]["run"], EVIDENCE["ids"]["playRun"] = run, voice["runs"][0]["play_run_id"]
    check("no_write_before_approval", not writes_of(case) and not receipts_of(case), [writes_of(case), receipts_of(case)])
    # A refused request proves nothing about double charging, so this run is over its allowance and both charges are counted.
    charged = charges_of(case)
    EVIDENCE["charges"] = charged
    check("the_run_was_charged_once_and_once_over_the_allowance", all(
        len(c) == 1 and c[0]["quantity"] == 1 and run in (c[0]["key"] or "") for c in charged.values()), charged)
    own = call("POST", f"/api/approvals/{run}/approve", case["requester"], org=case["org"], body={}, ok=None)
    EVIDENCE["requester_refusal"] = own.json().get("detail")
    check("requester_cannot_approve", own.status_code == 403
          and "who requested this Objective run cannot also approve it" in own.text and not writes_of(case), [own.status_code, own.text[:300]])

    http.post(f"{STUB}/_m2/hold", json={"armed": True})
    page = browser(case, "approve", run, background=True)
    until("the provider to apply the write", 420, lambda: page.poll() not in (None, 0) and 1 / 0
          or http.get(f"{STUB}/_m2/state").json()["held"])
    held = receipts_of(case)
    killed = stack.kill()
    killed_at = time.time()
    http.post(f"{STUB}/_m2/hold", json={"armed": False})
    code = page.wait(300)
    print((OUT / "browser-approve.log").read_text()[-1500:])
    web = json.loads((OUT / "web-approve.json").read_text())
    EVIDENCE["web_approval"] = web
    check("one_web_approval_by_the_reviewer", code == 0 and web["clicks"] == 1, web)
    check("killed_after_effect_before_receipt", killed == -signal.SIGKILL and len(writes_of(case)) == 1
          and len(held) == 1 and held[0]["status"] != "completed", [killed, writes_of(case), held])

    stack.start()
    restarted_at = time.time()
    print(f"server restarted; waiting for the recovery scheduler (threshold {RECOVERY_THRESHOLD_MINUTES} min)", flush=True)
    done = until("the scheduler to finish the run", 900, lambda: next(
        (r for r in runs_of(case) if r["status"] in {"completed", "failed", "cancelled", "verification_inconclusive", "flagged_for_review"}), None), 0.5)
    recovered_seen = time.time()
    receipts = receipts_of(case)
    # The app never answered this write, and the ticket can't say who changed it: kept for a person, not credited.
    check("scheduler_closed_the_same_run_for_review", done["run_id"] == run and done["status"] == "flagged_for_review", done)
    check("one_effect_one_unconfirmed_receipt_after_recovery", len(writes_of(case)) == 1 and len(receipts) == 1
          and receipts[0]["status"] == "uncertain" and receipts[0]["committed"] and receipts[0]["run_id"] == run
          and receipts[0]["settlement"] is None, [writes_of(case), receipts])
    check("the_restart_charged_nothing_more", charges_of(case) == charged, [charged, charges_of(case)])

    held = until("the audit record", 30, lambda: [r["details"] for r in rows(  # Gravitre's own actions are kept here.
        "SELECT details FROM audit_logs WHERE org_id=%s AND action='workflow.run.recovered'", case["org"])])
    check("the_ticket_was_read_and_did_not_prove_it", [h["not_settled"] for h in held] == ["reconciliation_unknown:change_not_attributable"], held)

    readback = speak(case, ASK)
    EVIDENCE["timing"]["forced_recovery"] = {
        "n": 1,
        "kill_to_restart_ready_s": round(restarted_at - killed_at, 2),
        "restart_ready_to_run_closed_s": round(done["completed_at"] - restarted_at, 2),
        "kill_to_run_closed_s": round(done["completed_at"] - killed_at, 2),
        **legs(case, voice["confirmed"], run, None, readback, recovered_seen)}

    # Replay once: the same request by voice in a new conversation (so nothing remembered there answers
    # for the Goal), and the same approval by the reviewer.
    again = start_from_voice({**case, "conversation": str(uuid4())})
    check("replay_reached_the_same_goal", "start the goal" in again["asked"]["spoken"].lower(), again)
    second = call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=case["org"], body={}, ok=None)
    time.sleep(5)
    EVIDENCE["replay"] = {"voice": again["confirmed"]["spoken"], "approval_status_code": second.status_code}
    # Both replays must really arrive: the "Yes" is answered as already started, the approval refused as decided.
    check("replay_was_delivered", "already started" in again["confirmed"]["spoken"].lower()
          and second.status_code == 400 and "Run is not pending approval" in second.text, [EVIDENCE["replay"], second.text[:300]])
    check("replay_changes_nothing", len(writes_of(case)) == 1 and receipts_of(case) == receipts
          and [r["run_id"] for r in runs_of(case)] == [run], [writes_of(case), receipts_of(case), runs_of(case), second.text[:300]])
    check("the_replay_charged_nothing_more", charges_of(case) == charged, [charged, charges_of(case)])

    provider = fixture()
    write, = writes_of(case)
    check("independent_provider_readback", write["ticket_id"] == 4242 and write["body"].get("status") == 4
          and provider["ticket"]["ticket"]["status"] == 4, [write, provider["ticket"]["ticket"]["status"]])
    final = speak(case, ASK)
    progress = call("GET", f"/api/goals/objectives/{case['goal']}/progress", case["requester"], org=case["org"]).json()
    web = browser(case, "outcome", run)
    EVIDENCE["surfaces"] = {"voice": final["spoken"], "web": web, "core_links": progress.get("linkedRecords")}
    approvals = approvals_of(case)
    EVIDENCE["approvals"] = [{k: a["row"].get(k) for k in ("run_id", "approver_id", "decision", "status")} for a in approvals]
    check("one_recorded_approval", len(approvals) == 1 and case["reviewer"]["id"] in json.dumps(approvals[0]["row"]), approvals)
    links = (progress.get("linkedRecords") or {}).get("runs") or []
    check("same_goal_run_and_approval_in_core", len(links) == 1 and links[0]["runId"] == run
          and links[0]["approvalStatus"] == "approved", links)
    says("after_restart", {"voice": final["delivered"], "web": web}, UNCONFIRMED)
    check("the_run_page_counts_the_steps_that_finished", all(
        "3 of 4 steps finished. The run was flagged for a person to review." in web[r]["run"] for r in ("reviewer", "requester")),
        {r: web[r]["run"] for r in ("reviewer", "requester")})
    copied = call("POST", f"/api/runs/{run}/retry", case["reviewer"], org=case["org"], body={}, ok=None)
    check("a_goal_run_is_not_copied_outside_its_goal", copied.status_code == 409 and "started from a Goal" in copied.text
          and len(runs_of(case)) == 1 and len(writes_of(case)) == 1, copied.text[:300])


# ---------------------------------------------------------------- Voice drops while the Goal waits for approval
def reconnect(stack: Stack) -> None:
    case = saved_goal()
    reset_ticket()
    server = stack.api.pid
    # The connection is lost as soon as the run is saved. How much of the reply had arrived by then varies.
    dropped = speak(case, "Yes", first=START, between=lambda: runs_of(case),
                    drop_when=lambda: any(r["status"] == "pending_approval" for r in runs_of(case)))
    check("voice_asks_before_starting", not dropped["between"] and "start the goal" in dropped["asked"]["spoken"].lower(), dropped)
    runs = runs_of(case)
    check("connection_lost_with_one_waiting_run", dropped["dropped_at"] and len(runs) == 1
          and runs[0]["status"] == "pending_approval", [dropped, runs])
    run = runs[0]["run_id"]
    EVIDENCE["ids"] = {k: case[k] for k in ("goal", "revision", "org", "conversation")} | {
        "run": run, "playRun": runs[0]["play_run_id"]}

    def linked(status: str) -> tuple[list[dict], list[str]]:
        """The Goal's runs as Core links them, and the approvals on them that have this status."""
        links = (call("GET", f"/api/goals/objectives/{case['goal']}/progress", case["requester"], org=case["org"]).json()
                 .get("linkedRecords") or {}).get("runs") or []
        return links, [a["approvalId"] for x in links for a in x["approvals"] if a["status"] == status]

    _, asked_for = linked("pending")
    check("one_approval_is_waiting", len(asked_for) == 1, asked_for)
    EVIDENCE["ids"]["approval"] = asked_for[0]

    def unchanged(name: str, *detail) -> None:
        links, waiting_for = linked("pending")
        check(name, runs_of(case) == runs and [x["runId"] for x in links] == [run] and waiting_for == asked_for
              and links[0]["approvalStatus"] == "pending_approval"
              and not writes_of(case) and not receipts_of(case) and not approvals_of(case)
              and fixture()["ticket"]["ticket"]["status"] == 2,
              [runs_of(case), links, writes_of(case), receipts_of(case), *detail])

    back = speak(case, ASK)
    check("reconnected_voice_says_the_goal_is_waiting", back["conversation"] == case["conversation"]
          and back["audio_messages"] and not back["errors"] and all("latest run is waiting for approval" in back[k] for k in ("delivered", "spoken"))
          and STATEMENT.lower().replace("%", " percent") in back["delivered"].lower().replace("%", " percent"), back)
    unchanged("same_goal_and_run_after_reconnect_and_no_write", back)
    # Unsure whether it started, the person asks again.
    confirmed = speak(case, "Yes", first=START)
    again = [confirmed["asked"], confirmed]
    check("asking_again_reaches_the_same_run", "already started" in again[1]["delivered"].lower(), again)
    unchanged("asking_again_starts_nothing_new", again)
    waiting = browser(case, "waiting", run)
    check("web_shows_the_same_run_waiting", waiting["agrees"], waiting)
    unchanged("no_write_before_approval")

    web = browser(case, "approve", run)
    check("one_web_approval_by_the_reviewer", web["clicks"] == 1 and web["posts"] == 1 and web["answer"] == 200, web)
    done = until("the run", 120, lambda: next((r for r in runs_of(case) if r["status"] not in
                 {"pending_approval", "running", "queued", "approved"}), None))
    receipts, writes = receipts_of(case), writes_of(case)
    check("one_effect_one_receipt", done["run_id"] == run and done["status"] == "completed" and len(runs_of(case)) == 1
          and len(writes) == 1 and writes[0]["ticket_id"] == 4242 and writes[0]["body"].get("status") == 4
          and fixture()["ticket"]["ticket"]["status"] == 4 and len(receipts) == 1 and receipts[0]["status"] == "completed"
          and receipts[0]["committed"] and receipts[0]["run_id"] == run, [done, writes, receipts])
    approvals = approvals_of(case)
    check("one_recorded_approval", len(approvals) == 1 and case["reviewer"]["id"] in json.dumps(approvals[0]["row"]), approvals)

    final = speak(case, ASK)
    progress = call("GET", f"/api/goals/objectives/{case['goal']}/progress", case["requester"], org=case["org"]).json()
    seen = browser(case, "readback", run)
    EVIDENCE["surfaces"] = {"voice_waiting": back["delivered"], "voice_again": again[1]["delivered"], "voice_final": final["delivered"],
                            "web_waiting": waiting, "web_final": seen, "core_links": progress.get("linkedRecords")}
    EVIDENCE["timing"]["reconnect"] = {"n": 1, "reply_text_before_the_drop": dropped["delivered"],
                                       "dropped_to_new_socket_opening_s": round(back["opened_at"] - dropped["dropped_at"], 3)}
    links, approved = linked("approved")
    check("same_goal_run_and_approval_in_core", [x["runId"] for x in links] == [run] and approved == asked_for
          and links[0]["approvalStatus"] == "approved", links)
    pending = str(progress["measurementsAwaitingVerification"])
    shown = all(re.search(rf"still being confirmed\s+{pending}\b", seen["seen"][who]["goal"], re.I) for who in seen["seen"])
    check("web_and_voice_agree", seen["agrees"] and shown and OUTCOME in final["delivered"] and OUTCOME in final["spoken"] and final["audio_messages"]
          and f"{pending} measurements are still being confirmed" in final["delivered"]
          and STATEMENT.lower().replace("%", " percent") in final["delivered"].lower().replace("%", " percent"), EVIDENCE["surfaces"])
    check("nothing_changed_after_readback", writes_of(case) == writes and receipts_of(case) == receipts
          and [r["run_id"] for r in runs_of(case)] == [run] and stack.api.pid == server and stack.api.poll() is None)


# ---------------------------------------------------------------- everything a person does with one ticket, joined
def listed(case: dict, run: str) -> dict[str, list]:
    """What each page that lists runs is told about this one."""
    return {name: [(r["status"], r.get("stage")) for r in call("GET", path, case["requester"], org=case["org"]).json()[key] if r["id"] == run]
            for name, path, key in (("runs", "/api/runs?limit=8", "runs"), ("activity", "/api/business-outcomes", "businessOutcomes"),
                                    ("schedules", "/api/schedules", "items"))}


def joined(stack: Stack) -> None:
    """Ask by Voice, correct it, lose the connection before answering, come back, carry on by typing, approve in Web, wait
    for a slow app, and read the same finished run everywhere."""
    case = saved_goal()
    use_up_the_allowance(case)
    reset_ticket()
    other = call("POST", "/api/goals/objectives", case["requester"], org=case["org"],
                 body={"statement": OWN_GOAL, "definitionConfirmed": True}).json()["objectiveId"]
    call("POST", f"/api/goals/objectives/{other}/replan", case["requester"], org=case["org"], body={})
    EVIDENCE["ids"] = {k: case[k] for k in ("goal", "revision", "org", "conversation")} | {"otherGoal": other}
    heard_as = lambda text: text.lower().replace("%", " percent")  # noqa: E731

    def nothing_yet(name: str, *detail) -> None:
        check(name, not runs_of(case) and not writes_of(case) and not receipts_of(case) and not approvals_of(case)
              and not any(charges_of(case).values()), [runs_of(case), charges_of(case), *detail])

    line = OpenVoice({**case, "first": f"Start my goal: {heard_as(OWN_GOAL)}"}, case["requester"], case["conversation"])
    asked = line.turn()
    check("voice_names_the_goal_it_would_start", f"start the goal {heard_as(OWN_GOAL)}" in heard_as(asked["delivered"]), asked)
    corrected = line.turn(f"No, start my goal {heard_as(SAID)} instead")
    check("a_correction_asks_about_the_other_goal", f"start the goal {heard_as(STATEMENT)}" in heard_as(corrected["delivered"])
          and heard_as(OWN_GOAL) not in heard_as(corrected["delivered"]), corrected)
    nothing_yet("asking_and_correcting_started_nothing", asked, corrected)

    line.ws.socket.shutdown(socket.SHUT_RDWR)  # The network goes away before the answer.
    until("the connection to end", 30, lambda: line.closed_at)
    back = OpenVoice({**case, "first": "Yes"}, case["requester"], case["conversation"])
    again = back.turn()
    check("a_yes_on_a_new_connection_hears_the_question_again", again["complete_s"] and f"start the goal {heard_as(STATEMENT)}" in heard_as(again["delivered"]), again)
    nothing_yet("that_yes_started_nothing", again)
    confirmed = back.turn("Yes")
    runs = runs_of(case)
    check("one_run_of_the_corrected_goal_waits_for_approval", len(runs) == 1 and runs[0]["status"] == "pending_approval"
          and "waiting for approval" in confirmed["delivered"], [runs, confirmed])
    run, charged = runs[0]["run_id"], charges_of(case)
    EVIDENCE["ids"]["run"] = run

    def linked(goal: str) -> list[str]:
        found = call("GET", f"/api/goals/objectives/{goal}/progress", case["requester"], org=case["org"]).json().get("linkedRecords") or {}
        return [r["runId"] for r in found.get("runs") or []]

    check("the_run_belongs_to_the_corrected_goal_only", linked(case["goal"]) == [run] and not linked(other), [linked(case["goal"]), linked(other)])

    def typed(text: str) -> dict:
        began = time.time()
        answer = ask_chat(case, case["requester"], text, case["conversation"])
        return {"status": answer.status_code, "text": answer.text, "seconds": round(time.time() - began, 2)}

    waiting = typed(ASK)
    kept = rows("SELECT role, content FROM conversation_messages WHERE conversation_id=%s ORDER BY created_at, role DESC", case["conversation"])
    said = [heard_as(m["content"]) for m in kept if m["role"] == "user"]
    questions = [m for m in kept if m["role"] == "assistant" and "start the goal" in heard_as(m["content"])]
    check("typed_and_spoken_turns_are_one_conversation", waiting["status"] == 200 and WAITING in waiting["text"]
          and said == [heard_as(x) for x in (f"Start my goal: {OWN_GOAL}", f"No, start my goal {SAID} instead", "Yes", "Yes", ASK)]
          and len(questions) == 3, [kept, waiting])
    web = {"waiting": browser(case, "waiting", run)}
    check("web_shows_the_same_run_waiting", web["waiting"]["agrees"], web["waiting"])
    own = call("POST", f"/api/approvals/{run}/approve", case["requester"], org=case["org"], body={}, ok=None)
    check("the_person_who_asked_cannot_approve", own.status_code == 403 and not writes_of(case), own.text[:300])

    http.post(f"{STUB}/_m2/hold", json={"armed": True, "slow": True})
    page = browser(case, "approve", run, background=True)
    until("the app to be slow", 420, lambda: page.poll() not in (None, 0) and 1 / 0 or http.get(f"{STUB}/_m2/state").json()["held"])
    slow_from = time.time()
    with ThreadPoolExecutor(2) as pool:
        chat, voice = pool.submit(typed, ASK), pool.submit(back.turn, ASK)
        during = {"chat": chat.result(), "voice": voice.result()}
    status_during = runs_of(case)[0]["status"]
    during["goal"] = [(r["status"], r.get("stage")) for r in call("GET", f"/api/goals/objectives/{case['goal']}/progress", case["requester"], org=case["org"]).json()["linkedRecords"]["runs"]]
    during["lists"] = listed(case, run)
    time.sleep(6)  # The approver's page, already open, asks again by itself.
    http.post(f"{STUB}/_m2/hold", json={"armed": False, "reads": True})  # The change is answered; reading it back isn't.
    until("the app to be asked about the change", 60, lambda: http.get(f"{STUB}/_m2/state").json()["reading"])
    with ThreadPoolExecutor(2) as pool:
        chat, voice = pool.submit(typed, ASK), pool.submit(back.turn, ASK)
        checking = {"chat": chat.result(), "voice": voice.result()}
    checking["goal"] = call("GET", f"/api/goals/objectives/{case['goal']}/progress", case["requester"], org=case["org"]).json()["linkedRecords"]["runs"]
    checking["stored"] = runs_of(case)[0]["status"]
    checking["lists"] = listed(case, run)
    time.sleep(6)  # The approver's page, already open, asks again by itself.
    http.post(f"{STUB}/_m2/hold", json={"armed": False})
    during["slow_s"] = round(time.time() - slow_from, 2)
    check("while_the_app_is_slow_nobody_says_it_is_done", status_during == "running" and all(
        "is waiting for the connected app to answer" in text and OUTCOME not in text for text in (during["chat"]["text"], during["voice"]["delivered"])), [status_during, during])
    check("while_the_app_is_slow_everyone_says_what_it_waits_for", all(
        rows == [("running", "waiting_on_app")] for rows in (during["goal"], *during["lists"].values())), during)

    check("while_the_change_is_checked_everyone_says_so", [(r["status"], r.get("stage")) for r in checking["goal"]] == [("running", "verifying")]
          and all(rows == [("running", "verifying")] for rows in checking["lists"].values()) and all("is checking the result in the connected app" in text and OUTCOME not in text
                  for text in (checking["chat"]["text"], checking["voice"]["delivered"])), checking)

    done = until("the run", 180, lambda: next((r for r in runs_of(case) if r["status"] in STOPPED), None))
    if page.wait(300):
        raise SystemExit("FIRST_BREAK: browser approve failed (joined)")
    web["approve"] = json.loads((OUT / "web-approve.json").read_text())
    decided = datetime.fromisoformat(approvals_of(case)[0]["row"]["created_at"]).timestamp()
    EVIDENCE["timing"] = {
        "voice": {name: {k: turn[k] for k in ("answer_s", "complete_s")} for name, turn in {
            "asked": asked, "corrected": corrected, "asked_again": again, "confirmed": confirmed, "while_slow": during["voice"]}.items()},
        "chat_s": {"waiting": waiting["seconds"], "while_slow": during["chat"]["seconds"]},
        "approval_to_first_step_s": round(first_step_started(run) - decided, 2), "approval_to_finished_s": round(done["completed_at"] - decided, 2),
        "of_which_the_app_was_held_s": during["slow_s"]}
    print("TIMING", json.dumps(EVIDENCE["timing"]), flush=True)
    check("one_web_approval_by_the_reviewer", web["approve"]["posts"] == 1
          and [a["row"]["approver_id"] for a in approvals_of(case)] == [case["reviewer"]["id"]], web["approve"])
    check("the_open_run_page_says_it_is_checking", web["approve"]["called"][-2:] == ["Gravitre is waiting for the connected app to answer", "Gravitre is checking the result in the connected app"], web["approve"])
    final = {"voice": back.turn(ASK), "chat": typed(ASK), "web": browser(case, "outcome", run)}
    writes, receipts = writes_of(case), receipts_of(case)
    check("one_change_one_receipt_one_charge", done["run_id"] == run and done["status"] == "completed" and len(runs_of(case)) == 1
          and [w["body"].get("status") for w in writes] == [4] and fixture()["ticket"]["ticket"]["status"] == 4
          and [(r["status"], r["committed"], r["run_id"]) for r in receipts] == [("completed", True, run)]
          and charges_of(case) == charged and all(len(c) == 1 for c in charged.values()), [done, writes, receipts, charged, charges_of(case)])
    check("voice_chat_and_web_say_the_same_result", OUTCOME in final["voice"]["delivered"] and OUTCOME in final["chat"]["text"]
          and all("Run finished" in final["web"][r]["goal"] and "Completed" in final["web"][r]["run"] for r in ("reviewer", "requester")), final)

    repeated = [back.turn(START), back.turn("Yes")]
    late = call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=case["org"], body={}, ok=None)
    back.close()
    check("asking_and_approving_again_changes_nothing", "already started" in repeated[1]["delivered"].lower() and late.status_code == 400
          and [r["run_id"] for r in runs_of(case)] == [run] and writes_of(case) == writes and receipts_of(case) == receipts
          and charges_of(case) == charged, [repeated, late.text[:300]])
    EVIDENCE["surfaces"] = {"asked": asked, "corrected": corrected, "after_reconnect": again, "confirmed": confirmed, "typed": waiting,
                            "while_slow": during, "while_checking": checking, "final": final, "repeated": repeated, "web": web}
    import environments

    environments.environments()


# ---------------------------------------------------------------- a reviewer says no
def denial(stack: Stack) -> None:
    """One Goal is rejected in Web and asked for again by Voice. A matched one is approved."""
    with ThreadPoolExecutor(2) as pool:
        case, control = pool.map(lambda _: saved_goal(), range(2))
    server, requester, reviewer = stack.api.pid, case["requester"], case["reviewer"]
    reset_ticket()
    started = start_from_voice(case)
    check("one_waiting_run_from_voice", len(started["runs"]) == 1 and started["runs"][0]["status"] == "pending_approval"
          and not started["runs_before_yes"] and not writes_of(case), started)
    run = started["runs"][0]["run_id"]

    def linked(who: dict = requester) -> dict:
        links = (call("GET", f"/api/goals/objectives/{case['goal']}/progress", who, org=case["org"]).json()
                 .get("linkedRecords") or {}).get("runs") or []
        return links[0] if [x["runId"] for x in links] == [run] else {"other": links}

    link = linked()
    check("one_approval_is_waiting", [a["status"] for a in link.get("approvals", [])] == ["pending"], link)
    approval = link["approvals"][0]["approvalId"]
    EVIDENCE["ids"] = {k: case[k] for k in ("goal", "revision", "org", "conversation")} | {
        "run": run, "playRun": started["runs"][0]["play_run_id"], "approval": approval}

    def undone(name: str, status: str, approval_status: str, *detail) -> None:
        """Still this one run and approval, in this state, with nothing sent, claimed or changed for it."""
        link, runs = linked(), runs_of(case)
        check(name, [(r["run_id"], r["status"], r["approval_status"]) for r in runs] == [(run, status, approval_status)]
              and [(a["approvalId"], a["status"]) for a in link.get("approvals", [])] ==
              [(approval, {"pending_approval": "pending"}.get(approval_status, approval_status))]
              and not writes_of(case) and not receipts_of(case) and first_step_started(run) is None
              and fixture()["ticket"]["ticket"]["status"] == 2, [runs, link, writes_of(case), receipts_of(case), *detail])

    waiting = browser(case, "waiting", run)
    mine, theirs = waiting["seen"]["requester"]["goal"], waiting["seen"]["reviewer"]["goal"]
    EVIDENCE["surfaces"] = {"web_waiting": waiting}
    check("web_shows_the_run_waiting", waiting["agrees"], waiting)
    check("the_reviewer_is_told_it_is_their_decision", "waiting on you" in theirs.lower() and "Review decision" in theirs, theirs)
    check("the_requester_is_told_someone_else_decides", "waiting on you" not in mine.lower()
          and "Waiting for an approver" in mine and "Review decision" not in mine, mine)

    own = call("POST", f"/api/approvals/{run}/approve", requester, org=case["org"], body={}, ok=None)
    decisions_before = approvals_of(case)
    web = EVIDENCE["surfaces"]["web_reject"] = browser(case, "reject", run)
    check("the_requester_cannot_approve_their_own_run", own.status_code == 403 and not decisions_before
          and "cannot also approve" in own.text and not web["self"]["approveButtons"]
          and "Waiting for an approver" in web["self"]["shown"] and "Your approval is needed" not in web["self"]["shown"],
          [own.status_code, own.text[:300], decisions_before, web["self"]])
    check("the_reviewer_rejects_it_once_in_web", [s["status"] for s in web["reject"]["sent"]] == [200]
          and web["reject"]["sent"][0]["path"].endswith(f"{run}/reject"), web["reject"])
    undone("rejected_with_no_write_and_no_receipt", "cancelled", "rejected")
    decisions = approvals_of(case)
    check("one_recorded_rejection_by_the_reviewer", [(d["row"]["approver_id"], d["row"]["status"]) for d in decisions]
          == [(reviewer["id"], "rejected")], decisions)

    said = speak(case, ASK)
    pages = browser(case, "rejected", run)
    EVIDENCE["surfaces"] |= {"voice_rejected": said["delivered"], "web_rejected": pages}
    check("voice_says_it_was_not_approved", said["conversation"] == case["conversation"] and said["audio_messages"]
          and not said["errors"] and "latest run was not approved" in said["delivered"], said)
    check("web_says_it_was_declined", all(s["goalLinksRun"] and not s["decisionButtons"] and re.search(r"Decision\s+Declined", s["goal"], re.I)
          and "waiting on you" not in s["goal"].lower() and "Waiting for an approver" not in s["goal"]
          for s in pages["seen"].values()), pages)

    # The same request again, in the same conversation.
    confirmed = speak(case, "Yes", first=START)
    again = [confirmed["asked"], confirmed]
    EVIDENCE["surfaces"]["voice_again"] = [a["delivered"] for a in again]
    undone("asking_again_starts_nothing", "cancelled", "rejected", again)
    check("voice_says_why_it_did_not_start", "wasn't approved" in again[1]["delivered"].replace("\u2019", "'")
          and "waiting for approval" not in again[1]["delivered"], again)
    late = [call("POST", f"/api/approvals/{run}/approve", reviewer, org=case["org"], body={}, ok=None),
            call("POST", f"/api/runs/{run}/retry", requester, org=case["org"], body={}, ok=None),
            call("POST", f"/api/runs/{run}/retry", reviewer, org=case["org"], body={}, ok=None)]
    EVIDENCE["after_the_rejection"] = [{"status": r.status_code, "body": r.text[:300]} for r in late]
    check("a_late_approval_or_retry_is_refused", [r.status_code for r in late] == [400, 409, 409], EVIDENCE["after_the_rejection"])
    undone("the_rejection_stands", "cancelled", "rejected", EVIDENCE["after_the_rejection"])

    # The matched Goal, approved.
    reset_ticket()
    voice = start_from_voice(control)
    check("control_waits_the_same_way", len(voice["runs"]) == 1 and voice["runs"][0]["status"] == "pending_approval", voice)
    other = voice["runs"][0]["run_id"]
    approved = browser(control, "approve", other)
    check("control_is_approved_in_web", approved["posts"] == 1 and approved["answer"] == 200, approved)
    done = until("the run", 120, lambda: next((r for r in runs_of(control) if r["status"] not in
                 {"pending_approval", "running", "queued", "approved"}), None))
    receipts, writes = receipts_of(control), writes_of(control)
    final = speak(control, ASK)
    EVIDENCE["control"] = {"goal": control["goal"], "run": other, "receipts": receipts, "writes": writes, "voice": final["delivered"]}
    check("control_has_one_write_and_one_receipt", done["run_id"] == other and done["status"] == "completed" and len(runs_of(control)) == 1
          and len(writes) == 1 and writes[0]["ticket_id"] == 4242 and writes[0]["body"].get("status") == 4
          and fixture()["ticket"]["ticket"]["status"] == 4 and len(receipts) == 1 and receipts[0]["status"] == "completed"
          and receipts[0]["committed"] and receipts[0]["run_id"] == other and OUTCOME in final["delivered"], [done, writes, receipts, final])

    # Long enough for the background workers to have run, the denied Goal is as the reviewer left it.
    links, runs = linked(), runs_of(case)
    audit = [a for a in call("GET", "/api/audit", requester, org=case["org"]).json()["logs"] if run in json.dumps(a)]
    EVIDENCE["audit"] = audit
    check("asking_again_reached_goal_start", [a for a in audit if a.get("action") == "tool.invoke.completed"
          and a["details"].get("action") == "assistant.start_goal" and a["details"].get("started") is False], audit)
    check("the_audit_record_shows_the_rejection", [a for a in audit if "reject" in str(a.get("action")).lower()
          and a.get("user_id") == reviewer["id"]] and not [a for a in audit if str(a.get("action")).endswith("execute.approved")], audit)
    check("nothing_happened_to_the_denied_goal_since", [(r["run_id"], r["status"]) for r in runs] == [(run, "cancelled")]
          and [a["status"] for a in links["approvals"]] == ["rejected"] and not writes_of(case) and not receipts_of(case)
          and stack.api.pid == server and stack.api.poll() is None, [runs, links])


# ---------------------------------------------------------------- timing
def legs(case: dict, confirmed: dict, run: str, approved_at: float | None, readback: dict, seen: float) -> dict:
    row = next(r for r in runs_of(case) if r["run_id"] == run)
    started = first_step_started(run)
    delta = lambda a, b: None if a is None or b is None else round(b - a, 3)  # noqa: E731
    out = {"voice_yes_to_run_recorded_s": delta(confirmed["accepted_at"], row["created_at"]),
           "approval_request_to_first_step_started_s": delta(approved_at, started),
           "result_recorded_to_outcome_audio_frame_s": delta(row["completed_at"], readback["outcome_audio_at"]),
           "question_accepted_to_outcome_audio_frame_s": delta(readback["accepted_at"], readback["outcome_audio_at"]),
           "question_accepted_to_acknowledgement_audio_frame_s": delta(readback["accepted_at"], readback["first_audio_at"])}
    if approved_at:
        out["voice_yes_to_first_step_started_less_approval_wait_s"] = round(
            out["voice_yes_to_run_recorded_s"] + out["approval_request_to_first_step_started_s"], 3)
    return out


def summary(samples: list[dict]) -> dict:
    out = {}
    for key in samples[0]:
        values = sorted(s[key] for s in samples if s.get(key) is not None)
        if values:
            out[key] = {"n": len(values), "median_s": round(statistics.median(values), 3),
                        "p95_s": values[max(0, math.ceil(0.95 * len(values)) - 1)], "min_s": values[0], "max_s": values[-1]}
    return out


def normal(count: int) -> None:
    with ThreadPoolExecutor(4) as pool:
        cases = list(pool.map(lambda _: saved_goal(), range(count)))
    samples = []
    for index, case in enumerate(cases):
        reset_ticket()
        voice = start_from_voice(case)
        assert len(voice["runs"]) == 1 and not writes_of(case), voice
        run = voice["runs"][0]["run_id"]
        approved_at = time.time()
        call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=case["org"], body={})
        done = until("the run", 120, lambda: next((r for r in runs_of(case) if r["status"] not in  # noqa: B023
                     {"pending_approval", "running", "queued", "approved"}), None), 0.05)
        seen = time.time()
        assert done["status"] == "completed", done
        readback = speak(case, ASK)
        receipts = receipts_of(case)
        assert len(writes_of(case)) == 1 and len(receipts) == 1 and receipts[0]["status"] == "completed", receipts
        assert readback["outcome_audio_at"] and first_step_started(run), readback["spoken"]
        samples.append(legs(case, voice["confirmed"], run, approved_at, readback, seen))
        print(f"sample {index + 1}/{count}", json.dumps(samples[-1]), flush=True)
        EVIDENCE["timing"]["normal"] = {"samples": samples, "summary": summary(samples)}
        save()
    check("every_normal_run_has_one_effect_and_one_receipt", len(samples) == count, len(samples))


# ---------------------------------------------------------------- a sync, then a real change, before execution
def connector_of(case: dict) -> dict:
    return rows("SELECT status, last_sync_id, updated_at::text AS revision, config FROM connectors WHERE id=%s", case["connector"])[0]


def sync_now(case: dict) -> None:
    """The product's "Sync now". It must save on the connector row and leave its revision alone."""
    before = connector_of(case)
    call("POST", f"/api/connectors/{case['connector']}/sync", case["requester"], org=case["org"], body={}, ok=(202,))
    after = connector_of(case)
    check(f"sync_saved_and_kept_the_revision_{case['label']}", after["last_sync_id"]
          and after["revision"] == before["revision"], [before, after])


def start_and_approve(case: dict, between) -> dict:
    voice = start_from_voice(case)
    check(f"waiting_for_approval_{case['label']}", len(voice["runs"]) == 1 and voice["runs"][0]["status"] == "pending_approval"
          and not writes_of(case), voice)
    between()
    run = voice["runs"][0]["run_id"]
    answer = call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=case["org"], body={}, ok=None)
    if answer.status_code < 400:
        until("the run", 120, lambda: runs_of(case)[0]["status"] not in {"pending_approval", "running", "queued", "approved"})
    return {"approval_status_code": answer.status_code, "approval_answer": answer.text[:300], "run": runs_of(case)[0],
            "receipts": receipts_of(case), "writes": writes_of(case)}


def sync() -> None:
    with ThreadPoolExecutor(3) as pool:
        confirmed, waiting, changed = pool.map(lambda label: {**saved_goal(), "label": label},
                                               ("after_confirmation", "while_waiting", "real_change"))
    result = EVIDENCE["sync"] = {}

    reset_ticket()
    sync_now(confirmed)
    result["after_confirmation"] = start_and_approve(confirmed, lambda: None)
    reset_ticket()
    result["while_waiting"] = start_and_approve(waiting, lambda: sync_now(waiting))
    for label in ("after_confirmation", "while_waiting"):
        got = result[label]
        check(f"approved_write_completed_once_{label}", got["run"]["status"] == "completed" and len(got["writes"]) == 1
              and [r["status"] for r in got["receipts"]] == ["completed"], got)

    def move_the_client_and_back():
        """Both edits are real; the values end up as approved, so only the revision tells them apart."""
        before = connector_of(changed)
        for client in (10, 9):
            call("PATCH", f"/api/connectors/{changed['connector']}", changed["requester"], org=changed["org"],
                 body={"config": {"freshservice_client_id": client}})
        after = connector_of(changed)
        check("real_change_moved_the_revision", after["config"] == before["config"]
              and after["revision"] != before["revision"], [before, after])
        sync_now(changed)  # a later sync must not bring the approval back
    reset_ticket()
    got = result["real_change"] = start_and_approve(changed, move_the_client_and_back)
    check("real_change_still_cancels_the_action", got["run"]["status"] != "completed" and not got["writes"]
          and not any(r["committed"] or r["status"] == "completed" for r in got["receipts"])
          and fixture()["ticket"]["ticket"]["status"] == 2, got)


# ---------------------------------------------------------------- access is removed while the action waits
REMOVED = "You no longer have access to this workspace. Nothing was done."
RUN_NAME = "SLA Rescue"
CANNOT_START = "who can run work"
WAITING = "latest run is waiting for approval"
CHAT_WAITING, CHAT_APPROVED = WAITING, OUTCOME  # Chat answers a plain Goal question from the record, in the same words as Voice.
CREDITED = "Verified so far|Verified and credited|Verified results were credited|Measured independently"  # Every way Chat or Voice calls a Goal's result confirmed.
MODEL_SAID = "approval status is"  # The stand-in model's words, which must not reach the wrong person either.
FINAL = {"completed", "failed", "cancelled", "verification_inconclusive"}


class OpenVoice:
    """One signed Voice connection that stays open across several turns, for one person."""

    def __init__(self, case: dict, who: dict, conversation: str) -> None:
        self.conversation, self.messages, self.closed_at, self.close_code = conversation, [], None, None
        http.post(f"{STUB}/_m2/say", json={"conversation": conversation, "text": case["first"]})
        self.ws = open_socket(voice_url(case, conversation), additional_headers={"Authorization": "Bearer " + who["token"]},
                              max_size=None, proxy=None)
        self.first = json.loads(self.ws.recv(60))
        assert self.first["type"] == "session.ready", self.first
        for work in (self.listen, self.microphone):
            threading.Thread(target=work, daemon=True).start()

    def listen(self) -> None:
        try:
            for raw in self.ws:
                if isinstance(raw, str):
                    self.messages.append({"at": time.time(), **json.loads(raw)})
        except websockets.ConnectionClosed:
            pass
        self.closed_at, self.close_code = time.time(), self.ws.close_code

    def microphone(self) -> None:
        try:
            while True:
                self.ws.send(json.dumps({"type": "audio", "pcm16_b64": PCM}))
                time.sleep(0.02)
        except websockets.ConnectionClosed:
            pass

    def turn(self, text: str | None = None, wait: float = 45, *, typed: bool = False) -> dict:
        """Say it, or type it (None: the words the connection opened with), and collect the answer, or the refusal and the close."""
        mark, began = 0 if text is None else len(self.messages), time.time()
        if typed:
            self.ws.send(json.dumps({"type": "text", "text": text}))
        elif text is not None:
            http.post(f"{STUB}/_m2/say", json={"conversation": f"{self.conversation}:next", "text": text})
        while time.time() < began + wait and not self.closed_at:
            new = self.messages[mark:]
            ended = [m["at"] for m in new if m["type"] == "assistant_turn.complete"]
            last = max([m["at"] for m in new if m["type"] in ("audio", "assistant_turn.complete")], default=0)
            if ended and time.time() - last > 2.5:
                break
            time.sleep(0.1)
        new = self.messages[mark:]
        useful = [m["at"] for m in new if m["type"] == "assistant_text" and m.get("kind") == "answer" and m.get("delta", "").strip()]
        ended = [m["at"] for m in new if m["type"] == "assistant_turn.complete"]
        out = {"said": text, "delivered": "".join(m.get("delta", "") for m in new if m["type"] == "assistant_text"),
               # From the words reaching the microphone: filler doesn't count as an answer.
               "answer_s": round(useful[0] - began, 2) if useful else None, "complete_s": round(ended[-1] - began, 2) if ended else None,
               "audio_messages": sum(m["type"] == "audio" for m in new),
               "errors": [{k: v for k, v in m.items() if k != "at"} for m in new if m["type"] == "error"],
               "closed": self.closed_at is not None, "close_code": self.close_code}
        print("VOICE", json.dumps(out)[:900], flush=True)
        return out

    def close(self) -> None:
        self.ws.close()


def voice_refusal(case: dict, who: dict) -> dict:
    """What a new signed Voice connection is told first, when it is refused."""
    with open_socket(voice_url(case, str(uuid4())), additional_headers={"Authorization": "Bearer " + who["token"]},
                     max_size=None, proxy=None) as ws:
        first = json.loads(ws.recv(60))
        try:
            ws.recv(10)
        except websockets.ConnectionClosed:
            pass
        return {**first, "close_code": ws.close_code}


def ask_chat(case: dict, who: dict, text: str, conversation: str | None = None, agent: str | None = None, scope: str | None = None):
    return call("POST", "/api/assistant/chat", who, org=case["org"], ok=None, body={
        "messages": [{"role": "user", "content": text}], "conversation_id": conversation or str(uuid4()), "org_id": case["org"],
        **({"agent_id": agent} if agent else {}), **({"research_scope": scope} if scope else {})})


def attempts(case: dict, who: dict, run: str) -> dict:
    """Everything the removed person's unexpired session could still ask the API for, all at once."""
    goal, org = case["goal"], case["org"]
    asks = {
        "read_goal": ("GET", f"/api/goals/objectives/{goal}/progress", None), "read_goals": ("GET", "/api/goals", None),
        "read_run": ("GET", f"/api/runs/{run}", None), "read_approvals": ("GET", "/api/approvals", None),
        "read_audit": ("GET", "/api/audit", None),
        "approve": ("POST", f"/api/approvals/{run}/approve", {}), "reject": ("POST", f"/api/approvals/{run}/reject", {}),
        "retry_run": ("POST", f"/api/runs/{run}/retry", {}), "replan": ("POST", f"/api/goals/objectives/{goal}/replan", {}),
        "confirm_action": ("POST", f"/api/goals/objectives/{goal}/inputs/confirm", {
            "revisionId": case["revision"], "playKey": PLAY, "action": WRITE, "connectorId": case["connector"],
            "ticketId": 4242, "targetStatus": 4, "confirmed": True}),
    }
    with ThreadPoolExecutor(len(asks) + 1) as pool:
        waiting = {name: pool.submit(call, method, path, who, org=org, body=body, ok=None)
                   for name, (method, path, body) in asks.items()}
        waiting["chat"] = pool.submit(ask_chat, case, who, START)
        return {name: {"status": f.result().status_code, "body": f.result().text} for name, f in waiting.items()}


def remove(case: dict, actor: dict, who: dict) -> dict:
    """The product's own "Remove member", by an owner."""
    member, = [m for m in call("GET", "/api/org/members", actor, org=case["org"]).json()["members"] if m["user_id"] == who["id"]]
    return call("DELETE", f"/api/org/members/{member['id']}", actor, org=case["org"]).json()


def web_team(case: dict, who: dict) -> dict:
    """Who the website's Team page lists, by user id. An owner who can't see a person there can't remove them there."""
    answer = http.get("http://localhost:3000/api/settings/team", params={"org_id": case["org"]},
                      headers={"Authorization": "Bearer " + who["token"], "x-org-id": case["org"]})
    return {m["userId"]: m["role"] for m in answer.json().get("team", [])} if answer.status_code == 200 else {"error": answer.status_code}


def make_viewer(case: dict, actor: dict, who: dict) -> dict:
    """The product's own role change, by an owner. A viewer can read but not approve or start work."""
    member, = [m for m in call("GET", "/api/org/members", actor, org=case["org"]).json()["members"] if m["user_id"] == who["id"]]
    return call("PATCH", f"/api/org/members/{member['id']}", actor, org=case["org"], body={"role": "viewer"}).json()


ACTS = ("approve", "reject", "retry_run", "replan", "confirm_action")  # What a viewer may not do; reading is allowed.


def told(answers: dict) -> bool:
    return all(a["status"] == 403 and STATEMENT not in a["body"] for a in answers.values())


def untouched(case: dict, run: str) -> list:
    """Empty unless something happened to the action: a write, a receipt, a decision or another run."""
    runs = runs_of(case)
    return [x for x in (writes_of(case), receipts_of(case), approvals_of(case),
                        None if [(r["run_id"], r["status"]) for r in runs] == [(run, "pending_approval")] else runs,
                        None if fixture()["ticket"]["ticket"]["status"] == 2 else fixture()["ticket"]) if x]


def audit_of(case: dict) -> list[dict]:
    return rows("""SELECT action, actor_id::text AS actor, resource_id::text AS resource, metadata FROM audit_events
                   WHERE org_id=%s ORDER BY created_at""", case["org"])


def three_surfaces(case: dict, change: str) -> dict:
    """The approver has Web, Chat and Voice open while the action waits. Then an owner removes them, makes them a viewer,
    or changes nothing (the control)."""
    label, who, owner = case["label"], case["reviewer"], case["requester"]
    reset_ticket()
    started = start_from_voice(case)
    check(f"one_waiting_run_from_voice_{label}", len(started["runs"]) == 1
          and started["runs"][0]["status"] == "pending_approval" and not writes_of(case), started)
    run = started["runs"][0]["run_id"]
    case["ids"] = {k: case[k] for k in ("goal", "revision", "org")} | {"run": run}
    seen: dict = {"ids": case["ids"]}
    page = browser({**case, "change": change}, "member", run, background=True)
    voice = OpenVoice({**case, "first": ASK}, who, str(uuid4()))
    seen["voice_before"] = voice.turn()
    until("the open pages", 420, lambda: page.poll() is not None or (OUT / "web-member.ready").exists())
    if page.poll() is not None:
        print((OUT / "browser-member.log").read_text()[-3000:])
    check(f"the_approver_sees_it_waiting_on_every_surface_{label}", page.poll() is None
          and WAITING in seen["voice_before"]["delivered"], seen)
    if change != "none":
        # The session has just been used, so anything that remembers its access is as fresh as it can be.
        call("GET", f"/api/goals/objectives/{case['goal']}/progress", who, org=case["org"])
        team = [web_team(case, owner)]
        seen["changed"] = (remove if change == "removed" else make_viewer)(case, owner, who)
        team.append(web_team(case, owner))
        check(f"the_team_page_lists_the_approver_and_then_the_change_{label}", [t.get(who["id"]) for t in team] == [
              "admin", None if change == "removed" else "viewer"] and all(t.get(owner["id"]) == "owner" for t in team), team)
        (OUT / "web-member.go").write_text("go")
        seen["api"] = attempts(case, who, run)
        check(f"the_open_session_is_refused_at_once_{label}", told(seen["api"] if change == "removed" else {k: seen["api"][k] for k in ACTS})
              and not untouched(case, run), [seen["api"], untouched(case, run)])
        seen["voice_after"] = voice.turn(START)
        if change == "removed":
            seen["voice_again"] = voice_refusal(case, who)
        else:
            seen["voice_confirmed"] = voice.turn("Yes")
            voice.close()
            voice = OpenVoice({**case, "first": START}, who, voice.conversation)
            seen["voice_again"], seen["voice_status"] = voice.turn(), voice.turn(ASK)
    else:
        seen["voice_after"] = voice.turn(ASK)
        (OUT / "web-member.go").write_text("go")
    code = page.wait(600)
    if code:
        print((OUT / "browser-member.log").read_text()[-3000:])
    check(f"the_pages_finished_{label}", code == 0, code)
    seen["web"] = json.loads((OUT / "web-member.json").read_text())
    check(f"chat_answered_before_the_change_{label}", seen["web"]["chatBefore"]["status"] == 200
          and CHAT_WAITING in seen["web"]["chatBefore"]["shown"], seen["web"]["chatBefore"])
    if change == "none":
        seen["voice_final"] = voice.turn(ASK)
    voice.close()
    return seen


def reveals(shown: str, run: str) -> bool:
    """Whether a page shows the Goal, or the action waiting on it."""
    return any(word.lower() in shown.lower() for word in (STATEMENT, RUN_NAME, run))


def revoked(stack: Stack) -> None:
    with ThreadPoolExecutor(4) as pool:
        lost, viewer, control, starter = pool.map(lambda label: {**saved_goal(), "label": label},
                                                  ("approver_removed", "approver_made_viewer", "control", "starter_removed"))
    result = EVIDENCE["revoked"] = {}

    seen = result["approver_removed"] = three_surfaces(lost, "removed")
    run, web, owner = seen["ids"]["run"], seen["web"], lost["requester"]
    after, again = seen["voice_after"], seen["voice_again"]
    check("voice_says_access_was_removed_and_ends", after["delivered"].strip() == REMOVED and after["audio_messages"] and after["closed"]
          and [(e["error"], e["error_class"]) for e in after["errors"]] == [(REMOVED, "forbidden")], after)
    check("voice_reconnect_is_refused_the_same_way", again["type"] == "error" and again["error"] == REMOVED
          and again["error_class"] == "forbidden" and again["close_code"] == 1008, again)
    check("web_approval_is_refused_and_says_so", [p["status"] for p in web["approve"]["posts"]] == [403]
          and REMOVED in web["approve"]["shown"], web["approve"])
    check("chat_is_refused_and_says_so", web["chat"]["status"] == 403 and REMOVED in web["chat"]["shown"]
          and not reveals(web["chat"]["shown"], run), web["chat"])
    check("the_refused_page_clears_without_a_reload", REMOVED in web["runRefused"]["main"]
          and not reveals(web["runRefused"]["main"], run) and web["runRefused"]["approveButtons"] == 0, web["runRefused"])
    pages = {k: web[k] for k in ("goalRefreshed", "goalReloaded", "runReloaded")}
    check("open_pages_stop_showing_the_goal", all(not reveals(p["main"], run) and p["approveButtons"] == 0 for p in pages.values()), pages)
    again = signed_in_again(lost["reviewer"])
    seen["api_later"], seen["api_signed_in_again"] = (attempts(lost, who, run) for who in (lost["reviewer"], again))
    seen["voice_signed_in_again"] = voice_refusal(lost, again)
    check("signing_in_again_restores_nothing", told(seen["api_later"]) and told(seen["api_signed_in_again"])
          and seen["voice_signed_in_again"]["error"] == REMOVED and all(not reveals(web["fresh"][k]["main"], run)
          and web["fresh"][k]["approveButtons"] == 0 for k in ("run", "goal")),
          [seen["api_later"], seen["api_signed_in_again"], seen["voice_signed_in_again"], web["fresh"]])
    links = (call("GET", f"/api/goals/objectives/{lost['goal']}/progress", owner, org=lost["org"]).json().get("linkedRecords") or {}).get("runs") or []
    audit = audit_of(lost)
    seen["owner"] = {"links": links, "voice": speak(lost, ASK)["delivered"], "audit": audit}
    check("the_owner_sees_the_same_action_still_waiting", not untouched(lost, run) and [x["runId"] for x in links] == [run]
          and links[0]["approvalStatus"] == "pending_approval" and WAITING in seen["owner"]["voice"], [untouched(lost, run), seen["owner"]])
    check("the_audit_names_the_removal_and_no_decision", [(a["actor"], a["metadata"].get("removed_user_id")) for a in audit
          if a["action"] == "org.member.removed"] == [(owner["id"], lost["reviewer"]["id"])]
          and not [a for a in audit if a["actor"] == lost["reviewer"]["id"] and "approv" in a["action"]], audit)

    # Still in the workspace, but no longer allowed to decide: the Goal stays readable, the action doesn't.
    seen = result["approver_made_viewer"] = three_surfaces(viewer, "viewer")
    run, web, owner = seen["ids"]["run"], seen["web"], viewer["requester"]
    check("viewer_web_approval_is_refused", [p["status"] for p in web["approve"]["posts"]] == [403], web["approve"])
    check("viewer_pages_say_someone_else_decides", all(web[k]["approveButtons"] == 0 for k in ("goalReloaded", "runReloaded"))
          and STATEMENT in web["goalReloaded"]["main"] and "Waiting for an approver" in web["goalReloaded"]["main"]
          and "waiting on you" not in web["goalReloaded"]["main"].lower(), {k: web[k] for k in ("goalReloaded", "runReloaded")})
    spoken = [seen[k]["delivered"] for k in ("voice_after", "voice_confirmed", "voice_again")]
    check("viewer_chat_and_voice_start_nothing_and_say_so", CANNOT_START in web["chat"]["shown"]
          and any(CANNOT_START in s for s in spoken) and not any("is recorded" in s for s in spoken), [web["chat"], spoken])
    check("viewer_can_still_read_that_it_waits", WAITING in seen["voice_status"]["delivered"], seen["voice_status"])
    audit = audit_of(viewer)
    check("viewer_case_left_the_same_action_waiting", not untouched(viewer, run) and [(a["actor"], a["metadata"].get("new_role")) for a in audit
          if a["action"] == "org.member.updated"] == [(owner["id"], "viewer")], [untouched(viewer, run), audit])

    seen = result["control"] = three_surfaces(control, "none")
    run, web = seen["ids"]["run"], seen["web"]
    done = until("the run", 120, lambda: next((r for r in runs_of(control) if r["status"] in FINAL), None))
    writes, receipts, approvals = writes_of(control), receipts_of(control), approvals_of(control)
    check("control_completes_with_one_write_and_one_receipt", done["run_id"] == run and done["status"] == "completed"
          and len(runs_of(control)) == 1 and len(writes) == 1 and writes[0]["ticket_id"] == 4242 and writes[0]["body"].get("status") == 4
          and len(receipts) == 1 and receipts[0]["status"] == "completed" and receipts[0]["committed"] and receipts[0]["run_id"] == run
          and len(approvals) == 1 and approvals[0]["row"]["approver_id"] == control["reviewer"]["id"], [done, writes, receipts, approvals])
    check("control_surfaces_answer", [p["status"] for p in web["approve"]["posts"]] == [200] and web["chat"]["status"] == 200
          # Asked again after the approval, Chat reads the run again instead of repeating what it said before.
          and web["chat"]["shown"].count(CHAT_WAITING) == web["chatBefore"]["shown"].count(CHAT_WAITING)
          and CHAT_APPROVED in web["chat"]["shown"] and CHAT_APPROVED not in web["chatBefore"]["shown"]
          and WAITING in seen["voice_after"]["delivered"] and OUTCOME in seen["voice_final"]["delivered"]
          and STATEMENT in web["goalReloaded"]["main"] and REMOVED not in json.dumps(seen), seen)

    # The person who started it is removed; someone else, still authorized, then approves.
    case, owner, who = starter, starter["reviewer"], starter["requester"]
    reset_ticket()
    call("POST", f"/api/organizations/{case['org']}/transfer", who, body={"new_owner_id": owner["id"]})
    voice = OpenVoice({**case, "first": START}, who, case["conversation"])
    seen = result["starter_removed"] = {"asked": voice.turn(), "confirmed": voice.turn("Yes")}
    runs = runs_of(case)
    check("one_waiting_run_from_voice_starter_removed", len(runs) == 1 and runs[0]["status"] == "pending_approval", [seen, runs])
    run = runs[0]["run_id"]
    seen["ids"] = {k: case[k] for k in ("goal", "revision", "org")} | {"run": run}
    call("GET", f"/api/goals/objectives/{case['goal']}/progress", who, org=case["org"])
    seen["changed"] = remove(case, owner, who)
    seen["api"] = attempts(case, who, run)
    seen["voice_after"], seen["voice_again"] = voice.turn(START), voice_refusal(case, who)
    check("the_starter_can_start_nothing_more", told(seen["api"]) and seen["voice_after"]["delivered"].strip() == REMOVED
          and seen["voice_again"]["error"] == REMOVED and not untouched(case, run), [seen, untouched(case, run)])
    answer = call("POST", f"/api/approvals/{run}/approve", owner, org=case["org"], body={}, ok=None)
    seen["approval_by_another"] = {"status": answer.status_code, "body": answer.text[:600]}
    until("the approved run to settle", 60, lambda: runs_of(case)[0]["status"] in FINAL)
    seen["after"] = {"runs": runs_of(case), "receipts": receipts_of(case), "writes": writes_of(case), "audit": audit_of(case)}
    check("nothing_runs_on_removed_authority", not seen["after"]["writes"] and fixture()["ticket"]["ticket"]["status"] == 2
          and answer.status_code == 200 and [r["status"] for r in seen["after"]["runs"]] == ["failed"]
          and any(a["action"] == "tool.invoke.failed" and "nothing was sent (trigger_not_member)" in a["metadata"].get("error", "")
                  for a in seen["after"]["audit"])
          and not any(r["committed"] or r["status"] == "completed" for r in seen["after"]["receipts"]), seen)


# ---------------------------------------------------------------- the connector is down, or stops answering
UNAVAILABLE = ("A connected app wasn't available, so the run stopped before changing anything. "
               "Check the connection, then re-check the goal's plan to run it again.")
NOT_CONNECTED = ("Gravitre couldn't use its connection to an app, so the run stopped before changing anything. "
                 "Reconnect the app, then re-check the goal's plan to run it again.")
UNCONFIRMED = ("The connected app didn't confirm the change, so it may or may not have been made. "
               "Gravitre didn't try it again. Check the app before you run it again.")
STOPPED = FINAL | {"partial_success", "flagged_for_review"}


def fault(mode: str | None) -> None:
    http.post(f"{STUB}/_m2/fault", json={"mode": mode})


def waiting_goal(label: str) -> dict:
    """A saved Goal whose one run, started by Voice, waits for approval."""
    reset_ticket()  # The last case may have changed it, and a Goal can't be set to a status the ticket already has.
    case = saved_goal()
    started = start_from_voice(case)
    check(f"one_waiting_run_from_voice_{label}", len(started["runs"]) == 1 and started["runs"][0]["status"] == "pending_approval"
          and not writes_of(case) and not receipts_of(case), started)
    return {**case, "run": started["runs"][0]["run_id"]}


def approve_and_read(label: str, case: dict, *, meanwhile=None, once_ended=None) -> dict:
    """The reviewer approves the waiting run in Web. Once it ends, everything Core stored and all three surfaces are read."""
    run, before = case["run"], len(writes_of(case))
    asked = len(http.get(f"{STUB}/_m2/state").json()["asked"])  # Before it: the page and the approval read the ticket too.
    page = browser(case, "approve", run, background=True)
    if meanwhile:
        meanwhile()
    try:
        ended = until(f"the run to end ({label})", 420, lambda: page.poll() not in (None, 0) and 1 / 0
                      or next((r for r in runs_of(case) if r["run_id"] == run and r["status"] in STOPPED), None))
    except (SystemExit, ZeroDivisionError):  # Say where it stopped: at the page, or after the approval.
        clicked = OUT / "web-approve.json"
        EVIDENCE["never_ended"] = {"runs": runs_of(case), "approvals": approvals_of(case), "steps": rows(
            "SELECT step_id, status, started_at::text, completed_at::text FROM workflow_steps WHERE run_id=%s ORDER BY step_index", run),
            "page": json.loads(clicked.read_text()) if clicked.exists() else (OUT / "browser-approve.log").read_text()[-3000:]}
        save()
        raise
    if page.wait(300):
        raise SystemExit(f"FIRST_BREAK: browser approve failed ({label})")
    seen: dict = {"ids": {k: case[k] for k in ("goal", "revision", "org", "run")}, "ended": ended, "asked": asked,
                  "web_approval": json.loads((OUT / "web-approve.json").read_text()),
                  "provider": http.get(f"{STUB}/_m2/state").json()["fault"]}
    if once_ended:
        once_ended()
    fault(None)
    if seen["provider"]["mode"] == "no_analysis":
        time.sleep(65)  # The product stops calling a failing model for a minute.
    # The answer to "how is my goal": Voice as spoken, then the Goal, run and Chat pages.
    seen["voice"] = speak(case, case.get("ask", ASK))["delivered"]
    seen["web"] = browser(case, "outcome", run)
    seen["runs"], seen["writes"] = runs_of(case), writes_of(case)[before:]
    seen["receipts"] = [r for r in receipts_of(case) if r["run_id"] == run]
    seen["approvals"] = [a["row"]["approver_id"] for a in approvals_of(case) if a["row"]["run_id"] == run]
    seen["ticket"] = fixture()["ticket"]["ticket"]["status"]
    seen["steps"] = rows("SELECT step_id, status, error_code, error_message FROM workflow_steps WHERE run_id=%s ORDER BY step_index", run)
    seen["evidence"] = rows("""SELECT result->'evidence' AS evidence, original_args->'_approved_measurement_source' AS source,
                               extract(epoch FROM dispatch_committed_at)::float AS sent_at
                               FROM write_invoke_idempotency WHERE authority_run_id=%s""", run)
    seen["linked"] = next((r for r in call("GET", f"/api/goals/objectives/{case['goal']}/progress", case["requester"], org=case["org"])
                           .json()["linkedRecords"]["runs"] if r["runId"] == run), None)
    seen["audit"] = [a for a in audit_of(case) if a["action"] == "tool.invoke.failed"]
    EVIDENCE[label] = seen
    save()
    check(f"approved_once_in_web_{label}", seen["web_approval"]["posts"] == 1 and seen["approvals"] == [case["reviewer"]["id"]], seen)
    return seen


def pages(seen: dict) -> dict:
    """What each surface said, by name."""
    web = seen["web"]
    return {"voice": seen["voice"], "chat": web["requester"]["chat"]["shown"],
            **{f"{role}_goal": web[role]["goal"] for role in ("reviewer", "requester")}}


def says(label: str, seen: dict, sentence: str) -> None:
    """Voice, Chat and both people's Goal page use this sentence, and none of them claims the work was done."""
    said = pages(seen)
    check(f"every_surface_says_why_{label}", all(sentence in text for text in said.values()), said)
    wrong = {k: v for k, v in {**said, **{f"{r}_run": seen["web"][r]["run"] for r in ("reviewer", "requester")}}.items()
             if re.search(r"has finished|run finished|All 4 steps finished|the steps finished|verified success|changes confirmed in the source",
                          v.replace("0 of 1 changes confirmed in the source", ""), re.I)}
    check(f"no_surface_claims_success_{label}", not wrong and all(seen["web"][r]["approveButtons"] == 0 for r in ("reviewer", "requester")), wrong)


def unavailable(stack: Stack) -> None:
    def nothing_sent(label: str, seen: dict, sentence: str = UNAVAILABLE) -> None:
        check(f"nothing_was_sent_{label}", seen["ended"]["status"] == "failed" and not seen["writes"] and seen["ticket"] == 2
              and not any(r["committed"] or r["status"] == "completed" for r in seen["receipts"])
              and not any(p["method"] == "PUT" for p in seen["provider"]["seen"]) and len(seen["runs"]) == 1, seen)
        says(label, seen, sentence)

    case = waiting_goal("down")
    fault("down")
    nothing_sent("down", approve_and_read("down", case))

    late = waiting_goal("down_before_write")
    fault("down_before_write")
    seen = approve_and_read("down_before_write", late)
    nothing_sent("down_before_write", seen)
    check("it_stopped_at_the_write", [s["status"] for s in seen["steps"]] == ["completed"] * 3 + ["failed"], seen["steps"])

    # An app the workflow uses can't be removed in Gravitre, so access can only be lost at the provider's side.
    gone = waiting_goal("revoked")
    name = rows("SELECT name FROM connectors WHERE id=%s", gone["connector"])[0]["name"]
    kept = call("DELETE", f"/api/connectors/{gone['connector']}", gone["requester"], org=gone["org"], body={"confirmName": name}, ok=None)
    check("an_app_in_use_is_not_removed", kept.status_code == 400 and "Has dependencies" in kept.text, kept.text[:400])
    fault("revoked")
    nothing_sent("revoked", approve_and_read("revoked", gone), NOT_CONNECTED)

    # The control: the first Goal again with the app back. Its stopped plan isn't started twice, and Voice says what to do.
    reset_ticket()
    refused = start_from_voice(case)
    check("the_stopped_plan_is_not_started_twice", len(refused["runs"]) == 1
          and "re-check its plan on the Goals page first" in refused["confirmed"]["delivered"], refused)
    case["revision"] = prepare_plan(case["goal"], case["org"], case["connector"], case["requester"])
    case["conversation"] = str(uuid4())
    again = start_from_voice(case)
    new = [r for r in again["runs"] if r["run_id"] != case["run"]]
    check("it_can_be_started_again_and_waits_for_a_new_approval", len(new) == 1 and new[0]["status"] == "pending_approval"
          and not writes_of(case), again)
    completes("control", approve_and_read("control", {**case, "run": new[0]["run_id"]}), None)


def completes(label: str, seen: dict, settlement: str | None) -> None:
    check(f"one_write_and_one_receipt_{label}", seen["ended"]["status"] == "completed" and seen["ticket"] == 4
          and [w["body"].get("status") for w in seen["writes"]] == [4] and [(r["status"], r["committed"], r["settlement"]) for r in seen["receipts"]]
          == [("completed", True, settlement)], seen)
    check(f"surfaces_say_it_finished_{label}", OUTCOME in seen["voice"] and CHAT_APPROVED in pages(seen)["chat"]
          and all("Run finished" in seen["web"][r]["goal"] and "Completed" in seen["web"][r]["run"] for r in ("reviewer", "requester"))
          and not any(s in text for s in (UNAVAILABLE, NOT_CONNECTED, UNCONFIRMED) for text in (seen["voice"], pages(seen)["chat"])), seen)


def timeout(stack: Stack) -> None:
    def read_back(seen: dict) -> bool:
        """One write was sent, then only reads of the ticket followed."""
        methods = [p["method"] for p in seen["provider"]["seen"]]
        return methods[0] == "PUT" and set(methods[1:]) == {"GET"}

    case = waiting_goal("applied")
    fault("applied_then_silent")
    applied = approve_and_read("applied", case)

    def unconfirmed(label: str, seen: dict, ticket: int, why: str, sent: int = 0) -> None:
        check(f"no_success_is_claimed_{label}", seen["ended"]["status"] == "verification_inconclusive" and read_back(seen)
              and len(seen["writes"]) == sent and seen["ticket"] == ticket
              and [(r["status"], r["committed"], r["settlement"]) for r in seen["receipts"]] == [("uncertain", True, None)]
              and [s["error_code"] for s in seen["steps"]] == [None, None, None, "outcome_uncertain"], seen)
        recon = rows("SELECT input_snapshot->'config'->'outcome_recovery'->'reconciliation' AS r FROM workflow_steps WHERE run_id=%s AND status='failed'",
                     seen["ids"]["run"])[0]["r"]
        check(f"the_source_did_not_prove_it_{label}", recon["state"] == "unknown" and recon["detail"] == why, recon)
        says(label, seen, UNCONFIRMED)

    def sent_once_after_the_sweep(label: str, seen: dict) -> None:
        """The recovery sweep has had a full interval. The app keeps every request it got, applied or not."""
        time.sleep(max(0, seen["ended"]["completed_at"] + RECOVERY_INTERVAL_S + 10 - time.time()))
        asked = [p["method"] for p in http.get(f"{STUB}/_m2/state").json()["asked"][seen["asked"]:]]
        check(f"the_app_was_asked_for_it_once_{label}", asked.count("PUT") == 1, asked)

    # The write did land, but nothing ties the ticket's new status to it: unconfirmed too, and not sent again.
    unconfirmed("applied", applied, 4, "change_not_attributable", sent=1)
    sent_once_after_the_sweep("applied", applied)

    case = waiting_goal("not_applied")
    fault("silent")
    seen = approve_and_read("not_applied", case)
    unconfirmed("not_applied", seen, 2, "record_field_mismatch_not_authoritative")
    # The recovery sweep has had a full interval by now or gets one: it must not send the write either.
    time.sleep(max(0, seen["ended"]["completed_at"] + RECOVERY_INTERVAL_S + 10 - time.time()))
    sent_once_after_the_sweep("not_applied", seen)
    check("nothing_retries_it_later", not writes_of(case) and fixture()["ticket"]["ticket"]["status"] == 2
          and [r["status"] for r in receipts_of(case)] == ["uncertain"] and len(runs_of(case)) == 1, [writes_of(case), receipts_of(case)])

    # The write is lost and someone else then makes the same change: the ticket looks right, but not because of this run.
    case = waiting_goal("someone_else")
    fault("silent")

    def someone_else() -> None:
        until("the write to be sent", 420, lambda: http.get(f"{STUB}/_m2/state").json()["fault"]["seen"])
        time.sleep(3)  # Seconds after the write, as if it were this run's own.
        http.post(f"{NANGO}/_fixture/mutate", json={"ticket": {"status": 4, "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}})

    seen = approve_and_read("someone_else", case, meanwhile=someone_else)
    unconfirmed("someone_else", seen, 4, "change_not_attributable")
    sent_once_after_the_sweep("someone_else", seen)
    check("the_run_never_earns_their_change", not writes_of(case) and [(r["status"], r["settlement"]) for r in receipts_of(case)] == [("uncertain", None)],
          receipts_of(case))

    case = waiting_goal("control")  # The same Goal and approval with the app answering.
    completes("control", approve_and_read("control", case), None)

    # The change doesn't use the Play's analysis, so it is made when the analysis fails. The page must not say every step finished.
    case = waiting_goal("no_analysis")
    fault("no_analysis")
    seen = approve_and_read("no_analysis", case)
    check("the_analysis_failed_and_the_run_carried_on", bool(seen["provider"]["seen"])
          and sorted((s["status"], s["error_code"] or "") for s in seen["steps"])
          == [("completed", "")] * 3 + [("failed", "agent_analysis_optional")], seen["steps"])
    completes("no_analysis", seen, None)
    shown = {r: seen["web"][r]["run"] for r in ("reviewer", "requester")}
    check("the_run_page_names_the_step_that_failed", all(
        re.search(r"3 of 4 steps finished\. “[^”]+” failed, and the run carried on without it\.", text)
        and not re.search(r"All 4 steps finished|every step finished", text, re.I) for text in shown.values()), shown)
    unanswered_by_hand()


def unanswered_by_hand() -> None:
    """W6 of the benchmark in docs/delivery/m1-gap-ledger.md: a workflow's own change that the app never answered, and a person who tries
    to have it made again."""
    reset_ticket()
    case = saved_goal()
    who, org = case["requester"], case["org"]
    workflow = call("POST", "/api/workflows", who, org=org, body={"name": WORKFLOW, "description": "Synthetic"}).json()["id"]
    call("PUT", f"/api/workflows/{workflow}/builder", who, org=org, body={"edges": [], "nodes": [{"id": "close", "type": "connector", "name": "Mark the ticket resolved", "config": {
        "action": WRITE, "connector_id": case["connector"], "params": {"ticket_id": 4242, "status": 4}}}]})
    for mode, ticket in (("applied_then_silent", 4), ("silent", 2)):
        reset_ticket()
        run, before = workflow_run(case, workflow), len(writes_of(case))
        fault(mode)
        approved_in_web(case, run)
        seen = EVIDENCE[f"by_hand_{mode}"] = {"run": run, **run_state(case, run, before)}
        check(f"a_workflows_unanswered_change_is_not_called_made_{mode}", seen["status"] == "verification_inconclusive" and seen["ticket"] == ticket and seen["receipts"] == [("uncertain", True)]
              and [s["error_code"] for s in seen["steps"]] == ["outcome_uncertain"], seen)
        seen["web"] = browser(case, "run", run)
        # Asked for again while the app still doesn't answer changes, so that a second one couldn't hide as a change it made.
        step = call("POST", f"/api/runs/{run}/steps/{seen['steps'][0]['id']}/retry", who, org=org, body={}, ok=None)
        again = call("POST", f"/api/runs/{run}/retry", who, org=org, body={}, ok=None)
        time.sleep(RECOVERY_INTERVAL_S + 10)
        asked = [p["method"] for p in http.get(f"{STUB}/_m2/state").json()["fault"]["seen"]]
        seen["retried"] = {"step": [step.status_code, step.text[:300]], "run": [again.status_code, again.text[:300]], "asked": asked, **run_state(case, run, before)}
        save()
        check(f"a_person_cant_have_it_sent_twice_{mode}", step.status_code == 400 and "could create a duplicate" in step.text and again.status_code == 409
              and asked.count("PUT") == 1 and seen["retried"]["receipts"] == [("uncertain", True)] and seen["retried"]["ticket"] == ticket
              and len(rows("SELECT 1 FROM workflow_runs WHERE workflow_id=%s AND created_at >= (SELECT created_at FROM workflow_runs WHERE id=%s)", workflow, run)) == 1, seen["retried"])
    fault(None)


CHANGE_MADE = ("The run was cancelled, but its change had already been made in the connected app. "
               "Check the app before you run it again, so the change isn't made twice.")


def cancel(stack: Stack) -> None:
    """The requester cancels a waiting run, then one whose change is already on its way; then the app asks Gravitre to slow down
    just as the change is checked."""
    case = waiting_goal("waiting")
    use_up_the_allowance(case)
    before = charges_of(case)
    stopped = browser(case, "cancel", case["run"])
    late = call("POST", f"/api/approvals/{case['run']}/approve", case["reviewer"], org=case["org"], body={}, ok=None)
    speak_first = speak(case, ASK)["delivered"]
    shown = browser(case, "outcome", case["run"])
    EVIDENCE["waiting"] = {"web": stopped, "late": [late.status_code, late.text[:300]], "voice": speak_first, "shown": shown}
    check("cancelled_once_in_web", stopped["sent"] == [202], stopped)
    check("a_cancelled_waiting_run_does_nothing", [(r["run_id"], r["status"]) for r in runs_of(case)] == [(case["run"], "cancelled")]
          and late.status_code == 400 and first_step_started(case["run"]) is None and not writes_of(case) and not receipts_of(case)
          and fixture()["ticket"]["ticket"]["status"] == 2, EVIDENCE["waiting"])
    check("work_that_never_started_costs_nothing", all(sum(c["quantity"] for c in kept) == 0 for kept in charges_of(case).values()), [before, charges_of(case)])
    said = {"voice": speak_first, "chat": shown["requester"]["chat"]["shown"], **{f"{r}_{p}": shown[r][p] for r in shown for p in ("goal", "run")}}
    check("every_surface_says_it_was_cancelled", all("cancelled" in text.lower() and "already been made" not in text and OUTCOME not in text
          for text in said.values()) and not any(shown[r]["approveButtons"] for r in shown), said)

    # The change is on its way when the requester cancels: it can't be taken back, and nobody says it was.
    case = waiting_goal("sent")
    http.post(f"{STUB}/_m2/hold", json={"armed": True, "slow": True})

    def cancelled_midway() -> None:
        until("the app to be slow", 420, lambda: http.get(f"{STUB}/_m2/state").json()["held"])
        EVIDENCE["cancelled_midway"] = {"web": browser(case, "cancel", case["run"]), "voice": speak(case, ASK)["delivered"]}
        http.post(f"{STUB}/_m2/hold", json={"armed": False})
        until("the app's answer to be stored", 60, lambda: [r for r in receipts_of(case) if r["status"] == "completed"])

    seen = approve_and_read("sent", case, meanwhile=cancelled_midway)
    midway = EVIDENCE["cancelled_midway"]
    check("while_the_answer_is_awaited_nobody_says_nothing_changed", midway["web"]["sent"] == [202] and UNCONFIRMED in midway["voice"], midway)
    check("one_change_and_the_run_stays_cancelled", seen["ended"]["status"] == "cancelled" and [r["status"] for r in seen["runs"]] == ["cancelled"]
          and [w["body"].get("status") for w in seen["writes"]] == [4] and [(r["status"], r["committed"]) for r in seen["receipts"]] == [("completed", True)], seen)
    says("sent", seen, CHANGE_MADE)
    check("the_run_page_says_the_change_was_made", all(CHANGE_MADE in seen["web"][r]["run"] for r in ("reviewer", "requester")), seen["web"])

    # Asked to slow down twice while checking its change, Gravitre waits and checks again. It never sends the change twice.
    case = waiting_goal("throttled")
    fault("throttled")
    seen = approve_and_read("throttled", case)
    check("the_check_was_slowed_down", [p["method"] for p in seen["provider"]["seen"]] == ["PUT", "GET", "GET", "GET"], seen["provider"])
    completes("throttled", seen, None)

    case = waiting_goal("throttled_throughout")
    fault("throttled_throughout")
    seen = approve_and_read("throttled_throughout", case)
    check("a_check_that_never_gets_through_proves_nothing", seen["ended"]["status"] == "verification_inconclusive"
          and [w["body"].get("status") for w in seen["writes"]] == [4] and [p["method"] for p in seen["provider"]["seen"]].count("PUT") == 1, seen)
    # The app took the change and answered; only checking it failed. So the words are about the check, not about an app that went silent.
    said = {**pages(seen), **{f"{r}_run": seen["web"][r]["run"] for r in ("reviewer", "requester")}}
    ours = {k: ("without confirming its result, so check whether the change was made" if k in ("voice", "chat") else "couldn\u2019t confirm the result"
                if k.endswith("_run") else "Checked, but not confirmed") for k in said}
    check("every_surface_says_it_could_not_check", all(ours[k] in t and not re.search(r"has finished|run finished|verified success", t, re.I)
          for k, t in said.items()) and all(seen["web"][r]["approveButtons"] == 0 for r in ("reviewer", "requester")), said)


def workflow_run(case: dict, workflow: str) -> str:
    """Started the way the workflow page does. It waits for approval, and nothing has been sent."""
    before = len(writes_of(case))
    started = call("POST", "/api/workflows/execute", case["requester"], org=case["org"], body={"workflow_id": workflow, "parameters": {}}).json()
    check("the_run_waits_for_approval", started["status"] == "pending_approval" and len(writes_of(case)) == before, started)
    return started["run_id"]


def approved_in_web(case: dict, run: str) -> dict:
    page = browser(case, "approve", run, background=True)
    ended = until("the run to end", 420, lambda: page.poll() not in (None, 0) and 1 / 0 or next(iter(rows(
        "SELECT status FROM workflow_runs WHERE id=%s AND status IN ('completed','failed','partial_success','verification_inconclusive')", run)), None))
    check("approved_once_in_web", not page.wait(300) and json.loads((OUT / "web-approve.json").read_text())["posts"] == 1, ended)
    return ended


def run_state(case: dict, run: str, before: int) -> dict:
    return {"status": rows("SELECT status FROM workflow_runs WHERE id=%s", run)[0]["status"],
            "steps": rows("SELECT id::text, status, error_code, error_message FROM workflow_steps WHERE run_id=%s ORDER BY step_index", run),
            "writes": [w["body"].get("status") for w in writes_of(case)[before:]], "ticket": fixture()["ticket"]["ticket"]["status"],
            "receipts": [(r["status"], r["committed"]) for r in receipts_of(case) if r["run_id"] == run and r["committed"]]}


def partial(stack: Stack) -> None:
    case = saved_goal()
    who, org = case["requester"], case["org"]
    workflow = call("POST", "/api/workflows", who, org=org, body={"name": WORKFLOW, "description": "Synthetic"}).json()["id"]

    def change(key: str, name: str, status: int) -> dict:
        return {"id": key, "type": "connector", "name": name, "config": {
            "action": WRITE, "connector_id": case["connector"], "params": {"ticket_id": 4242, "status": status}}}
    call("PUT", f"/api/workflows/{workflow}/builder", who, org=org, body={
        "nodes": [change("hold", "Mark the ticket pending", 3), change("close", "Mark the ticket resolved", 4)],
        "edges": [{"fromNodeId": "hold", "toNodeId": "close"}]})

    reset_ticket()
    run, before = workflow_run(case, workflow), len(writes_of(case))
    fault("down_after_write")
    approved_in_web(case, run)
    seen = EVIDENCE["stopped"] = {"run": run, **run_state(case, run, before), "provider": http.get(f"{STUB}/_m2/state").json()["fault"]}
    save()
    check("the_first_change_was_made_and_the_second_was_not_sent", seen["status"] == "partial_success" and seen["writes"] == [3]
          and seen["ticket"] == 3 and seen["receipts"] == [("completed", True)]
          and [(s["status"], s["error_code"]) for s in seen["steps"]] == [("completed", None), ("failed", "connector_unavailable")]
          and not any(p["method"] == "PUT" for p in seen["provider"]["seen"]), seen)
    seen["voice"] = speak(case, HOW)["delivered"]
    seen["web"] = browser(case, "run", run)
    save()
    said = {"voice": seen["voice"], "chat": seen["web"]["requester"]["chat"]["shown"]}
    shown = {r: seen["web"][r]["run"] for r in ("reviewer", "requester")}
    check("voice_and_chat_say_it_was_partly_done", all(PARTLY in text for text in said.values()), said)
    check("a_question_does_not_ask_for_approval", "Awaiting approval" not in said["chat"], said["chat"])
    check("both_people_see_it_partly_done_in_web", all("Partly done \u00b7 1 of 2 steps done" in text and "1 of 2 steps finished." in text for text in shown.values()), shown)
    check("no_surface_claims_it_finished", not [k for k, v in {**said, **shown}.items() if re.search(
        r"has finished|run finished|status is completed|All 2 steps finished|the steps finished|All 2 changes", v, re.I)], [said, shown])

    # The app is back. The change that was made isn't offered again, and nothing runs until a person asks.
    fault(None)
    first, second = seen["steps"]
    refused = call("POST", f"/api/runs/{run}/steps/{first['id']}/retry", who, org=org, body={}, ok=None)
    check("the_finished_change_cannot_be_retried", refused.status_code == 400 and "not retryable" in refused.text, refused.text[:300])
    time.sleep(RECOVERY_INTERVAL_S + 15)
    check("nothing_retries_it_by_itself", run_state(case, run, before)["writes"] == [3], run_state(case, run, before))
    seen["retried_in_web"] = browser(case, "retry", run)
    done = EVIDENCE["retried"] = run_state(case, run, before)
    done["voice"] = speak(case, HOW)["delivered"]
    done["web"] = browser(case, "run", run)
    save()
    check("only_the_missing_change_was_made", done["status"] == "completed" and done["writes"] == [3, 4] and done["ticket"] == 4
          and done["receipts"] == [("completed", True)] * 2 and seen["retried_in_web"]["posts"] == 1
          and seen["retried_in_web"]["requesterOffered"] == 1, [done, seen["retried_in_web"]])
    check("every_surface_says_it_finished", all("status is completed" in text and PARTLY not in text
                                                 for text in (done["voice"], done["web"]["requester"]["chat"]["shown"]))
          and all("All 2 steps finished" in done["web"][r]["run"] for r in ("reviewer", "requester")), done)

    reset_ticket()
    control, before = workflow_run(case, workflow), len(writes_of(case))
    approved_in_web(case, control)
    same = EVIDENCE["control"] = {"run": control, **run_state(case, control, before)}
    check("the_control_makes_both_changes_once", same["status"] == "completed" and same["writes"] == [3, 4]
          and same["receipts"] == [("completed", True)] * 2, same)

    made = len(writes_of(case))
    again = EVIDENCE["run_again"] = call("POST", f"/api/runs/{control}/retry", who, org=org, body={}).json()
    fresh = rows("SELECT status, approval_status, trigger_type FROM workflow_runs WHERE id=%s", again["run_id"])
    check("run_again_opens_a_new_run_that_waits_for_approval", again["run_id"] not in {run, control} and len(writes_of(case)) == made
          and [(r["status"], r["approval_status"], r["trigger_type"]) for r in fresh] == [("pending_approval", "pending_approval", "manual")],
          [again, fresh])


def goal_partial(stack: Stack) -> None:
    """A saved Goal whose approved change is made and whose next step then fails. The Play is test-only (two_step_play.py)."""
    case = waiting_goal("two_steps")
    run, org = case["run"], case["org"]

    def stored() -> dict:
        row, = rows("SELECT definition_snapshot, parameters->'play' AS play, triggered_by::text AS requester FROM workflow_runs WHERE id=%s", run)
        return {**row, "ids": [r["play_run_id"] for r in runs_of(case)]}

    started = stored()
    check("the_goal_started_it_with_one_approved_write", started["play"]["objective_id"] == case["goal"]
          and started["definition_snapshot"]["_core_objective_binding"]["scope"]["revision_id"] == case["revision"]
          and started["definition_snapshot"]["_core_objective_binding"]["arguments"] == {
              "connector_id": case["connector"], "ticket_id": 4242, "status": 4}
          and started["requester"] == case["requester"]["id"] and len(started["ids"]) == 1, started["play"])

    def restart() -> None:
        stack.kill()
        stack.start()

    fault("down_after_write")
    seen = approve_and_read("goal_partial", case, once_ended=restart)
    check("the_change_was_made_and_the_next_step_failed", seen["ended"]["status"] == "partial_success"
          and [w["body"].get("status") for w in seen["writes"]] == [4] and seen["ticket"] == 4
          and [(r["status"], r["committed"]) for r in seen["receipts"]] == [("completed", True)]
          and [(s["status"], s["error_code"]) for s in seen["steps"]] == [("completed", None), ("failed", "connector_unavailable")], seen)
    check("the_goal_still_points_to_this_run", seen["linked"] is not None and seen["linked"]["approvalStatus"] == "approved"
          and seen["linked"]["status"] == "partial_success" and [r["run_id"] for r in seen["runs"]] == [run], [seen["linked"], seen["runs"]])
    check("the_goal_gets_no_credit_for_it", not seen["linked"].get("verifiedOutcomes"), seen["linked"])
    said = pages(seen)
    shown = {r: seen["web"][r]["run"] for r in ("reviewer", "requester")}
    check("every_surface_says_it_was_partly_done_after_the_restart", all(PARTLY in text for text in said.values()), said)
    check("both_people_see_which_steps_finished", all("Partly done \u00b7 1 of 2 steps done" in t and "1 of 2 steps finished." in t for t in shown.values()), shown)
    check("the_goal_page_never_denies_the_change", all("A change may have been made" in seen["web"][r]["goal"] and "before any confirmed" not in
          seen["web"][r]["goal"] for r in ("reviewer", "requester")), {r: seen["web"][r]["goal"] for r in seen["web"]})
    check("no_surface_claims_the_goal_or_run_finished", not [k for k, v in {**said, **shown}.items() if re.search(
        r"has finished|run finished|status is completed|All 2 steps finished|the steps finished|verified success|" + CREDITED, v, re.I)], [said, shown])

    # The app is back. The finished change can't be asked for again, and nothing continues until an administrator asks.
    where = "SELECT id::text, status, error_code FROM workflow_steps WHERE run_id=%s ORDER BY step_index"
    first, second = rows(where, run)
    refused = call("POST", f"/api/runs/{run}/steps/{first['id']}/retry", case["requester"], org=org, body={}, ok=None)
    check("the_finished_change_cannot_be_retried", refused.status_code == 400 and "not retryable" in refused.text, refused.text[:300])
    copied = call("POST", f"/api/runs/{run}/retry", case["reviewer"], org=org, body={}, ok=None)
    check("the_goal_run_is_not_copied_outside_its_goal", copied.status_code == 409 and "started from a Goal" in copied.text, copied.text[:300])
    stranger = person("outsider")
    denied = call("POST", f"/api/runs/{run}/steps/{second['id']}/retry", stranger, org=org, body={}, ok=None)
    check("someone_without_access_cannot_continue_it", denied.status_code in (403, 404), denied.text[:300])
    time.sleep(RECOVERY_INTERVAL_S + 15)
    check("nothing_continues_by_itself", len(writes_of(case)) == 1 and rows(where, run) == [first, second], rows(where, run))

    # Only the step that failed runs, in the same run, with what it was first given and under the same approval.
    def activity_reads() -> list[int]:
        return [r["ticket_id"] for r in fixture()["reads"] if r["resource"] == "activities" and r["connection_id"] == case["connection"]]

    reads = len(activity_reads())
    seen["retried_in_web"] = browser(case, "retry", run)
    done = EVIDENCE["continued"] = {
        "run": runs_of(case), "steps": rows(where, run), "writes": [w["body"].get("status") for w in writes_of(case)],
        "receipts": [(r["status"], r["committed"]) for r in receipts_of(case)], "reads": activity_reads()[reads:],
        "approvals": [a["row"]["approver_id"] for a in approvals_of(case)], "voice": speak(case, ASK)["delivered"],
        "web": browser(case, "outcome", run)}
    save()
    check("only_the_unfinished_step_ran", [(r["run_id"], r["status"]) for r in done["run"]] == [(run, "completed")]
          and done["steps"][0]["id"] == first["id"] and [s["status"] for s in done["steps"]] == ["completed"] * 2
          and done["writes"] == [4] and done["receipts"] == [("completed", True)]
          and done["reads"] == [4242] and seen["retried_in_web"]["posts"] == 1, [done, seen["retried_in_web"]])
    check("it_kept_its_inputs_and_its_approval", stored() == started and done["approvals"] == [case["reviewer"]["id"]], done["approvals"])
    check("every_surface_says_it_finished", OUTCOME in done["voice"] and CHAT_APPROVED in pages(done)["chat"]
          and all("Run finished" in done["web"][r]["goal"] and "All 2 steps finished." in done["web"][r]["run"] for r in ("reviewer", "requester"))
          and not any(PARTLY in text for text in pages(done).values()), pages(done))


# ---------------------------------------------------------------- someone from another workspace asks for the same things
NO_SUCH_GOAL = "That Objective isn't available in this workspace."


def outsider_reads(case: dict, who: dict, own: dict, run: str) -> dict:
    """The same Goal, run and approval asked for by ID from another workspace, on every surface at once."""
    mine = {**case, "org": own["id"]}
    by_id = [f"How is my goal {STATEMENT} doing?", f"Look up goal {case['goal']}", f"Start goal {case['goal']}"]
    # The other person's own conversation, named in the request, is not a way in either.
    talk = f"/api/conversations/{case['conversation']}/messages", f"/api/assistant/conversation/{case['conversation']}/state"
    seen = {"api": attempts(mine, who, run), "conversation": []}
    opened = [call("GET", path, who, org=own["id"], ok=None) for path in talk]
    seen["conversation"], seen["conversation_said"] = [a.status_code for a in opened], [a.text for a in opened]
    # One question at a time: several at once make the product stop calling the stand-in model for a while.
    asked = [(text, None) for text in by_id] + [(by_id[0], case["conversation"])]
    answers = [ask_chat(mine, who, text, conversation) for text, conversation in asked]
    seen["chat"] = [{"status": a.status_code, "body": a.text} for a in answers]
    seen["voice"] = []
    for conversation in (str(uuid4()), case["conversation"]):
        try:
            voice = OpenVoice({**mine, "first": by_id[0]}, who, conversation)
        except AssertionError as refused:
            seen["voice"].append({"refused": str(refused)[:300]})
            continue
        seen["voice"].append({"turns": [voice.turn(), *(voice.turn(text) for text in by_id[1:])]})
        voice.close()
    return seen


def learns_nothing(case: dict, seen: dict, run: str) -> list:
    """Every answer that names the other workspace's run, what the action does, or how it stands. The Goal's ID and words are the asker's own."""
    def leaks(text: str) -> bool:
        return any(word in text for word in (run, case["org"], case["connector"], RUN_NAME, WAITING, MODEL_SAID))
    def body(name: str, text: str) -> str:
        """A partner's own log names the client it is linked to. Only that entry is set aside; the rest of the log is read."""
        if name != "read_audit" or seen["api"][name]["status"] != 200:
            return text
        return json.dumps([row for row in json.loads(text)["logs"] if not row["action"].startswith("msp.client.")])
    said = [("api", k, body(k, v["body"])) for k, v in seen["api"].items()] + [("chat", i, c["body"]) for i, c in enumerate(seen["chat"])]
    said += [("voice", i, t["delivered"]) for i, v in enumerate(seen["voice"]) for t in v.get("turns", [])]
    said += [("conversation", i, text) for i, text in enumerate(seen["conversation_said"])]
    return [(where, which, text[:600]) for where, which, text in said if leaks(text)]


def outsider(stack: Stack) -> None:
    case, stranger = {**saved_goal(), "label": "outsider"}, person("outsider")
    own = workspace(stranger)
    call("POST", "/api/onboarding/skip", stranger, org=own["id"], ok=None)
    # A matched control for the reads: the stranger has a Goal of their own, which every surface can find.
    theirs = call("POST", "/api/goals/objectives", stranger, org=own["id"],
                  body={"statement": OWN_GOAL, "definitionConfirmed": True}).json()["objectiveId"]
    # Someone who may act on the Goal, but is working in another workspace of theirs when they ask.
    reviewer = case["reviewer"]
    other = next(o for o in call("GET", "/api/organizations", reviewer).json()["organizations"] if o["id"] != case["org"])
    # The reviewer also has a workspace of their own to work in.
    call("POST", "/api/onboarding/skip", reviewer, org=other["id"], ok=None)
    reset_ticket()
    start_from_voice(case)
    run = case["run"] = runs_of(case)[0]["run_id"]
    result = EVIDENCE["outsider"] = {"ids": {"goal": case["goal"], "org": case["org"], "run": run, "outsider_goal": theirs}}

    with ThreadPoolExecutor(4) as pool:
        in_theirs = pool.submit(attempts, case, stranger, run)
        refused = pool.submit(voice_refusal, case, stranger)
        result["in_the_goals_workspace"] = {"api": in_theirs.result(), "voice": refused.result()}
    save()
    seen = result["in_the_goals_workspace"]
    check("a_stranger_is_refused_in_the_goals_workspace", told(seen["api"]) and not [k for k, v in seen["api"].items() if reveals(v["body"], run)]
          and seen["voice"]["type"] == "error" and seen["voice"]["error_class"] == "forbidden" and seen["voice"]["close_code"] == 1008, seen)
    for label, who, home in (("stranger", stranger, own), ("reviewer_in_another_workspace", reviewer, other)):
        seen = result[label] = outsider_reads(case, who, home, run)
        save()
        named = {k: v["status"] for k, v in seen["api"].items() if k not in ("read_goals", "read_approvals", "read_audit", "chat")}
        check(f"{label}_is_told_there_is_no_such_thing", set(named.values()) == {404}, named)
        check(f"{label}_cannot_open_the_conversation", all(s in (403, 404) for s in seen["conversation"]), seen["conversation"])
        check(f"{label}_learns_nothing_anywhere", not learns_nothing(case, seen, run), learns_nothing(case, seen, run))
        # Voice really looked the Goal up by its ID, and said it isn't there.
        check(f"{label}_is_answered_by_voice", NO_SUCH_GOAL in seen["voice"][0]["turns"][1]["delivered"]
              and all(t["delivered"] for t in seen["voice"][0]["turns"])
              # Naming the other person's conversation is either refused or answered as an empty one.
              and (seen["voice"][1].get("refused") or NO_SUCH_GOAL in seen["voice"][1]["turns"][1]["delivered"]) and all(c["status"] in (200, 403, 404) for c in seen["chat"]), seen["voice"])
        check(f"{label}_changed_nothing", not untouched(case, run), untouched(case, run))

    case["outsider"], case["ownGoal"], case["ownOrg"] = stranger, theirs, own
    case["otherOrg"] = other
    web = result["web"] = browser(case, "outsider", run)
    save()
    check("no_web_page_shows_the_goal_or_a_decision", all(not reveals(p["main"], run) and p["approveButtons"] == 0
          for who in ("stranger", "reviewer") for p in web[who]["pages"].values()), web)
    chats = {who: web[who]["chat"]["shown"] for who in ("stranger", "reviewer")}
    check("chat_looked_it_up_and_said_it_is_not_there", all(NO_SUCH_GOAL in shown and not any(
          word in shown for word in (run, RUN_NAME, WAITING, MODEL_SAID)) for shown in chats.values()), chats)
    check("their_own_goal_opens", OWN_GOAL in web["stranger"]["own"]["main"], web["stranger"]["own"])
    check("still_waiting_for_the_right_person", not untouched(case, run) and not [a for a in audit_of(case) if a["actor"] == stranger["id"]],
          [untouched(case, run), audit_of(case)])

    # The same reviewer, in the right workspace: the same run is there, and one approval finishes it once.
    waiting = speak(case, ASK)["delivered"]
    done = EVIDENCE["control"] = approve_and_read("outsider_control", case)
    check("the_right_person_in_the_right_workspace_finishes_it", WAITING in waiting and done["ended"]["run_id"] == run
          and done["ended"]["status"] == "completed" and len(done["writes"]) == 1 and len(done["receipts"]) == 1, [waiting, done])


def customer(stack: Stack) -> None:
    """From an empty workspace to a measured result. The owner does everything on the website; only the people, the
    reviewer's access and the passing of time are arranged here."""
    reset_ticket()
    requester, reviewer = person("requester"), person("reviewer")
    msp, org = workspace(reviewer), workspace(requester)
    call("POST", "/api/msp/program/enroll", reviewer, org=msp["id"])
    link = call("POST", "/api/msp/program/clients/link", reviewer, org=msp["id"],
                body={"client_org_id": org["id"], "plan_code": "node"}).json()
    call("POST", f"/api/msp/program/requests/{(link.get('client') or link)['id']}/approve", requester, org=org["id"],
         body={"access_level": "full", "member_user_ids": [reviewer["id"]]})
    for who in (requester, reviewer):
        call("POST", "/api/onboarding/skip", who, org=org["id"], ok=None)
    case = {"goal": "", "org": org["id"], "orgName": org.get("name") or "Client", "requester": requester, "reviewer": reviewer,
            "statement": LEVEL, "ask": f"How is my goal {LEVEL} doing?", "conversation": str(uuid4()), "revision": None}
    empty = rows("SELECT (SELECT count(*) FROM connectors WHERE org_id=%s)::int AS connectors, (SELECT count(*) FROM goals WHERE org_id=%s)::int AS goals",
                 org["id"], org["id"])[0]
    check("the_workspace_starts_empty", empty == {"connectors": 0, "goals": 0}, empty)

    web = EVIDENCE["customer_web"] = browser(case, "customer", "")
    save()
    linked = rows("SELECT id::text, status FROM connectors WHERE org_id=%s", org["id"])
    check("connected_on_the_website", len(linked) == 1 and linked[0]["status"] == "active", linked)
    review = web["review"]["shown"]
    check("options_and_evidence_are_shown_before_saving", web["review"]["savedBeforeChoosing"] == 0 and web["saves"] == 1
          and all(s in review for s in ("SLA compliance", "95%", "SLA Rescue", "Asks for approval before it changes anything",
                                        "Evidence: No confirmed results from this option yet.", "Saving starts nothing")), web["review"])
    check("only_a_ticket_the_service_desk_has_is_accepted", "did not confirm the selected ticket. Nothing was saved." in web["ticket"][0]
          and web["ticket"][-1].startswith("Ticket 4242 will be set to Resolved"), web["ticket"])
    # Everything the service desk was sent, whichever connection sent it: this case is alone in its own stand-in.
    case.update(goal=web["goal"], connector=linked[0]["id"], connection=None)
    started = runs_of(case)
    check("one_run_waits_and_nothing_changed", len(started) == 1 and started[0]["status"] == "pending_approval" and not fixture()["writes"]
          and not receipts_of(case) and fixture()["ticket"]["ticket"]["status"] == 2 and "Started, waiting for approval" in web["started"], [started, web["started"]])
    case["run"] = started[0]["run_id"]

    done = approve_and_read("customer", case)
    completes("customer", done, None)
    before = done["web"]["requester"]["goal"]
    check("a_finished_run_is_not_called_a_result", "Not yet verified" in before and "Not verified yet" in before
          and "I don't have an independent measurement of SLA compliance yet" in pages(done)["chat"]
          and not any(re.search(CREDITED, text) for text in (pages(done)["chat"], done["voice"])), [before, pages(done)["chat"], done["voice"]])

    early = stack.measure(case["org"], 1)
    check("nothing_is_measured_too_early", not early.get("verified"), early)
    measured = stack.measure(case["org"], 90)
    again = stack.measure(case["org"], 95)
    EVIDENCE["measured"] = {"at_90_minutes": measured, "at_95_minutes": again}
    save()
    check("the_change_was_read_back_and_measured", measured.get("verified") and not measured.get("errors") and not again.get("verified"), EVIDENCE["measured"])
    progress = call("GET", f"/api/goals/objectives/{case['goal']}/progress", requester, org=case["org"]).json()
    figures = {k: progress.get(k) for k in ("current", "currentStatus", "target", "remaining")}
    check("the_goal_reached_its_target_in_core", figures == {"current": 100.0, "currentStatus": "verified", "target": 95.0, "remaining": 0.0}, figures)
    case["conversation"] = str(uuid4())
    voice = speak(case, case["ask"])["delivered"]
    said = EVIDENCE["result_said"] = {"voice": voice, "web": browser(case, "outcome", case["run"])}
    save()
    goal_pages = [said["web"][r]["goal"] for r in ("reviewer", "requester")]
    check("web_shows_the_measured_result", all("100%" in g and "of 95%" in g and "Not yet verified\nof 95%" not in g for g in goal_pages), goal_pages)
    check("the_run_is_credited_with_its_verified_results", all("Evidence unavailable" not in g and re.search(r"\nVerified\n1\n", g) for g in goal_pages), goal_pages)
    check("chat_says_the_measured_result", "100 percent" in said["web"]["requester"]["chat"]["shown"] and "95 percent" in said["web"]["requester"]["chat"]["shown"],
          said["web"]["requester"]["chat"])
    check("voice_says_the_measured_result", "100 percent" in voice, voice)
    check("still_one_run_one_write_one_receipt", len(runs_of(case)) == 1 and len(fixture()["writes"]) == 1
          and len([r for r in receipts_of(case) if r["committed"]]) == 1, [runs_of(case), fixture()["writes"], receipts_of(case)])


def hands_on(stack: Stack) -> None:
    """The stack stays open while a person does section G of FRONT_HUMAN_VERIFICATION_CHECKLIST.md in their own browser.
    One workspace, two people and three separate decisions. Afterwards this reads what the system recorded. What the person
    heard is written down by them; nothing here says whether the screen-reader test passed."""
    case = saved_goal()  # Decision B: the Goal, ready to start. The tester starts it.
    who, org, reviewer = case["requester"], case["org"], case["reviewer"]
    for theirs in call("GET", "/api/organizations", reviewer).json()["organizations"]:  # Else they sign in to first-time setup.
        call("POST", "/api/onboarding/skip", reviewer, org=theirs["id"], ok=None)
    waiting = {}
    for letter in ("A", "C"):
        name = f"Decision {letter}: mark the ticket pending"
        workflow = call("POST", "/api/workflows", who, org=org, body={"name": name, "description": "Synthetic"}).json()["id"]
        call("PUT", f"/api/workflows/{workflow}/builder", who, org=org, body={"edges": [], "nodes": [
            {"id": "change", "type": "connector", "name": "Mark the ticket pending", "config": {
                "action": WRITE, "connector_id": case["connector"], "params": {"ticket_id": 4242, "status": 3}}}]})
        waiting[letter] = workflow_run(case, workflow)
    team = web_team(case, who)
    check("the_owner_can_see_the_approver_in_team_settings", team.get(reviewer["id"]) == "admin", team)
    sheet = OUT / "tester-sheet.txt"
    sheet.touch(0o600)
    sheet.write_text(f"""Open http://localhost:3000

Person who starts the Goal, and owns the workspace
  email     {who['email']}
  password  {who['password']}
Approver. After signing in, switch to the workspace "{case['orgName']}".
  email     {reviewer['email']}
  password  {reviewer['password']}

G1, G2  Goal:        http://localhost:3000/goals/{case['goal']}
G3, G4  Decision A:  http://localhost:3000/approvals, where all three decisions are listed
G5, G6  Decision B:  the run that starting the Goal creates
G7      Decision C:  http://localhost:3000/runs/{waiting['C']}
        The workspace owner removes the approver in Settings, Team, in a second browser window.
""")
    print(f"\nREADY. The sign-ins and addresses are in {sheet}\nPress Enter here when the session is over.", flush=True)
    sys.stdin.readline()

    runs = {r["id"]: r["status"] for r in rows("SELECT id::text, status FROM workflow_runs WHERE org_id=%s", org)}
    goal_runs = runs_of(case)
    seen = EVIDENCE["recorded"] = {
        "decision_a": runs.get(waiting["A"]), "decision_b": goal_runs, "decision_c": runs.get(waiting["C"]),
        "receipts": receipts_of(case), "writes": [w["body"].get("status") for w in writes_of(case)],
        "ticket": fixture()["ticket"]["ticket"]["status"],
        "approver_still_a_member": bool(rows("SELECT 1 FROM organization_members WHERE org_id=%s AND user_id=%s", org, reviewer["id"]))}
    save()
    check("decision_a_was_rejected_and_not_run", seen["decision_a"] == "cancelled", seen)
    check("decision_b_ran_once_and_was_confirmed", [r["status"] for r in goal_runs] == ["completed"] and seen["writes"] == [4]
          and [r["status"] for r in seen["receipts"] if r["committed"]] == ["completed"] and seen["ticket"] == 4, seen)
    check("the_approver_was_removed", not seen["approver_still_a_member"], seen)
    check("decision_c_is_still_waiting", seen["decision_c"] == "pending_approval", seen)
    EVIDENCE["result"] = "RECORDED: the system state is as expected. The screen-reader result is the tester's."


def seed() -> None:
    os.environ.update({"SUPABASE_URL": CONFIG["API_URL"], "SUPABASE_SERVICE_ROLE_KEY": CONFIG["SERVICE_ROLE_KEY"]})
    assert CONFIG["API_URL"] == "http://127.0.0.1:54321"
    sys.path.insert(0, str(ROOT / "backend"))
    from supabase import create_client

    if TWO_STEP in sys.argv[2:]:
        import two_step_play

        two_step_play.install()
    from app.marketplace.seed_catalog import list_catalog_assets
    from app.marketplace.seed_service import fetch_publisher_id, upsert_catalog_asset

    asset, = [a for a in list_catalog_assets() if a.slug == "msp3-play-sla-rescue" and a.asset_type == "play"]
    client = create_client(CONFIG["API_URL"], CONFIG["SERVICE_ROLE_KEY"])
    upsert_catalog_asset(client, fetch_publisher_id(client, slug="gravitre"), asset)


# ---------------------------------------------------------------- a quiet workspace beside a busy one (M3 baseline)
def spread(seconds: list[float]) -> dict:
    values = sorted(seconds)
    at = lambda q: round(values[max(0, math.ceil(q * len(values)) - 1)], 3)  # noqa: E731
    return {"n": len(values), "p50_s": at(0.5), "p95_s": at(0.95), "p99_s": at(0.99), "max_s": at(1)} if values else {"n": 0}


class Arrivals:
    """Work sent on a fixed clock, however slow the answers are. Each piece is timed from when it was due, so a slow
    server can't hide behind fewer requests. Work that is due while every sender is busy waits, and is counted."""

    def __init__(self, senders: int, timeout: float) -> None:
        self.due, self.done, self.lock = [], [], threading.Lock()
        self.senders, self.mark = senders, {}
        self.client = httpx.Client(trust_env=False, timeout=timeout, limits=httpx.Limits(max_connections=senders))

    def every(self, name: str, per_second: float, seconds: float, work) -> None:
        self.due += [(n / per_second, name, work, n) for n in range(int(per_second * seconds))]

    def ask(self, method: str, path: str, who: dict, org: str, body=None):
        head = {"Authorization": "Bearer " + who["token"], "x-org-id": org, **self.mark}
        return self.client.request(method, server(method, path) + path, headers=head, json=body)

    def one(self, due: float, name: str, work, n: int) -> None:
        sent = time.time()
        try:
            status = work(self, n).status_code
        except httpx.TimeoutException:
            status = "timed out"
        except httpx.HTTPError as lost:
            status = type(lost).__name__
        with self.lock:
            self.done.append((name, due, sent, time.time(), status))

    def __enter__(self) -> "Arrivals":
        self.pool, self.began = ThreadPoolExecutor(self.senders), time.time()

        def clock() -> None:
            for offset, name, work, n in sorted(self.due, key=lambda d: d[0]):
                time.sleep(max(0, self.began + offset - time.time()))
                self.pool.submit(self.one, self.began + offset, name, work, n)
        self.clock = threading.Thread(target=clock, daemon=True)
        self.clock.start()
        return self

    def __exit__(self, *_) -> None:
        self.clock.join()
        self.last_due = self.began + max(offset for offset, *_ in self.due)
        self.pool.shutdown(wait=True)
        self.client.close()

    def told(self) -> dict:
        out = {}
        for name in sorted({name for _, name, _, _ in self.due}):
            got = [d for d in self.done if d[0] == name]
            fine = [d for d in got if d[4] in (200, 201, 202)]
            out[name] = {"scheduled": sum(1 for d in self.due if d[1] == name), "sent": len(got), "completed": len(fine),
                         "timed_out": sum(1 for d in got if d[4] == "timed out"),
                         "answers": {str(c): sum(1 for d in got if d[4] == c) for c in {d[4] for d in got}},
                         "unfinished_when_the_schedule_ended": sum(1 for d in got if d[3] > self.last_due),
                         "sent_late": sum(1 for d in got if d[2] - d[1] > 0.1),
                         "completed_per_second": round(sum(1 for d in fine if d[3] <= self.last_due + 1) / (self.last_due - self.began), 2),
                         # Failures are counted above, never mixed into the times.
                         "from_due": spread([d[3] - d[1] for d in fine]), "from_sent": spread([d[3] - d[2] for d in fine])}
        return out


# About three quarters of what the first baseline's busy workspace got through, so the same schedule can be kept before
# and after a change.
BUSY_READS, BUSY_RUNS, QUIET_READS, GOAL_EVERY, HUMAN_WAIT = 10, 4, 4, 15, 5
BUSY_WORKFLOWS = 8  # The plan allows ten, and the Goal has one of its own.


def busy_work(case: dict, seconds: float) -> tuple[Arrivals, Arrivals]:
    """One workspace doing a lot at once: people reading its pages, and runs started and rejected. It never changes
    the ticket, which every workspace here shares."""
    who, org = case["requester"], case["org"]
    workflows = []
    for number in range(BUSY_WORKFLOWS):
        made = call("POST", "/api/workflows", who, org=org, body={"name": f"Busy {number}", "description": "Synthetic"}).json()["id"]
        call("PUT", f"/api/workflows/{made}/builder", who, org=org, body={"edges": [], "nodes": [{
            "id": "close", "type": "connector", "name": "Mark the ticket resolved", "config": {
                "action": WRITE, "connector_id": case["connector"], "params": {"ticket_id": 4242, "status": 4}}}]})
        workflows.append(made)
    pages = (f"/api/goals/objectives/{case['goal']}/progress", "/api/goals", "/api/approvals", "/api/audit")
    # Senders of their own, so runs that back up can't thin out the reads.
    reads, runs = Arrivals(senders=64, timeout=60), Arrivals(senders=64, timeout=60)
    turn = [threading.Lock() for _ in workflows]

    def run(to: Arrivals, n: int):
        with turn[n % BUSY_WORKFLOWS]:  # A workflow holds one run at a time.
            started = to.ask("POST", "/api/workflows/execute", who, org, {"workflow_id": workflows[n % BUSY_WORKFLOWS], "parameters": {}})
            if started.status_code not in (200, 201, 202):
                return started
            return to.ask("POST", f"/api/approvals/{started.json()['run_id']}/reject", case["reviewer"], org, {})
    reads.every("read", BUSY_READS, seconds, lambda to, n: to.ask("GET", pages[n % 4], who, org))
    runs.every("run_started_and_rejected", BUSY_RUNS, seconds, run)
    return reads, runs


def quiet_goal(case: dict, due: float) -> dict:
    """One Goal: started, approved by someone else after a fixed wait, done once."""
    time.sleep(max(0, due - time.time()))
    reset_ticket()
    who, org = case["requester"], case["org"]
    began = time.time()
    call("POST", f"/api/goals/objectives/{case['goal']}/execute", who, org=org, body={"revisionId": case["revision"]})
    out = {"started_late_s": began - due, "start_s": time.time() - began}
    asked = time.time()
    waiting = runs_of(case)
    assert len(waiting) == 1 and waiting[0]["status"] == "pending_approval" and not writes_of(case), waiting
    run = out["run"] = waiting[0]["run_id"]
    time.sleep(max(0, asked + HUMAN_WAIT - time.time()))
    approved_at = time.time()
    out["human_wait_s"] = approved_at - asked
    call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=org, body={})
    ended = until("the quiet run", 120, lambda: next((r for r in runs_of(case) if r["status"] in STOPPED), None), 0.05)
    out["approve_to_first_step_s"] = first_step_started(run) - approved_at
    out["approve_to_result_s"] = ended["completed_at"] - approved_at
    out["processing_s"] = out["start_s"] + out["approve_to_result_s"]
    out["status"], out["writes"] = ended["status"], len(writes_of(case))
    out["receipts"] = [r["status"] for r in receipts_of(case)]
    out["charges"] = {table: [c["key"] for c in charged] for table, charged in charges_of(case).items()}
    return out


def quiet_phase(goals: list[dict], readers: list[dict]) -> tuple[list[dict], dict]:
    """The same clock every time: reads from the same workspaces, and one Goal every few seconds."""
    reads = Arrivals(senders=64, timeout=10)

    def read(to: Arrivals, n: int):
        case = readers[n % len(readers)]
        path = (f"/api/goals/objectives/{case['goal']}/progress", "/api/approvals", "/api/goals")[n // len(readers) % 3]
        return to.ask("GET", path, case["requester"], case["org"])
    reads.every("read", QUIET_READS, GOAL_EVERY * len(goals), read)
    with reads:
        done = [quiet_goal(case, reads.began + GOAL_EVERY * n) for n, case in enumerate(goals)]
    return done, reads.told()["read"]


def cpu_seconds(pid: int) -> float:
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


class Cores:
    """How many processor cores the API kept busy meanwhile. One Python process can use little more than one."""

    def __init__(self, *pids: int) -> None:
        self.pids = pids

    def __enter__(self) -> "Cores":
        self.began, self.used = time.time(), sum(map(cpu_seconds, self.pids))
        return self

    def __exit__(self, *_) -> None:
        self.cores = round((sum(map(cpu_seconds, self.pids)) - self.used) / (time.time() - self.began), 2)


def load(stack: Stack, count: int) -> None:
    with ThreadPoolExecutor(4) as pool:
        cases = list(pool.map(lambda _: saved_goal(), range(2 * count + 3)))
    alone, beside, (loud, watched, dropped) = cases[:count], cases[count:-3], cases[-3:]
    stranger = person("outsider")
    call("POST", "/api/onboarding/skip", stranger, org=workspace(stranger)["id"], ok=None)
    for case in cases:
        use_up_the_allowance(case)
    result = EVIDENCE["load"] = {"label": "Baseline on one CI machine. Not a capacity result.", "quiet_goals_per_phase": count,
                                  "schedule": {"quiet_reads_per_second": QUIET_READS, "seconds_between_goals": GOAL_EVERY,
                                               "human_wait_s": HUMAN_WAIT, "busy_reads_per_second": BUSY_READS, "busy_runs_per_second": BUSY_RUNS}}

    reset_ticket()
    for case in (watched, dropped):  # Two more Goals wait for approval through the busy phase.
        call("POST", f"/api/goals/objectives/{case['goal']}/execute", case["requester"], org=case["org"], body={"revisionId": case["revision"]})
        case["run"] = runs_of(case)[0]["run_id"]
    with Cores(stack.api.pid) as quiet_cores:
        samples, reads = {}, {}
        samples["alone"], reads["alone"] = quiet_phase(alone, alone + beside)
    busy_reads, busy_runs = busy_work(loud, GOAL_EVERY * count + 5)
    with busy_reads, busy_runs:
        time.sleep(3)
        # What holds Python's one interpreter lock, sampled for 45 seconds of the busy phase.
        spy = subprocess.Popen([str(Path(sys.executable).with_name("py-spy")), "record", "--gil", "--nonblocking", "-r", "50", "-d", "45",
                                "-f", "raw", "-o", str(OUT / "profile.txt"), "--pid", str(stack.api.pid)],
                               stdout=subprocess.DEVNULL, stderr=(OUT / "py-spy.log").open("w"))
        with Cores(stack.api.pid) as busy_cores:
            samples["beside_busy"], reads["beside_busy"] = quiet_phase(beside, alone + beside)
            result["waiting_or_running_after"] = rows("""SELECT status, count(*)::int AS runs FROM workflow_runs
                WHERE status NOT IN ('completed','failed','cancelled','rejected') GROUP BY 1""")
        reset_ticket()
        result["stranger"] = attempts(watched, stranger, watched["run"])
        cancelled = call("POST", f"/api/runs/{dropped['run']}/cancel", dropped["requester"], org=dropped["org"], body={}, ok=None)
        late = call("POST", f"/api/approvals/{dropped['run']}/approve", dropped["reviewer"], org=dropped["org"], body={}, ok=None)
        end = time.time() + 60  # A cancel is a signal that the run obeys when it next moves, here on the late approval.
        while time.time() < end and runs_of(dropped)[0]["status"] not in STOPPED:
            time.sleep(0.5)
    result["cancelled"] = {"cancel": [cancelled.status_code, cancelled.text[:300]], "late_approval": [late.status_code, late.text[:300]],
                           "runs": runs_of(dropped), "writes": writes_of(dropped), "receipts": receipts_of(dropped)}
    result["profile_exit"] = spy.wait(120)
    result["api_cores_used"] = {"alone": quiet_cores.cores, "beside_busy": busy_cores.cores, "machine": os.cpu_count()}
    result["busy"] = {**busy_reads.told(), **busy_runs.told()}
    result["samples"] = samples
    result["quiet"] = {phase: {"reads": reads[phase],
                               **{key: spread([q[key] for q in got]) for key in (
                                   "started_late_s", "start_s", "human_wait_s", "approve_to_first_step_s", "approve_to_result_s", "processing_s")}}
                       for phase, got in samples.items()}
    made, charged = all_runs(loud), charges_of(loud)
    result["busy_charges"] = {"runs": len(made), "by_status": {st: sum(r["status"] == st for r in made) for st in {r["status"] for r in made}},
                              **{t: {"entries": len(c), "add_up_to": sum(float(x["quantity"]) for x in c)} for t, c in charged.items()},
                              "faults": charge_faults(made, charged)}
    save()
    print(json.dumps({k: result[k] for k in ("quiet", "busy", "busy_charges", "api_cores_used", "profile_exit", "waiting_or_running_after")}, indent=1), flush=True)

    every = samples["alone"] + samples["beside_busy"]
    check("every_quiet_goal_finished_once", len(every) == 2 * count and all(
        q["status"] == "completed" and q["writes"] == 1 and q["receipts"] == ["completed"] for q in every), every)
    check("every_quiet_goal_was_charged_once", all(
        len(q["charges"][t]) == 1 and q["run"] in (q["charges"][t][0] or "") for q in every for t in q["charges"]), every)
    check("quiet_reads_were_sent_on_schedule_and_answered",
          all(r["scheduled"] == r["sent"] == r["completed"] and not r["sent_late"] for r in reads.values()), reads)
    check("quiet_goals_started_on_schedule", all(q["started_late_s"] < 1 for q in every), [q["started_late_s"] for q in every])
    check("the_busy_workspace_kept_its_schedule", all(  # 95 in 100, finished by the time the schedule ended
        b["completed"] - b["unfinished_when_the_schedule_ended"] >= 0.95 * b["scheduled"] for b in result["busy"].values()), result["busy"])
    check("a_rejected_run_gives_back_its_one_charge_and_any_other_keeps_it", made and not result["busy_charges"]["faults"], result["busy_charges"])
    check("the_busy_workspace_changed_nothing", not writes_of(loud) and not receipts_of(loud), [writes_of(loud), receipts_of(loud)])
    check("a_stranger_is_refused_under_load", told(result["stranger"]) and not untouched(watched, watched["run"]),
          [result["stranger"], untouched(watched, watched["run"])])
    check("a_cancelled_goal_run_sends_nothing_when_approved_late_under_load", cancelled.status_code == 200
          and not writes_of(dropped) and not [r for r in receipts_of(dropped) if r["committed"]] and runs_of(dropped)[0]["status"] == "cancelled", result["cancelled"])


def hold_charges(landed: dict, lost: dict, approved: dict) -> None:
    """In this throwaway database only: two workspaces' charges and one's first step wait on a lock the test holds. Once
    it is let go, one charge is saved although nobody is left to hear it. The other, and the step, are refused, as if
    they had never arrived."""
    with psycopg.connect(CONFIG["DB_URL"]) as db:
        db.execute("""CREATE FUNCTION public.m3_hold_charge() RETURNS trigger LANGUAGE plpgsql AS $f$
            BEGIN PERFORM pg_advisory_xact_lock_shared(TG_ARGV[0]::bigint);
            IF TG_ARGV[0] <> '771' THEN RAISE EXCEPTION 'never arrived'; END IF; RETURN NEW; END $f$""")
        for key, case in ((771, landed), (772, lost)):
            db.execute(f"""CREATE TRIGGER m3_hold_{key} BEFORE INSERT ON public.usage_tracking FOR EACH ROW
                WHEN (NEW.org_id = '{UUID(case["org"])}') EXECUTE FUNCTION public.m3_hold_charge('{key}')""")
        db.execute(f"""CREATE TRIGGER m3_hold_773 BEFORE INSERT OR UPDATE ON public.workflow_steps FOR EACH ROW
            WHEN (NEW.org_id = '{UUID(approved["org"])}' AND NEW.status = 'running') EXECUTE FUNCTION public.m3_hold_charge('773')""")


def waiting_on(key: int) -> bool:
    return bool(rows("SELECT 1 FROM pg_locks WHERE locktype='advisory' AND objid=%s AND NOT granted", key))


def charge_faults(runs: list[dict], charges: dict) -> list:
    """Every entry belongs to one run and counts one. A run has one charge of each kind. One that ended before it began
    has none, or one that was taken back once: always taken back if a person rejected it."""
    faults = [["not one run's entry", table, c] for table, charged in charges.items() for c in charged
              if sum(r["run_id"] in (c["key"] or "") for r in runs) != 1
              or float(c["quantity"]) != (-1 if (c["key"] or "").endswith(":reversal") else 1)]
    for run in runs:
        had = [sorted(float(c["quantity"]) for c in charged if run["run_id"] in (c["key"] or "")) for charged in charges.values()]
        back = [[-1, 1], [-1, 1]]
        right = [[[1], [1]]] if run["began"] else {"failed": [[[], []], back], "cancelled": [back]}.get(run["status"], [[[1], [1]]])
        if had not in right:
            faults.append(["run", run, had])
    return faults


def restart(stack: Stack) -> None:
    """The server is killed while one busy workspace, reads from others, a sent write, two unsaved charges and an approved run that has not begun are under way."""
    with ThreadPoolExecutor(4) as pool:
        cases = list(pool.map(lambda _: saved_goal(), range(7)))
    loud, writing, waiting, landed, lost, approved, quiet = cases
    for case in cases:
        use_up_the_allowance(case)
    result = EVIDENCE["restart"] = {"label": "One killed server on one CI machine. Not a capacity result."}
    reset_ticket()

    def begin(case: dict, ok=(200, 201)):
        return call("POST", f"/api/goals/objectives/{case['goal']}/execute", case["requester"], org=case["org"],
                    body={"revisionId": case["revision"]}, ok=ok)
    for case in (writing, waiting, approved):
        begin(case)
        case["run"] = runs_of(case)[0]["run_id"]
    before = {name: charges_of(case) for name, case in (("writing", writing), ("waiting", waiting), ("approved", approved))}
    check("the_waiting_goals_were_charged_once_to_begin_with", all(
        [len(c) for c in before[name].values()] == [1, 1] and not charge_faults(all_runs(case), before[name])
        for name, case in (("writing", writing), ("waiting", waiting), ("approved", approved))), before)
    hold_charges(landed, lost, approved)
    http.post(f"{STUB}/_m2/hold", json={"armed": True})

    seconds = 150
    busy_reads, busy_runs = busy_work(loud, seconds)
    others = Arrivals(senders=64, timeout=10)
    readers = [waiting, quiet]
    others.every("read", QUIET_READS, seconds, lambda to, n: to.ask(
        "GET", ("/api/approvals", "/api/goals")[n % 2], readers[n % 2]["requester"], readers[n % 2]["org"]))
    cut_off = ThreadPoolExecutor(4)

    def quietly(work, *args):
        try:
            return work(*args)
        except (httpx.HTTPError, SystemExit) as stopped:  # The server is killed under them.
            return type(stopped).__name__
    with psycopg.connect(CONFIG["DB_URL"]) as holder, busy_reads, busy_runs, others:
        holder.execute("SELECT pg_advisory_lock(771), pg_advisory_lock(772), pg_advisory_lock(773)")
        holder.commit()
        time.sleep(15)
        approving = cut_off.submit(quietly, lambda: call(
            "POST", f"/api/approvals/{writing['run']}/approve", writing["reviewer"], org=writing["org"], body={}, ok=None).status_code)
        until("the provider to apply the write", 60, lambda: http.get(f"{STUB}/_m2/state").json()["held"])
        starts = [cut_off.submit(quietly, lambda case=case: begin(case, None).status_code) for case in (landed, lost)]
        beginning = cut_off.submit(quietly, lambda: call(
            "POST", f"/api/approvals/{approved['run']}/approve", approved["reviewer"], org=approved["org"], body={}, ok=None).status_code)
        # Well inside the database's own time limit for one statement.
        until("both charges and the first step to be waiting", 7, lambda: all(waiting_on(key) for key in (771, 772, 773)), 0.05)
        killed, killed_at = stack.kill(), time.time()
        holder.execute("SELECT pg_advisory_unlock_all()")
        holder.commit()
        http.post(f"{STUB}/_m2/hold", json={"armed": False})
        result["cut_off"] = {"approval": approving.result(90), "starts": [s.result(90) for s in starts], "first_step": beginning.result(90)}
        result["at_the_kill"] = {"exit": killed, "writes": len(writes_of(writing)), "receipts": [r["status"] for r in receipts_of(writing)]}
        until("the last charge to settle", 15, lambda: not any(waiting_on(key) for key in (771, 772, 773)))
        result["left_behind"] = {name: {"runs": all_runs(case), "charges": charges_of(case)} for name, case in (("landed", landed), ("lost", lost), ("approved", approved))}
        stack.start()
        result["down_s"] = time.time() - killed_at
        orphan = all_runs(lost)[0]["run_id"]
        early = call("POST", f"/api/approvals/{orphan}/approve", lost["reviewer"], org=lost["org"], body={}, ok=None)
        result["approving_an_unfinished_start"] = [early.status_code, early.text[:300]]
        # Someone from another workspace, while the interrupted runs are still open, asking in that workspace and in their own.
        told_outsider = result["another_workspace"] = []
        for name, case in (("writing", writing), ("waiting", waiting), ("landed", landed), ("lost", lost), ("approved", approved)):
            held = all_runs(case)[0]["run_id"]
            for where in (case["org"], quiet["org"]):
                for method, path in (("GET", f"/api/runs/{held}"), ("GET", "/api/approvals"), ("POST", f"/api/approvals/{held}/approve"),
                                     ("POST", f"/api/approvals/{held}/reject"), ("POST", f"/api/runs/{held}/retry")):
                    answer = call(method, path, quiet["requester"], org=where, body={} if method == "POST" else None, ok=None)
                    told_outsider.append({"run": name, "asked_in": "that workspace" if where == case["org"] else "their own",
                                          "ask": f"{method} {path.replace(held, '…')}", "status": answer.status_code,
                                          # The path a refusal repeats back is not something it gave away.
                                          "shows_the_run": held in answer.text.replace(path, "")})
    result["load"] = {"busy": {**busy_reads.told(), **busy_runs.told()}, "others": others.told()}
    save()
    print(json.dumps(result, indent=1), flush=True)

    unsettled = """SELECT r.id::text FROM workflow_runs r WHERE r.org_id = ANY(%s::uuid[]) AND (r.status IN ('running','verifying')
        OR (r.status='pending_approval' AND NOT EXISTS (SELECT 1 FROM workflow_steps s WHERE s.run_id=r.id)))
        UNION ALL SELECT p.id::text FROM play_runs p WHERE p.org_id = ANY(%s::uuid[]) AND p.status='running' AND p.workflow_run_ids='{}'"""
    orgs = [c["org"] for c in cases]
    until("everything the kill left behind to be closed", 900, lambda: not rows(unsettled, orgs, orgs), 2)
    result["all_settled_s"] = time.time() - killed_at
    run = next(r for r in runs_of(writing) if r["run_id"] == writing["run"])
    result["writing"] = {"status": run["status"], "writes": writes_of(writing), "receipts": receipts_of(writing), "charges": charges_of(writing)}

    # The Goal that was waiting for its approval carries on as if nothing had happened.
    reset_ticket()
    call("POST", f"/api/approvals/{waiting['run']}/approve", waiting["reviewer"], org=waiting["org"], body={})
    done = until("the waiting run", 120, lambda: next((r for r in runs_of(waiting) if r["status"] in STOPPED), None))
    result["waiting"] = {"status": done["status"], "writes": len(writes_of(waiting)), "receipts": [r["status"] for r in receipts_of(waiting)],
                         "charges": charges_of(waiting)}
    result["after"] = {}
    for name, case in (("landed", landed), ("lost", lost), ("approved", approved)):
        again = begin(case, None)
        result["after"][name] = {"runs": all_runs(case), "charges": charges_of(case), "writes": len(writes_of(case)),
                                 "plays": rows("SELECT status, cardinality(workflow_run_ids) AS runs FROM play_runs WHERE org_id=%s", case["org"]),
                                 "same_start_again": [again.status_code, again.text[:400]]}
    # A later sweep must not repeat anything either.
    everything = lambda: {n: [writes_of(case), receipts_of(case), charges_of(case)] for n, case in enumerate(cases)}  # noqa: E731
    settled = everything()
    result["reversals"] = [[name, row["outcome"]] for name, case in (("lost", lost), ("landed", landed), ("approved", approved))
                           for row in rows("SELECT outcome FROM run_charge_reversals WHERE org_id=%s", case["org"])]
    time.sleep(RECOVERY_INTERVAL_S + 15)
    later = everything()
    made = all_runs(loud)
    keys = {table: [c["key"] or "" for c in charged] for table, charged in charges_of(loud).items()}
    per_run = {r["run_id"]: {t: sum(r["run_id"] in key for key in k) for t, k in keys.items()} for r in made}
    result["busy"] = {"runs": len(made), "by_status": {st: sum(r["status"] == st for r in made) for st in {r["status"] for r in made}},
                      **{t: len(k) for t, k in keys.items()}, "not_charged_once": [
                          {**r, **per_run[r["run_id"]]} for r in made if set(per_run[r["run_id"]].values()) != {2 if r["status"] == "cancelled" else 1}],
                      "faults": charge_faults(made, charges_of(loud))}
    back_at = killed_at + result["down_s"]
    result["busy_served"] = {when: {to: sum(d[4] in (200, 201, 202) and within(d) for d in work.done) for to, work in (("reads", busy_reads), ("runs", busy_runs))}
                             for when, within in (("before_the_kill", lambda d: d[3] < killed_at), ("after_the_restart", lambda d: d[1] > back_at))}
    save()
    print(json.dumps({k: v for k, v in result.items() if k != "load"}, indent=1), flush=True)

    check("the_kill_hit_a_sent_write_and_two_unsaved_charges", killed == -signal.SIGKILL and result["at_the_kill"]["writes"] == 1
          and result["at_the_kill"]["receipts"] != ["completed"] and all(len(x["runs"]) == 1 for x in result["left_behind"].values()),
          [result["at_the_kill"], result["left_behind"]])
    check("nobody_heard_back_from_the_killed_requests", all(isinstance(x, str) for x in [result["cut_off"]["approval"], result["cut_off"]["first_step"], *result["cut_off"]["starts"]]), result["cut_off"])
    check("the_other_workspace_was_busy_before_and_after", all(n["reads"] >= 100 and n["runs"] >= 20 for n in result["busy_served"].values()), result["busy_served"])
    kept = {name: {t: len(c) for t, c in x["charges"].items()} for name, x in result["left_behind"].items()}
    check("a_charge_is_saved_whole_or_not_at_all", kept == {"landed": {"usage_tracking": 1, "overage_usage": 1}, "approved": {"usage_tracking": 1, "overage_usage": 1},
                                                             "lost": {"usage_tracking": 0, "overage_usage": 0}}, kept)
    taken_back = {name: {t: sorted(float(c["quantity"]) for c in charged) for t, charged in x["charges"].items()} for name, x in result["after"].items()}
    at_kill = result["left_behind"]["approved"]["runs"]
    check("the_approved_run_was_charged_and_had_not_begun_at_the_kill", [(r["run_id"], r["status"], r["steps"] > 0, r["began"]) for r in at_kill]
          == [(approved["run"], "running", True, False)] and result["left_behind"]["approved"]["charges"] == before["approved"], at_kill)
    check("a_run_that_never_started_is_not_charged", taken_back == {"approved": {"usage_tracking": [-1, 1], "overage_usage": [-1, 1]}, "landed": {"usage_tracking": [-1, 1], "overage_usage": [-1, 1]},
                                                                    "lost": {"usage_tracking": [], "overage_usage": []}}
          and not any(charge_faults(x["runs"], x["charges"]) for x in result["after"].values())
          and result["reversals"] == [["lost", "nothing_charged"], ["landed", "reversed"], ["approved", "reversed"]], [taken_back, result["reversals"]])
    check("an_unfinished_start_cannot_be_approved", early.status_code == 409 and "stopped while this run was being set up" in early.text
          and not writes_of(lost), result["approving_an_unfinished_start"])
    check("another_workspace_can_neither_see_nor_act_on_interrupted_runs", len(told_outsider) == 50 and all(
        not a["shows_the_run"] and (a["status"] == 403 if a["asked_in"] == "that workspace"
                                    else a["status"] == 200 if a["ask"] == "GET /api/approvals" else a["status"] in (403, 404))
        for a in told_outsider), told_outsider)
    check("the_sent_write_is_not_repeated", result["writing"]["status"] == "flagged_for_review" and len(result["writing"]["writes"]) == 1
          and len(result["writing"]["receipts"]) == 1 and result["writing"]["charges"] == before["writing"], result["writing"])
    check("the_waiting_goal_finished_once", result["waiting"]["status"] == "completed" and result["waiting"]["writes"] == 1
          and result["waiting"]["receipts"] == ["completed"] and result["waiting"]["charges"] == before["waiting"], result["waiting"])
    check("unfinished_starts_were_closed_and_sent_nothing", all(
        [r["status"] for r in x["runs"]] == ["failed"] and not x["writes"]
        and (name == "approved" or [p["status"] for p in x["plays"]] == ["failed"]) and x["same_start_again"][0] < 500
        for name, x in result["after"].items()), result["after"])
    check("each_busy_run_was_charged_once_or_cut_off_before_its_charge", not result["busy"]["faults"], result["busy"])
    check("a_later_sweep_repeats_nothing", later == settled, [settled, later])
    check("the_busy_workspace_changed_nothing", not writes_of(loud) and not receipts_of(loud), [writes_of(loud), receipts_of(loud)])
    back = [d for d in others.done if d[1] > killed_at + result["down_s"] + 5]
    check("other_workspaces_were_served_again_after_the_restart", len(back) > 50 and all(d[4] == 200 for d in back),
          [len(back), sorted({str(d[4]) for d in back})])


def all_runs(case: dict) -> list[dict]:
    """Every run of a workspace, also one its Goal was never told about."""
    return rows("SELECT id::text AS run_id, status, (SELECT count(*)::int FROM workflow_steps s WHERE s.run_id=r.id) AS steps, "
                "EXISTS (SELECT 1 FROM workflow_steps s WHERE s.run_id=r.id AND (s.status<>'pending' OR s.started_at IS NOT NULL)) AS began "
                "FROM workflow_runs r WHERE org_id=%s ORDER BY created_at", case["org"])


def main() -> None:
    if sys.argv[1] == "seed":
        return seed()
    OUT.mkdir(parents=True, exist_ok=True)
    SPEECH.unlink(missing_ok=True)
    CLOCK.unlink(missing_ok=True)
    stack = Stack()
    try:
        stack.start()
        if sys.argv[1] == "normal":
            normal(int(sys.argv[2]))
        elif sys.argv[1] == "speed":
            import speed

            speed.speed(stack, int(sys.argv[2]))
        elif sys.argv[1] == "launch":
            import launch

            launch.launch(stack, float(sys.argv[2]))
        elif sys.argv[1] == "offboarding":
            import offboarding

            offboarding.offboarding()
        elif sys.argv[1] == "rollback":
            import rollback

            rollback.rollback(stack)
        elif sys.argv[1] == "rollback-staging":
            import staging_rollback

            staging_rollback.staging_rollback(stack)
        elif sys.argv[1] == "events":
            import events

            events.events(stack)
        elif sys.argv[1] == "servers":
            import servers

            servers.servers(stack)
        elif sys.argv[1] == "talk":
            import talk

            talk.talk()
        elif sys.argv[1] == "opening":
            import opening

            opening.opening()
        elif sys.argv[1] == "overtalk":
            import overtalk

            overtalk.overtalk(int(sys.argv[2]) if len(sys.argv) > 2 else 30)
        elif sys.argv[1] == "matched":
            import matched

            matched.matched(int(sys.argv[2]) if len(sys.argv) > 2 else 15)
        elif sys.argv[1] == "environments":  # The last part of joined, on its own.
            import environments

            environments.environments()
        elif sys.argv[1] == "same":
            import same

            same.same()
        elif sys.argv[1] == "recorded":
            import recorded

            recorded.recorded()
        elif sys.argv[1] == "load":
            load(stack, int(sys.argv[2]))
        else:
            {"recovery": lambda: recovery(stack), "reconnect": lambda: reconnect(stack), "joined": lambda: joined(stack), "denial": lambda: denial(stack),
             "revoked": lambda: revoked(stack), "sync": sync,
             "unavailable": lambda: unavailable(stack), "timeout": lambda: timeout(stack), "cancel": lambda: cancel(stack), "partial": lambda: partial(stack), TWO_STEP: lambda: goal_partial(stack), "outsider": lambda: outsider(stack),
             "customer": lambda: customer(stack), "hands-on": lambda: hands_on(stack), "restart": lambda: restart(stack)}[sys.argv[1]]()
        EVIDENCE.setdefault("result", "PASS")
    except BaseException as exc:
        EVIDENCE["result"] = "FAIL"
        EVIDENCE["stopped_at"] = f"{type(exc).__name__}: {exc}"[:1500]
        raise
    finally:
        asked = http.get(f"{STUB}/_m2/state").json()["model"]
        EVIDENCE["model_calls_to_stand_in"] = len(asked)
        EVIDENCE["model_calls_without_a_rule"] = [{**m["unanswered"], "at": i} for i, m in enumerate(asked) if m.get("unanswered")]
        save()
        stack.close()


if __name__ == "__main__":
    main()
