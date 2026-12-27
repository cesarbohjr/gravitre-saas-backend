"""BE-20: Policy resolution, role validation, concurrency check."""
from __future__ import annotations

from supabase import Client

from app.config import Settings
from app.workflows.constants import (
    ALLOWED_ROLES,
    EXECUTE_ALLOWED_STEP_TYPES,
    SAFE_DEFAULT_APPROVER_ROLES,
    SAFE_DEFAULT_REQUIRED_APPROVALS,
)


class PolicyResolutionError(Exception):
    """Raised when policy or role cannot be resolved."""


class MembershipNotFound(PolicyResolutionError):
    """The user has no membership in the org (e.g. it was revoked): a refusal, not a server error."""


# What every surface tells someone whose access was removed. The web app shows the same words
# (ACCESS_REMOVED_MESSAGE in apps/web/lib/api-error-message.ts). It names no Goal, run or workspace.
ACCESS_REMOVED_MESSAGE = "You no longer have access to this workspace. Nothing was done."


def not_a_member_detail() -> dict[str, str]:
    """The one 403 detail every route gives a user who is no longer a member of the org."""
    return {"code": "not_a_member", "message": ACCESS_REMOVED_MESSAGE}


ROLE_NOT_PERMITTED_DETAIL = {"code": "role_not_permitted", "message": "Your role in this workspace doesn't allow this."}


def role_refusal_detail(exc: Exception) -> dict[str, str]:
    """The 403 detail for a role that could not be resolved: ``not_a_member`` for a revoked member,
    else a generic refusal that does not echo the role or the allowed-role list (Nexus M-1)."""
    if isinstance(exc, MembershipNotFound):
        return not_a_member_detail()
    return dict(ROLE_NOT_PERMITTED_DETAIL)


class PolicyResolution(tuple):
    """``(required_approvals, approver_roles)``, plus ``source``: ``policy`` when an approval-policy
    row applied (even one with an empty list, which the approval floor then fills), else
    ``safe_default``. Unpacks as the plain pair, so existing callers are unchanged."""

    source: str

    def __new__(cls, required_approvals: int, approver_roles: list[str], source: str):
        obj = super().__new__(cls, (required_approvals, approver_roles))
        obj.source = source
        return obj


def resolution_source(resolution: object) -> str | None:
    """The source of a ``resolve_policy`` result; None for a plain pair (an unknown source)."""
    return getattr(resolution, "source", None)


def resolve_policy(
    client: Client,
    org_id: str,
    workflow_id: str,
    run_type: str = "execute",
) -> tuple[int, list[str]]:
    """
    Resolve policy: 1) workflow-specific, 2) org default, 3) safe default.
    Returns (required_approvals, approver_roles).
    """
    # 1) Workflow-specific. A run with no workflow (an agent's task run) has no
    # workflow policy; an empty id is not a valid uuid filter and would make the
    # lookup itself fail, refusing every approved agent write (CH-73).
    if str(workflow_id or "").strip():
        r = (
            client.table("approval_policies")
            .select("required_approvals, approver_roles, run_types")
            .eq("org_id", org_id)
            .eq("workflow_id", workflow_id)
            .limit(1)
            .execute()
        )
        if r.data and len(r.data) > 0:
            row = r.data[0]
            if run_type in (row.get("run_types") or []):
                return PolicyResolution(
                    int(row.get("required_approvals", 1)),
                    list(row.get("approver_roles") or []),
                    "policy",
                )
    # 2) Org default (workflow_id IS NULL)
    r = (
        client.table("approval_policies")
        .select("required_approvals, approver_roles, run_types")
        .eq("org_id", org_id)
        .is_("workflow_id", None)
        .limit(1)
        .execute()
    )
    if r.data and len(r.data) > 0:
        row = r.data[0]
        if run_type in (row.get("run_types") or []):
            return PolicyResolution(
                int(row.get("required_approvals", 1)),
                list(row.get("approver_roles") or []),
                "policy",
            )
    # 3) Safe default
    return PolicyResolution(SAFE_DEFAULT_REQUIRED_APPROVALS, list(SAFE_DEFAULT_APPROVER_ROLES), "safe_default")


