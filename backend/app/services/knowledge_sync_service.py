"""STA-45: Unified knowledge sync scheduler (Notion → RAG v1)."""
from __future__ import annotations
from app.core.db import shared_service_client

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from app.config import Settings
from app.connectors.constants import ACTIVE_CONNECTOR_STATUSES
from app.core.ingestion_kill_switch import INGESTION_DISABLED_DETAIL, IngestionDisabledError
from app.services.connector_sync_progress import save_sync_progress
from app.services.hubspot_knowledge_sync_service import (
    hubspot_knowledge_sync_enabled,
    run_hubspot_knowledge_sync,
)
from app.services.confluence_sync_service import get_confluence_sync_targets, run_confluence_sync
from app.services.notion_sync_service import get_notion_sync_targets, run_notion_sync
from app.services.zendesk_knowledge_sync_service import (
    run_zendesk_knowledge_sync,
    zendesk_knowledge_sync_enabled,
)
from app.workflows.audit import write_audit_event
from app.core.safe_dict import safe_normalize_stored_dict

logger = logging.getLogger(__name__)

_CONNECTOR_PAGE = 500  # Read in pages, so no source is left out of a large list.
_SYNC_INTERVAL_RE = re.compile(r"^(\d+)\s*(h|hr|hour|hours|d|day|days|w|week|weeks)$", re.I)

