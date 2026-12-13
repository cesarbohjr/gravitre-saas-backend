"""S2 G3-4/G3-5 child process (harness only; no product code changed).

Runs one product entry point in its own OS process so the driver can SIGKILL it mid-write:

  decide <run_id> <bearer> <org_id>        the approver decides the run's in-run gate through the registered
                                           workflows router (approval batch when offered, else resume)
  sweep                                    one tick of Core's stale-run recovery, called exactly as its scheduler
                                           calls it (app.schedulers.stale_run_recovery_scheduler._loop), in a fresh process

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
    )
    print("CHILD_SWEEP", json.dumps(result, default=str), flush=True)


if __name__ == "__main__":
    {"decide": decide, "sweep": sweep}[sys.argv[1]](*sys.argv[2:])
