"""Phase 15: Settings API."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool
from postgrest.exceptions import APIError
from supabase import create_client
from app.core.db import shared_service_client

from app.auth.dependencies import get_current_user, get_org_context, require_admin, require_capability
from app.config import Settings, get_settings
from app.core.org_state_cache import invalidate_org_state
from app.core.safe_dict import safe_normalize_stored_dict
from app.core.supabase_response import response_error
from app.services.org_member_invite_service import invite_org_member_by_email
from app.services.org_learning_profile_service import PRIVATE_OUTCOME_KEY, private_outcome_stamp
from app.services.model_policy_service import load_org_model_policy, normalize_model_policy, save_org_model_policy
from app.services.memory_entity_embeddings_settings import (
    load_memory_entity_embeddings_settings,
    normalize_memory_entity_embeddings,
    save_memory_entity_embeddings_settings,
)
from app.services.source_governance import (
    load_source_governance,
    normalize_source_governance,
    save_source_governance,
)
from app.workflows.audit import write_audit_event

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsUpdateRequest(BaseModel):
    settings: dict


class LiteSeatCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    lite_seat_allocation: int = Field(..., ge=0)
    department_admin_id: str | None = None


class LiteSeatUpdateRequest(BaseModel):
    id: str
    name: str | None = None
    lite_seat_allocation: int | None = Field(default=None, ge=0)
    department_admin_id: str | None = None


class DepartmentMemberAddRequest(BaseModel):
    department_id: str
    user_email: str = Field(..., min_length=3)
    role: str = Field(default="viewer", pattern="^(viewer|admin)$")
    send_invite: bool = True


class DepartmentMemberRemoveRequest(BaseModel):
    department_id: str
    user_id: str


class MesonAddonUpdateRequest(BaseModel):
    code: str
    enabled: bool


class VoiceAccessUpdateRequest(BaseModel):
    enabled: bool | None = None
    auto_topup_enabled: bool | None = None
    auto_topup_minutes: int | None = Field(default=None, ge=1, le=1200)
    auto_topup_threshold_minutes: int | None = Field(default=None, ge=0, le=600)
    auto_topup_max_charge_cents: int | None = Field(default=None, ge=100, le=12000)


class ModelPolicyUpdateRequest(BaseModel):
    mode: str = "open"
    providers: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)


class MemoryEntityEmbeddingsUpdateRequest(BaseModel):
    enabled: bool = False
    connectors: list[str] = Field(default_factory=list)


class CustomerContextPolicy(BaseModel):
    enabled: bool = False
    connectors: list[str] = Field(default_factory=list)


class SourceGovernanceUpdateRequest(BaseModel):
    customerContext: CustomerContextPolicy = Field(default_factory=CustomerContextPolicy)
    retentionDays: dict[str, int] = Field(default_factory=dict)


class HitlPolicyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    enabled: bool = True
    scope_type: str = Field(..., pattern="^(org|department|user)$")
    department_id: str | None = None
    subject_user_id: str | None = None
    action_kinds: list[str] = Field(default_factory=lambda: ["write", "delete"])
    approver_roles: list[str] = Field(default_factory=lambda: ["admin", "owner"])
    approver_user_ids: list[str] = Field(default_factory=list)
    required_approvals: int = Field(default=1, ge=1)


class HitlPolicyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    enabled: bool | None = None
    scope_type: str | None = Field(default=None, pattern="^(org|department|user)$")
    department_id: str | None = None
    subject_user_id: str | None = None
    action_kinds: list[str] | None = None
    approver_roles: list[str] | None = None
    approver_user_ids: list[str] | None = None
    required_approvals: int | None = Field(default=None, ge=1)


def _is_missing_table_error(error: Exception | None) -> bool:
    if error is None:
        return False
    return "does not exist" in str(error).lower()


def _current_month_start_iso() -> str:
    now = datetime.now(timezone.utc)
    month_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    return month_start.isoformat()


@router.get("")
def get_settings_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    r = client.table("organizations").select("id, settings").eq("id", org_id).limit(1).execute()
    if not r.data:
        raise HTTPException(status_code=404, detail="Organization not found")
    from app.services.intelligence_reports_service import without_author_emails

    return {"settings": without_author_emails(r.data[0].get("settings"))}


@router.patch("")
def update_settings_route(
    body: SettingsUpdateRequest,
    _admin: Annotated[tuple, Depends(require_capability("org_settings_billing"))],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    updated = client.table("organizations").update({"settings": body.settings}).eq("id", org_id).execute()
    invalidate_org_state(org_id)
    if not updated.data:
        raise HTTPException(status_code=404, detail="Organization not found")
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="settings.updated",
        resource_type="org_settings",
        resource_id=str(org_id),
        metadata={},
    )
    return {"settings": body.settings}


@router.get("/model-policy")
def get_model_policy_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    return {"modelPolicy": load_org_model_policy(client, org_id)}


@router.put("/model-policy")
def update_model_policy_route(
    body: ModelPolicyUpdateRequest,
    admin_ctx: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin_ctx
    client = shared_service_client(settings, create_client)
    policy = save_org_model_policy(
        client,
        org_id,
        normalize_model_policy(body.model_dump()),
    )
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user["user_id"],
        action="model_policy.updated",
        resource_type="org_settings",
        resource_id=str(org_id),
        metadata={"modelPolicy": policy},
    )
    return {"modelPolicy": policy}


@router.get("/memory-entity-embeddings")
def get_memory_entity_embeddings_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    return {
        "memoryEntityEmbeddings": load_memory_entity_embeddings_settings(client, org_id),
    }


@router.put("/memory-entity-embeddings")
def update_memory_entity_embeddings_route(
    body: MemoryEntityEmbeddingsUpdateRequest,
    admin_ctx: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin_ctx
    client = shared_service_client(settings, create_client)
    policy = save_memory_entity_embeddings_settings(
        client,
        org_id,
        normalize_memory_entity_embeddings(body.model_dump()),
    )
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user["user_id"],
        action="memory_entity_embeddings.updated",
        resource_type="org_settings",
        resource_id=str(org_id),
        metadata={"memoryEntityEmbeddings": policy},
    )
    return {"memoryEntityEmbeddings": policy}


@router.get("/source-governance")
def get_source_governance_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    return {"sourceDataGovernance": load_source_governance(client, org_id)}


@router.put("/source-governance")
def update_source_governance_route(
    body: SourceGovernanceUpdateRequest,
    admin_ctx: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin_ctx
    client = shared_service_client(settings, create_client)
    before = load_source_governance(client, org_id)
    policy = save_source_governance(client, org_id, normalize_source_governance(body.model_dump()))
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user["user_id"],
        action="source_governance.updated",
        resource_type="org_settings",
        resource_id=str(org_id),
        metadata={"before": before, "after": policy},
    )
    return {"sourceDataGovernance": policy}


@router.get("/lite-seats")
def get_lite_seats_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)

    departments_resp = (
        client.table("departments")
        .select("id, org_id, name, lite_seat_allocation, department_admin_id, created_at")
        .eq("org_id", org_id)
        .order("created_at", desc=False)
        .execute()
    )
    departments_err = response_error(departments_resp)
    if _is_missing_table_error(departments_err):
        return {"summary": {"included": 0, "allocated": 0, "used": 0}, "departments": []}
    if departments_err:
        raise HTTPException(status_code=500, detail=str(departments_err))
    departments = list(departments_resp.data or [])

    members_resp = (
        client.table("department_members")
        .select("id, department_id")
        .in_("department_id", [d["id"] for d in departments] or ["00000000-0000-0000-0000-000000000000"])
        .execute()
    )
    members_by_department: dict[str, int] = defaultdict(int)
    if not _is_missing_table_error(response_error(members_resp)):
        for member in members_resp.data or []:
            dept_id = member.get("department_id")
            if dept_id:
                members_by_department[str(dept_id)] += 1

    # Assigned resources per department (workflows, agents, councils, knowledge
    # packs). Fail soft when the assignments table is not migrated yet.
    resources_by_department: dict[str, int] = defaultdict(int)
    try:
        assignments_resp = (
            client.table("department_resource_assignments")
            .select("department_id")
            .eq("org_id", org_id)
            .execute()
        )
        if not response_error(assignments_resp):
            for assignment in assignments_resp.data or []:
                dept_id = assignment.get("department_id")
                if dept_id:
                    resources_by_department[str(dept_id)] += 1
    except Exception:  # noqa: BLE001
        resources_by_department = defaultdict(int)

    # E1: included Lite seats from plan features.lite_users (SoT).
    # None = unlimited (Command/Enterprise); never invent a fake large number.
    from app.middleware.entitlements import resolve_entitlements

    entitlements = resolve_entitlements(settings, org_id)
    included_limit = (entitlements.get("limits") or {}).get("lite_seats_included")
    unlimited = included_limit is None
    included: int | None = None if unlimited else int(included_limit)

    allocated = sum(int(d.get("lite_seat_allocation") or 0) for d in departments)
    used = sum(members_by_department.values())
    result = []
    for d in departments:
        dept_id = str(d["id"])
        allocation = int(d.get("lite_seat_allocation") or 0)
        used_seats = int(members_by_department.get(dept_id, 0))
        result.append(
            {
                "id": dept_id,
                "name": d.get("name") or "",
                "lite_seat_allocation": allocation,
                "used_seats": used_seats,
                "available_seats": max(allocation - used_seats, 0),
                "resource_count": int(resources_by_department.get(dept_id, 0)),
                "department_admin_id": d.get("department_admin_id"),
                "status": "active" if allocation > 0 else "inactive",
                "created_at": d.get("created_at"),
            }
        )

    return {
        "summary": {
            "included": included,
            "included_display": "Unlimited" if unlimited else str(included),
            "unlimited": unlimited,
            "allocated": allocated,
            "used": used,
            "plan_code": entitlements.get("tier"),
        },
        "departments": result,
    }


@router.post("/lite-seats")
def create_lite_seat_department_route(
    body: LiteSeatCreateRequest,
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    # Bug fix (2026-09-12): postgrest-py's SyncQueryRequestBuilder (returned
    # by .insert()) has no .select()/.single() method — chaining them raised
    # an uncaught AttributeError on every call. .insert() already returns the
    # full row by default (returning=representation); take the first row
    # in place of the (non-functional) .single().
    created = (
        client.table("departments")
        .insert(
            {
                "org_id": org_id,
                "name": body.name.strip(),
                "lite_seat_allocation": body.lite_seat_allocation,
                "department_admin_id": body.department_admin_id,
            }
        )
        .execute()
    )
    if response_error(created):
        raise HTTPException(status_code=500, detail=str(response_error(created)))
    if not created.data:
        raise HTTPException(status_code=500, detail="Unable to create department")
    return {"department": created.data[0]}


@router.patch("/lite-seats")
def update_lite_seat_department_route(
    body: LiteSeatUpdateRequest,
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    payload: dict = {}
    if body.name is not None:
        payload["name"] = body.name.strip()
    if body.lite_seat_allocation is not None:
        payload["lite_seat_allocation"] = body.lite_seat_allocation
    if body.department_admin_id is not None:
        payload["department_admin_id"] = body.department_admin_id
    if not payload:
        raise HTTPException(status_code=400, detail="No updates provided")
    # Bug fix: .update() returns SyncFilterRequestBuilder, which has no
    # .select()/.single() — chaining them raised AttributeError -> HTTP 500.
    # .update() already returns the full updated row(s) by default; since
    # .single() was removed, .data is now a list, so index [0] explicitly.
    client = shared_service_client(settings, create_client)
    updated = (
        client.table("departments")
        .update(payload)
        .eq("org_id", org_id)
        .eq("id", body.id)
        .execute()
    )
    if response_error(updated):
        raise HTTPException(status_code=500, detail=str(response_error(updated)))
    if not updated.data:
        raise HTTPException(status_code=404, detail="Department not found")
    return {"department": updated.data[0]}


@router.delete("/lite-seats")
def delete_lite_seat_department_route(
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
    department_id: str = Query(..., alias="departmentId"),
) -> dict:
    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    deleted = (
        client.table("departments")
        .delete()
        .eq("org_id", org_id)
        .eq("id", department_id)
        .execute()
    )
    if getattr(deleted, "error", None):
        raise HTTPException(status_code=500, detail=str(response_error(deleted)))
    return {"success": True}


def _resolve_org_user_id(client, org_id: str, email: str) -> str | None:
    """Resolve email → org member user_id via users + organization_members."""
    normalized = email.strip().lower()
    profile = (
        client.table("users")
        .select("id, auth_user_id, email")
        .ilike("email", normalized)
        .limit(1)
        .execute()
    )
    if getattr(profile, "error", None) or not profile.data:
        return None
    row = profile.data[0]
    candidates: list[str] = []
    for key in ("auth_user_id", "id"):
        val = row.get(key)
        if val:
            sid = str(val)
            if sid not in candidates:
                candidates.append(sid)
    for user_id in candidates:
        membership = (
            client.table("organization_members")
            .select("user_id")
            .eq("org_id", org_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        if getattr(membership, "error", None):
            continue
        if membership.data:
            return user_id
    # Allow add when profile exists even if membership row is missing
    # (matches prior fallback; route still scopes by org_id on department).
    return candidates[0] if candidates else None


def _org_membership_role(client: Any, org_id: str, user_id: str) -> str | None:
    """Return organization_members.role when present (owner/admin/member/viewer)."""
    try:
        admin_resp = (
            client.table("organization_members")
            .select("role")
            .eq("org_id", org_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        if _is_missing_table_error(exc):
            return None
        raise
    rows = admin_resp.data or []
    if not rows:
        return None
    return str((rows[0] or {}).get("role") or "").strip().lower() or None


@router.get("/lite-membership")
def get_lite_membership_route(
    current_user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    user_id = str(current_user.get("user_id") or "")

    # Org owner/admin (Command purchaser, billing owner) always keep admin access —
    # department_members must not force them into Lite-only mode.
    org_role = _org_membership_role(client, org_id, user_id)
    org_is_admin = org_role in {"owner", "admin"}

    member_resp = (
        client.table("department_members")
        .select("id, department_id, role, departments(id, name, org_id)")
        .eq("user_id", user_id)
        .execute()
    )
    if _is_missing_table_error(getattr(member_resp, "error", None)):
        return {
            "is_lite": False,
            "is_full_seat": True,
            "is_admin": True,
            "is_department_manager": False,
            "department": None,
        }
    rows = [
        row
        for row in (member_resp.data or [])
        if isinstance(row.get("departments"), dict)
        and str((row.get("departments") or {}).get("org_id")) == org_id
    ]
    if not rows:
        if org_role is None:
            # Missing membership table/row — fail open for the org purchaser path.
            return {
                "is_lite": False,
                "is_full_seat": True,
                "is_admin": True,
                "is_department_manager": False,
                "department": None,
            }
        return {
            "is_lite": False,
            "is_full_seat": True,
            "is_admin": org_is_admin,
            "is_department_manager": False,
            "department": None,
        }

    row = rows[0]
    dept = row.get("departments") or {}
    dept_is_admin = str(row.get("role") or "").strip().lower() == "admin"
    # Department seat alone is Lite UX; org owner/admin can still switch to Admin.
    # D1: department_members.role=admin is department_manager (scoped), still a Lite seat.
    return {
        "is_lite": False if org_is_admin else True,
        "is_full_seat": bool(org_is_admin) or not bool(rows),
        "is_admin": org_is_admin or dept_is_admin,
        "is_department_manager": (not org_is_admin) and dept_is_admin,
        "department": {
            "id": str(dept.get("id") or row.get("department_id")),
            "name": dept.get("name") or "Department",
        },
    }


@router.post("/lite-seats/members")
async def add_department_member_route(
    body: DepartmentMemberAddRequest,
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    dept = (
        client.table("departments")
        .select("id, lite_seat_allocation")
        .eq("org_id", org_id)
        .eq("id", body.department_id)
        .limit(1)
        .execute()
    )
    if not dept.data:
        raise HTTPException(status_code=404, detail="Department not found")
    user_id = _resolve_org_user_id(client, org_id, body.user_email)
    invite_result: dict[str, Any] | None = None
    if not user_id and body.send_invite:
        invite_result = invite_org_member_by_email(
            client,
            settings,
            org_id=org_id,
            email=body.user_email,
            role="viewer",
            invited_by_user_id=_user["user_id"],
            send_invite=True,
            invite_context="lite_seat_assignment",
        )
        user_id = str(invite_result["user_id"])
    if not user_id:
        raise HTTPException(
            status_code=404,
            detail="User not found in organization. Enable invite email to create and invite this Lite user.",
        )
    role = "admin" if body.role == "admin" else "viewer"
    inserted = (
        client.table("department_members")
        .upsert(
            {"department_id": body.department_id, "user_id": user_id, "role": role},
            on_conflict="department_id,user_id",
        )
        .execute()
    )
    if getattr(inserted, "error", None):
        raise HTTPException(status_code=500, detail=str(response_error(inserted)))
    member_row = None
    if isinstance(inserted.data, list) and inserted.data:
        member_row = inserted.data[0]
    elif isinstance(inserted.data, dict):
        member_row = inserted.data
    if not member_row:
        fetched = (
            client.table("department_members")
            .select("id, department_id, user_id, role")
            .eq("department_id", body.department_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        if getattr(fetched, "error", None):
            raise HTTPException(status_code=500, detail=str(response_error(fetched)))
        member_row = (fetched.data or [None])[0]
    if not member_row:
        raise HTTPException(status_code=500, detail="Department member upsert failed")
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="department_member.added",
        resource_type="department_member",
        resource_id=str(member_row.get("id") or user_id),
        metadata={
            "departmentId": body.department_id,
            "userId": user_id,
            "role": role,
            "invite_email_sent": bool(invite_result and invite_result.get("invite_email_sent")),
            "invite_email_status": (invite_result or {}).get("invite_email_status"),
        },
    )
    return {"member": member_row, "invite": invite_result}


@router.delete("/lite-seats/members")
async def remove_department_member_route(
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
    department_id: str = Query(..., alias="departmentId"),
    user_id: str = Query(..., alias="userId"),
) -> dict:
    _user, org_id = _admin
    client = shared_service_client(settings, create_client)
    dept = (
        client.table("departments")
        .select("id")
        .eq("org_id", org_id)
        .eq("id", department_id)
        .limit(1)
        .execute()
    )
    if not dept.data:
        raise HTTPException(status_code=404, detail="Department not found")
    deleted = (
        client.table("department_members")
        .delete()
        .eq("department_id", department_id)
        .eq("user_id", user_id)
        .execute()
    )
    if getattr(deleted, "error", None):
        raise HTTPException(status_code=500, detail=str(response_error(deleted)))
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=_user["user_id"],
        action="department_member.removed",
        resource_type="department_member",
        resource_id=str(user_id),
        metadata={"departmentId": department_id, "userId": user_id},
    )
    return {"success": True}


@router.get("/meson-addons")
def get_meson_addons_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    from app.billing.meson_addon_catalog import is_customer_facing_billable_addon
    from app.billing.voice_access import load_voice_org_settings

    client = shared_service_client(settings, create_client)
    catalog_resp = (
        client.table("meson_addon_catalog")
        .select("id, code, name, description, monthly_price_usd, stripe_price_id, archived_at")
        .order("monthly_price_usd", desc=False)
        .execute()
    )
    catalog_err = response_error(catalog_resp)
    if _is_missing_table_error(catalog_err):
        return {
            "addons": [],
            "monthly_total_usd": 0,
            "voice": None,
            "addon_audit": {
                "customer_facing_rule": "stripe_price_id_required_and_not_archived",
                "scaffolding_skus": "archived_hidden",
            },
        }
    if catalog_err:
        raise HTTPException(status_code=500, detail=str(catalog_err))

    sub_resp = (
        client.table("subscriptions")
        .select("meson_addons")
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    enabled_codes: set[str] = set()
    sub_err = response_error(sub_resp)
    if not _is_missing_table_error(sub_err):
        values = (sub_resp.data or [{}])[0].get("meson_addons") or []
        if isinstance(values, list):
            enabled_codes = {str(item) for item in values}

    addons = []
    monthly_total = 0.0
    for row in catalog_resp.data or []:
        # Honesty: only Stripe-wired, non-archived addons are customer-facing.
        # Scaffolding SKUs (multi_language, advanced_analytics, compliance_pack,
        # custom_model_training) and retired voice_interface are archived/hidden.
        if not is_customer_facing_billable_addon(row):
            continue
        code = str(row.get("code") or "")
        monthly_price = float(row.get("monthly_price_usd") or 0)
        enabled = code in enabled_codes
        if enabled:
            monthly_total += monthly_price
        addons.append(
            {
                "id": row.get("id"),
                "code": code,
                "name": row.get("name") or "",
                "description": row.get("description") or "",
                "monthly_price_usd": monthly_price,
                "enabled": enabled,
                "billing_mechanism": "stripe_price",
                "stripe_charged": True,
                "stripe_price_id": row.get("stripe_price_id"),
            }
        )

    voice = load_voice_org_settings(client, org_id=org_id)
    return {
        "addons": addons,
        "monthly_total_usd": monthly_total,
        "voice": {
            "plan_included": True,
            "enabled": voice["voice_enabled"],
            "minutes_prepaid": voice["voice_minutes_prepaid"],
            "auto_topup_enabled": voice["voice_auto_topup_enabled"],
            "auto_topup_minutes": voice["voice_auto_topup_minutes"],
            "auto_topup_threshold_minutes": voice["voice_auto_topup_threshold_minutes"],
            "billing_href": "/settings/billing",
            "note": "Voice access is included with your plan. Toggle org ON/OFF and top up minutes on Billing & Plan.",
        },
        "addon_audit": {
            "customer_facing_rule": "stripe_price_id_required_and_not_archived",
            "scaffolding_skus": "archived_hidden",
            "voice_interface": "retired_purchase_gate_plan_included",
        },
    }


@router.patch("/meson-addons")
def update_meson_addons_route(
    body: MesonAddonUpdateRequest,
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    from app.billing.meson_addon_catalog import ARCHIVED_MESON_ADDON_CODES

    _user, org_id = _admin
    code = str(body.code or "").strip()
    if code in ARCHIVED_MESON_ADDON_CODES or code == "voice_interface":
        raise HTTPException(
            status_code=400,
            detail=(
                "This Meson catalog entry is archived and cannot be enabled. "
                "Voice is plan-included via PATCH /api/settings/voice-access."
            ),
        )
    client = shared_service_client(settings, create_client)
    catalog = (
        client.table("meson_addon_catalog")
        .select("code, stripe_price_id, archived_at")
        .eq("code", code)
        .limit(1)
        .execute()
    )
    if response_error(catalog):
        raise HTTPException(status_code=500, detail=str(response_error(catalog)))
    row = (catalog.data or [None])[0]
    if not row or row.get("archived_at") is not None or not str(row.get("stripe_price_id") or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Only active, Stripe-wired Meson addons can be enabled.",
        )
    existing = (
        client.table("subscriptions").select("meson_addons").eq("org_id", org_id).limit(1).execute()
    )
    if _is_missing_table_error(response_error(existing)):
        raise HTTPException(status_code=400, detail="subscriptions table missing; run migrations")
    if response_error(existing):
        raise HTTPException(status_code=500, detail=str(response_error(existing)))
    current = (existing.data or [{}])[0].get("meson_addons") or []
    if not isinstance(current, list):
        current = []
    enabled = {str(item) for item in current}
    if body.enabled:
        enabled.add(body.code)
    else:
        enabled.discard(body.code)
    # Bug fix (2026-09-12): postgrest-py's SyncQueryRequestBuilder (returned
    # by .upsert()) has no .select()/.single() method — chaining them raised
    # an uncaught AttributeError on every call. .upsert() already returns the
    # full row by default (returning=representation); take the first row in
    # place of the (non-functional) .single().
    updated = (
        client.table("subscriptions")
        .upsert({"org_id": org_id, "meson_addons": sorted(enabled)}, on_conflict="org_id")
        .execute()
    )
    invalidate_org_state(org_id)
    if response_error(updated):
        raise HTTPException(status_code=500, detail=str(response_error(updated)))
    if not updated.data:
        raise HTTPException(status_code=500, detail="Unable to update Meson addons")
    return {"subscription": updated.data[0]}


@router.get("/voice-access")
def get_voice_access_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    from app.billing.voice_access import load_voice_org_settings

    client = shared_service_client(settings, create_client)
    voice = load_voice_org_settings(client, org_id=org_id)
    return {"voice": {**voice, "plan_included": True}, "topup_href": "/settings/billing"}


@router.patch("/voice-access")
def update_voice_access_route(
    body: VoiceAccessUpdateRequest,
    _admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    _user, org_id = _admin
    from app.billing.voice_access import load_voice_org_settings, set_voice_org_enabled

    client = shared_service_client(settings, create_client)
    if body.enabled is not None:
        set_voice_org_enabled(client, org_id=org_id, enabled=bool(body.enabled))
    patch: dict[str, Any] = {"org_id": org_id}
    if body.auto_topup_enabled is not None:
        patch["voice_auto_topup_enabled"] = bool(body.auto_topup_enabled)
    if body.auto_topup_minutes is not None:
        patch["voice_auto_topup_minutes"] = int(body.auto_topup_minutes)
    if body.auto_topup_threshold_minutes is not None:
        patch["voice_auto_topup_threshold_minutes"] = int(body.auto_topup_threshold_minutes)
    if body.auto_topup_max_charge_cents is not None:
        patch["voice_auto_topup_max_charge_cents"] = int(body.auto_topup_max_charge_cents)
    if len(patch) > 1:
        # Refuse enabling auto-top-up while voice is org-disabled.
        voice = load_voice_org_settings(client, org_id=org_id)
        if patch.get("voice_auto_topup_enabled") and not voice["voice_enabled"]:
            raise HTTPException(
                status_code=400,
                detail="Enable org voice before turning on auto top-up",
            )
        client.table("subscriptions").upsert(patch, on_conflict="org_id").execute()
        invalidate_org_state(org_id)
    return {"voice": load_voice_org_settings(client, org_id=org_id)}


@router.get("/billing-usage")
def get_billing_usage_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    from app.billing.usage_records_summary import summarize_usage_records_billing

    client = shared_service_client(settings, create_client)
    try:
        summary = summarize_usage_records_billing(client, org_id, settings=settings)
    except RuntimeError as exc:
        if "usage_records" in str(exc).lower():
            month_start = _current_month_start_iso()
            return {
                "period_start": month_start,
                "totals": {"outputs": 0, "workflow_runs": 0, "api_calls": 0, "ai_tokens": 0},
                "included_outputs": 0,
                "overage_outputs": 0,
                "overage_cost_usd": 0,
                "internet_research_enabled": bool(settings.internet_research_enabled),
                "research_lookups_billing_visible": bool(settings.internet_research_enabled),
            }
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    plan = summary.pop("plan", None)
    _ = plan
    return summary


@router.get("/grounding-volume")
def get_grounding_volume_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Platform + org grounding lookup volume vs Google 10k/day free tier (gate 2 live monitor)."""
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    from app.services.grounding_volume_monitor import get_platform_grounding_status, check_org_grounding_circuit

    client = shared_service_client(settings, create_client)
    platform = get_platform_grounding_status(client, settings)
    org_circuit = check_org_grounding_circuit(client, org_id, settings)
    org_daily = 0
    try:
        from datetime import datetime, timezone

        today = datetime.now(timezone.utc).date().isoformat()
        rows = (
            client.table("org_research_lookup_daily")
            .select("lookup_count")
            .eq("org_id", org_id)
            .eq("usage_date", today)
            .limit(1)
            .execute()
            .data
            or []
        )
        if rows:
            org_daily = int(rows[0].get("lookup_count") or 0)
    except Exception:  # noqa: BLE001
        pass
    from app.services.research_lookup_metering import included_lookups_for_plan_code
    from app.billing.service import get_plan_for_org

    plan = get_plan_for_org(client, org_id)
    tier = str(plan.get("code") or "node")
    return {
        **platform,
        "org_id": org_id,
        "org_lookup_count_today": org_daily,
        "included_research_lookups_per_month": included_lookups_for_plan_code(tier),
        "tier": tier,
        "org_hourly_circuit": org_circuit,
    }