def get_user_role(client: Client, org_id: str, user_id: str) -> str:
    """
    Get organization_members.role for user. Raises PolicyResolutionError if
    role is missing or not in ALLOWED_ROLES (stop condition).
    """
    r = (
        client.table("organization_members")
        .select("role")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if not r.data or len(r.data) == 0:
        raise MembershipNotFound("User has no organization membership")
    role = (r.data[0].get("role") or "").strip().lower()
    if not role or role not in ALLOWED_ROLES:
        raise PolicyResolutionError(f"Invalid or missing role: {role!r}; allowed: {ALLOWED_ROLES}")
    return role


def get_member_role(client: Client, org_id: str, user_id: str) -> str:
    """Like ``get_user_role`` but accepts every membership role, viewers and custom roles included.

    For checks that go through the workspace's role permissions matrix
    (``app.auth.org_role_permissions.has_capability``) instead of a fixed role list.
    """
    from app.auth.platform_admin import is_org_member_role

    r = (
        client.table("organization_members")
        .select("role")
        .eq("org_id", org_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if not r.data:
        raise MembershipNotFound("User has no organization membership")
    role = (r.data[0].get("role") or "").strip().lower()
    if not is_org_member_role(role):
        raise PolicyResolutionError(f"Invalid or missing role: {role!r}")
    return role


def widen_to_member_role(resolve, client: Client, org_id: str, user_id: str) -> str:
    """``resolve`` (normally ``get_user_role``), falling back to ``get_member_role``.

    Viewers and custom roles fail ``get_user_role``'s fixed list; checks that go
    through the role permissions matrix still need their role.
    """
    try:
        return resolve(client, org_id, user_id)
    except PolicyResolutionError:
        return get_member_role(client, org_id, user_id)


def can_approve(role: str, approver_roles: list[str]) -> bool:
    """Check if role is in approver_roles."""
    return role in (approver_roles or [])


def check_concurrency(
    client: Client,
    org_id: str,
    workflow_id: str,
    environment_name: str = "default",
) -> str | None:
    """
    Check for active execute run. Returns active_run_id if one exists, else None.
    Active = run_type=execute AND status IN (pending_approval, running).
    """
    r = (
        client.table("workflow_runs")
        .select("id")
        .eq("org_id", org_id)
        .eq("workflow_id", workflow_id)
        .eq("environment", environment_name)
        .eq("run_type", "execute")
        .in_("status", ["pending_approval", "running"])
        .limit(1)
        .execute()
    )
    if r.data and len(r.data) > 0:
        return str(r.data[0]["id"])
    return None


def can_inline_drain_unstarted_run(run: dict | None) -> bool:
    """True when a RUNNING assistant_chat run has no completed/failed steps.

    Used so chat force_inline can finish a queued-but-undrained job without
    creating a second execute run. pending_approval is never drainable here.
    """
    from app.workflows.constants import RUN_STATUS_RUNNING, STEP_STATUS_COMPLETED, STEP_STATUS_FAILED

    if not run:
        return False
    if str(run.get("status") or "") != RUN_STATUS_RUNNING:
        return False
    trigger = str(run.get("trigger_type") or run.get("trigger") or "").strip()
    params = run.get("parameters") if isinstance(run.get("parameters"), dict) else {}
    chat_origin = trigger in {"assistant_chat", "chat"} or (
        trigger == "api"
        and (
            str(params.get("source") or "") == "assistant_chat"
            or bool(str(params.get("conversation_id") or "").strip())
        )
    )
    if trigger and not chat_origin:
        return False
    steps = run.get("steps") or []
    if any(str(s.get("status") or "") in {STEP_STATUS_COMPLETED, STEP_STATUS_FAILED} for s in steps):
        return False
    return True


def active_run_conflict_detail(active_run_id: str, *, status: str | None = None) -> dict[str, str]:
    """Plain-language 409 payload for execute concurrency conflicts."""
    short = active_run_id[:8] if active_run_id else ""
    if str(status or "").strip() == "pending_approval":
        message = (
            f"This workflow already has a run waiting for approval ({short}…). "
            "Approve or cancel that run, then try again."
        )
    else:
        message = (
            f"This workflow already has a run in progress ({short}…). "
            "Open that run to monitor or cancel it, then try again."
        )
    return {
        "message": message,
        "detail": message,
        "active_run_id": active_run_id,
        "active_run_status": str(status or ""),
    }


def validate_execute_steps(definition: dict) -> None:
    """Validate all steps are in EXECUTE_ALLOWED_STEP_TYPES; email_send requires connector_id. Raises ValueError."""
    steps = definition.get("steps") or []
    for i, s in enumerate(steps):
        stype = (s.get("type") or "").strip()
        if stype not in EXECUTE_ALLOWED_STEP_TYPES:
            raise ValueError(
                f"Step {i} has type {stype!r}; execute only allows: {sorted(EXECUTE_ALLOWED_STEP_TYPES)}"
            )
        if stype == "email_send":
            cfg = s.get("config") or {}
            if not cfg.get("connector_id"):
                raise ValueError(f"Step {i} (email_send) requires config.connector_id for execute")
        if stype == "webhook_post":
            cfg = s.get("config") or {}
            if not cfg.get("connector_id"):
                raise ValueError(f"Step {i} (webhook_post) requires config.connector_id for execute")
        if stype == "invoke_tool":
            cfg = s.get("config") or {}
            if not cfg.get("action"):
                raise ValueError(f"Step {i} (invoke_tool) requires config.action for execute")
