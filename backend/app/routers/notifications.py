"""Notifications API."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from postgrest.exceptions import APIError
from supabase import create_client
from app.core.db import shared_service_client

from app.auth.dependencies import get_current_user, get_org_context, still_belongs
from app.config import Settings, get_settings
from app.services.notification_preference_service import (
    QUIET_HOURS_KEY,
    VOICE_OPENING_KEY,
    default_structured_preferences,
    flatten_structured_preferences,
    normalize_quiet_hours,
    structured_preferences,
    voice_opening_mode,
)

from app.services.notification_live_bus import tell

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _is_missing_table_error(error: object | None) -> bool:
    if error is None:
        return False
    return "does not exist" in str(error).lower()


def _execute(query: Any) -> Any:
    """Run a PostgREST query; map missing-table to None, other API errors to HTTP 500.

    Newer supabase-py raises APIError on failure and success responses have no `.error`.
    """
    try:
        return query.execute()
    except APIError as exc:
        if _is_missing_table_error(exc):
            return None
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _normalize_notification(row: dict) -> dict:
    return {
        "id": str(row.get("id") or ""),
        "type": row.get("type") or "system",
        "title": row.get("title") or "Notification",
        "body": row.get("body") or "",
        "entity_type": row.get("entity_type"),
        "entity_id": row.get("entity_id"),
        "url": row.get("url"),
        "is_read": bool(row.get("is_read") or False),
        "is_archived": bool(row.get("is_archived") or False),
        "created_at": row.get("created_at") or datetime.now(timezone.utc).isoformat(),
    }


@router.get("/stream")
async def stream_notifications(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    """Says when the caller's notifications change, on any device or server process. They then read the list again.

    It ends once they may no longer enter the workspace, and says nothing before asking that again."""
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id, expires_at = _user["user_id"], _user.get("expires_at")

    from app.auth.access_news import may_use_what_is_remembered
    from app.services.notification_live_bus import LOOK_AGAIN, STOPPING, subscribe, unsubscribe

    async def event_generator():
        queue = subscribe(org_id, user_id)
        try:
            # They were let in before this queue could hear of a change.
            if not await still_belongs(settings, user_id, org_id):
                return
            yield "event: connected\ndata: {}\n\n"
            while True:
                left = expires_at - time.time() if expires_at else 25.0
                if left <= 0:  # Their session is over; the page opens it again with the next one.
                    return
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=min(25.0, left))
                except asyncio.TimeoutError:
                    # Out of touch with the other processes, nobody here would hear of a removal.
                    if not may_use_what_is_remembered() and not await still_belongs(settings, user_id, org_id):
                        return
                    yield ": keepalive\n\n"
                    continue
                if payload is STOPPING or not await still_belongs(settings, user_id, org_id):
                    return
                if payload is LOOK_AGAIN:
                    continue
                yield f"event: notification\ndata: {json.dumps(payload)}\n\n"
        finally:
            unsubscribe(org_id, user_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("")
def list_notifications(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    unread_only: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)

    query = (
        client.table("notifications")
        .select("id, type, title, body, entity_type, entity_id, url, is_read, is_archived, created_at")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .eq("is_archived", False)
    )
    if unread_only:
        query = query.eq("is_read", False)
    response = _execute(query.order("created_at", desc=True).range(offset, offset + limit - 1))
    if response is None:
        return {"notifications": [], "unread_count": 0}

    unread = _execute(
        client.table("notifications")
        .select("id", count="exact")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .eq("is_read", False)
        .eq("is_archived", False)
    )
    unread_count = int(unread.count or 0) if unread is not None else 0
    return {
        "notifications": [_normalize_notification(row) for row in (response.data or [])],
        "unread_count": unread_count,
    }


@router.get("/unread-count")
def get_unread_count(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)
    response = _execute(
        client.table("notifications")
        .select("id", count="exact")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .eq("is_read", False)
        .eq("is_archived", False)
    )
    if response is None:
        return {"count": 0}
    return {"count": int(response.count or 0)}


@router.post("/{notification_id}/read")
def mark_read(
    notification_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)
    _execute(
        client.table("notifications")
        .update({"is_read": True})
        .eq("id", notification_id)
        .eq("org_id", org_id)
        .eq("user_id", user_id)
    )
    tell(org_id, user_id, notification_id, "read")
    return {"ok": True}


@router.post("/read-all")
def mark_all_read(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)
    _execute(
        client.table("notifications")
        .update({"is_read": True})
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .eq("is_read", False)
    )
    tell(org_id, user_id, None, "read")
    return {"ok": True}


@router.post("/{notification_id}/archive")
def archive_notification(
    notification_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)
    _execute(
        client.table("notifications")
        .update({"is_archived": True})
        .eq("id", notification_id)
        .eq("org_id", org_id)
        .eq("user_id", user_id)
    )
    tell(org_id, user_id, notification_id, "archived")
    return {"ok": True}


@router.delete("/{notification_id}")
def delete_notification(
    notification_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)
    from app.services.operator_bell import KIND

    # Its problem is still open, and with the row gone the next check would show it again.
    kept = _execute(client.table("notifications").update({"is_archived": True}).eq("id", notification_id).eq("org_id", org_id)
                    .eq("user_id", user_id).eq("entity_type", KIND))
    if kept is not None and kept.data:
        tell(org_id, user_id, notification_id, "archived")
        return {"ok": True}
    _execute(
        client.table("notifications")
        .delete()
        .eq("id", notification_id)
        .eq("org_id", org_id)
        .eq("user_id", user_id)
    )
    tell(org_id, user_id, notification_id, "deleted")
    return {"ok": True}


@router.get("/preferences")
def get_notification_preferences(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)
    response = _execute(
        client.table("notification_preferences")
        .select("preferences")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .limit(1)
    )
    raw = (response.data[0].get("preferences") if response is not None and response.data else None) or {}
    raw = raw if isinstance(raw, dict) else {}
    return {
        "preferences": structured_preferences(raw),
        "quietHours": normalize_quiet_hours(raw.get(QUIET_HOURS_KEY)),
        # Offered only where Voice can tell whether it was heard.
        "voiceOpening": voice_opening_mode(raw.get(VOICE_OPENING_KEY)) if settings.voice_playback_grounded_history_v1 else None,
        "defaults": default_structured_preferences(),
    }


@router.patch("/preferences")
def update_notification_preferences(
    preferences: Annotated[dict[str, Any], Body(...)],
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)
    existing = _execute(
        client.table("notification_preferences")
        .select("preferences")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .limit(1)
    )
    stored = (existing.data[0].get("preferences") if existing is not None and existing.data else None) or {}
    try:
        flat = flatten_structured_preferences(preferences, stored if isinstance(stored, dict) else {})
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    payload = {"org_id": org_id, "user_id": user_id, "preferences": flat}
    _execute(
        client.table("notification_preferences").upsert(payload, on_conflict="org_id,user_id")
    )
    return {
        "ok": True,
        "preferences": structured_preferences(flat),
        "quietHours": normalize_quiet_hours(flat.get(QUIET_HOURS_KEY)),
        "voiceOpening": voice_opening_mode(flat.get(VOICE_OPENING_KEY)),
    }
