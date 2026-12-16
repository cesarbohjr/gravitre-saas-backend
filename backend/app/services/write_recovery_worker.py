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
    context_factory: Callable[[str, str], Any],
    limit: int = 50,
) -> dict[str, int]:
    """Poll persisted recovery work; no mutating provider calls are issued.

    The context factory MUST resolve the original tenant-owned connector using
    trusted service-side credentials, never values from a user request.
    A single malformed entry does not prevent processing subsequent entries.
    """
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
        org = connector = action = key = lease = ""
        terminal = False
        try:
            if not isinstance(row, dict):
                stats["unknown"] += 1
                continue
            org = str(row.get("org_id") or "").strip()
            connector = str(row.get("connector_id") or "").strip()
            action = str(row.get("invoke_action") or "").strip()
            key = str(row.get("idempotency_key") or "").strip()
            args = row.get("original_args")
            lease = str(row.get("recovery_lease_token") or "").strip()
            if not all((org, connector, action, key, lease)) or not isinstance(args, dict):
                stats["unknown"] += 1
                continue
            ctx = context_factory(org, connector)
            if (str(getattr(ctx, "org_id", "")) != org or
                    str(getattr(ctx, "connector_id", "")) != connector or
                    getattr(ctx, "client", None) is None):
                stats["rejected"] += 1
                continue
            # Preserve immutable contexts and the original tenant/connector.
            ledger_ctx = replace(ctx, client=service_client) if is_dataclass(ctx) else copy(ctx)
            if not is_dataclass(ctx):
                ledger_ctx.client = service_client
            outcome = recover_uncertain_write(
                ctx=ledger_ctx, idempotency_key=key,
                invoke_action=action, original_args=args,
                recovery_lease_token=lease,
            )
            stats[outcome.state] += 1
            terminal = outcome.state in ("completed", "not_applied")
        except Exception:
            logger.exception("write_recovery_item_failed")
            stats["error"] += 1
        finally:
            # Unknown, rejected or malformed work with a valid persisted lease
            # gets backoff; a bad context must not monopolize the ready queue.
            if not terminal and org and key and lease:
                try:
                    service_client.rpc("defer_leased_write_recovery", {
                        "p_org_id": org, "p_key": key, "p_lease_token": lease,
                    }).execute()
                except Exception:
                    logger.exception("write_recovery_defer_failed")
                    stats["error"] += 1
    return stats
