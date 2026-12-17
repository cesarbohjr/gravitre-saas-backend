"""M1 harness child process (fixture driver, no product code changed).

Runs one registered entry point in its own OS process so the harness can kill it:

  approve <run_id> <bearer> <org_id>      POST /api/workflows/runs/{id}/approve on the registered router
  worker  <run_id> <org_id> <workflow_id> <attempt>
                                          one redelivered job through app.workers.workflow_worker.process_workflow_run_job

Settings come from the inherited environment exactly as the parent harness set them.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
import os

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


def approve(run_id: str, bearer: str, org_id: str) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routers import workflows

    api = FastAPI()
    api.include_router(workflows.router)
    http = TestClient(api, raise_server_exceptions=False)
    r = http.post(f"/api/workflows/runs/{run_id}/approve",
                  headers={"Authorization": bearer, "x-org-id": org_id}, json={})
    print("CHILD_APPROVE", r.status_code, r.text[:400], flush=True)


def worker(run_id: str, org_id: str, workflow_id: str, attempt: str) -> None:
    from app.config import get_settings
    from app.workers.workflow_queue import WorkflowRunJob
    from app.workers.workflow_worker import process_workflow_run_job

    if os.environ.get("JOURNEY_SELFTEST_WORKER_RUN_LOOKUP") == "1":
        # HARNESS SELF-TEST ONLY, NOT M1 ACCEPTANCE: the worker looks the run up in environment "default";
        # load it in its own environment instead (Core's restart fixture mocks this lookup the same way).
        import app.workers.workflow_worker as _ww
        _orig_get = _ww.get_run_with_steps
        def _get(client, org, rid, environment_name=None, _o=_orig_get):
            env = (client.table("workflow_runs").select("environment").eq("id", rid).eq("org_id", org)
                   .limit(1).execute().data or [{}])[0].get("environment") or "default"
            return _o(client, org, rid, env)
        _ww.get_run_with_steps = _get
    job = WorkflowRunJob(run_id=run_id, org_id=org_id, workflow_id=workflow_id, delivery_attempt=int(attempt))
    processed = process_workflow_run_job(get_settings(), json.dumps(job.__dict__))
    print("CHILD_WORKER", json.dumps({"processed": processed, "attempt": int(attempt)}), flush=True)


def recover(run_id: str, org_id: str) -> None:
    """Invoke the same fenced recovery service used by the periodic scheduler."""
    from app.config import get_settings
    from app.services.stale_run_recovery import recover_stale_runs
    from app.workflows.repository import get_supabase_client

    settings = get_settings()
    if str(settings.supabase_url).rstrip("/") != "http://127.0.0.1:54321":
        raise RuntimeError("recovery probe requires disposable local Supabase")
    client = get_supabase_client(settings)
    # Refuse to sweep if any other run is a candidate. There is no synthetic
    # clock or timestamp mutation: the parent has waited for real staleness.
    preview = recover_stale_runs(client, threshold_minutes=5, dry_run=True, settings=settings)
    scope = {(str(row["run_id"]), str(row["org_id"])) for row in preview["runs"]}
    if preview["candidates"] != 1 or scope != {(run_id, org_id)}:
        raise RuntimeError("recovery scope was not exactly the interrupted fixture run")
    result = recover_stale_runs(client, threshold_minutes=5, dry_run=False, settings=settings)
    print("CHILD_RECOVERY", json.dumps({
        "continued": result["applied"] == 1 and result["by_outcome"].get("continued") == 1,
        "exact_scope": result["candidates"] == 1 and {
            (str(row["run_id"]), str(row["org_id"])) for row in result["runs"]
        } == {(run_id, org_id)},
    }), flush=True)


if __name__ == "__main__":
    {"approve": approve, "worker": worker, "recover": recover}[sys.argv[1]](*sys.argv[2:])
