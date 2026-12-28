"""Single source of truth for org billing access (trial expiry, subscription state)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from supabase import Client

from app.auth.dependencies import get_org_context
from app.billing.service import UNSET, get_org_billing, get_supabase_client, normalize_plan_code
from app.config import Settings, get_settings

PLAN_REQUIRED_ERROR = "plan_required"
UPGRADE_URL = "/settings/billing"

# Paths that remain reachable when billing is blocked (user must be able to upgrade).
BILLING_GATE_ALLOWED_PREFIXES: tuple[str, ...] = (
    "/health",
    "/api/auth",
    "/api/billing",
    "/api/onboarding",
    "/api/webhooks",
    "/api/internal",
    "/api/entitlements",
    "/api/settings",
    "/api/org",
    "/api/platform",
)

# Product usage paths blocked when trial expired / subscription inactive.
BILLING_GATE_BLOCKED_PREFIXES: tuple[str, ...] = (
    "/api/agent-jobs",
    "/api/agent-swarm",
    "/api/agents/",
    "/api/assistant",
    "/api/chat",
    "/api/connectors/oauth/",
    "/api/conversations",
    "/api/lite",
    "/api/marketplace/",
    "/api/meson",
    "/api/operators/sessions",
    "/api/rag",
    "/api/runs",
    "/api/sessions",
    "/api/sources",
    "/api/workflows/execute",
    "/api/workflows/dry-run",
    "/api/workflows/digital-twin",
    "/api/workflows/from-goal",
)

# Sending these starts work that costs money or changes a customer's app. Reading and stopping stay open.
_STARTS_WORK = re.compile(
    r"/api/(?:approvals/[^/]+/approve$|plays/[^/]+/runs$|goals/objectives/[^/]+/(?:execute|execute-one|replan)$"
    r"|goals/objectives(?:/plan)?$|workflows/[^/]+/(?:execute|run|ai/)|extension/(?:chat|actions/|workflows/|enrich)"
    r"|voice/(?:tts|stt|preview|session/turn|design)|voice-gateway/sessions$|agent-council/start$|intelligence/(?:ask|execute|plan|forecast)$"
    r"|training/|ml/(?:models/[^/]+/(?:deploy|predict)$|train/)|knowledge/connectors/[^/]+/sync$|connectors/[^/]+/[a-z]+-sync/run$)"
)
# A workspace that can't start work can still stop, refuse or pause what is already running.
_STOPS_WORK = re.compile(
    r"/api/(?:runs/[^/]+/(?:cancel|reject|pause)|assistant/chat/stop|agent-jobs/[^/]+/(?:cancel|reject|pause)"
    r"|agent-swarm/[^/]+/cancel|lite/tasks/[^/]+/cancel|agents/[^/]+/stop|training/jobs/[^/]+/cancel)"
)


def _parse_iso_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def load_org_settings(client: Client, org_id: str) -> dict[str, Any] | None:
    """organizations.settings for ``org_id`` (None when the org row is missing)."""
    org_row = (
        client.table("organizations")
        .select("settings")
        .eq("id", org_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not org_row:
        return None
    settings = org_row[0].get("settings") or {}
    return settings if isinstance(settings, dict) else {}


def _trial_ends_at_from_settings(org_settings: dict[str, Any] | None) -> datetime | None:
    if not org_settings:
        return None
    billing_settings = org_settings.get("billing")
    if isinstance(billing_settings, dict):
        return _parse_iso_datetime(billing_settings.get("trial_ends_at"))
    return None


def _sandbox_exempt_from_settings(org_settings: dict[str, Any] | None) -> bool:
    if not isinstance(org_settings, dict):
        return False
    billing_settings = org_settings.get("billing") or {}
    if isinstance(billing_settings, dict) and billing_settings.get("sandbox_exempt"):
        return True
    marketplace = org_settings.get("marketplace") or {}
    return isinstance(marketplace, dict) and bool(marketplace.get("sandbox"))


def _load_trial_ends_at(
    client: Client,
    org_id: str,
    billing: dict[str, Any],
    *,
    org_settings: dict[str, Any] | None = UNSET,
) -> datetime | None:
    trial_ends_at = _parse_iso_datetime(billing.get("current_period_end"))
    if trial_ends_at:
        return trial_ends_at
    if org_settings is UNSET:
        org_settings = load_org_settings(client, org_id)
    return _trial_ends_at_from_settings(org_settings)


def _is_sandbox_exempt(
    client: Client,
    org_id: str,
    *,
    org_settings: dict[str, Any] | None = UNSET,
) -> bool:
    if org_settings is UNSET:
        org_settings = load_org_settings(client, org_id)
    return _sandbox_exempt_from_settings(org_settings)


# Authoritative block-reason precedence when multiple signals apply (highest wins first):
# active/sandbox_exempt → canceled → past_due → trial_expired (trialing + past date) → trialing
BLOCK_REASON_PRECEDENCE: tuple[str, ...] = (
    "active",
    "canceled",
    "past_due",
    "trial_expired",
    "trialing",
)


def resolve_billing_state(
    *,
    billing_row: dict[str, Any] | None,
    trial_ends_at: datetime | None,
    sandbox_exempt: bool = False,
) -> dict[str, Any]:
    """Compute authoritative billing state for an org."""
    now = datetime.now(timezone.utc)
    billing = billing_row or {}
    raw_status = str(billing.get("billing_status") or "trialing").strip().lower()
    # Stripe's own words, saved as they arrive: payment has stopped, or never went through.
    raw_status = {"canceled": "cancelled", "incomplete_expired": "cancelled",
                  "unpaid": "past_due", "paused": "past_due"}.get(raw_status, raw_status)

    plan_code = normalize_plan_code(billing.get("plan_code") or "node")
    status = raw_status
    days_remaining: int | None = None

    if trial_ends_at:
        delta = trial_ends_at - now
        days_remaining = max(0, int(delta.total_seconds() // 86400))

    if sandbox_exempt or raw_status == "active":
        return {
            "plan": plan_code,
            "status": "active" if sandbox_exempt else status,
            "trial_ends_at": trial_ends_at.isoformat() if trial_ends_at else None,
            "is_blocked": False,
            "days_remaining_in_trial": days_remaining,
        }

    if raw_status == "trialing" and trial_ends_at and trial_ends_at <= now:
        return {
            "plan": plan_code,
            "status": "trial_expired",
            "trial_ends_at": trial_ends_at.isoformat(),
            "is_blocked": True,
            "days_remaining_in_trial": 0,
        }

    if raw_status in {"cancelled", "canceled"}:
        return {
            "plan": plan_code,
            "status": "canceled",
            "trial_ends_at": trial_ends_at.isoformat() if trial_ends_at else None,
            "is_blocked": True,
            "days_remaining_in_trial": days_remaining,
        }

    if raw_status == "past_due":
        return {
            "plan": plan_code,
            "status": "past_due",
            "trial_ends_at": trial_ends_at.isoformat() if trial_ends_at else None,
            "is_blocked": True,
            "days_remaining_in_trial": days_remaining,
        }

    return {
        "plan": plan_code,
        "status": status if status != "trialing" else "trialing",
        "trial_ends_at": trial_ends_at.isoformat() if trial_ends_at else None,
        "is_blocked": False,
        "days_remaining_in_trial": days_remaining,
    }


def get_org_billing_state(
    client: Client,
    org_id: str,
    *,
    billing: dict[str, Any] | None = UNSET,
    org_settings: dict[str, Any] | None = UNSET,
) -> dict[str, Any]:
    """Authoritative billing state.

    ``billing`` (the org_billing row, or None for no row) and ``org_settings``
    (organizations.settings, or None for no org row) may be passed when the
    caller already loaded them in this request; otherwise each is read once.
    """
    if billing is UNSET:
        billing = get_org_billing(client, org_id)
    billing = billing or {
        "plan_code": "node",
        "billing_status": "trialing",
    }
    if org_settings is UNSET:
        org_settings = load_org_settings(client, org_id)
    trial_ends_at = _load_trial_ends_at(client, org_id, billing, org_settings=org_settings)
    sandbox_exempt = _is_sandbox_exempt(client, org_id, org_settings=org_settings)
    return resolve_billing_state(
        billing_row=billing,
        trial_ends_at=trial_ends_at,
        sandbox_exempt=sandbox_exempt,
    )


class PlanRequiredError(HTTPException):
    """402 — subscription/trial required; structured for frontend upgrade UX."""

    def __init__(self, subscription_status: str, upgrade_url: str = UPGRADE_URL) -> None:
        message = (
            "Your 7-day trial has ended. Upgrade to continue using Gravitre."
            if subscription_status == "trial_expired"
            else "An active subscription is required to continue using Gravitre."
        )
        super().__init__(
            status_code=402,
            detail={
                "error": PLAN_REQUIRED_ERROR,
                "subscription_status": subscription_status,
                "message": message,
                "upgrade_url": upgrade_url,
            },
        )


class PlanLimitExceededError(HTTPException):
    """402 — plan resource limit reached; same shape for every resource type."""

    def __init__(
        self,
        limit_type: str,
        current: int,
        max_allowed: int,
        upgrade_url: str = UPGRADE_URL,
    ) -> None:
        super().__init__(
            status_code=402,
            detail={
                "error": "plan_limit_exceeded",
                "limit_type": limit_type,
                "current": current,
                "max": max_allowed,
                "upgrade_url": upgrade_url,
            },
        )


def assert_org_not_blocked(client: Client, org_id: str) -> dict[str, Any]:
    state = get_org_billing_state(client, org_id)
    if state["is_blocked"]:
        raise PlanRequiredError(str(state["status"]))
    return state


def assert_org_can_start_work(client: Client, org_id: str) -> None:
    """Refuse new work for an unpaid, paused or expired workspace, however it was asked for.

    Called where a workflow or Lite run is created, where an approval would release one, and before budgeted model calls,
    so a schedule, webhook or Voice session is held to the same answer as the pages. Call it before saving a decision. "Not blocked" is remembered for up to 30 seconds and dropped when billing changes.
    """
    from app.core.org_state_cache import can_start_work_cache, cache_allowed, org_tag

    shared = cache_allowed(client)
    if shared and can_start_work_cache.get((org_id,)):
        return
    generation = can_start_work_cache.token()
    assert_org_not_blocked(client, org_id)
    if shared:
        can_start_work_cache.set((org_id,), True, tags=(org_tag(org_id),), token=generation)


def should_gate_path(path: str, method: str = "GET") -> bool:
    if not path.startswith("/api/"):
        return False
    if method == "POST" and _STOPS_WORK.fullmatch(path):
        return False
    if method == "POST" and _STARTS_WORK.match(path):
        return True
    for prefix in BILLING_GATE_ALLOWED_PREFIXES:
        if path.startswith(prefix):
            return False
    for prefix in BILLING_GATE_BLOCKED_PREFIXES:
        if path.startswith(prefix):
            return True
    return False


async def require_active_plan(
    org_id: Annotated[str | None, Depends(get_org_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """FastAPI dependency — block plan-gated routes when trial expired or unpaid."""
    if not org_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context required")
    client = get_supabase_client(settings)
    assert_org_not_blocked(client, org_id)
