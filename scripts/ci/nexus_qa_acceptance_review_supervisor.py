"""One fixture-only QA witness, never creates a user or changes Acceptance records."""
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from uuid import UUID
from xml.etree import ElementTree

import httpx

from checkpoint_bridge import serve
from checkpoint_identity import ScopedReviewerReader
from nexus_qa_hosted_signin import ORIGIN, rest, request
from witness_relay import AUDIENCE, relay_origin

WORKSPACE = "deb879b6-a7a2-44e4-9fa9-14e236137a0d"
FIXTURE = "nexus-viewer-dummy-deb879b6"
CASE = "test_manual_native_witness"
SOURCE = Path("/tmp/nexus-evidence-source")


def reservation(value, *, now):
    keys = {"session", "reviewer", "operator", "custodian", "workspace", "not_after"}
    if type(value) is not dict or set(value) not in (keys, keys | {"relay_origin"}) or type(value["not_after"]) is not int:
        raise ValueError("invalid reservation")
    if value["workspace"] != WORKSPACE or not now+45 <= value["not_after"] <= now+1200:
        raise ValueError("expired or wrong fixture")
    ids = [value[k] for k in ("session","reviewer","operator","custodian","workspace")]
    if any(type(i) is not str or str(UUID(i)) != i or UUID(i).version != 4 for i in ids):
        raise ValueError("noncanonical fixture identities")
    if len(set(ids)) != 5:
        raise ValueError("fixture identities must be separate")
    if "relay_origin" in value:
        if not isinstance(value["relay_origin"], str):
            raise ValueError("invalid sandbox origin")
        relay_origin(UUID(value["session"]), value["relay_origin"])
    return value