SOURCE_REGISTRY: dict[str, dict[str, Any]] = {
    "notion": {
        "targets_key": "notion_sync_targets",
        "last_synced_key": "notion_last_synced_at",
        "runner": "notion",
    },
    "confluence": {
        "targets_key": "confluence_sync_targets",
        "last_synced_key": "confluence_last_synced_at",
        "runner": "confluence",
    },
    "hubspot": {
        "last_synced_key": "hubspot_last_synced_at",
        "runner": "hubspot",
        "skip_targets_check": True,
    },
    "zendesk": {
        "last_synced_key": "zendesk_last_synced_at",
        "runner": "zendesk",
        "skip_targets_check": True,
    },
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def parse_sync_interval(sync_frequency: str | None) -> timedelta:
    """Map connector sync_frequency (e.g. 1h, 24h, daily) to timedelta."""
    raw = (sync_frequency or "24h").strip().lower()
    if raw in {"daily", "day"}:
        return timedelta(hours=24)
    if raw in {"weekly", "week"}:
        return timedelta(days=7)
    match = _SYNC_INTERVAL_RE.match(raw.replace(" ", ""))
    if not match:
        return timedelta(hours=24)
    amount = int(match.group(1))
    unit = match.group(2).lower()
    if unit.startswith("h"):
        return timedelta(hours=max(1, amount))
    if unit.startswith("d"):
        return timedelta(days=max(1, amount))
    return timedelta(weeks=max(1, amount))


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def connector_is_due(connector: dict[str, Any], *, now: datetime | None = None) -> bool:
    """True when sync_frequency elapsed since last sync."""
    now = now or _now()
    config = connector.get("config") or {}
    vendor = str(connector.get("type") or connector.get("vendor") or "").lower()
    spec = SOURCE_REGISTRY.get(vendor)
    if not spec:
        return False
    if vendor == "hubspot" and not hubspot_knowledge_sync_enabled(connector):
        return False
    if vendor == "zendesk" and not zendesk_knowledge_sync_enabled(connector):
        return False
    if not spec.get("skip_targets_check"):
        targets_key = spec.get("targets_key")
        if not targets_key:
            return False
        targets = config.get(targets_key) or []
        if not isinstance(targets, list) or not targets:
            return False

    from app.services.knowledge_refresh import CHOICES, refresh_choice, turn_is_taken

    if turn_is_taken(connector, now):
        return False
    last = _parse_ts(config.get(spec["last_synced_key"])) or _parse_ts(
        connector.get("last_sync_at") or connector.get("last_synced_at")
    )
    if not last:
        return True
    every = CHOICES.get(refresh_choice(connector))
    return now >= last + (every or parse_sync_interval(connector.get("sync_frequency")))


def list_due_knowledge_connectors(client: Any, *, environment: str | None = None) -> list[dict[str, Any]]:
    """Sources to sync now. A finished sync marks the connector healthy, so after its first one a source is
    listed only when an owner or admin turned on its recurring refresh."""
    from app.services.knowledge_refresh import refresh_choice, turned_off

    rows: list[dict[str, Any]] = []
    while True:
        query = (
            client.table("connectors")
            .select("id,org_id,type,vendor,status,config,environment,sync_frequency,last_sync_at,last_sync_id")
            .in_("type", list(SOURCE_REGISTRY.keys()))
            .in_("status", sorted(ACTIVE_CONNECTOR_STATUSES))
            .is_("deleted_at", "null")
        )
        if environment:
            query = query.eq("environment", environment)
        page = query.order("id").range(len(rows), len(rows) + _CONNECTOR_PAGE - 1).execute().data or []
        rows.extend(dict(r) for r in page)
        if len(page) < _CONNECTOR_PAGE:
            break
    return [row for row in rows if connector_is_due(row)
            and (refresh_choice(row) != "off" or (row.get("status") == "active" and not turned_off(row)))]


def create_knowledge_sync_job(
    client: Any,
    *,
    org_id: str,
    connector_id: str,
    source_type: str,
    trigger_type: str,
    environment_name: str,
    created_by: str | None = None,
    status: str = "queued",
) -> dict[str, Any]:
    row = {
        "org_id": org_id,
        "connector_id": connector_id,
        "source_type": source_type,
        "environment": environment_name,
        "status": status,
        "trigger_type": trigger_type,
        "scheduled_at": _now_iso(),
        "created_by": created_by,
    }
    if status == "running":
        row["started_at"] = _now_iso()
    inserted = client.table("knowledge_sync_jobs").insert(row).execute()
    if not inserted.data:
        raise RuntimeError("knowledge_sync_jobs insert failed")
    return dict(inserted.data[0])


def _update_knowledge_sync_job(client: Any, job_id: str, payload: dict[str, Any]) -> None:
    client.table("knowledge_sync_jobs").update(payload).eq("id", job_id).execute()


def _update_connector_after_sync(
    client: Any,
    org_id: str,
    connector_id: str,
    *,
    pages_synced: int,
    ingest_jobs_queued: int,
    source_type: str,
    last_synced_at: str,
) -> None:
    last_key = (SOURCE_REGISTRY.get(source_type) or {}).get("last_synced_key")
    save_sync_progress(
        client, org_id, connector_id, {last_key: last_synced_at} if last_key else {},
        finished={"last_sync_at": last_synced_at, "records_synced": int(pages_synced)},
    )


def _run_notion_sync(
    client: Any,
    settings: Settings,
    connector: dict[str, Any],
    *,
    actor_id: str,
    full_sync: bool = False,
) -> dict[str, Any]:
    return run_notion_sync(
        client,
        str(connector["org_id"]),
        str(connector["id"]),
        settings,
        actor_id=actor_id,
        full_sync=full_sync,
    )


def _run_confluence_sync(
    client: Any,
    settings: Settings,
    connector: dict[str, Any],
    *,
    actor_id: str,
    full_sync: bool = False,
) -> dict[str, Any]:
    return run_confluence_sync(
        client,
        str(connector["org_id"]),
        str(connector["id"]),
        settings,
        actor_id=actor_id,
        full_sync=full_sync,
    )


def _run_hubspot_sync(
    client: Any,
    settings: Settings,
    connector: dict[str, Any],
    *,
    actor_id: str,
    full_sync: bool = False,
) -> dict[str, Any]:
    return run_hubspot_knowledge_sync(
        client,
        str(connector["org_id"]),
        str(connector["id"]),
        settings,
        actor_id=actor_id,
        full_sync=full_sync,
    )


def _run_zendesk_sync(
    client: Any,
    settings: Settings,
    connector: dict[str, Any],
    *,
    actor_id: str,
    full_sync: bool = False,
) -> dict[str, Any]:
    return run_zendesk_knowledge_sync(
        client,
        str(connector["org_id"]),
        str(connector["id"]),
        settings,
        actor_id=actor_id,
        full_sync=full_sync,
    )


_RUNNERS: dict[str, Callable[..., dict[str, Any]]] = {
    "notion": _run_notion_sync,
    "confluence": _run_confluence_sync,
    "hubspot": _run_hubspot_sync,
    "zendesk": _run_zendesk_sync,
}


_SYNC_FAILURE = "Knowledge sync failed"


class _SyncPreflightError(ValueError):
    """A fixed, locally authored diagnostic with no dependency payload."""


def _safe_sync_error(exc: Exception) -> Exception:
    if isinstance(exc, _SyncPreflightError):
        return _SyncPreflightError(str(exc))
    if isinstance(exc, IngestionDisabledError):
        return IngestionDisabledError(INGESTION_DISABLED_DETAIL)
    if isinstance(exc, ValueError):
        return ValueError(_SYNC_FAILURE)
    return RuntimeError(_SYNC_FAILURE)


def execute_knowledge_sync_job(
    client: Any,
    settings: Settings,
    job: dict[str, Any],
    connector: dict[str, Any],
    *,
    actor_id: str,
    full_sync: bool = False,
) -> dict[str, Any]:
    """Run one knowledge sync job; returns result summary."""
    job_id = str(job["id"])
    org_id = str(job["org_id"])
    connector_id = str(connector["id"])
    source_type = str(job.get("source_type") or connector.get("type") or "").lower()

    _update_knowledge_sync_job(
        client,
        job_id,
        {"status": "running", "started_at": _now_iso()},
    )
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=actor_id,
        action="knowledge.sync.started",
        resource_type="knowledge_sync_job",
        resource_id=job_id,
        metadata={
            "connector_id": connector_id,
            "source_type": source_type,
            "trigger_type": job.get("trigger_type"),
        },
    )

    try:
        runner = _RUNNERS.get(source_type)
        if not runner:
            raise _SyncPreflightError("Unsupported knowledge source")
        if source_type == "notion" and not get_notion_sync_targets(connector):
            raise _SyncPreflightError("No Notion sync targets configured")
        if source_type == "confluence" and not get_confluence_sync_targets(connector):
            raise _SyncPreflightError("No Confluence sync targets configured")
        if source_type == "hubspot" and not hubspot_knowledge_sync_enabled(connector):
            raise _SyncPreflightError("HubSpot knowledge sync is disabled")
        if source_type == "zendesk" and not zendesk_knowledge_sync_enabled(connector):
            raise _SyncPreflightError("Zendesk knowledge sync is disabled")

        result = runner(client, settings, connector, actor_id=actor_id, full_sync=full_sync)
        pages = int(result.get("pages_synced") or 0)
        queued = int(result.get("jobs_queued") or 0)
        last_synced = str(result.get("last_synced_at") or _now_iso())

        _update_connector_after_sync(
            client,
            org_id,
            connector_id,
            pages_synced=pages,
            ingest_jobs_queued=queued,
            source_type=source_type,
            last_synced_at=last_synced,
        )
        _update_knowledge_sync_job(
            client,
            job_id,
            {
                "status": "completed",
                "completed_at": _now_iso(),
                "pages_synced": pages,
                "ingest_jobs_queued": queued,
                "chunks_added": 0,
                "result": result,
                "error_message": None,
            },
        )
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=actor_id,
            action="knowledge.sync.completed",
            resource_type="knowledge_sync_job",
            resource_id=job_id,
            metadata={
                "connector_id": connector_id,
                "source_type": source_type,
                "pages_synced": pages,
                "ingest_jobs_queued": queued,
            },
        )
        return result
    except Exception as exc:  # noqa: BLE001
        # SDK/DB errors may embed request URLs, response bodies, or document
        # text. Do not serialize them or chain them into the boundary error.
        failure = _safe_sync_error(exc)
    msg = str(failure)
    _update_knowledge_sync_job(
        client,
        job_id,
        {"status": "failed", "completed_at": _now_iso(), "error_message": msg},
    )
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=actor_id,
        action="knowledge.sync.failed",
        resource_type="knowledge_sync_job",
        resource_id=job_id,
        metadata={"connector_id": connector_id, "source_type": source_type, "error": msg},
    )
    raise failure


