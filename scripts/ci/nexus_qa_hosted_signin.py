"""One authorized dummy account, Acceptance only. Never print responses or credentials."""
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from uuid import UUID

ORIGIN = "https://aadnwmjzrmbvadszroqt.supabase.co"

class Refused(Exception):
    pass

def check(ok, stage):
    if not ok:
        raise Refused(stage)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

CLIENT = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

def request(method, path, key, bearer=None, body=None):
    check(path.startswith(("/auth/v1/","/rest/v1/")),"unsafe endpoint")
    req=urllib.request.Request(ORIGIN+path,method=method,
        headers={"apikey":key,"Authorization":"Bearer "+(bearer or key),"Content-Type":"application/json"},
        data=json.dumps(body).encode() if body is not None else None)
    try:
        with CLIENT.open(req,timeout=8) as response:
            data=response.read(65537)
            check(len(data)<=65536,"response limit")
            return response.status,json.loads(data) if data else None
    except urllib.error.HTTPError as err:
        return err.code,None
    except Exception:
        raise Refused("connection failed") from None

def rest(table,key,**filters):
    status,rows=request("GET","/rest/v1/"+table+"?"+urllib.parse.urlencode(filters),key)
    check(status==200 and type(rows) is list,"scoped Acceptance read failed: "+table)
    return rows

def auth_user(value):
    check(isinstance(value,dict),"invalid user response")
    result=value.get("user",value)
    check(isinstance(result,dict),"invalid user record")
    return result

def uuid4(value):
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise Refused("invalid scoped UUID") from None
    check(parsed.version == 4 and str(parsed) == value, "invalid scoped UUID")
    return value


def owner_flags(user, subject, email, tag):
    metadata = user.get("app_metadata")
    return (user.get("id") == subject and user.get("email") == email
            and isinstance(metadata, dict)
            and metadata.get("gravitre_fixture_tag") == tag
            and metadata.get("gravitre_qa_reviewer") is True)


def verify_scoped_absence(admin, subject):
    check(not rest("organization_members", admin, user_id="eq."+subject, select="org_id"),
          "membership not absent")
    check(not rest("users", admin, auth_user_id="eq."+subject, select="org_id"),
          "profile not absent")


def binding(env):
    subject = uuid4(env.get("NEXUS_DUMMY_AUTH_ID"))
    workspace = uuid4(env.get("NEXUS_DUMMY_WORKSPACE_ID"))
    check(subject != workspace, "fixture identifiers cannot be equal")
    email = "nexus-viewer-" + subject + "@example.test"
    tag = "nexus-viewer-dummy-" + subject
    digest = env.get("NEXUS_ARMED_TRIGGER_SHA256", "")
    check(re.fullmatch(r"[a-f0-9]{64}", digest) is not None, "invalid trigger pin")
    return subject, workspace, email, tag, digest


def verify_armed(rows, subject, workspace, email, tag, digest, now, run_id, head_sha):
    check(len(rows) == 1 and rows[0].get("id") == workspace, "unexpected workspace")
    marker = (rows[0].get("settings") or {}).get("nexus_reviewer_dummy") or {}
    check(marker.get("tag") == tag and marker.get("armed") is True
          and marker.get("auth_id") == subject and marker.get("email") == email
          and marker.get("trigger_sha256") == digest
          and marker.get("run_id") == run_id and marker.get("head_sha") == head_sha, "reservation binding mismatch")
    deadline = marker.get("expires_epoch")
    check(type(deadline) is int and now + 30 < deadline <= now + 150, "invalid fixture expiry")


def reconcile_created(admin, anon, subject, email, tag, session):
    endpoint = "/auth/v1/admin/users/" + subject
    code, stored = request("GET", endpoint, admin)
    if code in {404, 410}:
        verify_scoped_absence(admin, subject)
        return False  # Ambiguous creation is never reported as a sign-in pass.
    check(code == 200 and owner_flags(auth_user(stored), subject, email, tag),
          "exact UUID requires manual reconciliation; no unproven user was deleted")
    if session:
        try:
            request("POST", "/auth/v1/logout?scope=local", anon, bearer=session)
        except Refused:
            pass
    code, _ = request("DELETE", endpoint, admin)
    check(code in {200, 204}, "scoped dummy deletion failed")
    gone, _ = request("GET", endpoint, admin)
    check(gone in {404, 410}, "dummy user not verified absent")
    verify_scoped_absence(admin, subject)
    return True