def oidc(client, env):
    target = env.get("ACTIONS_ID_TOKEN_REQUEST_URL","")
    url = urlsplit(target)
    if (url.scheme!="https" or not url.hostname or not url.hostname.endswith(".actions.githubusercontent.com")
            or url.username or url.password or url.port not in (None,443) or url.fragment):
        raise ValueError("unexpected Actions identity endpoint")
    reply = client.get(target, params=[*httpx.QueryParams(url.query).multi_items(),("audience",AUDIENCE)],
                       headers={"Authorization":"Bearer "+env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
    reply.raise_for_status()
    token = reply.json()["value"]
    if type(token) is not str or len(token)>8192:
        raise ValueError("invalid workload identity")
    return token


def ready(client, fixture, env):
    until = min(time.time()+360,fixture["not_after"]-120)
    expected = env["GITHUB_RUN_ID"]+":"+env["GITHUB_SHA"]
    origin = relay_origin(UUID(fixture["session"]), fixture.get("relay_origin"))
    while time.time() < until:
        try:
            response=client.get(f"{origin}/ready/{fixture['session']}")
            if response.status_code==200 and response.text==expected:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise RuntimeError("QA relay not bound to the exact hosted run")


def joint_result(native, relay, report, *, deadline):
    while time.monotonic() < deadline:
        if relay.poll() is not None:
            raise RuntimeError("relay closed before independent acknowledgment finished")
        done = native.poll()
        if done is not None:
            if done:
                raise RuntimeError("native witness did not pass")
            raw = subprocess.check_output(["sudo","-u","nexuscheck","--","head","-c","262145",str(report)],timeout=5)
            if len(raw)>262144:
                raise RuntimeError("native verdict exceeded its output limit")
            case, = ElementTree.fromstring(raw).iter("testcase")
            if case.get("name") != CASE or any(case.find(x) is not None for x in ("skipped","failure","error")):
                raise RuntimeError("native witness was not graded")
            if relay.poll() is not None:
                raise RuntimeError("relay closed during final verification")
            return
        time.sleep(.1)
    raise TimeoutError("bounded QA witness expired")


def stop(process):
    if process and process.poll() is None:
        subprocess.run(["sudo","kill","-KILL","--",f"-{process.pid}"], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            raise RuntimeError("QA worker exit not verified") from None


def run(env, manifest):
    if not (env.get("GITHUB_REF")=="refs/heads/development" and env.get("GITHUB_EVENT_NAME")=="push"
            and env.get("GITHUB_RUN_ATTEMPT")=="1" and env.get("RUNNER_ENVIRONMENT")=="github-hosted"
            and env.get("GITHUB_REPOSITORY")=="cesarbohjr/gravitre-saas-backend" and env.get("E2E_SUPABASE_URL")==ORIGIN
            and re.fullmatch(r"[0-9]+", env.get("GITHUB_RUN_ID",""))
            and re.fullmatch(r"[a-f0-9]{40}",env.get("GITHUB_SHA",""))):
        raise ValueError("unapproved QA runner or environment")
    fixture = reservation(manifest,now=int(time.time()))
    with httpx.Client(timeout=5,follow_redirects=False,trust_env=False) as client:
        ready(client,fixture,env)
        anon, admin = env["E2E_SUPABASE_ANON_KEY"],env["E2E_SUPABASE_SERVICE_ROLE_KEY"]
        if not anon or not admin or anon == admin:
            raise RuntimeError("Acceptance binding unavailable")
        scope = rest("organizations",admin,id="eq."+fixture["workspace"],select="id,settings")
        if (len(scope)!=1 or scope[0].get("id")!=WORKSPACE or
                (((scope[0].get("settings") or {}).get("nexus_reviewer_dummy") or {}).get("tag")) != FIXTURE):
            raise RuntimeError("Acceptance synthetic workspace marker differs")
        identity = ScopedReviewerReader(request,rest,subject=fixture["reviewer"],workspace=WORKSPACE,
                                        anon=anon,admin=admin)
        if identity.membership(UUID(WORKSPACE),UUID(fixture["reviewer"])) is None:
            raise RuntimeError("exact Acceptance reviewer is not an active Viewer")
        token = oidc(client,env)
    with tempfile.TemporaryDirectory(prefix="nx-review-",dir="/tmp") as root:
        base=Path(root)
        py=sys.executable
        native_py=env["NEXUS_NATIVE_PYTHON"]
        if not Path(native_py).is_absolute() or not Path(native_py).is_file():
            raise ValueError("native interpreter not verified")
        qa_user=pwd.getpwnam("nexuscheck")
        base.chmod(0o750)
        subprocess.run(["sudo","chgrp","nexuscheck",root],check=True)
        private=base/"qa"
        private.mkdir(mode=0o700)
        subprocess.run(["sudo","chown","nexuscheck:nexuscheck",str(private)],check=True)
        report=private/"case.xml"
        endpoint=private/"review.sock"
        path=str(base/"identity.sock")
        identity_relay, identity_thread = serve(path,identity)
        native=link=None
        try:
            subprocess.run(["sudo","chgrp","nexuscheck",path],check=True)
            isolated=SOURCE/"scripts/ci/nexus_qa_acceptance_review_worker.sh"
            native=subprocess.Popen(["sudo","unshare","--net","--","bash",str(isolated),
                str(SOURCE),native_py,path,str(private),fixture["session"],fixture["reviewer"],fixture["operator"],
                fixture["custodian"],WORKSPACE],start_new_session=True,stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            until=time.monotonic()+40
            def socket_ready():
                return subprocess.run(["sudo","-u","nexuscheck","--","test","-S",str(endpoint)],
                                      timeout=5,check=False).returncode==0

            while not socket_ready() and native.poll() is None and time.monotonic()<until:
                time.sleep(.12)
            if not socket_ready():
                raise RuntimeError("native private reviewer socket unavailable")
            tool=SOURCE/"scripts/ci/nexus_qa_ingress/launch_relay_client.py"
            link=subprocess.Popen(["sudo","-u","nexuscheck","--","env","-i",
                "PATH=/usr/sbin:/usr/bin:/sbin:/bin","HOME="+qa_user.pw_dir,py,"-B",str(tool),
                fixture["session"],str(endpoint),relay_origin(UUID(fixture["session"]),fixture.get("relay_origin"))],start_new_session=True,stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,text=True)
            link.stdin.write(token)
            link.stdin.close()
            del token
            joint_result(native,link,report,deadline=time.monotonic()+min(290,fixture["not_after"]-time.time()))
        finally:
            try:
                stop(native)
            finally:
                try:
                    stop(link)
                finally:
                    identity_relay.shutdown()
                    identity_relay.server_close()
                    identity_thread.join(3)
                    subprocess.run(["sudo","-u","nexuscheck","--","rm","-f","--",str(report),str(endpoint)],
                                   timeout=5,check=True)
                    subprocess.run(["sudo","rmdir","--",str(private)],timeout=5,check=True)
    print("Both manual checkpoints completed on the pinned, synthetic Acceptance rehearsal.")


if __name__ == "__main__":
    try:
        run(os.environ,json.loads(Path(sys.argv[1]).read_text()))
    except Exception:
        print("REFUSED: exact QA binding, private witness setup, or bounded end-to-end verification did not pass.",
              file=sys.stderr)
        sys.exit(1)
