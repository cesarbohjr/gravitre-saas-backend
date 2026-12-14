"""S2 G3-4/G3-5 child process (harness only; no product code changed).

Runs one product entry point in its own OS process so the driver can SIGKILL it mid-write:

  decide <run_id> <bearer> <org_id>        the approver decides the run's in-run gate through the registered
                                           workflows router (approval batch when offered, else resume)
  sweep                                    one tick of Core's stale-run recovery, called exactly as its scheduler
                                           calls it (app.schedulers.stale_run_recovery_scheduler._loop), in a fresh process
  worker                                   one iteration of the real queue worker loop
                                           (app.workers.workflow_worker._worker_loop): dequeue, claim, process, ack

Settings come from the inherited environment exactly as the driver set them. The HubSpot redirect to the loopback
fixture is installed by this folder's sitecustomize (S2_HUBSPOT_FIXTURE). No self-test switch exists here.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))


def decide(run_id: str, bearer: str, org_id: str) -> None:
    from app.routers import workflows
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    api = FastAPI()
    api.include_router(workflows.router)
    http = TestClient(api, raise_server_exceptions=False)
    headers = {"Authorization": bearer, "x-org-id": org_id}
    batch = http.get(f"/api/workflows/runs/{run_id}/approval-batch", headers=headers)
    items = ((batch.json() or {}).get("batch") or {}).get("items") if batch.is_success else None
    if items:
        r = http.post(f"/api/workflows/runs/{run_id}/approval-batch/decide", headers=headers,
                      json={"decisions": [{"itemKey": i["itemKey"], "decision": "approved"} for i in items], "resume": True})
    else:
        r = http.post(f"/api/workflows/runs/{run_id}/resume", headers=headers, json={"decision": "approved"})
    print("CHILD_DECIDE", r.status_code, r.text[:400], flush=True)


def sweep() -> None:
    from app.config import get_settings
    from app.core.db import shared_service_client
    from app.services.stale_run_recovery import recover_stale_runs
    from supabase import create_client

    settings = get_settings()
    if not settings.stale_run_recovery_enabled:
        print("CHILD_SWEEP", json.dumps({"enabled": False}), flush=True)
        return
    result = recover_stale_runs(
        shared_service_client(settings, create_client),
        threshold_minutes=int(settings.stale_run_recovery_threshold_minutes or 60),
        verifying_threshold_minutes=int(settings.stale_run_recovery_verifying_threshold_minutes or 1440),
        dry_run=False,
        settings=settings,
    )
    print("CHILD_SWEEP", json.dumps(result, default=str), flush=True)


def worker(timeout_seconds: str = "20") -> None:
    import asyncio

    from app.config import get_settings
    from app.workers.workflow_queue import (
        acknowledge_workflow_run,
        dequeue_workflow_run,
        parse_workflow_run_job,
        requeue_workflow_run,
        workflow_run_claim,
    )
    from app.workers.workflow_worker import process_workflow_run_job

    settings = get_settings()

    async def once() -> dict:
        raw = await dequeue_workflow_run(timeout_seconds=int(timeout_seconds))
        if not raw:
            return {"dequeued": False}
        job = parse_workflow_run_job(raw)
        with workflow_run_claim(raw):
            ok = await asyncio.to_thread(process_workflow_run_job, settings, raw)
        await (acknowledge_workflow_run(raw) if ok else requeue_workflow_run(raw))
        return {"dequeued": True, "ok": ok, "run_id": getattr(job, "run_id", None),
                "idempotency_key": getattr(job, "idempotency_key", None)}

    print("CHILD_WORKER", json.dumps(asyncio.run(once()), default=str), flush=True)


if __name__ == "__main__":
    {"decide": decide, "sweep": sweep, "worker": worker}[sys.argv[1]](*sys.argv[2:])