def _refresh_hold_reason(client: Any, connector: dict[str, Any], *, first: bool) -> str | None:
    """Why a source isn't synced this time, or None when it is this server's to sync. Its first sync was never held for the plan."""
    from app.billing.entitlement_service import PlanRequiredError, assert_org_can_start_work
    from app.services.knowledge_refresh import take_turn

    try:
        if not first:
            assert_org_can_start_work(client, str(connector["org_id"]))
        return None if take_turn(client, connector) else "not_due_any_more"
    except PlanRequiredError:
        return "plan_required"
    except Exception as exc:  # noqa: BLE001 - one source's trouble must not stop the others
        logger.warning("knowledge_refresh_held connector_id=%s error=%s", connector.get("id"), type(exc).__name__)
        return "could_not_check"


def run_scheduled_knowledge_syncs(
    settings: Settings,
    *,
    client: Any | None = None,
    actor_id: str = "system",
) -> dict[str, Any]:
    """Process all connectors due for scheduled knowledge sync."""
    from supabase import create_client

    from app.core.ingestion_kill_switch import ingestion_disabled

    if ingestion_disabled(settings):
        # Kill switch: nothing is listed, no sync job row is written, due connectors stay due.
        logger.warning("knowledge_sync_skipped reason=ingestion_disabled")
        return {"due_count": 0, "processed": 0, "outcomes": [], "skipped": "ingestion_disabled"}

    from app.services.ingestion_interlock import existing_ingestion_hold_reason
    from app.services.source_copy_policy import durable_copy_hold_reason

    # Existing syncs run as before unless EXISTING_INGESTION_REQUIRES_LIFECYCLE=true.
    held = existing_ingestion_hold_reason(settings)
    if held:
        logger.warning("knowledge_sync_held reason=%s", held)
        return {"due_count": 0, "processed": 0, "outcomes": [], "held_reason": held}

    from app.services.knowledge_refresh import refresh_choice
    from app.services.storage_meter import storage_quota_block_reason

    client = client or shared_service_client(settings, create_client)
    due = list_due_knowledge_connectors(client)
    outcomes: list[dict[str, Any]] = []

    for connector in due:
        org_id = str(connector["org_id"])
        connector_id = str(connector["id"])
        source_type = str(connector.get("type") or "").lower()
        held = existing_ingestion_hold_reason(settings, source_type) or durable_copy_hold_reason(connector)
        if held:
            # Skipped before a sync job row is written, so nothing is queued or marked failed.
            outcomes.append({"connector_id": connector_id, "status": "held", "reason": held})
            continue
        quota = storage_quota_block_reason(client, settings, org_id)
        if quota is not None:
            # Plan storage limit reached (enforcement flag on): skipped the same way; stays due.
            outcomes.append({"connector_id": connector_id, "status": "held", "reason": "storage_quota_exceeded"})
            continue
        reason = _refresh_hold_reason(client, connector, first=refresh_choice(connector) == "off")
        if reason:
            outcomes.append({"connector_id": connector_id, "status": "held", "reason": reason})
            continue
        env = str(connector.get("environment") or "production")
        job = create_knowledge_sync_job(
            client,
            org_id=org_id,
            connector_id=connector_id,
            source_type=source_type,
            trigger_type="schedule",
            environment_name=env,
            created_by=None,
        )
        try:
            result = execute_knowledge_sync_job(
                client,
                settings,
                job,
                connector,
                actor_id=actor_id,
            )
            outcomes.append(
                {
                    "connector_id": connector_id,
                    "job_id": str(job["id"]),
                    "status": "completed",
                    "pages_synced": result.get("pages_synced"),
                    "ingest_jobs_queued": result.get("jobs_queued"),
                }
            )
        except Exception as exc:  # noqa: BLE001
            msg = str(_safe_sync_error(exc))
            logger.warning("knowledge_sync_failed connector_id=%s error=%s", connector_id, msg)
            outcomes.append(
                {
                    "connector_id": connector_id,
                    "job_id": str(job["id"]),
                    "status": "failed",
                    "error": msg,
                }
            )

    ran = [o for o in outcomes if o.get("status") != "held"]
    summary: dict[str, Any] = {"due_count": len(due), "processed": len(ran), "outcomes": outcomes}
    if len(outcomes) > len(ran):
        # Only reported when the lifecycle switch held something, so the summary is unchanged while it is off.
        summary["held"] = len(outcomes) - len(ran)
    return summary


