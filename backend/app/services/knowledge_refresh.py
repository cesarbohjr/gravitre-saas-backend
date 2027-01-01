"""Recurring refresh of a connected source: off until an owner or admin turns it on for that source.

The choice is kept in the connector's settings under a ``managed_`` key, which a connector edit cannot set.
It says how often to sync and nothing else: every other rule of a sync (the approval to keep a copy, the
holds, the storage limit, the connection's own state) is still checked each time one is due.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.connectors.constants import ACTIVE_CONNECTOR_STATUSES
from app.core.safe_dict import safe_normalize_stored_dict

REFRESH_KEY = "managed_knowledge_refresh"
CHOICES = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7)}
# One server at a time syncs a source. A sync that stopped without finishing is tried again after this long.
TURN = timedelta(hours=1)
# Kept in last_sync_id. Changing anything in ``config`` moves the connector's revision, and an approved
# action pinned to that revision would be cancelled every time a refresh ran.
_TURN_MARK = "refresh:"
_ATTEMPTS = 5


def refresh_choice(connector: dict[str, Any]) -> str:
    """"off", or how often this source is synced."""
    saved = safe_normalize_stored_dict(connector, key="config").get(REFRESH_KEY)
    every = saved.get("every") if isinstance(saved, dict) else None
    return every if every in CHOICES else "off"


def turned_off(connector: dict[str, Any]) -> bool:
    """Someone chose "off", rather than never choosing."""
    saved = safe_normalize_stored_dict(connector, key="config").get(REFRESH_KEY)
    return isinstance(saved, dict) and saved.get("every") == "off"


def turn_is_taken(connector: dict[str, Any], now: datetime) -> bool:
    try:
        return now < datetime.fromisoformat(str(connector.get("last_sync_id") or "").removeprefix(_TURN_MARK)) + TURN
    except (TypeError, ValueError):
        return False


def choose_refresh(client: Any, org_id: str, connector_id: str, *, every: str, actor_id: str) -> str:
    """Save how often this source is synced. Callers check that the person is an owner or admin."""
    from app.services.knowledge_sync_service import SOURCE_REGISTRY

    if every != "off" and every not in CHOICES:
        raise ValueError("Choose off, every hour, every day or every week")

    for _ in range(_ATTEMPTS):
        rows = (client.table("connectors").select("id,type,config,updated_at").eq("id", connector_id)
                .eq("org_id", org_id).is_("deleted_at", "null").limit(1).execute().data)
        if not rows:
            raise ValueError("Connector not found")
        if str(rows[0].get("type") or "").lower() not in SOURCE_REGISTRY:
            raise ValueError("This app isn't a knowledge source")
        config = safe_normalize_stored_dict(rows[0], key="config")
        if refresh_choice(rows[0]) == every and (every != "off" or turned_off(rows[0])):
            return every  # Saving it again would count as a change to the connection.
        config[REFRESH_KEY] = {"every": every, "by": actor_id, "at": datetime.now(UTC).isoformat()}
        query = client.table("connectors").update({"config": config}).eq("id", connector_id).eq("org_id", org_id)
        query = query.eq("updated_at", rows[0]["updated_at"]) if rows[0].get("updated_at") else query
        if query.execute().data:
            return every
    raise RuntimeError("The connector kept changing while its refresh was saved")


def take_turn(client: Any, connector: dict[str, Any], *, now: datetime | None = None) -> bool:
    """Whether this server is the one to sync the source now. False when another has it, or it was turned off meanwhile."""
    from app.services.knowledge_sync_service import connector_is_due

    now = now or datetime.now(UTC)
    org_id, connector_id = str(connector["org_id"]), str(connector["id"])
    # Read again: another server may have finished a sync since the list was made.
    rows = (client.table("connectors").select("id,type,vendor,status,config,sync_frequency,last_sync_at,last_sync_id")
            .eq("id", connector_id).eq("org_id", org_id).is_("deleted_at", "null").limit(1).execute().data)
    if not rows or turned_off(rows[0]) or rows[0].get("status") not in ACTIVE_CONNECTOR_STATUSES:
        return False
    if refresh_choice(rows[0]) == "off" and rows[0]["status"] != "active":  # Nobody chose, and its first sync is done.
        return False
    if not connector_is_due(rows[0], now=now):
        return False
    query = (client.table("connectors").update({"last_sync_id": f"{_TURN_MARK}{now.isoformat()}"})
             .eq("id", connector_id).eq("org_id", org_id))
    held = rows[0].get("last_sync_id")
    return bool((query.eq("last_sync_id", held) if held else query.is_("last_sync_id", "null")).execute().data)
