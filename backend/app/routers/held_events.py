"""A workflow's events that wait for their turn: how many, and an admin's way to drop them. Never their content."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.dependencies import get_current_user, get_org_context, require_admin
from app.config import Settings, get_settings
from app.services.held_workflow_events import discard_waiting, held_summary
from app.workflows.repository import get_supabase_client, write_audit_event

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


@router.get("/{workflow_id}/held-events")
def held_events_route(
    workflow_id: UUID,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    since = datetime.now(timezone.utc) - timedelta(days=7)
    return held_summary(get_supabase_client(settings), org_id, str(workflow_id), since)


@router.delete("/{workflow_id}/held-events")
def discard_held_events_route(
    workflow_id: UUID,
    admin: Annotated[tuple[dict, str], Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin
    client = get_supabase_client(settings)
    discarded = discard_waiting(client, org_id, str(workflow_id))
    if discarded:
        write_audit_event(client, org_id=org_id, action="workflow.events.discarded", actor_id=user["user_id"],
                          resource_type="workflow", resource_id=str(workflow_id), metadata={"count": discarded})
    return {"discarded": discarded}
