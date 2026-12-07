"""Optional in-process recovery tick, using PostgreSQL recovery leases.

Safe for multiple API replicas: SKIP LOCKED leasing provides ownership and
CAS-fenced settlement; unverified cases are deferred without reissuing writes.
Disabled by default until original provider readback capability is certified.
"""
from __future__ import annotations

import asyncio

from supabase import create_client
from app.config import get_settings
from app.connectors.constants import is_connector_usable
from app.core.db import shared_service_client
from app.core.logging import get_logger
from app.services.tool_types import ToolContext
from app.services.write_recovery_worker import process_due_write_recoveries

logger = get_logger(__name__)


def resolve_run_bound_recovery_context(
    settings, client, org_id: str, connector_id: str, key: str, lease_token: str,
) -> ToolContext | None:
    """Reconstruct readback scope from the current lease and canonical run.

    Historical rows without a bound run carry no authoritative environment.
    Never infer one from the current connector or the ToolContext default.
    """
    def exact_one(query):
        data = query.limit(2).execute().data
        return data[0] if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict) else None

    ledger = exact_one(
        client.table("write_invoke_idempotency").select("authority_run_id,connector_id")
        .eq("org_id", org_id).eq("idempotency_key", key).eq("status", "uncertain")
        .eq("recovery_lease_token", lease_token)
    )
    if not ledger or ledger.get("connector_id") != connector_id or not ledger.get("authority_run_id"):
        return None
    run_id = ledger["authority_run_id"]
    run = exact_one(
        client.table("workflow_runs").select("id,environment")
        .eq("org_id", org_id).eq("id", run_id)
    )
    environment = (run or {}).get("environment")
    if (not run or run.get("id") != run_id or not isinstance(environment, str)
            or not environment or environment.strip() != environment):
        return None
    connector = exact_one(
        client.table("connectors").select("id,environment,status,deleted_at")
        .eq("org_id", org_id).eq("id", connector_id).eq("environment", environment)
    )
    if (not connector or connector.get("id") != connector_id
            or connector.get("environment") != environment
            or not is_connector_usable(connector.get("status")) or connector.get("deleted_at") is not None):
        return None
    return ToolContext(
        settings=settings, client=client, org_id=org_id, environment_name=environment,
        run_id=run_id, actor_id="system:write-recovery", connector_id=connector_id,
        write_idempotency_required=True,
    )


async def _loop(settings, interval: int) -> None:
    service_client = shared_service_client(settings, create_client)

    def resolve_context(org_id: str, connector_id: str, key: str, lease_token: str) -> ToolContext | None:
        return resolve_run_bound_recovery_context(settings, service_client, org_id, connector_id, key, lease_token)

    await asyncio.sleep(min(30, interval))
    while True:
        try:
            stats = await asyncio.to_thread(
                process_due_write_recoveries,
                service_client=service_client,
                leased_context_factory=resolve_context,
            )
            if stats["seen"] or stats["error"]:
                logger.info("write_recovery_tick %s", stats)
        except Exception:
            logger.exception("write_recovery_tick_failed")
        await asyncio.sleep(interval)


def start_write_recovery_scheduler() -> asyncio.Task | None:
    settings = get_settings()
    if not bool(getattr(settings, "write_recovery_scheduler_enabled", False)):
        return None
    interval = int(getattr(settings, "write_recovery_scheduler_interval_seconds", 120))
    if interval <= 0:
        return None
    return asyncio.create_task(_loop(settings, interval))


async def stop_write_recovery_scheduler(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
