"""Observe the native signed Goal fixture's real progress GETs in a fresh browser.

Run only in the offline CI namespace. The fixture owns creation, approvals,
measurement, the scheduler and replay. No saved decision or HTTP result is seeded.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
from types import SimpleNamespace

import psycopg
from starlette.responses import HTMLResponse, JSONResponse, Response
import uvicorn

from tests.db import test_installed_sla_rescue_pg as installed
from tests.db.pg_harness import requires_pg
from tests.db.test_installed_sla_rescue_pg import pack_definition  # noqa: F401
from tests.db.test_nexus_signed_goal_decision_proof_pg import FreshserviceTriggerProbe


def browser_read(app, goal, headers):
    path = f"/api/goals/objectives/{goal}/progress"
    seen = []

    async def loopback(scope, receive, send):
        # Only the view shell and disposable identity endpoint are harness routes.
        # Forward the browser's actual request, without injecting auth or scope.
        req = dict(scope["headers"])
        authenticated = secrets.compare_digest(req.get(b"authorization", b""), headers["Authorization"].encode())
        reply = Response(status_code=403)
        if scope["method"] == "GET":
            if scope["path"] == f"/goals/{goal}":
                reply = HTMLResponse('<!doctype html><div id="root"></div>')
            elif scope["path"] == "/auth/v1/user" and authenticated:
                reply = JSONResponse({"id": installed.REQUESTER, "aud": "authenticated", "role": "authenticated"})
            elif scope["path"] == path:
                seen.append((authenticated, req.get(b"x-org-id"), req.get(b"x-environment")))
                return await app(scope, receive, send)
        await reply(scope, receive, send)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        config = uvicorn.Config(loopback, lifespan="off", access_log=False, log_level="error", ws="none")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            data = {"port": sock.getsockname()[1], "goal": goal, "org": installed.ORG,
                    "token": headers["Authorization"].removeprefix("Bearer ")}
            process = subprocess.run(
                ["node", str(Path(__file__).with_name("m1-signed-goal-browser.cjs"))],
                input=json.dumps(data), text=True, capture_output=True, timeout=75, check=False)
            if process.returncode:
                for stage in ("bundle", "launch", "load component", "session and signed progress",
                              "visible revision", "verified progress and approval reminder"):
                    if "Goal browser failed at " + stage in process.stderr:
                        raise AssertionError("Chromium check failed at " + stage)
                raise AssertionError("Browser process did not initialize")
        finally:
            server.should_exit = True
            thread.join(timeout=8)
            assert not thread.is_alive()
    assert seen == [(True, installed.ORG.encode(), b"staging")]
    return json.loads(process.stdout)


class FrontProbe(FreshserviceTriggerProbe):
    bound = True

    def check_bound(self, client, run, receipt, http, headers, calls, settings):
        views = []

        def observe(path, **kwargs):
            response = http.get(path, **kwargs)
            assert path == f"/api/goals/objectives/{self.goal}/progress" and response.status_code == 200
            payload = response.json()
            if payload["revisionId"] == self.revision:
                assert not views
                return response
            with psycopg.connect(client.db.info.dsn) as observer:
                observer.execute("SET TRANSACTION READ ONLY")
                plans = observer.execute("""
                    SELECT id::text, estimated_impact FROM goal_plans WHERE goal_id=%s AND org_id=%s
                    ORDER BY (estimated_impact->>'revision')::int DESC
                    """, (self.goal, installed.ORG)).fetchall()
            (successor, impact), (first, _) = plans
            assert first == self.revision == impact["predecessorId"] != successor
            assert impact["environmentId"] == installed.ENV_ID
            assert impact["revision"] == 2 and impact["reason"] == "below_target"
            assert impact["replanLineage"]["previousRevisionId"] == first
            view = browser_read(http.app, self.goal, headers)
            assert view["revisionId"] == payload["revisionId"] == successor
            assert view["objectiveId"] == self.goal and view["planHistory"] == payload["planHistory"] == [
                {"revision": row["revision"], "reason": row["reason"]} for _, row in plans]
            assert view["steps"] == [step["playKey"] for step in payload["plan"]]
            views.append(view)
            return response

        # Observe both progress reads bracketing the original replay. The parent
        # still verifies the original receipt, action count, vote and plan rows.
        super().check_bound(client, run, receipt, SimpleNamespace(get=observe), headers, calls, settings)
        assert len(views) == 2 and views[0] == views[1]
        view = views[0]
        fingerprint = hashlib.sha256(json.dumps(
            [self.goal, self.revision, view["revisionId"], receipt], separators=(",", ":")
        ).encode()).hexdigest()
        summary = {"identity_sha256": fingerprint, "browser_reads": len(views), "stable_after_replay": True,
                   "history": view["planHistory"], "visible": view["visible"]}
        Path("goal-evidence/browser.json").write_text(json.dumps(summary, sort_keys=True) + "\n")


@requires_pg
def test_signed_goal_successor_in_chromium(monkeypatch):
    assert os.environ["APP_ENV"] == "test"
    assert [i["ifname"] for i in json.loads(subprocess.check_output(["ip", "-j", "link"]))] == ["lo"]
    monkeypatch.setattr(installed, "ENVIRONMENT", "staging")
    probe = FrontProbe(True)
    installed.run_installed_sla_rescue(
        monkeypatch, interrupt=True, triggered=True, restart=False, review_probe=probe,
        dated_goal={"statement": "Rescue 3 tickets per week", "metricKey": "tickets_rescued",
                    "definitionConfirmed": True, "target": 3, "period": "week"})
    assert probe.checked
