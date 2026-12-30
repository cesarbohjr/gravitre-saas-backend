"""Lite mode APIs for department users."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from supabase import create_client
from app.core.db import shared_service_client

from app.auth.dependencies import get_current_user, get_department_context, get_environment_context, get_org_context
from app.config import Settings, get_settings
from app.core.supabase_response import response_error

router = APIRouter(prefix="/api/lite", tags=["lite"])


def _is_missing_table_error(error: Exception | None) -> bool:
    if error is None:
        return False
    return "does not exist" in str(error).lower()


_LITE_GROUPS = {
    "queued": "pending", "pending": "pending", "approved": "pending",
    "pending_approval": "waiting", "awaiting_approval": "waiting", "needs_approval": "waiting",
    "running": "processing", "verifying": "processing",
    "completed": "completed",
    "partial_success": "review", "verification_inconclusive": "review", "flagged_for_review": "review", "paused": "review",
    "failed": "failed", "cancelled": "cancelled", "rejected": "cancelled",
}
# Finished one way or another. Stopping a run, or refusing it, isn't a failure of the work.
_SETTLED = {"completed", "partial_success", "verification_inconclusive", "flagged_for_review", "failed"}


def _lite_status(run_status: str | None) -> str:
    """Which list a run belongs in. What it is called comes from ``run_status``, as on every other page."""
    return _LITE_GROUPS.get((run_status or "").lower(), "review")


def _extract_required_inputs(definition: dict[str, Any] | None) -> list[str]:
    if not isinstance(definition, dict):
        return []
    steps = definition.get("steps")
    if not isinstance(steps, list):
        return []
    keys: list[str] = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        inputs = step.get("inputs")
        if isinstance(inputs, list):
            for item in inputs:
                if isinstance(item, str) and item and item not in keys:
                    keys.append(item)
                elif isinstance(item, dict):
                    key = item.get("key") or item.get("name")
                    if isinstance(key, str) and key and key not in keys:
                        keys.append(key)
    return keys


def _build_input_summary(parameters: dict[str, Any] | None) -> str | None:
    if not isinstance(parameters, dict):
        return None
    notes = parameters.get("notes")
    if isinstance(notes, str) and notes.strip():
        return notes.strip()[:200]
    inputs = parameters.get("inputs")
    if isinstance(inputs, dict) and inputs:
        parts = []
        for key, value in list(inputs.items())[:3]:
            parts.append(f"{key}: {value}")
        return "; ".join(parts)[:200]
    return None


def _build_task_out(row: dict[str, Any], workflow_name: str | None) -> dict[str, Any]:
    return {
        "id": str(row.get("id") or ""),
        "workflow_id": str(row.get("workflow_id") or ""),
        "workflow_name": workflow_name or "Workflow",
        "status": _lite_status(row.get("status")),
        "run_status": row.get("status"),
        "input_summary": _build_input_summary(row.get("parameters")),
        "created_at": row.get("created_at"),
        "completed_at": row.get("completed_at"),
        "error": row.get("error_message"),
    }


def _deliverable_from_run(run: dict[str, Any], workflow_name: str | None) -> dict[str, Any]:
    run_id = str(run.get("id") or "")
    payload = {
        "run_id": run_id,
        "workflow_id": str(run.get("workflow_id") or ""),
        "workflow_name": workflow_name or "Workflow",
        "parameters": run.get("parameters") or {},
        "status": run.get("status"),
        "created_at": run.get("created_at"),
        "completed_at": run.get("completed_at"),
        "error_message": run.get("error_message"),
    }
    serialized = json.dumps(payload, default=str)
    return {
        "id": f"dl_{run_id}",
        "task_id": run_id,
        "task_name": workflow_name or "Workflow output",
        "name": f"{(workflow_name or 'workflow').replace(' ', '_').lower()}_output_{run_id[:8]}.json",
        "type": "application/json",
        "size_bytes": len(serialized.encode("utf-8")),
        "download_url": f"/api/lite/deliverables/dl_{run_id}/download",
        "preview_url": f"/lite/tasks?task={run_id}",
        "created_at": run.get("completed_at") or run.get("created_at"),
    }


@router.get("/home")
def get_lite_home(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)

    runs_resp = (
        client.table("workflow_runs")
        .select("id, workflow_id, status, parameters, created_at, completed_at, error_message")
        .eq("org_id", org_id)
        .eq("triggered_by", user_id)
        .eq("run_type", "execute")
        .order("created_at", desc=True)
        .limit(20)
        .execute()
    )
    runs_error = response_error(runs_resp)
    if _is_missing_table_error(runs_error):
        return {
            "recent_tasks": [],
            "pending_deliverables": [],
            "quick_actions": [],
            "stats": {"tasks_this_week": 0, "completed_this_week": 0, "pending_deliverables": 0},
        }
    if runs_error:
        raise HTTPException(status_code=500, detail=str(runs_error))
    runs = list(runs_resp.data or [])

    workflow_ids = list({str(row.get("workflow_id")) for row in runs if row.get("workflow_id")})
    workflow_names: dict[str, str] = {}
    workflows: list[dict[str, Any]] = []
    if workflow_ids:
        wf_resp = (
            client.table("workflow_defs")
            .select("id, name, description")
            .eq("org_id", org_id)
            .in_("id", workflow_ids)
            .execute()
        )
        wf_error = response_error(wf_resp)
        if wf_error and not _is_missing_table_error(wf_error):
            raise HTTPException(status_code=500, detail=str(wf_error))
        workflows = list(wf_resp.data or [])
        workflow_names = {str(row.get("id")): row.get("name") or "Workflow" for row in workflows}

    recent_tasks = [
        _build_task_out(row, workflow_names.get(str(row.get("workflow_id"))))
        for row in runs[:6]
    ]

    completed_runs = [row for row in runs if row.get("status") == "completed"]
    pending_deliverables = [
        _deliverable_from_run(row, workflow_names.get(str(row.get("workflow_id"))))
        for row in completed_runs[:6]
    ]

    since = datetime.now(timezone.utc) - timedelta(days=7)
    tasks_this_week = 0
    completed_this_week = 0
    for row in runs:
        created_raw = row.get("created_at")
        if not created_raw:
            continue
        try:
            created_dt = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        if created_dt >= since:
            tasks_this_week += 1
            if row.get("status") == "completed":
                completed_this_week += 1

    quick_actions = [
        {
            "id": str(row.get("id")),
            "name": row.get("name") or "Workflow",
            "description": row.get("description"),
            "workflow_id": str(row.get("id")),
            "icon": "sparkles",
        }
        for row in workflows[:6]
    ]

    return {
        "recent_tasks": recent_tasks,
        "pending_deliverables": pending_deliverables,
        "quick_actions": quick_actions,
        "stats": {
            "tasks_this_week": tasks_this_week,
            "completed_this_week": completed_this_week,
            "pending_deliverables": len(pending_deliverables),
        },
    }


def _filter_workflows_for_department(rows: list[dict[str, Any]], department: str | None) -> list[dict[str, Any]]:
    if not department:
        return rows
    needle = department.strip().lower()
    filtered: list[dict[str, Any]] = []
    for row in rows:
        definition = row.get("definition") if isinstance(row.get("definition"), dict) else {}
        meta = definition.get("metadata") if isinstance(definition.get("metadata"), dict) else {}
        dept = str(meta.get("department") or definition.get("department") or "").lower()
        name = str(row.get("name") or "").lower()
        if dept == needle or needle in name:
            filtered.append(row)
    return filtered if filtered else rows[:12]


def _user_department_name(
    client,
    org_id: str,
    user_id: str,
    requested_department: str | None,
) -> str | None:
    if requested_department:
        return requested_department
    member_resp = (
        client.table("department_members")
        .select("department_id, departments(name, org_id)")
        .eq("user_id", user_id)
        .execute()
    )
    for row in member_resp.data or []:
        dept = row.get("departments") or {}
        if str(dept.get("org_id")) == org_id:
            name = str(dept.get("name") or "").strip()
            if name:
                return name
    return None


@router.get("/workflows")
def get_lite_workflows(
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    department_name: Annotated[str | None, Depends(get_department_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    from app.billing.seat_context import list_assigned_resource_ids, resolve_seat_context

    user_id = str(current_user.get("user_id") or "")
    seat = resolve_seat_context(client, org_id=org_id, user_id=user_id)
    assigned_ids = list_assigned_resource_ids(
        client,
        org_id=org_id,
        department_ids=list(seat.get("member_department_ids") or []),
        resource_type="workflow",
    )
    response = (
        client.table("workflow_defs")
        .select("id, name, description, definition")
        .eq("org_id", org_id)
        .order("updated_at", desc=True)
        .limit(100)
        .execute()
    )
    resp_err = response_error(response)
    if _is_missing_table_error(resp_err):
        return {"workflows": []}
    if resp_err:
        raise HTTPException(status_code=500, detail=str(resp_err))
    rows = list(response.data or [])
    scope = _user_department_name(client, org_id, user_id, department_name)
    # Prefer explicit department assignments (B1: Lite USE of assigned workflows).
    # Fall back to soft name match only when no assignments exist yet.
    if assigned_ids:
        rows = [row for row in rows if str(row.get("id")) in assigned_ids]
    else:
        rows = _filter_workflows_for_department(rows, scope)
    return {
        "workflows": [
            {
                "id": str(row.get("id")),
                "name": row.get("name") or "Workflow",
                "description": row.get("description"),
                "required_inputs": _extract_required_inputs(row.get("definition")),
                "department": scope,
            }
            for row in rows
        ]
    }


@router.post("/assign")
async def assign_lite_work(
    payload: Annotated[dict, Body(...)],
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    environment_name: Annotated[str, Depends(get_environment_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    workflow_id = str(payload.get("workflow_id") or "").strip()
    try:
        workflow_id = UUID(workflow_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="workflow_id is required") from exc

    from app.billing.entitlement_service import assert_org_can_start_work

    await asyncio.to_thread(assert_org_can_start_work, shared_service_client(settings, create_client), org_id)
    # The one start every surface uses: active version, approval policy, one run at a time and the run charge.
    from app.routers.workflows import ExecuteRequest, _execute_workflow

    inputs = payload.get("inputs") if isinstance(payload.get("inputs"), dict) else {}
    started = await _execute_workflow(
        ExecuteRequest(
            workflow_id=workflow_id,
            parameters={**inputs, "inputs": inputs, "notes": payload.get("notes"), "lite_mode": True},
        ),
        _user, org_id, environment_name, settings,
    )
    return {
        "task_id": started["run_id"],
        "queued": bool(started.get("queued")),
        "status": started["status"],
        "approval_required": bool(started.get("approval_required")),
    }


@router.get("/tasks")
def list_lite_tasks(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    status_filter: str | None = Query(default=None, alias="status"),
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)

    response = (
        client.table("workflow_runs")
        .select("id, workflow_id, status, parameters, created_at, completed_at, error_message")
        .eq("org_id", org_id)
        .eq("triggered_by", user_id)
        .eq("run_type", "execute")
        .order("created_at", desc=True)
        .limit(200)
        .execute()
    )
    response_err = response_error(response)
    if _is_missing_table_error(response_err):
        return {"tasks": []}
    if response_err:
        raise HTTPException(status_code=500, detail=str(response_err))
    rows = list(response.data or [])

    workflow_ids = list({str(row.get("workflow_id")) for row in rows if row.get("workflow_id")})
    workflow_names: dict[str, str] = {}
    if workflow_ids:
        wf_resp = (
            client.table("workflow_defs")
            .select("id, name")
            .eq("org_id", org_id)
            .in_("id", workflow_ids)
            .execute()
        )
        wf_resp_err = response_error(wf_resp)
        if wf_resp_err and not _is_missing_table_error(wf_resp_err):
            raise HTTPException(status_code=500, detail=str(wf_resp_err))
        workflow_names = {
            str(row.get("id")): row.get("name") or "Workflow"
            for row in (wf_resp.data or [])
        }

    tasks = [
        _build_task_out(row, workflow_names.get(str(row.get("workflow_id"))))
        for row in rows
    ]
    if status_filter:
        tasks = [task for task in tasks if task["status"] == status_filter]
    return {"tasks": tasks}


@router.get("/tasks/{task_id}")
def get_lite_task(
    task_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)

    response = (
        client.table("workflow_runs")
        .select("id, workflow_id, status, parameters, created_at, completed_at, error_message")
        .eq("org_id", org_id)
        .eq("triggered_by", user_id)
        .eq("run_type", "execute")
        .eq("id", task_id)
        .limit(1)
        .execute()
    )
    response_err = response_error(response)
    if response_err:
        raise HTTPException(status_code=500, detail=str(response_err))
    if not response.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    row = response.data[0]

    workflow_name = "Workflow"
    workflow_id = row.get("workflow_id")
    if workflow_id:
        wf_resp = (
            client.table("workflow_defs")
            .select("name")
            .eq("org_id", org_id)
            .eq("id", str(workflow_id))
            .limit(1)
            .execute()
        )
        if not response_error(wf_resp) and wf_resp.data:
            workflow_name = wf_resp.data[0].get("name") or workflow_name

    return _build_task_out(row, workflow_name)


@router.post("/tasks/{task_id}/cancel")
def cancel_lite_task(
    task_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)

    check = (
        client.table("workflow_runs")
        .select("id, status")
        .eq("org_id", org_id)
        .eq("triggered_by", user_id)
        .eq("run_type", "execute")
        .eq("id", task_id)
        .limit(1)
        .execute()
    )
    check_err = response_error(check)
    if check_err:
        raise HTTPException(status_code=500, detail=str(check_err))
    if not check.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    run_status = str(check.data[0].get("status") or "")
    if run_status not in {"queued", "running", "paused", "pending", "pending_approval", "approved"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This task has ended, or it can’t be stopped now.")
    # The one stop every surface uses. It never changes a run that has ended, and it is recorded.
    from app.services.agent_interrupt_service import request_interrupt

    request_interrupt(
        client, org_id=org_id, target_type="workflow_run", target_id=task_id, signal="cancel",
        actor_id=user_id, source="ui", metadata={"surface": "lite"},
    )
    return {"ok": True}


@router.get("/deliverables")
def list_lite_deliverables(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)

    response = (
        client.table("workflow_runs")
        .select("id, workflow_id, status, parameters, created_at, completed_at, error_message")
        .eq("org_id", org_id)
        .eq("triggered_by", user_id)
        .eq("run_type", "execute")
        .eq("status", "completed")
        .order("completed_at", desc=True)
        .limit(200)
        .execute()
    )
    response_err = response_error(response)
    if _is_missing_table_error(response_err):
        return {"deliverables": []}
    if response_err:
        raise HTTPException(status_code=500, detail=str(response_err))
    rows = list(response.data or [])

    workflow_ids = list({str(row.get("workflow_id")) for row in rows if row.get("workflow_id")})
    workflow_names: dict[str, str] = {}
    if workflow_ids:
        wf_resp = (
            client.table("workflow_defs")
            .select("id, name")
            .eq("org_id", org_id)
            .in_("id", workflow_ids)
            .execute()
        )
        wf_resp_err = response_error(wf_resp)
        if wf_resp_err and not _is_missing_table_error(wf_resp_err):
            raise HTTPException(status_code=500, detail=str(wf_resp_err))
        workflow_names = {
            str(row.get("id")): row.get("name") or "Workflow"
            for row in (wf_resp.data or [])
        }

    return {
        "deliverables": [
            _deliverable_from_run(row, workflow_names.get(str(row.get("workflow_id"))))
            for row in rows
        ]
    }


@router.get("/deliverables/{deliverable_id}/download")
def download_lite_deliverable(
    deliverable_id: str,
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    if not deliverable_id.startswith("dl_"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deliverable not found")
    run_id = deliverable_id.replace("dl_", "", 1)

    client = shared_service_client(settings, create_client)
    run_resp = (
        client.table("workflow_runs")
        .select("id, workflow_id, status, parameters, created_at, completed_at, error_message")
        .eq("org_id", org_id)
        .eq("triggered_by", user_id)
        .eq("id", run_id)
        .eq("run_type", "execute")
        .limit(1)
        .execute()
    )
    run_resp_err = response_error(run_resp)
    if run_resp_err:
        raise HTTPException(status_code=500, detail=str(run_resp_err))
    if not run_resp.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deliverable not found")
    run = run_resp.data[0]

    workflow_name = "workflow"
    workflow_id = run.get("workflow_id")
    if workflow_id:
        wf_resp = (
            client.table("workflow_defs")
            .select("name")
            .eq("org_id", org_id)
            .eq("id", str(workflow_id))
            .limit(1)
            .execute()
        )
        if not response_error(wf_resp) and wf_resp.data:
            workflow_name = (wf_resp.data[0].get("name") or "workflow").strip() or "workflow"

    payload = {
        "task_id": run_id,
        "workflow_id": str(run.get("workflow_id") or ""),
        "workflow_name": workflow_name,
        "status": run.get("status"),
        "parameters": run.get("parameters") or {},
        "created_at": run.get("created_at"),
        "completed_at": run.get("completed_at"),
        "error": run.get("error_message"),
    }
    body = json.dumps(payload, indent=2, default=str)
    filename = f"{workflow_name.replace(' ', '_').lower()}_{run_id[:8]}.json"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Content-Type": "application/json",
    }
    return Response(content=body, headers=headers, media_type="application/json")


@router.get("/results")
def get_lite_results(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    range: str | None = Query(default="30d"),
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    user_id = _user["user_id"]
    client = shared_service_client(settings, create_client)

    range_value = (range or "30d").lower().strip()
    days_map = {"7d": 7, "30d": 30, "90d": 90}
    days = days_map.get(range_value, 30)
    since = datetime.now(timezone.utc) - timedelta(days=days)

    response = (
        client.table("workflow_runs")
        .select("id, workflow_id, status, parameters, created_at, completed_at, duration_ms, error_message")
        .eq("org_id", org_id)
        .eq("triggered_by", user_id)
        .eq("run_type", "execute")
        .gte("created_at", since.isoformat())
        .order("created_at", desc=True)
        .limit(500)
        .execute()
    )
    response_err = response_error(response)
    if _is_missing_table_error(response_err):
        return {
            "summary": {
                "period": range_value,
                "tasks_completed": 0,
                "success_rate": None,
                "avg_completion_time_hours": None,
                "by_workflow": [],
            },
            "recent": [],
        }
    if response_err:
        raise HTTPException(status_code=500, detail=str(response_err))
    rows = list(response.data or [])

    workflow_ids = list({str(row.get("workflow_id")) for row in rows if row.get("workflow_id")})
    workflow_names: dict[str, str] = {}
    if workflow_ids:
        wf_resp = (
            client.table("workflow_defs")
            .select("id, name")
            .eq("org_id", org_id)
            .in_("id", workflow_ids)
            .execute()
        )
        wf_resp_err = response_error(wf_resp)
        if wf_resp_err and not _is_missing_table_error(wf_resp_err):
            raise HTTPException(status_code=500, detail=str(wf_resp_err))
        workflow_names = {
            str(row.get("id")): row.get("name") or "Workflow"
            for row in (wf_resp.data or [])
        }

    completed = [row for row in rows if row.get("status") == "completed"]
    settled = sum(1 for row in rows if row.get("status") in _SETTLED)
    success_rate = round((len(completed) / settled) * 100, 2) if settled else None

    completed_with_duration = [
        int(row.get("duration_ms") or 0)
        for row in completed
        if int(row.get("duration_ms") or 0) > 0
    ]
    avg_hours = (
        round((sum(completed_with_duration) / len(completed_with_duration)) / 3600000, 2)
        if completed_with_duration
        else None
    )

    by_workflow_map: dict[str, int] = {}
    for row in completed:
        workflow_name = workflow_names.get(str(row.get("workflow_id")), "Workflow")
        by_workflow_map[workflow_name] = by_workflow_map.get(workflow_name, 0) + 1
    by_workflow = [
        {"workflow_name": name, "count": count}
        for name, count in sorted(by_workflow_map.items(), key=lambda item: item[1], reverse=True)
    ]

    recent = [
        _build_task_out(row, workflow_names.get(str(row.get("workflow_id"))))
        for row in rows[:20]
    ]
    return {
        "summary": {
            "period": range_value,
            "tasks_completed": len(completed),
            "success_rate": success_rate,
            "avg_completion_time_hours": avg_hours,
            "by_workflow": by_workflow,
        },
        "recent": recent,
    }
