"""The one way a sync saves its progress on a connector row.

An approved Goal write pins the connector's ``updated_at``. The ``connectors`` trigger leaves
that alone when only the progress named here changes, so a sync must never write anything else.
It also never writes back the settings it read when it started: a reconnect or a permission
change made while it ran would be undone.
"""
from __future__ import annotations

from typing import Any

from app.connectors.constants import ACTIVE_CONNECTOR_STATUSES
from app.core.safe_dict import safe_normalize_stored_dict

# Must match ``progress_keys`` in 20261227120000_connector_revision_ignores_sync_progress.sql
# (which also lists "health", saved by the health monitor).
SYNC_PROGRESS_KEYS = frozenset({
    "confluence_last_synced_at", "confluence_rag_source_id", "confluence_verify_position",
    "hubspot_archived_cursors", "hubspot_last_synced_at", "hubspot_rag_source_id",
    "hubspot_sync_cursors", "hubspot_verify_position",
    "notion_last_synced_at", "notion_rag_source_id", "notion_reconcile_position",
    "workday_last_synced_at", "workday_rag_source_id",
    "zendesk_deleted_scan_since", "zendesk_last_synced_at", "zendesk_rag_source_id",
    "zendesk_sync_cursor", "zendesk_verify_position",
})
_ATTEMPTS = 5


def save_sync_progress(
    client: Any, org_id: str, connector_id: str, config: dict[str, Any], *, finished: dict[str, Any] | None = None,
) -> None:
    """Merge the progress keys of ``config`` into the connector's current settings.

    ``finished`` holds the run's summary columns; a usable connector is then marked healthy, and
    one that was disabled or lost its authorization meanwhile keeps its status. Two syncs saving at
    once can still overwrite each other's progress, which only repeats work.
    """
    progress = {key: value for key, value in config.items() if key in SYNC_PROGRESS_KEYS}
    for _ in range(_ATTEMPTS):
        rows = (client.table("connectors").select("config,status,updated_at")
                .eq("id", connector_id).eq("org_id", org_id).limit(1).execute().data)
        if not rows:
            return
        row = rows[0]
        update: dict[str, Any] = {"config": {**safe_normalize_stored_dict(row, key="config"), **progress}, **(finished or {})}
        if finished is not None and row.get("status") in ACTIVE_CONNECTOR_STATUSES:
            update["status"] = "healthy"
        query = client.table("connectors").update(update).eq("id", connector_id).eq("org_id", org_id)
        if not row.get("updated_at"):
            query.execute()
            return
        if query.eq("updated_at", row["updated_at"]).execute().data:
            return
        # Someone changed the connection since this read: start again from their settings.
    raise RuntimeError("The connector kept changing while the sync saved its progress")
