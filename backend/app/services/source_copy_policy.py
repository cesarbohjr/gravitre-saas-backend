"""DATA-RETENTION-001: no durable Gravitre copy of connector source content by default.

The legacy knowledge syncs (Notion, Confluence, HubSpot, Zendesk, Workday;
scheduled, manual, webhook and connector routes) copy source pages and records
into ingest jobs, chunks and embeddings. The founder-approved retention
contract (docs/delivery/DATA_RETENTION_AND_STORAGE_CONTRACT.md) says source
documents get no durable Gravitre copy by default; a capability that needs one
stays off until it is separately approved, purpose-scoped and time-bounded.

This module is that default, per connector:

* A sync that would write a durable copy runs only when the connector carries a
  valid approval under ``config.managed_durable_source_copy``. The ``managed_``
  prefix is server-owned: the customer connector-config filter drops it, so a
  caller cannot approve its own copy by editing config. Only
  ``approve_durable_source_copy`` (an org-admin action) writes it.
* An approval is valid only when it names a purpose, the approving admin, when
  it was given, the connector's own environment, and has a mandatory finite expiration, and has not expired or been
  revoked.
* Without one, the sync refuses before any sync job, RAG source, ingest job,
  queue payload or log line containing source content is written. Jobs already
  queued for such a connector are held by the worker, not processed and not
  deleted (no destructive cleanup here).

Authorized on-demand reads (search, governed reads) are unchanged: they do not
write a durable copy. This changes no managed setting and deletes no data.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.core.logging import get_logger
from app.services.ingestion_interlock import IngestionHeldError

logger = get_logger(__name__)

APPROVAL_KEY = "managed_durable_source_copy"
MAX_PURPOSE_CHARS = 280


class DurableSourceCopyNotApprovedError(IngestionHeldError):
    """A sync would write a durable source copy without a valid approval. Routes answer 403."""


def _config(connector: dict[str, Any] | None) -> dict[str, Any]:
    config = (connector or {}).get("config")
    return config if isinstance(config, dict) else {}


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def durable_copy_hold_reason(connector: dict[str, Any] | None, *, now: datetime | None = None) -> str | None:
    """Why this connector may not write a durable source copy, or None when it is approved."""
    approval = _config(connector).get(APPROVAL_KEY)
    if not isinstance(approval, dict):
        return "durable_source_copy_not_approved"
    if approval.get("approved") is not True or approval.get("revoked_at"):
        return "durable_source_copy_not_approved"
    purpose = approval.get("purpose")
    if not isinstance(purpose, str) or not purpose.strip() or len(purpose) > MAX_PURPOSE_CHARS:
        return "durable_source_copy_purpose_missing"
    actor, approved_at = approval.get("approved_by"), _parse(approval.get("approved_at"))
    current = now or datetime.now(UTC)
    if (not isinstance(actor, str) or not actor.strip() or actor == "system"
            or approved_at is None or approved_at > current):
        return "durable_source_copy_approver_missing"
    environment = (connector or {}).get("environment")
    if not isinstance(environment, str) or not environment.strip() or approval.get("environment") != environment:
        return "durable_source_copy_scope_mismatch"
    expiry = _parse(approval.get("expires_at"))
    if expiry is None or expiry <= current or expiry <= approved_at:
        return "durable_source_copy_expired"
    return None


def ensure_durable_copy_approved(connector: dict[str, Any] | None, vendor: str | None = None) -> None:
    """Refuse a durable-copy sync before anything is written. Logs ids and reasons only."""
    reason = durable_copy_hold_reason(connector)
    if reason:
        logger.warning(
            "durable_source_copy_refused vendor=%s connector_id=%s reason=%s",
            str(vendor or (connector or {}).get("type") or "unknown").lower(),
            (connector or {}).get("id"),
            reason,
        )
        raise DurableSourceCopyNotApprovedError(
            "This connector has no approval to keep a copy of its source content in Gravitre "
            f"({reason}). Reads from the source system still work."
        )


CONNECTOR_SOURCE_TYPES = frozenset({"notion", "confluence", "hubspot", "zendesk", "workday"})


def job_durable_copy_hold_reason(client: Any, job: dict[str, Any]) -> str | None:
    """Why a queued ingest job must not be indexed into a durable copy, or None to index it.

    Applies to jobs of connector-sync sources (the legacy knowledge syncs). The
    connector is resolved from the job's source; when it cannot be confirmed the
    job is held (fail closed). Jobs of other sources (for example an explicit
    upload) are not this path and return None.
    """
    org_id = str(job.get("org_id") or "")
    try:
        rows = (
            client.table("rag_sources").select("type,metadata")
            .eq("id", str(job.get("source_id") or "")).eq("org_id", org_id).limit(2).execute().data or []
        )
    except Exception:  # noqa: BLE001
        return "durable_source_copy_unverified"
    if len(rows) != 1 or not isinstance(rows[0], dict) or not rows[0].get("type"):
        return "durable_source_copy_unverified"
    source = rows[0]
    metadata = source.get("metadata") if isinstance(source.get("metadata"), dict) else {}
    connector_id = metadata.get("connector_id")
    if not connector_id:
        if str(source.get("type") or "").lower() in CONNECTOR_SOURCE_TYPES:
            return "durable_source_copy_connector_unknown"
        return None
    try:
        connectors = (
            client.table("connectors").select("id,type,config,environment")
            .eq("id", str(connector_id)).eq("org_id", org_id).limit(1).execute().data or []
        )
    except Exception:  # noqa: BLE001
        return "durable_source_copy_unverified"
    if not connectors:
        return "durable_source_copy_connector_missing"
    return durable_copy_hold_reason(connectors[0])


def approve_durable_source_copy(
    client: Any,
    org_id: str,
    connector_id: str,
    *,
    actor_id: str,
    purpose: str,
    expires_at: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record an org admin's purpose-scoped approval on one connector (callers enforce admin)."""
    text = str(purpose or "").strip()
    if not text:
        raise ValueError("An approval needs a purpose")
    if len(text) > MAX_PURPOSE_CHARS:
        raise ValueError("The purpose is too long")
    if not str(actor_id or "").strip() or actor_id == "system":
        raise ValueError("An approval needs the approving admin")
    current = now or datetime.now(UTC)
    expiry = _parse(expires_at)
    if expiry is None or expiry <= current:
        raise ValueError("The approval must expire in the future")
    expires_at = expiry.isoformat()
    connector = _load(client, org_id, connector_id)
    environment = connector.get("environment")
    if not isinstance(environment, str) or not environment.strip():
        raise ValueError("The connector has no verified environment")
    config = dict(_config(connector))
    config[APPROVAL_KEY] = {
        "approved": True,
        "purpose": text,
        "approved_by": str(actor_id),
        "approved_at": current.isoformat(),
        "environment": environment,
        "expires_at": expires_at,
    }
    client.table("connectors").update({"config": config}).eq("id", connector_id).eq("org_id", org_id).execute()
    return public_approval({**connector, "config": config})


