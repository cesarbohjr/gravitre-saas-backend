"""QA-only, single-session reviewer relay. Never a generic proxy."""
import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import time
from uuid import UUID, uuid4

import jwt
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response
from starlette.routing import Route, WebSocketRoute

ISSUER = "https://token.actions.githubusercontent.com"
AUDIENCE = "gravitre-nexus-acceptance-witness"
REF = "refs/heads/development"
REPO = "cesarbohjr/gravitre-saas-backend"
WORKFLOW = f"{REPO}/.github/workflows/nexus-qa-acceptance-reviewer.yml@{REF}"
QA_ORIGIN = "https://eco001-fastapi-qa.up.railway.app"


def relay_origin(session, origin=None):
    """Only the legacy QA origin or the exact session-named Railway sandbox."""
    if not isinstance(session, UUID) or session.version != 4:
        raise ValueError("invalid rehearsal session")
    if origin is None or origin == QA_ORIGIN:
        return QA_ORIGIN
    expected = rf"https://nexus-qa-{session.hex}-[a-f0-9]{{16}}\.up\.railway\.app"
    if type(origin) is not str or not re.fullmatch(expected, origin):
        raise ValueError("relay origin is not bound to the rehearsal")
    return origin


MAX_ORIGINAL = 262144
TOKEN = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
DIGEST = re.compile(r"[0-9a-f]{64}")
HEADERS = {"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff",
           "Referrer-Policy":"no-referrer", "Content-Security-Policy":"default-src 'none'"}


@dataclass(frozen=True)
class Pin:
    session: UUID
    repository_id: str
    sha: str
    run_id: str

    def claims(self, claims):
        expected = {"repository": REPO, "repository_id": self.repository_id, "ref": REF,
                    "workflow_ref": WORKFLOW, "workflow_sha": self.sha, "sha": self.sha,
                    "run_id": self.run_id, "run_attempt": "1", "runner_environment": "github-hosted",
                    "environment": "acceptance", "event_name": "push"}
        return (all(claims.get(k) == v for k, v in expected.items())
                and type(claims.get("exp")) is int
                and type(claims.get("iat")) is int
                and 0 < claims["exp"] - claims["iat"] <= 600)


def github_token_verifier(pin):
    keys = jwt.PyJWKClient(ISSUER + "/.well-known/jwks", timeout=4)

    def verify(token):
        try:
            if jwt.get_unverified_header(token).get("alg") != "RS256":
                return False
            key = keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(token, key.key, algorithms=["RS256"], issuer=ISSUER,
                                audience=AUDIENCE, options={"require":["iat","exp","iss","aud"]})
            return pin.claims(claims)
        except (jwt.PyJWTError, OSError, ValueError):
            return False

    return verify


def bearer(headers):
    values = headers.getlist("authorization")
    if len(values) != 1 or not values[0].startswith("Bearer "):
        return None
    value = values[0][7:]
    return value if len(value) <= 8192 and TOKEN.fullmatch(value) else None


def operation(phase, arm, action, method):
    if phase not in {"pre", "post"}:
        return False
    if arm in {"off", "on"}:
        return (action,method) in {("originals","GET"),("inspect","POST")}
    return arm is None and action in {"acknowledge","refuse"} and method == "POST"


def payload_valid(action, value):
    def digest(v):
        return type(v) is str and bool(DIGEST.fullmatch(v))
    if action in {"originals","refuse"}:
        return value is None
    if action == "inspect":
        return digest(value)
    return type(value) is list and len(value) == 2 and all(digest(v) for v in value)