@router.get("/hitl-policies")
def list_hitl_policies_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    from app.services.hitl_policy_service import get_hitl_policy_service

    client = shared_service_client(settings, create_client)
    policies = get_hitl_policy_service(settings).list_policies(client, org_id)
    return {"policies": policies}


@router.post("/hitl-policies")
def create_hitl_policy_route(
    body: HitlPolicyCreateRequest,
    admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin
    from app.services.hitl_policy_service import get_hitl_policy_service

    client = shared_service_client(settings, create_client)
    try:
        policy = get_hitl_policy_service(settings).create_policy(
            client,
            org_id=org_id,
            created_by=str(user.get("user_id") or "") or None,
            payload=body.model_dump(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        if _is_missing_table_error(exc):
            raise HTTPException(
                status_code=503,
                detail="HITL policies table is not available yet. Apply the hitl_policies migration.",
            ) from exc
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user["user_id"],
        action="hitl_policy.created",
        resource_type="hitl_policy",
        resource_id=str(policy.get("id") or org_id),
        metadata={"name": policy.get("name"), "scope_type": policy.get("scope_type")},
    )
    return {"policy": policy}


@router.patch("/hitl-policies/{policy_id}")
def update_hitl_policy_route(
    policy_id: str,
    body: HitlPolicyUpdateRequest,
    admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin
    from app.services.hitl_policy_service import get_hitl_policy_service

    client = shared_service_client(settings, create_client)
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    # Allow clearing optional UUID fields when scope changes via explicit nulls in JSON —
    # model_dump already drops None; accept empty strings as clear for department/user.
    raw = body.model_dump(exclude_unset=True)
    for key in ("department_id", "subject_user_id"):
        if key in raw:
            payload[key] = raw[key]
    try:
        policy = get_hitl_policy_service(settings).update_policy(
            client,
            org_id=org_id,
            policy_id=policy_id,
            payload=payload,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        if _is_missing_table_error(exc):
            raise HTTPException(
                status_code=503,
                detail="HITL policies table is not available yet. Apply the hitl_policies migration.",
            ) from exc
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user["user_id"],
        action="hitl_policy.updated",
        resource_type="hitl_policy",
        resource_id=str(policy_id),
        metadata={"name": policy.get("name"), "scope_type": policy.get("scope_type")},
    )
    return {"policy": policy}


@router.delete("/hitl-policies/{policy_id}")
def delete_hitl_policy_route(
    policy_id: str,
    admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    user, org_id = admin
    from app.services.hitl_policy_service import get_hitl_policy_service

    client = shared_service_client(settings, create_client)
    try:
        get_hitl_policy_service(settings).delete_policy(
            client, org_id=org_id, policy_id=policy_id
        )
    except Exception as exc:  # noqa: BLE001
        if _is_missing_table_error(exc):
            raise HTTPException(
                status_code=503,
                detail="HITL policies table is not available yet. Apply the hitl_policies migration.",
            ) from exc
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user["user_id"],
        action="hitl_policy.deleted",
        resource_type="hitl_policy",
        resource_id=str(policy_id),
        metadata={},
    )
    return {"ok": True}


# ---------------------------------------------------------------------------
# Settings v5: workspace defaults (accent colour, time zone) and the org-wide
# approval rules behind Settings > Human in the loop. Both live on
# organizations.settings and are merged, never replaced, so other keys
# (enterprise branding, onboarding, notification channels) survive.
# ---------------------------------------------------------------------------

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_ACCENT_COLOR = "#2E9E5B"


class WorkspaceDefaultsUpdateRequest(BaseModel):
    accentColor: str | None = None
    timeZone: str | None = None
    privateOutcomeOptIn: StrictBool = False


def _workspace_row(client: Any, org_id: str, *, require_choice: bool = False) -> dict[str, Any]:
    try:
        rows = (client.table("organizations").select(f"id, settings, {PRIVATE_OUTCOME_KEY}")
                .eq("id", org_id).limit(1).execute().data or [])
    except APIError as exc:
        if exc.code not in {"42703", "PGRST204"} or PRIVATE_OUTCOME_KEY not in str(exc):
            raise
        # While the additive column is absent, existing workspace defaults still work.
        if require_choice:
            raise HTTPException(status_code=503, detail="Workspace choice unavailable") from exc
        return {"settings": _org_settings_row(client, org_id)}
    if len(rows) != 1 or rows[0].get("id") != org_id:
        raise HTTPException(status_code=404, detail="Organization not found")
    return rows[0]


def _org_settings_row(client: Any, org_id: str) -> dict[str, Any]:
    rows = client.table("organizations").select("id, settings").eq("id", org_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Organization not found")
    raw = rows[0].get("settings")
    return dict(raw) if isinstance(raw, dict) else {}


def _save_org_settings(client: Any, org_id: str, org_settings: dict[str, Any]) -> None:
    client.table("organizations").update({"settings": org_settings}).eq("id", org_id).execute()
    invalidate_org_state(org_id)


def _workspace_defaults(org_id: str, row: dict[str, Any]) -> dict[str, Any]:
    from app.services.branding_service import DEFAULT_BRANDING, get_org_branding
    from app.services.org_approval_rules import timezone_from_settings

    org_settings = safe_normalize_stored_dict(row, key="settings")
    color = str(get_org_branding(org_settings).get("primaryColor") or "")
    if not _HEX_COLOR.match(color) or color.lower() == str(DEFAULT_BRANDING["primaryColor"]).lower():
        color = DEFAULT_ACCENT_COLOR
    result: dict[str, Any] = {"accentColor": color.upper(), "timeZone": timezone_from_settings(org_settings)}
    if PRIVATE_OUTCOME_KEY in row:
        result["privateOutcomeOptIn"] = private_outcome_stamp(org_id, row[PRIVATE_OUTCOME_KEY]) is not None
    return result


@router.get("/workspace")
def get_workspace_defaults_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    return {"workspace": _workspace_defaults(org_id, _workspace_row(client, org_id))}


@router.patch("/workspace")
def update_workspace_defaults_route(
    body: WorkspaceDefaultsUpdateRequest,
    admin: Annotated[tuple, Depends(require_capability("org_settings_billing"))],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    from app.services.branding_service import merge_branding
    from app.services.org_approval_rules import is_valid_timezone

    user, org_id = admin
    client = shared_service_client(settings, create_client)
    requested = "privateOutcomeOptIn" in body.model_fields_set
    row = _workspace_row(client, org_id, require_choice=requested)
    org_settings = safe_normalize_stored_dict(row, key="settings")
    changed: dict[str, Any] = {}
    if body.accentColor is not None:
        color = body.accentColor.strip()
        if not _HEX_COLOR.match(color):
            raise HTTPException(status_code=400, detail="accentColor must be a hex colour like #2E9E5B")
        # The accent is the white-label primary colour: shared reports and
        # notification emails already read it from enterprise.branding.
        org_settings = merge_branding(org_settings, {"primaryColor": color.upper()})
        changed["accentColor"] = color.upper()
    if body.timeZone is not None:
        tz = body.timeZone.strip()
        if not is_valid_timezone(tz):
            raise HTTPException(status_code=400, detail="timeZone must be an IANA time zone like America/Vancouver")
        org_settings["timezone"] = tz
        changed["timeZone"] = tz
    # Keep the consent generation independent of whole-document preference writers.
    payload: dict[str, Any] = {"settings": org_settings} if changed else {}
    if requested:
        enabled = body.privateOutcomeOptIn
        previous = row.get(PRIVATE_OUTCOME_KEY)
        active = private_outcome_stamp(org_id, previous) is not None
        if enabled != active or not isinstance(previous, dict) or previous.get("enabled") is not enabled:
            payload[PRIVATE_OUTCOME_KEY] = {
                "org_id": org_id, "actor_id": user["user_id"], "enabled": enabled,
                "changed_at": datetime.now(timezone.utc).isoformat(),
            }
            changed["privateOutcomeOptIn"] = enabled
    if changed:
        query = client.table("organizations").update(payload).eq("id", org_id)
        for key in payload:
            old = row.get(key)
            if old is None:
                query = query.is_(key, "null")
            else:
                query = query.eq(key, json.dumps(old, sort_keys=True, separators=(",", ":")))
        saved = query.execute().data
        if not saved:
            raise HTTPException(status_code=409, detail="Workspace settings changed. Reload and retry.")
        row = saved[0]
        invalidate_org_state(org_id)
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user["user_id"],
            action="settings.workspace_updated",
            resource_type="org_settings",
            resource_id=str(org_id),
            metadata=changed,
        )
    return {"workspace": _workspace_defaults(org_id, row)}


@router.get("/approval-rules")
def get_approval_rules_route(
    _user: Annotated[dict, Depends(get_current_user)],
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    from app.services.org_approval_rules import rules_from_settings

    if org_id is None:
        raise HTTPException(status_code=403, detail="Organization context required")
    client = shared_service_client(settings, create_client)
    return {"rules": rules_from_settings(_org_settings_row(client, org_id)).to_api()}


@router.patch("/approval-rules")
def update_approval_rules_route(
    body: dict[str, Any],
    admin: Annotated[tuple, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    from app.services.org_approval_rules import SETTINGS_KEY, merge_rules_update, rules_from_settings

    user, org_id = admin
    client = shared_service_client(settings, create_client)
    org_settings = _org_settings_row(client, org_id)
    try:
        rules = merge_rules_update(rules_from_settings(org_settings), body if isinstance(body, dict) else {})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    stored = rules.to_api()
    stored.pop("slaMinutes", None)
    org_settings[SETTINGS_KEY] = stored
    _save_org_settings(client, org_id, org_settings)
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=user["user_id"],
        action="settings.approval_rules_updated",
        resource_type="org_settings",
        resource_id=str(org_id),
        metadata=stored,
    )
    return {"rules": rules.to_api()}
