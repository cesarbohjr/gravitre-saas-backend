"""Knowledge sync scheduler API (STA-45)."""
from __future__ import annotations

import asyncio
import hmac
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from supabase import create_client
from app.core.db import shared_service_client

from app.auth.dependencies import get_org_context, require_admin, require_org_member
from app.auth.platform_admin import can_trigger_knowledge_sync, is_org_admin_role
from app.config import Settings, get_settings
from app.connectors.notion_oauth import normalize_vendor
from app.core.ingestion_kill_switch import INGESTION_DISABLED_DETAIL, IngestionDisabledError
from app.services.knowledge_sync_service import (
    list_recent_sync_jobs,
    run_scheduled_knowledge_syncs,
    trigger_connector_knowledge_sync,
)

internal_router = APIRouter(prefix="/api/internal/knowledge", tags=["knowledge-internal"])
admin_router = APIRouter(prefix="/api/admin/knowledge", tags=["knowledge-admin"])
customer_router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
webhook_router = APIRouter(prefix="/api/webhooks/knowledge", tags=["knowledge-webhooks"])


async def require_internal_secret(
    settings: Annotated[Settings, Depends(get_settings)],
    x_internal_secret: Annotated[str | None, Header()] = None,
) -> None:
    secret = (settings.internal_api_secret or "").strip()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="INTERNAL_API_SECRET is not configured",
        )
    if not x_internal_secret or not hmac.compare_digest(x_internal_secret, secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal secret")


@internal_router.post("/sync-due")
async def internal_sync_due(
    _secret: Annotated[None, Depends(require_internal_secret)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Cron entry: run all due knowledge syncs (Notion, etc.)."""
    summary = await asyncio.to_thread(run_scheduled_knowledge_syncs, settings)
    return summary


class KnowledgeSyncRunRequest(BaseModel):
    full_sync: bool = Field(default=False, alias="fullSync")

    model_config = {"populate_by_name": True}


@admin_router.get("/sync-jobs")
async def admin_list_sync_jobs(
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
    connector_id: str | None = Query(default=None, alias="connectorId"),
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    return await _list_sync_jobs_handler(org_id, settings, connector_id=connector_id, limit=limit)


@admin_router.post("/connectors/{connector_id}/sync")
async def admin_trigger_connector_sync(
    connector_id: str,
    body: KnowledgeSyncRunRequest,
    org_id: Annotated[str, Depends(get_org_context)],
    user_admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user, _org = user_admin
    return await _trigger_connector_sync_handler(
        connector_id,
        org_id,
        str(user["user_id"]),
        settings,
        full_sync=body.full_sync,
    )


class DurableSourceCopyApprovalRequest(BaseModel):
    purpose: str = Field(min_length=1, max_length=280)
    expires_at: str = Field(alias="expiresAt")

    model_config = {"populate_by_name": True}


@admin_router.get("/connectors/{connector_id}/durable-source-copy")
async def admin_durable_source_copy_status(
    connector_id: str,
    org_id: Annotated[str, Depends(get_org_context)],
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """DATA-RETENTION-001: whether this connector may keep a copy of its source content."""
    from app.services.source_copy_policy import _load, public_approval

    client = shared_service_client(settings, create_client)
    try:
        return public_approval(await asyncio.to_thread(_load, client, org_id, connector_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@admin_router.post("/connectors/{connector_id}/durable-source-copy")
async def admin_approve_durable_source_copy(
    connector_id: str,
    body: DurableSourceCopyApprovalRequest,
    org_id: Annotated[str, Depends(get_org_context)],
    user_admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """An org admin approves a purpose-scoped, expiring durable copy for one connector."""
    from app.services.source_copy_policy import approve_durable_source_copy

    user, _org = user_admin
    client = shared_service_client(settings, create_client)
    try:
        return await asyncio.to_thread(
            approve_durable_source_copy, client, org_id, connector_id,
            actor_id=str(user["user_id"]), purpose=body.purpose, expires_at=body.expires_at,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@admin_router.delete("/connectors/{connector_id}/durable-source-copy")
async def admin_revoke_durable_source_copy(
    connector_id: str,
    org_id: Annotated[str, Depends(get_org_context)],
    user_admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from app.services.source_copy_policy import revoke_durable_source_copy

    user, _org = user_admin
    client = shared_service_client(settings, create_client)
    try:
        return await asyncio.to_thread(revoke_durable_source_copy, client, org_id, connector_id,
                                       actor_id=str(user["user_id"]))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class KnowledgeRefreshRequest(BaseModel):
    every: str = Field(max_length=8)


@admin_router.put("/connectors/{connector_id}/refresh")
async def admin_choose_refresh(
    connector_id: UUID,
    body: KnowledgeRefreshRequest,
    org_id: Annotated[str, Depends(get_org_context)],
    user_admin: Annotated[tuple, Depends(require_admin)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """How often this source is synced by itself: off (the default), 1h, 24h or 7d."""
    from app.workflows.audit import write_audit_event
    from app.services.knowledge_refresh import choose_refresh

    user, _org = user_admin
    client = shared_service_client(settings, create_client)
    try:
        every = await asyncio.to_thread(choose_refresh, client, org_id, str(connector_id), every=body.every, actor_id=str(user["user_id"]))
    except ValueError as exc:
        raise HTTPException(status_code=404 if str(exc) == "Connector not found" else 400, detail=str(exc)) from exc
    await asyncio.to_thread(write_audit_event, client, org_id=org_id, actor_id=str(user["user_id"]), action="knowledge.refresh.changed",
                            resource_type="connector", resource_id=str(connector_id), metadata={"every": every})
    return {"connectorId": str(connector_id), "refresh": every}


async def _list_sync_jobs_handler(
    org_id: str,
    settings: Settings,
    *,
    connector_id: str | None,
    limit: int,
) -> dict[str, Any]:
    client = shared_service_client(settings, create_client)
    jobs = list_recent_sync_jobs(client, org_id, limit=limit, connector_id=connector_id)
    return {"jobs": jobs}


async def _trigger_connector_sync_handler(
    connector_id: str,
    org_id: str,
    user_id: str,
    settings: Settings,
    *,
    full_sync: bool,
) -> dict[str, Any]:
    client = shared_service_client(settings, create_client)
    try:
        result = await asyncio.to_thread(
            trigger_connector_knowledge_sync,
            client,
            settings,
            org_id,
            connector_id,
            actor_id=user_id,
            trigger_type="manual",
            full_sync=full_sync,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except IngestionDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=INGESTION_DISABLED_DETAIL) from exc
    return {"connector_id": connector_id, **result}


@customer_router.get("/sync-jobs")
async def customer_list_sync_jobs(
    member_ctx: Annotated[tuple, Depends(require_org_member)],
    settings: Settings = Depends(get_settings),
    connector_id: str | None = Query(default=None, alias="connectorId"),
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    """Org member knowledge sync history (product path — STA-279)."""
    _user, org_id, _role = member_ctx
    return await _list_sync_jobs_handler(org_id, settings, connector_id=connector_id, limit=limit)


@customer_router.post("/connectors/{connector_id}/sync")
async def customer_trigger_connector_sync(
    connector_id: str,
    body: KnowledgeSyncRunRequest,
    member_ctx: Annotated[tuple, Depends(require_org_member)],
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Org member manual knowledge sync; full sync requires admin (STA-279)."""
    user, org_id, role = member_ctx
    if not can_trigger_knowledge_sync(role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Viewer role cannot trigger knowledge sync",
        )
    if body.full_sync and not is_org_admin_role(role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Full sync requires workspace admin role",
        )
    return await _trigger_connector_sync_handler(
        connector_id,
        org_id,
        str(user["user_id"]),
        settings,
        full_sync=body.full_sync,
    )


@webhook_router.post("/{connector_id}/sync")
async def webhook_trigger_sync(
    connector_id: str,
    settings: Settings = Depends(get_settings),
    x_webhook_secret: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    """Webhook-on-publish hook: enqueue immediate knowledge sync for a connector."""
    client = shared_service_client(settings, create_client)
    row = (
        client.table("connectors")
        .select("id,org_id,type,config,status")
        .eq("id", connector_id)
        .limit(1)
        .execute()
    )
    if not row.data:
        raise HTTPException(status_code=404, detail="Connector not found")
    connector = dict(row.data[0])
    if str(connector.get("status") or "") != "active":
        raise HTTPException(status_code=400, detail="Connector not active")
    vendor = normalize_vendor(str(connector.get("type") or ""))
    if vendor != "notion":
        raise HTTPException(status_code=400, detail="Webhook sync only supported for Notion in v1")

    config = connector.get("config") or {}
    expected = str(
        config.get("knowledge_webhook_secret")
        or config.get("webhook_secret")
        or ""
    ).strip()
    if expected:
        if not x_webhook_secret or not hmac.compare_digest(x_webhook_secret, expected):
            raise HTTPException(status_code=401, detail="Invalid webhook secret")

    org_id = str(connector["org_id"])
    try:
        result = await asyncio.to_thread(
            trigger_connector_knowledge_sync,
            client,
            settings,
            org_id,
            connector_id,
            actor_id="system",
            trigger_type="webhook",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except IngestionDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=INGESTION_DISABLED_DETAIL) from exc
    return {"connector_id": connector_id, "trigger": "webhook", **result}