def trigger_connector_knowledge_sync(
    client: Any,
    settings: Settings,
    org_id: str,
    connector_id: str,
    *,
    actor_id: str,
    trigger_type: str = "manual",
    full_sync: bool = False,
) -> dict[str, Any]:
    from app.core.ingestion_kill_switch import ensure_ingestion_enabled

    # Manual, webhook and connector-alias syncs: refused before any row is written.
    ensure_ingestion_enabled(settings, "knowledge_sync.trigger")
    row = (
        client.table("connectors")
        .select("id,org_id,type,vendor,status,config,environment,sync_frequency,last_sync_at")
        .eq("id", connector_id)
        .eq("org_id", org_id)
        .is_("deleted_at", "null")
        .limit(1)
        .execute()
    )
    if not row.data:
        raise ValueError("Connector not found")
    connector = dict(row.data[0])
    source_type = str(connector.get("type") or "").lower()
    if source_type not in SOURCE_REGISTRY:
        raise ValueError(f"Connector type {source_type} does not support knowledge sync")

    from app.services.ingestion_interlock import ensure_existing_ingestion_allowed

    # Raises IngestionHeldError (503) only when EXISTING_INGESTION_REQUIRES_LIFECYCLE=true.
    ensure_existing_ingestion_allowed(settings, source_type)
    from app.services.source_copy_policy import ensure_durable_copy_approved

    # DATA-RETENTION-001: refused (403) before any sync job row when the connector has no approval.
    ensure_durable_copy_approved(connector, source_type)
    from app.services.storage_meter import ensure_storage_quota

    # 402 only with STORAGE_QUOTA_ENFORCEMENT_ENABLED=true and the org over its plan limit.
    ensure_storage_quota(client, settings, org_id, action="knowledge_sync.trigger")

    job = create_knowledge_sync_job(
        client,
        org_id=org_id,
        connector_id=connector_id,
        source_type=source_type,
        trigger_type=trigger_type,
        environment_name=str(connector.get("environment") or "production"),
        created_by=actor_id if actor_id != "system" else None,
        status="queued",
    )
    return execute_knowledge_sync_job(
        client,
        settings,
        job,
        connector,
        actor_id=actor_id,
        full_sync=full_sync,
    )


