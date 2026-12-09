"""Service-role recovery poller for durable uncertain write claims.

Invoke from an existing trusted scheduled job with a service-role database
client and a context factory that resolves the original tenant/connector
credentials. Never use a request/user client to enumerate recovery work.
"""
from __future__ import annotations

import logging
from copy import copy
from dataclasses import is_dataclass, replace
from typing import Any, Callable

from app.services.write_recovery_service import recover_uncertain_write

logger = logging.getLogger(__name__)


def process_due_write_recoveries(
    *,
    service_client: Any,
    context_factory: Callable[[str, str], Any] | None = None,
    leased_context_factory: Callable[[str, str, str, str], Any] | None = None,
    limit: int = 50,
) -> dict[str, int]:
    """Poll persisted recovery work; no mutating provider calls are issued.

    The context factory MUST resolve the original tenant-owned connector using
    trusted service-side credentials, never values from a user request.
    The production scheduler supplies the leased factory so environment
    lineage can be resolved from the exact persisted claim.
    A single malformed entry does not prevent processing subsequent entries.
    """
    if (context_factory is None) == (leased_context_factory is None):
        raise ValueError("configure exactly one trusted recovery context factory")
    stats = {"seen": 0, "completed": 0, "not_applied": 0,
             "unknown": 0, "rejected": 0, "error": 0}
    try:
        result = service_client.rpc("claim_due_write_recoveries", {
            "p_limit": max(1, min(int(limit), 100)),
        }).execute()
        rows = result.data
        if not isinstance(rows, list):
            raise ValueError("invalid recovery queue response")
    except Exception:
        logger.exception("write_recovery_queue_unavailable")
        stats["error"] += 1
        return stats

    for row in rows:
        stats["seen"] += 1
        try:
            org = str(row["org_id"])
            connector = str(row["connector_id"])
            action = str(row["invoke_action"])
            key = str(row["idempotency_key"])
            args = row["original_args"]
            lease = str(row.get("recovery_lease_token") or "").strip()
            if not all((org, connector, action, key, lease)) or not isinstance(args, dict):
                stats["unknown"] += 1
                continue
            if leased_context_factory is not None:
                ctx = leased_context_factory(org, connector, key, lease)
                if ctx is None:
                    # Unproven legacy or mismatched scope must not enter the
                    # provider read path. Preserve uncertainty and backoff.
                    stats["unknown"] += 1
                    service_client.rpc("defer_leased_write_recovery", {
                        "p_org_id": org, "p_key": key, "p_lease_token": lease,
                    }).execute()
                    continue
            else:
                assert context_factory is not None
                ctx = context_factory(org, connector)
            if (str(getattr(ctx, "org_id", "")) != org or
                    str(getattr(ctx, "connector_id", "")) != connector or
                    getattr(ctx, "client", None) is None):
                stats["rejected"] += 1
                continue
            # ToolContext is an immutable dataclass. Do not mutate it (or
            # callers' connector contexts) when switching to the service-role
            # ledger; preserve the original tenant and connector identity.
            # Other context factories may use simple mutable objects.
            ledger_ctx = replace(ctx, client=service_client) if is_dataclass(ctx) else copy(ctx)
            if not is_dataclass(ctx):
                ledger_ctx.client = service_client
            outcome = recover_uncertain_write(
                ctx=ledger_ctx, idempotency_key=key,
                invoke_action=action, original_args=args,
                recovery_lease_token=lease,
            )
            stats[outcome.state] += 1
            if outcome.state not in ("completed", "not_applied"):
                service_client.rpc("defer_leased_write_recovery", {
                    "p_org_id": org, "p_key": key, "p_lease_token": lease,
                }).execute()
        except Exception:
            logger.exception("write_recovery_item_failed")
            stats["error"] += 1
    return stats
