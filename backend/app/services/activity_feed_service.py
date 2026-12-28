"""Recent activity feed for connector writes and other non-run events."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


class ActivityFeedUnavailable(Exception):
    """Storage could not supply a scoped activity feed."""


def record_activity_event(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    source: str,
    event_type: str,
    title: str,
    body: str = "",
    status: str = "completed",
    entity_type: str | None = None,
    entity_id: str | None = None,
    url: str | None = None,
    integration: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> str | None:
    if not org_id or not user_id:
        return None
    row = {
        "org_id": org_id,
        "user_id": user_id,
        "source": source,
        "event_type": event_type,
        "title": title[:200],
        "body": body[:2000],
        "status": status,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "url": url,
        "integration": integration,
        "metadata": metadata or {},
    }
    try:
        response = client.table("activity_events").insert(row).execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "activity event insert failed org_id=%s user_id=%s source=%s: %s",
            org_id,
            user_id,
            source,
            exc,
        )
        return None
    if response.data and isinstance(response.data, list) and response.data:
        return str(response.data[0].get("id") or "") or None
    return None


def list_recent_activity(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    limit: int = 12,
    source: str | None = None,
) -> list[dict[str, Any]]:
    if not org_id or not user_id:
        return []
    capped = max(1, min(limit, 50))
    try:
        query = (
            client.table("activity_events")
            .select(
                "id, source, event_type, title, body, status, entity_type, entity_id, url, integration, metadata, created_at"
            )
            .eq("org_id", org_id)
            .eq("user_id", user_id)
        )
        if source:
            query = query.eq("source", source)
        response = query.order("created_at", desc=True).limit(capped).execute()
    except Exception as exc:
        raise ActivityFeedUnavailable from exc
    rows = getattr(response, "data", None)
    if getattr(response, "error", None) or not isinstance(rows, list):
        raise ActivityFeedUnavailable
    events = [_normalize_activity_row(row) for row in rows if isinstance(row, dict)]
    return _name_workflow_runs(client, org_id, events)


def workflow_names(client: Any, org_id: str, workflow_ids: set[str]) -> dict[str, str]:
    """Names of this workspace's workflows, from the current table and then the older one."""
    names: dict[str, str] = {}
    for table in ("workflows", "workflow_defs"):
        wanted = sorted(workflow_ids - names.keys())
        if wanted:
            rows = client.table(table).select("id, name").eq("org_id", org_id).in_("id", wanted).execute()
            names.update({str(r["id"]): str(r["name"]).strip() for r in rows.data or [] if str(r.get("name") or "").strip()})
    return names


def _name_workflow_runs(client: Any, org_id: str, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Say which workflow each run entry is about. A missing name never hides the feed."""
    runs = [e for e in events if e["entity_type"] == "workflow_run" and e["entity_id"]]
    for event in runs:
        # A partly finished run is stored under run_completed; never show it as a clean success.
        if event["event_type"] == "run_completed" and "partial success" in str(event["title"]).lower():
            event["status"] = "partial_success"
    run_ids = sorted({str(e["entity_id"]) for e in runs})
    if not run_ids:
        return events
    try:
        found = client.table("workflow_runs").select("id, workflow_id").eq("org_id", org_id).in_("id", run_ids).execute()
        workflow_by_run = {str(r["id"]): str(r["workflow_id"]) for r in found.data or [] if r.get("workflow_id")}
        names = workflow_names(client, org_id, set(workflow_by_run.values()))
    except Exception as exc:  # noqa: BLE001
        logger.warning("activity workflow name lookup failed error=%s", type(exc).__name__)
        return events
    for event in runs:
        name = names.get(workflow_by_run.get(str(event["entity_id"]), ""))
        if name:
            event["metadata"] = {**event["metadata"], "workflow_name": name}
    return events


def _normalize_activity_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row.get("id") or ""),
        "source": row.get("source") or "connector_write",
        "event_type": row.get("event_type") or "task_completed",
        "title": row.get("title") or "Activity",
        "body": row.get("body") or "",
        "status": row.get("status") or "completed",
        "entity_type": row.get("entity_type"),
        "entity_id": row.get("entity_id"),
        "url": row.get("url"),
        "integration": row.get("integration"),
        "metadata": row.get("metadata") if isinstance(row.get("metadata"), dict) else {},
        "created_at": row.get("created_at") or datetime.now(timezone.utc).isoformat(),
    }