def revoke_durable_source_copy(client: Any, org_id: str, connector_id: str, *, actor_id: str,
                               now: datetime | None = None) -> dict[str, Any]:
    """Withdraw an approval. New syncs stop at once; already stored data is handled by the purge path."""
    connector = _load(client, org_id, connector_id)
    config = dict(_config(connector))
    stored = config.get(APPROVAL_KEY)
    approval = dict(stored) if isinstance(stored, dict) else {}
    approval.update({"approved": False, "revoked_at": (now or datetime.now(UTC)).isoformat(),
                     "revoked_by": str(actor_id)})
    config[APPROVAL_KEY] = approval
    client.table("connectors").update({"config": config}).eq("id", connector_id).eq("org_id", org_id).execute()
    return public_approval({**connector, "config": config})


def public_approval(connector: dict[str, Any]) -> dict[str, Any]:
    stored = _config(connector).get(APPROVAL_KEY)
    approval = stored if isinstance(stored, dict) else {}
    reason = durable_copy_hold_reason(connector)
    return {
        "connectorId": connector.get("id"),
        "approved": reason is None,
        "reason": reason,
        "purpose": approval.get("purpose"),
        "approvedAt": approval.get("approved_at"),
        "expiresAt": approval.get("expires_at"),
        "environment": approval.get("environment"),
    }


def _load(client: Any, org_id: str, connector_id: str) -> dict[str, Any]:
    rows = (
        client.table("connectors").select("id,org_id,type,config,environment")
        .eq("id", connector_id).eq("org_id", org_id).limit(1).execute().data or []
    )
    if not rows:
        raise ValueError("Connector not found")
    return dict(rows[0])