def _indexing_since(client: Any, org_id: str, source_id: str, since: str) -> list[dict[str, Any]]:
    """The pages of a source queued since then and not indexed: waiting, or failed."""
    from app.services.source_lifecycle import SOURCE_DELETED_ERROR_CODE, SOURCE_EXCLUDED_ERROR_CODE

    found: list[dict[str, Any]] = []
    size = 1000
    for start in range(0, 10 * size, size):
        rows = (
            client.table("rag_ingest_jobs").select("id,status,error_code,created_at")
            .eq("org_id", org_id).eq("source_id", source_id).in_("status", ["queued", "running", "failed"])
            .gte("created_at", since).order("created_at", desc=True).order("id").range(start, start + size - 1).execute().data or []
        )
        found += rows
        if len(rows) < size:  # A page since removed from its source, or archived there, isn't a failure.
            return [r for r in found if r.get("error_code") not in (SOURCE_DELETED_ERROR_CODE, SOURCE_EXCLUDED_ERROR_CODE)]
    raise RuntimeError("too many unfinished pages to count")


def _tell_indexing(client: Any, org_id: str, jobs: list[dict[str, Any]]) -> None:
    """Says of each finished sync what became of the pages it queued: "completed" means only that the pages were read.

    A page belongs to the last sync that started before it was queued. indexing is None when that isn't known."""
    for job in jobs:
        job["read_problems"] = len(errors) if isinstance(errors := job.pop("page_errors", None), list) else 0
        job["indexing"] = None
    finished = [j for j in jobs if j.get("status") == "completed" and j.get("ingest_jobs_queued")]
    sources: dict[str, str] = {}
    if finished:
        rows = client.table("connectors").select("id,type,config").eq("org_id", org_id).in_("id", sorted({str(j["connector_id"]) for j in finished})).execute().data
        for row in rows or []:
            config = row.get("config") if isinstance(row.get("config"), dict) else {}
            sources[str(row["id"])] = str(config.get(f"{str(row.get('type') or '').lower()}_rag_source_id") or "")
    for connector_id, source_id in sources.items():
        # Newest first. Both times are the database's own, so another clock can't move a page to the wrong sync.
        mine = [j for j in jobs if str(j.get("connector_id")) == connector_id]
        if not source_id:
            continue
        try:
            pages = _indexing_since(client, org_id, source_id, str([j for j in mine if j in finished][-1]["created_at"]))
        except Exception as exc:  # noqa: BLE001
            logger.warning("knowledge_sync_indexing_unread org_id=%s error=%s", org_id, type(exc).__name__)
            continue
        for job in mine:
            job_pages = [p for p in pages if str(p["created_at"]) >= str(job["created_at"])]
            pages = [p for p in pages if str(p["created_at"]) < str(job["created_at"])]
            if job in finished:
                failed = sum(1 for p in job_pages if p["status"] == "failed")
                running = sum(1 for p in job_pages if p["status"] == "running")
                job["indexing"] = {"waiting": len(job_pages) - failed, "running": running, "failed": failed}


def list_recent_sync_jobs(
    client: Any,
    org_id: str,
    *,
    limit: int = 25,
    connector_id: str | None = None,
) -> list[dict[str, Any]]:
    query = (
        client.table("knowledge_sync_jobs")
        .select(
            "id,connector_id,source_type,status,trigger_type,scheduled_at,started_at,"
            "completed_at,pages_synced,ingest_jobs_queued,chunks_added,error_message,created_at,page_errors:result->errors"
        )
        .eq("org_id", org_id)
        .order("created_at", desc=True)
        .limit(max(1, min(int(limit), 100)))
    )
    if connector_id:
        query = query.eq("connector_id", connector_id)
    jobs = [dict(row) for row in query.execute().data or []]
    _tell_indexing(client, org_id, jobs)
    return jobs
