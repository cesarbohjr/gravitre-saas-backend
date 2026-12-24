"""Bounded integration check against pinned disposable GoTrue and Postgres containers."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).parent
URL = "http://127.0.0.1:54821"
PG = "nexus-fixture-pg"
REVIEWER = "70327d4f-17f0-4ccf-a4d4-b0ba8ca6122e"
WORKSPACE = "00000000-0000-0000-0000-00000000002a"
EMAIL = "reserved-reviewer@example.test"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def jwt():
    def enc(data):
        return base64.urlsafe_b64encode(data).rstrip(b"=")

    header = enc(b'{"alg":"HS256","typ":"JWT"}')
    body = enc(json.dumps({"role": "service_role", "exp": int(time.time()) + 300}).encode())
    digest = hmac.digest(os.environ["FIXTURE_JWT"].encode(), header + b"." + body, hashlib.sha256)
    return b".".join([header, body, enc(digest)]).decode()


def request(path, data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    try:
        with build_opener(NoRedirect()).open(Request(URL + path, data=body, headers=headers),
                                            timeout=8) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        try:
            detail = json.load(error)
        except (ValueError, OSError):
            detail = {}
        return error.code, {"error_code": detail.get("error_code")}


def sql(statement):
    return subprocess.run(
        ["docker", "exec", "-i", PG, "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
         "-U", "postgres", "-d", "postgres"],
        input=statement, text=True, check=True, capture_output=True,
    ).stdout.strip()


def counts():
    return sql("SELECT (SELECT count(*) FROM public.organizations),"
               "(SELECT count(*) FROM public.org_billing),"
               "(SELECT count(*) FROM public.environments),"
               "(SELECT count(*) FROM public.organization_members),"
               "(SELECT count(*) FROM public.users),"
               "(SELECT count(*) FROM auth.users);")


def create(email, uid=None, extra=None):
    attrs = {"email": email, "password": secrets.token_urlsafe(27), "email_confirm": True}
    if uid:
        attrs["id"] = uid
    attrs.update(extra or {})
    status, user = request("/admin/users", attrs, jwt())
    return status, user, attrs["password"]


def denied(status):
    return status in {400, 422, 500}


def main():
    for _ in range(50):
        try:
            if request("/health")[0] == 200:
                break
        except (URLError, OSError):
            pass
        time.sleep(1)
    else:
        raise RuntimeError("Disposable Auth did not start")
    sql((ROOT / "nexus_qa_auth_boundary_fixture.sql").read_text())
    require(counts() == "1|0|0|0|0|0", "Initial state did not match")
    status, old, _ = create("legacy-reviewer@example.test",
                            extra={"app_metadata": {"gravitre_qa_reviewer": True}})
    require(status in {200, 201},
            f"Legacy Auth create failed (HTTP {status}, {old.get('error_code')})")
    require(old.get("app_metadata", {}).get("gravitre_qa_reviewer") is True,
            "Legacy Admin API response did not retain the marker")
    require(counts() == "2|1|1|1|1|1"
            and sql("SELECT role FROM public.organization_members;") == "owner",
            "Legacy Auth request did not reproduce default Owner onboarding")
    print("Reproduced: admin marker exists after create, but the INSERT took the Owner path.",
          flush=True)

    sql((ROOT / "nexus_qa_auth_boundary_viewer.sql").read_text())
    baseline = counts()
    status, _ = request("/signup", {"id": REVIEWER, "email": EMAIL,
                                   "password": secrets.token_urlsafe(27),
                                   "data": {"gravitre_qa_reviewer": True}})
    require(denied(status) and counts() == baseline,
            "Unprivileged signup claimed the reserved identity or changed state")
    status, _, _ = create(EMAIL, "f7b97ef5-d0ed-43a1-876f-2f0176825273")
    require(denied(status) and counts() == baseline, "Wrong UUID changed state")
    status, _, _ = create("wrong@example.test", REVIEWER)
    require(denied(status) and counts() == baseline, "Wrong email changed state")
    sql("UPDATE rehearsal_fixture.viewer_reservation SET expires_at = clock_timestamp();")
    status, _, _ = create(EMAIL, REVIEWER)
    require(denied(status) and counts() == baseline, "Expired reservation changed state")
    sql("UPDATE rehearsal_fixture.viewer_reservation "
        "SET expires_at = clock_timestamp() + interval '5 minutes';")
    status, user, password = create(EMAIL, REVIEWER)
    require(status in {200, 201} and user.get("id") == REVIEWER, "Reserved user not created")
    require(counts() == "2|1|1|2|2|2", "Viewer created an extra workspace, profile, or billing fixture")
    member = sql("SELECT om.org_id || '|' || om.role || '|' || u.role "
                 "FROM public.organization_members om JOIN public.users u ON u.auth_user_id=om.user_id "
                 f"AND u.org_id=om.org_id WHERE om.user_id='{REVIEWER}';")
    require(member == WORKSPACE + "|viewer|viewer", "Viewer not scoped to the synthetic workspace")
    status, session = request("/token?grant_type=password", {"email": EMAIL, "password": password})
    require(status == 200 and session.get("user", {}).get("id") == REVIEWER, "Viewer sign-in failed")
    require(bool(session.get("access_token")), "Viewer sign-in returned no token")
    status, identity = request("/user", token=session["access_token"])
    require(status == 200 and identity.get("id") == REVIEWER, "Auth readback mismatch")
    print("Verified: reserved Admin identity signs in with exactly one Viewer membership.",
          flush=True)
    baseline = counts()
    status, _, _ = create(EMAIL, REVIEWER)
    require(status >= 400 and counts() == baseline, "Duplicate provisioning was not refused")
    status, user, _ = create("ordinary@example.test",
                             extra={"user_metadata": {"gravitre_qa_reviewer": True}})
    require(status in {200, 201} and counts() == "3|2|2|3|3|3"
            and sql("SELECT count(*) FROM public.organization_members "
                    "WHERE role='owner';") == "2", "Ordinary onboarding changed")
    print("Verified: ordinary onboarding unchanged; public signup, wrong identity, "
          "expired reservation and duplicate refused.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print("FAIL:", str(error), file=sys.stderr)
        sys.exit(1)
