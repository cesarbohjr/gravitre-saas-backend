"""Nexus N4 gap 9: a write whose connector is known to be disconnected stops before dispatch.

Without this, the run dispatch commit went first, and the executor's own credential fetch then
raised ``ToolConnectorNotConnectedError``. Nothing had been sent, but after the commit the claim
is fenced as ``uncertain`` ("may have been applied") and the run needs reconciliation.

The check is deliberately positive: it refuses only when the connector is known not to be
connected (the named connector is missing or has a disconnected status, or the org's only rows
for the vendor are disconnected). When it cannot tell (the vendor needs no tenant connector,
the action is not a catalog connector action, or the vendor maps to no connectors row), it lets
the write continue exactly as before, so no working write is refused by a naming mismatch.
"""
from __future__ import annotations

import logging
from typing import Any

from app.services.tool_types import (
    ToolConnectorNotConnectedError,
    ToolContext,
    ToolValidationError,
)

logger = logging.getLogger(__name__)

# Statuses that mean the connector cannot authenticate a write. "error" is not here: a connector
# whose last sync failed may still write, so it keeps today's behaviour.
DISCONNECTED_STATUSES = frozenset({"disconnected", "pending_auth", "needs_connection", "inactive", "pending", "expired"})


def _not_connected(vendor: str) -> ToolConnectorNotConnectedError:
    return ToolConnectorNotConnectedError(
        f"The {vendor} connector is not connected; nothing was sent. Reconnect it and run again."
    )


def _vendor_rows(ctx: ToolContext, vendor: str) -> list[dict[str, Any]]:
    from app.connectors.constants import connector_environment_candidates
    from app.intelligence_packs.shared.auth_mode import connector_type_lookup_keys

    rows: list[dict[str, Any]] = []
    keys = list(connector_type_lookup_keys(vendor))
    for env in connector_environment_candidates(ctx.environment_name):
        for column in ("type", "vendor"):
            result = (
                ctx.client.table("connectors").select("id,status")
                .eq("org_id", ctx.org_id).eq("environment", env).in_(column, keys)
                .is_("deleted_at", "null").execute()
            )
            rows.extend(r for r in (result.data or []) if isinstance(r, dict))
    return rows


def assert_write_connector_ready(ctx: ToolContext, action: str, params: dict[str, Any]) -> None:
    """Refuse before the dispatch commit when the write's connector is known to be disconnected.

    A lookup that fails is not knowledge: the write continues as before, and the executor's own
    credential fetch (after the commit, fenced) still stops it. This check only moves a known
    refusal ahead of the commit; it never authorizes anything.
    """
    try:
        known_disconnected = _known_disconnected(ctx, action, params)
    except ToolValidationError:
        raise
    except Exception:
        logger.warning("write_connector_readiness_lookup_failed action=%s", action, exc_info=True)
        return
    if known_disconnected:
        raise _not_connected(str(action).split(".", 1)[0])


def _known_disconnected(ctx: ToolContext, action: str, params: dict[str, Any]) -> bool:
    from app.connectors.action_catalog.registry import get_action_spec
    from app.connectors.constants import ACTIVE_CONNECTOR_STATUSES
    from app.connectors.repository import get_connector, get_connector_by_type
    from app.intelligence_packs.shared.auth_mode import requires_tenant_connector

    vendor = str(action or "").split(".", 1)[0].strip().lower()
    if not vendor or get_action_spec(action) is None or not requires_tenant_connector(vendor):
        return False
    if getattr(ctx.settings, "disable_connectors", False):
        raise ToolValidationError("Connectors are disabled; nothing was sent")
    explicit = params.get("connector_id") or ctx.connector_id
    if explicit:
        row = get_connector(ctx.client, ctx.org_id, str(explicit), environment_name=ctx.environment_name)
        return row is None or str(row.get("status") or "").lower() in DISCONNECTED_STATUSES
    if get_connector_by_type(ctx.client, ctx.org_id, vendor, environment_name=ctx.environment_name):
        return False
    rows = _vendor_rows(ctx, vendor)
    statuses = {str(r.get("status") or "").lower() for r in rows}
    return bool(rows) and not (statuses & ACTIVE_CONNECTOR_STATUSES) and statuses <= DISCONNECTED_STATUSES
