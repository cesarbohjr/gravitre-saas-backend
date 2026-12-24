"""One authorized dummy account, Acceptance only. Never print responses or credentials."""
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from uuid import UUID

ORIGIN = "https://aadnwmjzrmbvadszroqt.supabase.co"
WORKSPACE = "deb879b6-a7a2-44e4-9fa9-14e236137a0d"
TAG = "nexus-viewer-dummy-deb879b6"
EMAIL = "nexus-viewer-qa-deb879b6@example.test"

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

def owner_flags(user):
    return (user.get("email")==EMAIL
            and (user.get("app_metadata") or {}).get("gravitre_fixture_tag")==TAG
            and (user.get("app_metadata") or {}).get("gravitre_qa_reviewer") is True)

def run(mode):
    check(mode in {"preflight","test"} and os.environ.get("GITHUB_REF")=="refs/heads/development"
          and os.environ.get("GITHUB_RUN_ATTEMPT")=="1"
          and os.environ.get("GITHUB_REPOSITORY")=="cesarbohjr/gravitre-saas-backend"
          and os.environ.get("E2E_SUPABASE_URL")==ORIGIN,"forbidden target or run")
    admin=os.environ.get("E2E_SUPABASE_SERVICE_ROLE_KEY","")
    anon=os.environ.get("E2E_SUPABASE_ANON_KEY","")
    check(bool(admin and anon and admin!=anon),"missing scoped keys")
    path="/auth/v1/settings"
    status,value=request("GET",path,anon)
    check(status==200 and isinstance(value,dict),"Acceptance Auth settings unavailable")
    rest("organizations",admin,id="eq."+WORKSPACE,select="id,settings")
    if mode=="preflight":
        print("Acceptance Auth endpoint and exact workspace preflight reachable; no write.")
        return
    end=time.monotonic()+210
    deadline=None
    while time.monotonic()<end:
        rows=rest("organizations",admin,id="eq."+WORKSPACE,select="id,settings")
        if rows:
            marker=(rows[0].get("settings") or {}).get("nexus_reviewer_dummy") or {}
            check(len(rows)==1 and marker.get("tag")==TAG and marker.get("armed") is True,"unexpected fixture")
            deadline=marker.get("expires_epoch")
            check(type(deadline) is int and time.time()+30<deadline<=time.time()+240,"invalid fixture expiry")
            break
        time.sleep(3)
    check(deadline is not None,"fixture not armed")
    user_id=None
    session=None
    password=secrets.token_urlsafe(48)
    stage="provision test Viewer"
    try:
        code,raw=request("POST","/auth/v1/admin/users",admin,body={
            "email":EMAIL,"password":password,"email_confirm":True,
            "app_metadata":{"gravitre_qa_reviewer":True,"gravitre_fixture_tag":TAG}})
        check(code in {200,201},"dummy creation refused")
        user=auth_user(raw)
        check(owner_flags(user),"dummy tag mismatch")
        user_id=str(UUID(user["id"]))
        stage="viewer-only membership"
        memberships=rest("organization_members",admin,user_id="eq."+user_id,select="org_id,role")
        profiles=rest("users",admin,auth_user_id="eq."+user_id,select="org_id,role")
        check(memberships==profiles==[{"org_id":WORKSPACE,"role":"viewer"}],"unexpected role or workspace")
        stage="real Acceptance sign-in"
        code,reply=request("POST","/auth/v1/token?grant_type=password",anon,
                           body={"email":EMAIL,"password":password})
        check(code==200 and type(reply) is dict and isinstance(reply.get("access_token"),str),"sign-in failed")
        session=reply["access_token"]
        code,verified=request("GET","/auth/v1/user",anon,bearer=session)
        check(code==200,"verified user read failed")
        user=auth_user(verified)
        check(user.get("id")==user_id and user.get("role")=="authenticated" and owner_flags(user),"verified identity mismatch")
    except Exception as exc:
        raise Refused(stage + (": "+str(exc) if isinstance(exc,Refused) else "")) from None
    finally:
        if user_id:
            # Deletion is limited to this single new subject, after checking server-owned tags.
            code,stored=request("GET","/auth/v1/admin/users/"+user_id,admin)
            check(code==200 and owner_flags(auth_user(stored)),"scoped cleanup refused")
            if session:
                try:
                    request("POST","/auth/v1/logout?scope=local",anon,bearer=session)
                except Refused:
                    pass  # Deletion and exact readback still required.
            code,_=request("DELETE","/auth/v1/admin/users/"+user_id,admin)
            check(code in {200,204},"scoped dummy deletion failed")
            gone,_=request("GET","/auth/v1/admin/users/"+user_id,admin)
            check(gone in {404,410},"dummy user not verified absent")
            check(not rest("organization_members",admin,user_id="eq."+user_id,select="org_id"),"membership cleanup incomplete")
            check(not rest("users",admin,auth_user_id="eq."+user_id,select="org_id"),"profile cleanup incomplete")
    print("Acceptance Auth signed in as the single Viewer; dummy account, membership and profile verified removed. No reviewer was invited.")

try:
    run(sys.argv[1])
except Refused as exc:
    print("REFUSED:",str(exc),file=sys.stderr)
    sys.exit(1)
except Exception:
    print("REFUSED: unexpected sign-in fixture failure; reconcile exact dummy identity",file=sys.stderr)
    sys.exit(1)