def run(mode, witness=None):
    check(mode in {"preflight", "test"} and os.environ.get("GITHUB_REF") == "refs/heads/development"
          and os.environ.get("GITHUB_RUN_ATTEMPT") == "1"
          and os.environ.get("GITHUB_REPOSITORY") == "cesarbohjr/gravitre-saas-backend"
          and os.environ.get("E2E_SUPABASE_URL") == ORIGIN, "forbidden target or run")
    subject, workspace, email, tag, digest = binding(os.environ)
    admin = os.environ.get("E2E_SUPABASE_SERVICE_ROLE_KEY", "")
    anon = os.environ.get("E2E_SUPABASE_ANON_KEY", "")
    check(bool(admin and anon and admin != anon), "missing scoped keys")
    status, value = request("GET", "/auth/v1/settings", anon)
    check(status == 200 and isinstance(value, dict), "Acceptance Auth settings unavailable")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    head_sha = os.environ.get("GITHUB_SHA", "")
    check(run_id.isdecimal() and re.fullmatch(r"[a-f0-9]{40}", head_sha),
          "unbound workflow identity")
    status, _ = request("GET", "/auth/v1/admin/users/"+subject, admin)
    check(status in {404, 410}, "reserved Auth UUID is not vacant")
    verify_scoped_absence(admin, subject)
    rows = rest("organizations", admin, id="eq."+workspace, select="id,settings")
    check(len(rows) == 1 and rows[0].get("id") == workspace, "fixture not found")
    if mode == "preflight":
        print("Acceptance Auth, known workspace and vacant reserved UUID verified; no write.")
        print("NEXUS_QA_STAGE:acceptance-preflight-ready", flush=True)
        return
    print("Ready; awaiting the one short-lived reservation for this run.", flush=True)
    until = time.monotonic() + 185
    while time.monotonic() < until:
        rows = rest("organizations", admin, id="eq."+workspace, select="id,settings")
        marker = ((rows[0].get("settings") or {}).get("nexus_reviewer_dummy") or {}) if len(rows) == 1 else {}
        if marker.get("tag") == tag:
            verify_armed(rows, subject, workspace, email, tag, digest, time.time(), run_id, head_sha)
            if witness is not None:
                print("NEXUS_QA_STAGE:acceptance-reservation-verified", flush=True)
            break
        time.sleep(3)
    else:
        raise Refused("reservation was not armed; no write")
    session = None
    password = secrets.token_urlsafe(48)
    stage="provision test Viewer"
    try:
        code,raw=request("POST","/auth/v1/admin/users",admin,body={
            "id":subject,"email":email,"password":password,"email_confirm":True,
            "app_metadata":{"gravitre_qa_reviewer":True,"gravitre_fixture_tag":tag}})
        check(code in {200,201},"dummy creation refused")
        user=auth_user(raw)
        check(owner_flags(user, subject, email, tag),"dummy identity or tag mismatch")
        if witness is not None:
            print("NEXUS_QA_STAGE:acceptance-dummy-created", flush=True)
        stage="viewer-only membership"
        memberships=rest("organization_members",admin,user_id="eq."+subject,select="org_id,role")
        profiles=rest("users",admin,auth_user_id="eq."+subject,select="org_id,role")
        check(memberships==profiles==[{"org_id":workspace,"role":"viewer"}],"unexpected role or workspace")
        if witness is not None:
            print("NEXUS_QA_STAGE:acceptance-viewer-confirmed", flush=True)
        stage="real Acceptance sign-in"
        code,reply=request("POST","/auth/v1/token?grant_type=password",anon,
                           body={"email":email,"password":password})
        check(code==200 and type(reply) is dict and isinstance(reply.get("access_token"),str),"sign-in failed")
        session=reply["access_token"]
        code,verified=request("GET","/auth/v1/user",anon,bearer=session)
        check(code==200,"verified user read failed")
        user=auth_user(verified)
        check(user.get("role")=="authenticated" and owner_flags(user, subject, email, tag),"verified identity mismatch")
        if witness is not None:
            print("NEXUS_QA_STAGE:acceptance-viewer-token-verified", flush=True)
        stage = "both native checkpoints with real Acceptance Auth"
        if witness is None:
            from nexus_qa_hosted_runner import run_witness
            run_witness(request, rest, subject, workspace, session, anon, admin)
        else:
            witness(session)
    except Exception as exc:
        raise Refused(stage + (": "+str(exc) if isinstance(exc,Refused) else "")) from None
    finally:
        removed = reconcile_created(admin, anon, subject, email, tag, session)
        if removed and witness is not None:
            print("NEXUS_QA_STAGE:acceptance-dummy-removed", flush=True)
    check(removed, "successful sign-in without verified cleanup")
    print("Acceptance Viewer completed both native QA checkpoints; dummy account, membership and profile verified removed. No reviewer was invited.")

if __name__ == "__main__":
    try:
        run(sys.argv[1])
    except Refused as exc:
        print("REFUSED:",str(exc),file=sys.stderr)
        sys.exit(1)
    except Exception:
        print("REFUSED: unexpected sign-in fixture failure; reconcile exact dummy identity",file=sys.stderr)
        sys.exit(1)
