"""Data source sync orchestration, history, and SaaS connector linking."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from supabase import Client
from app.core.db import shared_service_client

from app.config import Settings
from app.core.crypto import decrypt_value
from app.core.logging import get_logger
from app.data.connection_service import ConnectionTestError, can_connect, cannot_connect_message, config_from_encrypted_blob, discover_schema, run_connection_test
from app.data.source_registry import DATA_SOURCE_TYPES, get_source_type
from app.workflows.audit import write_audit_event
from app.core.safe_dict import safe_normalize_stored_dict

logger = get_logger(__name__)

DEFAULT_SYNC_INTERVAL_SECONDS = 300

SAAS_CONNECTOR_VENDOR_MAP: dict[str, str] = {
    "salesforce": "salesforce",
    "hubspot": "hubspot",
    "stripe": "stripe",
    "notion": "notion",
    "google_sheets": "google_sheets",
    "zendesk": "zendesk",
    "jira": "jira",
    "github": "github",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_source_config(settings: Settings, row: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    metadata = row.get("metadata") or {}
    type_id = str(
        (metadata.get("typeId") if isinstance(metadata, dict) else None) or row.get("type") or "postgresql"
    ).lower()
    if not settings.encryption_key or not row.get("connection_string_encrypted"):
        return type_id, {}
    raw = decrypt_value(row["connection_string_encrypted"], settings.encryption_key)
    return type_id, config_from_encrypted_blob(raw)


def list_connectors_for_vendor(
    client: Client,
    org_id: str,
    *,
    environment: str,
    oauth_vendor: str,
) -> list[dict[str, Any]]:
    expected = SAAS_CONNECTOR_VENDOR_MAP.get(oauth_vendor, oauth_vendor)
    response = (
        client.table("connectors")
        .select("id, type, status, config, environment, created_at, updated_at")
        .eq("org_id", org_id)
        .eq("environment", environment)
        .in_("status", ["active", "connected"])
        .execute()
    )
    items: list[dict[str, Any]] = []
    for row in response.data or []:
        connector_type = str(row.get("type") or "").lower()
        config = row.get("config") or {}
        vendor = str(config.get("vendor") or connector_type).lower() if isinstance(config, dict) else connector_type
        if connector_type != expected and vendor != expected:
            continue
        name = config.get("name") if isinstance(config, dict) else None
        items.append(
            {
                "id": str(row["id"]),
                "type": connector_type,
                "status": row.get("status"),
                "name": name or f"{expected} connector",
                "environment": row.get("environment") or environment,
            }
        )
    return items


def list_source_sync_history(
    client: Client,
    org_id: str,
    source_id: str,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    response = (
        client.table("audit_events")
        .select("id, action, metadata, created_at, actor_id")
        .eq("org_id", org_id)
        .eq("resource_type", "source")
        .eq("resource_id", source_id)
        .like("action", "source.sync%")
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    history: list[dict[str, Any]] = []
    for row in response.data or []:
        metadata = row.get("metadata") or {}
        if not isinstance(metadata, dict):
            metadata = {}
        status = str(metadata.get("status") or ("success" if "error" not in metadata else "error"))
        history.append(
            {
                "id": str(row["id"]),
                "action": row.get("action"),
                "status": status,
                "records": metadata.get("records", 0),
                "tables": metadata.get("tables", 0),
                "durationMs": metadata.get("durationMs", metadata.get("duration_ms")),
                "error": metadata.get("error"),
                "trigger": metadata.get("trigger", "manual"),
                "createdAt": row.get("created_at"),
            }
        )
    return history


def _history_status(metadata: dict[str, Any]) -> str:
    return str(metadata.get("status") or ("success" if not metadata.get("error") else "error"))


def list_recent_source_activity(
    client: Client,
    org_id: str,
    source_ids: list[str],
    *,
    per_source: int = 7,
    feed_size: int = 8,
) -> dict[str, Any]:
    """Recent sync results per source plus a cross-source ingestion feed.

    One batched read of ``audit_events`` for every listed source: sync results
    (``source.sync.*``) fill each source's last ``per_source`` syncs, oldest
    first, and the newest events of any source kind (sync, created, updated)
    form the feed. Failures degrade to empty history; the list never fails.
    """
    ids = [str(i) for i in source_ids if i]
    if not ids:
        return {"syncs": {}, "feed": []}
    try:
        response = (
            client.table("audit_events")
            .select("id, action, metadata, created_at, resource_id")
            .eq("org_id", org_id)
            .eq("resource_type", "source")
            .in_("resource_id", ids)
            .like("action", "source.%")
            .order("created_at", desc=True)
            .limit(min(1000, max(50, len(ids) * per_source * 3)))
            .execute()
        )
        rows = list(response.data or [])
    except Exception as exc:  # noqa: BLE001
        logger.warning("source activity lookup failed org=%s error=%s", org_id, exc)
        return {"syncs": {}, "feed": []}
    syncs: dict[str, list[dict[str, Any]]] = {}
    feed: list[dict[str, Any]] = []
    for row in rows:
        source_id = str(row.get("resource_id") or "")
        action = str(row.get("action") or "")
        metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        if action == "source.deleted":
            continue
        is_sync = action.startswith("source.sync")
        event = {
            "sourceId": source_id,
            "kind": "sync" if is_sync else action.split(".", 1)[-1],
            "status": _history_status(metadata) if is_sync else "success",
            "records": metadata.get("records") if is_sync else None,
            "error": metadata.get("error") if is_sync else None,
            "createdAt": row.get("created_at"),
        }
        if is_sync:
            bucket = syncs.setdefault(source_id, [])
            if len(bucket) < per_source:
                bucket.append(
                    {
                        "status": event["status"],
                        "records": event["records"],
                        "error": event["error"],
                        "createdAt": event["createdAt"],
                    }
                )
        if len(feed) < feed_size:
            feed.append(event)
    for bucket in syncs.values():
        bucket.reverse()
    return {"syncs": syncs, "feed": feed}


async def sync_source_row(
    client: Client,
    settings: Settings,
    *,
    org_id: str,
    row: dict[str, Any],
    environment: str,
    actor_id: str,
    trigger: str = "manual",
    full_sync: bool = False,
) -> dict[str, Any]:
    """Test one source's connection and record how it went.

    Its database steps run on a worker thread: on the API's one event loop, every page waited for all of them.
    """
    started = time.perf_counter()
    source_id = str(row["id"])
    metadata = safe_normalize_stored_dict(row, key='metadata') if isinstance(row.get("metadata"), dict) else {}
    type_id, config = load_source_config(settings, row)
    tables_count = int(metadata.get("tablesCount") or row.get("tables_count") or 0)
    record_count = int(metadata.get("recordCount") or 0)
    if type_id in DATA_SOURCE_TYPES and not can_connect(type_id):
        # Saved before these were refused. Nothing can be checked, so nothing is changed and nobody is alerted.
        return {"success": False, "status": "unknown", "tables": tables_count, "records": record_count, "durationMs": 0, "error": cannot_connect_message(type_id)}
    status = "connected"
    before = str(row.get("status") or "")
    error_message: str | None = None

    await asyncio.to_thread(client.table("rag_sources").update({"status": "syncing"}).eq("id", source_id).execute)
    try:
        test_result = await run_connection_test(
            type_id,
            config,
            client=client,
            org_id=org_id,
            environment=environment,
        )
        if test_result.get("success") is False:  # It answered, but not with what a working one says.
            raise ConnectionTestError(str(test_result.get("message") or "The source answered with an error."))
        try:
            schema = await discover_schema(type_id, config)
        except ConnectionTestError:
            raise
        except Exception as exc:  # noqa: BLE001 - it did answer; only its tables couldn't be listed this time
            logger.warning("source_tables_not_listed source_id=%s error=%s", source_id, type(exc).__name__)
            schema = {"tableCount": metadata.get("schemaTableCount", 0)}
        tables_count = int(test_result.get("tables") or schema.get("tableCount") or 0)
        record_count = int(test_result.get("records") or 0)
        metadata.update(
            {
                "typeId": type_id,
                "tablesCount": tables_count,
                "recordCount": record_count,
                "lastSyncTrigger": trigger,
                "schemaTableCount": schema.get("tableCount", 0),
                "signInChecked": test_result.get("signInChecked", True),
            }
        )
        if full_sync:
            metadata["lastFullSyncAt"] = _now_iso()
    except ConnectionTestError as exc:
        status = "error"
        error_message = str(exc)
    except Exception as exc:  # noqa: BLE001 - e.g. nothing answers at its address; its own words can hold the address
        logger.warning("source_check_failed source_id=%s error=%s", source_id, type(exc).__name__)
        if (DATA_SOURCE_TYPES.get(type_id) or {}).get("driver") == "connector":
            # This kind is looked up in our own database, so the fault is ours: the source is as it was.
            await asyncio.to_thread(client.table("rag_sources").update({"status": before if before != "syncing" else "connected"}).eq("id", source_id).execute)
            raise
        status = "error"
        error_message = "The source could not be reached."
    if status == "error":
        metadata["lastSyncError"] = error_message
        if before == "error" and "failingSince" not in metadata:
            metadata["attentionTold"] = True  # It failed before this was kept, and was told then.
        metadata.setdefault("failingSince", str(metadata.get("lastCheckedAt") or "first"))
        metadata["failedChecks"] = int(metadata.get("failedChecks") or 0) + 1
    else:
        for key in ("failingSince", "failedChecks", "attentionTold"):
            metadata.pop(key, None)

    duration_ms = int((time.perf_counter() - started) * 1000)

    def record() -> None:
        from app.services.ops_notifications import notify_source_attention, settle_source_attention

        # Two in a row, so that one slow answer writes to nobody. Told before it's saved: if this stops halfway, the next check tells, under the same ID.
        if status == "error" and metadata["failedChecks"] >= 2 and not metadata.get("attentionTold"):
            try:
                metadata["attentionTold"] = bool(notify_source_attention(client, org_id=org_id, source=row, error=error_message, failing_since=metadata["failingSince"]))
            except Exception as exc:  # noqa: BLE001 - alerts never fail a sync
                logger.warning("source_attention_notify_failed source_id=%s error=%s", source_id, exc)

        # This run is a connection test plus schema discovery; no data is ingested. So it
        # records the health-check time in metadata and leaves ``last_sync_at`` alone:
        # that column means data moved, and freshness readers treat it that way.
        metadata["lastCheckedAt"] = _now_iso()
        saved = client.table("rag_sources").update(
            {
                "status": status,
                "tables_count": tables_count,
                "metadata": metadata,
            }
        ).eq("id", source_id).is_("deleted_at", "null").execute()
        if status == "connected" or not saved.data:  # It works, or was deleted meanwhile. Each time, so a late notice from another server goes too.
            try:
                settle_source_attention(client, org_id=org_id, source_id=source_id)
            except Exception as exc:  # noqa: BLE001 - the next good check does it
                logger.warning("source_attention_settle_failed source_id=%s error=%s", source_id, type(exc).__name__)

        write_audit_event(
            client,
            org_id=org_id,
            actor_id=actor_id,
            action="source.sync.scheduled" if trigger == "scheduled" else "source.sync.manual",
            resource_type="source",
            resource_id=source_id,
            metadata={
                "environment": environment,
                "trigger": trigger,
                "full_sync": full_sync,
                "tables": tables_count,
                "records": record_count,
                "durationMs": duration_ms,
                "status": "success" if status == "connected" else "error",
                "error": error_message,
            },
        )

    await asyncio.to_thread(record)
    return {
        "success": status == "connected",
        "status": status,
        "tables": tables_count,
        "records": record_count,
        "durationMs": duration_ms,
        "error": error_message,
    }


def _sync_interval_seconds(metadata: dict[str, Any]) -> int:
    raw = metadata.get("syncIntervalSeconds") or metadata.get("sync_interval_seconds")
    try:
        value = int(raw)
        return max(60, value)
    except (TypeError, ValueError):
        return DEFAULT_SYNC_INTERVAL_SECONDS


def _is_due(row: dict[str, Any], *, now: datetime) -> bool:
    metadata = row.get("metadata") or {}
    if isinstance(metadata, dict) and metadata.get("syncEnabled") is False:
        return False
    interval = _sync_interval_seconds(metadata if isinstance(metadata, dict) else {})
    # The scheduled run is a health check, so the most recent check (or a real sync,
    # for rows written before checks were recorded separately) decides when it is due.
    candidates = [
        row.get("last_sync_at"),
        metadata.get("lastCheckedAt") if isinstance(metadata, dict) else None,
    ]
    latest: datetime | None = None
    for raw in candidates:
        if not raw:
            continue
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        if latest is None or parsed > latest:
            latest = parsed
    if latest is None:
        return True
    return latest <= now - timedelta(seconds=interval)


async def run_scheduled_source_syncs(settings: Settings) -> dict[str, Any]:
    from supabase import create_client

    client = await asyncio.to_thread(shared_service_client, settings, create_client)
    now = datetime.now(timezone.utc)
    # Uploaded and synced documents are kept here too, without connection details. There is nothing to connect to, and
    # checking them marked each one as failing and told its admins so.
    response = await asyncio.to_thread(
        client.table("rag_sources")
        .select("id, org_id, name, environment, status, metadata, type, connection_string_encrypted, tables_count, last_sync_at")
        .is_("deleted_at", "null")
        .in_("status", ["connected", "error", "syncing"])
        .not_.is_("connection_string_encrypted", "null")
        .execute
    )
    due_rows = [row for row in (response.data or []) if _is_due(row, now=now)]
    processed = 0
    errors = 0

    for row in due_rows:
        try:
            result = await sync_source_row(
                client,
                settings,
                org_id=str(row["org_id"]),
                row=row,
                environment=str(row.get("environment") or "production"),
                actor_id="system",
                trigger="scheduled",
            )
            processed += 1
            if not result.get("success"):
                errors += 1
        except Exception as exc:  # noqa: BLE001
            errors += 1
            logger.warning("scheduled_source_sync_failed source_id=%s error=%s", row.get("id"), exc)

    return {"due_count": len(due_rows), "processed": processed, "errors": errors}


def validate_saas_connector_link(
    client: Client,
    org_id: str,
    *,
    type_id: str,
    config: dict[str, Any],
    environment: str,
) -> list[str]:
    spec = get_source_type(type_id)
    if not spec or spec.get("driver") != "connector":
        return []
    oauth_vendor = spec.get("oauth_vendor") or type_id
    connector_id = str(config.get("connector_id") or "").strip()
    if not connector_id:
        return ["Linked connector is required for this SaaS data source"]
    expected = SAAS_CONNECTOR_VENDOR_MAP.get(str(oauth_vendor), str(oauth_vendor))
    row = (
        client.table("connectors")
        .select("id, type, status, environment, config")
        .eq("org_id", org_id)
        .eq("id", connector_id)
        .limit(1)
        .execute()
    )
    if not row.data:
        return ["Connector not found"]
    connector = row.data[0]
    if str(connector.get("environment") or environment) != environment:
        return ["Connector environment does not match current environment"]
    connector_type = str(connector.get("type") or "").lower()
    cfg = connector.get("config") or {}
    vendor = str(cfg.get("vendor") or connector_type).lower() if isinstance(cfg, dict) else connector_type
    if connector_type != expected and vendor != expected:
        return [f"Connector must be a {expected} integration"]
    if str(connector.get("status") or "").lower() not in {"active", "connected"}:
        return ["Connector must be connected before linking"]
    return []