def create_app(pin, verify=None, *, window=900, request_timeout=9, worker_join=None):
    if not (0 < window <= 900 and 0 < request_timeout <= 12):
        raise ValueError("bounded reviewer window required")
    verify = verify or github_token_verifier(pin)
    deadline = time.monotonic() + window
    lock, queue = asyncio.Lock(), asyncio.Queue(maxsize=1)
    connected = used = False

    def error(code):
        return Response(status_code=code, headers=HEADERS)

    async def join(ws):
        nonlocal connected, used
        auth = bearer(ws.headers)
        try:
            valid_session = UUID(ws.path_params["session"]) == pin.session
        except ValueError:
            valid_session = False
        if (not auth or not valid_session or ws.scope.get("query_string") or used
                or time.monotonic() >= deadline or not await run_in_threadpool(verify, auth)):
            await ws.close(code=1008)
            return
        if used or time.monotonic() >= deadline:
            await ws.close(code=1008)
            return
        used = connected = True
        active = None
        try:
            await ws.accept()
            if worker_join is not None:
                worker_join(True)
            while connected and time.monotonic() < deadline:
                active, message = await asyncio.wait_for(queue.get(), max(0,deadline-time.monotonic()))
                if not connected or active.cancelled():
                    return
                await ws.send_json(message)
                raw = await asyncio.wait_for(ws.receive_text(), request_timeout)
                if len(raw.encode()) > 6*MAX_ORIGINAL:
                    return
                reply = json.loads(raw)
                if type(reply) is not dict or reply.get("id") != message["id"]:
                    return
                if not active.done():
                    active.set_result(reply)
                active = None
        except (Exception, asyncio.CancelledError):
            return
        finally:
            connected = False
            if active and not active.done():
                active.set_result(None)
            if not queue.empty():
                pending, _ = queue.get_nowait()
                if not pending.done():
                    pending.set_result(None)
            try:
                await ws.close()
            except Exception:
                pass
            finally:
                if worker_join is not None:
                    worker_join(False)

    async def view(request):
        nonlocal connected
        p = request.path_params
        token = bearer(request.headers)
        try:
            if UUID(p["session"]) != pin.session or request.url.query:
                return error(404)
        except ValueError:
            return error(404)
        arm, action, phase = p.get("arm"), p["action"], p["phase"]
        if not operation(phase,arm,action,request.method):
            return error(404)
        if not token:
            return error(403)
        if not connected or time.monotonic() >= deadline:
            return error(503)
        value = None
        if request.method == "POST":
            if request.headers.get("content-type") != "application/json":
                return error(415)
            raw = bytearray()
            async for part in request.stream():
                if len(raw)+len(part)>256:
                    return error(413)
                raw.extend(part)
            try:
                value = json.loads(raw)
            except ValueError:
                return error(400)
        if not payload_valid(action,value):
            return error(400)
        if lock.locked():
            return error(409)
        async with lock:
            if not connected or time.monotonic() >= deadline:
                return error(503)
            result = asyncio.get_running_loop().create_future()
            packet = {"id":str(uuid4()),"method":request.method,"phase":phase,"arm":arm,
                      "action":action,"bearer":token,"payload":value}
            try:
                queue.put_nowait((result,packet))
                reply = await asyncio.wait_for(result,request_timeout)
            except (TimeoutError, asyncio.QueueFull):
                connected = False
                return error(504)
        if not reply:
            return error(503)
        code = reply.get("status")
        if code == 200 and request.method == "GET":
            raw, digest, bundle = reply.get("body"), reply.get("original"), reply.get("bundle")
            if (type(raw) is not str or len(raw.encode()) > MAX_ORIGINAL or
                    not all(type(d) is str and DIGEST.fullmatch(d) for d in (digest,bundle))
                    or sha256(raw.encode()).hexdigest() != bundle):
                return error(502)
            return Response(raw, media_type="application/json", headers={
                **HEADERS,"X-Rehearsal-Original":digest,"X-Rehearsal-Bundle":bundle})
        if code == 425 and request.method == "GET":
            return error(425)
        if (code == 204 and request.method == "POST") or code in (403,404):
            return error(code)
        return error(502)

    async def ready(request):
        # A deployment check only; never returns user identity or native evidence.
        if (request.path_params["session"] != str(pin.session) or request.url.query
                or used or time.monotonic() >= deadline):
            return error(404)
        return Response(pin.run_id + ":" + pin.sha, headers=HEADERS)

    prefix = "/rehearsal/{session}/{phase}"
    return Starlette(routes=[WebSocketRoute("/internal/witness/{session}",join),
        Route(prefix+"/{arm}/{action}",view,methods=["GET","POST"]),
        Route(prefix+"/{action}",view,methods=["POST"]),
        Route("/ready/{session}",ready,methods=["GET"]),
        Route("/health", lambda _: Response("QA witness relay",headers=HEADERS))])


def railway_app():
    """Standalone QA entry point. Not imported by the Gravitre product app."""
    import os
    expected = {"RAILWAY_PROJECT_ID":"2359d5bd-ea19-49ed-9b5a-eed0a67d6009",
                "RAILWAY_ENVIRONMENT_ID":"3e18e9b5-57fb-4855-a38f-f87e38344dc1",
                "RAILWAY_SERVICE_ID":"16f4e445-4225-4c89-9b71-13401a5d0ca9",
                "GRAVITRE_QA_REVIEW_RELAY":"1"}
    if any(os.environ.get(k) != v for k,v in expected.items()):
        raise RuntimeError("QA witness relay disabled outside its approved service")
    repo_id, sha, run = (os.environ[k] for k in ("NEXUS_REPO_ID","NEXUS_RUN_SHA","NEXUS_RUN_ID"))
    if not re.fullmatch(r"[0-9]{1,20}",repo_id) or not re.fullmatch(r"[0-9a-f]{40}",sha) or not re.fullmatch(r"[0-9]{1,20}",run):
        raise ValueError("exact worker pin required")
    return create_app(Pin(UUID(os.environ["NEXUS_REVIEW_SESSION"]),repo_id,sha,run))
