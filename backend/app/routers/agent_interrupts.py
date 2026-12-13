"""STA-108: Human-in-the-loop interrupt API (pause/cancel running agent work)."""
from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from supabase import create_client
from app.core.db import shared_service_client

from app.auth.dependencies import get_current_user, get_org_context, is_org_admin_role, is_platform_admin
from app.config import Settings, get_settings
from app.services.agent_interrupt_service import (
    RunNotPausable,
    request_interrupt,
    resolve_operator_session_target,
)

router = APIRouter(prefix="/api/agent-interrupts", tags=["agent-interrupts"])


class InterruptRequest(BaseModel):
    target_type: Literal["agent_job", "workflow_run", "operator_session"] = Field(alias="targetType")
    target_id: str = Field(alias="targetId")
    signal: Literal["pause", "cancel"] = "cancel"

    model_config = {"populate_by_name": True}


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row.get("id")),
        "targetType": row.get("target_type"),
        "targetId": str(row.get("target_id")),
        "signal": row.get("signal"),
        "status": row.get("status"),
        "source": row.get("source"),
        "createdAt": row.get("created_at"),
        "appliedEagerly": bool(row.get("applied_eagerly")),
    }


def _actor_is_org_admin(client: Any, org_id: str, user_id: str) -> bool:
    """The same rule as ``require_admin``: a platform admin or an org admin role."""
    if is_platform_admin(client, user_id):
        return True
    rows = (
        client.table("organization_members")
        .select("role")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    return bool(rows) and is_org_admin_role(str(rows[0].get("role") or "").strip().lower())


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def create_interrupt(
    body: InterruptRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    target_type, target_id = body.target_type, body.target_id
    if body.signal == "pause" and target_type == "operator_session":
        resolved = resolve_operator_session_target(client, org_id, target_id)
        if not resolved:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No running job or workflow found for session")
        target_type, target_id = resolved
    # GOV-Q1: pausing a workflow run needs the same authority as /runs/{id}/pause.
    if (
        body.signal == "pause"
        and target_type == "workflow_run"
        and not _actor_is_org_admin(client, org_id, str(current_user.get("user_id") or ""))
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    try:
        row = request_interrupt(
            client,
            org_id=org_id,
            target_type=target_type,
            target_id=target_id,
            signal=body.signal,
            actor_id=current_user.get("user_id"),
            source="ui",
        )
    except RunNotPausable as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {"interrupt": _public(row)}
