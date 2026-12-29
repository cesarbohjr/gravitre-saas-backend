"""Workflow schedule dispatch worker (STA-47)."""
from __future__ import annotations
from app.core.db import shared_service_client

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from collections import defaultdict, deque

from app.config import Settings
from app.workflows.cron import compute_next_run_at, is_once_schedule
from app.workflows.schedule_identity import schedule_window_key

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _execute_scheduled_workflow(**kwargs: Any) -> dict[str, Any]:
    """Lazy wrapper so idempotent skip paths avoid router circular imports."""
    from app.routers.workflows import _execute_workflow_with_context

    return _execute_workflow_with_context(**kwargs)


def _schedule_enabled(schedule: dict[str, Any]) -> bool:
    if schedule.get("enabled") is False:
        return False
    if schedule.get("is_enabled") is False:
        return False
    return bool(schedule.get("enabled", schedule.get("is_enabled", True)))


def list_due_workflow_schedules(
    client: Any,
    *,
    now: datetime | None = None,
    org_id: str | None = None,
    environment_name: str | None = None,
) -> list[dict[str, Any]]:
    now = now or _now()
    query = (
        client.table("workflow_schedules")
        .select("*")
        .eq("enabled", True)
        .lte("next_run_at", now.isoformat())
        .not_.is_("next_run_at", "null")
    )
    if org_id:
        query = query.eq("org_id", org_id)
    if environment_name:
        query = query.eq("environment", environment_name)
    # Fetch all due pages before dispatching. An old blocked schedule must not
    # permanently hide other tenants behind PostgREST's default row limit.
    rows = []
    offset = 0
    page_size = 200
    while True:
        page = query.order("next_run_at").order("id").range(offset, offset + page_size - 1).execute().data
        if not isinstance(page, list):
            raise RuntimeError("Due schedule scan unavailable")
        rows.extend(row for row in page if _schedule_enabled(row))
        if len(page) < page_size:
            break
        offset += page_size
    return rows


def schedule_run_exists_for_window(
    client: Any, org_id: str, schedule_id: str, window_key: str,
    *, environment: str | None = None, workflow_id: str | None = None,
) -> bool:
    query = (client.table("workflow_runs").select("id").eq("org_id", org_id)
             .eq("schedule_id", schedule_id).eq("trigger_type", "schedule"))
    if environment is not None:
        query = query.eq("environment", environment)
    if workflow_id is not None:
        query = query.eq("workflow_id", workflow_id)
    data = query.contains("parameters", {"schedule_window": window_key}).limit(1).execute().data
    if not isinstance(data, list):
        raise RuntimeError("Schedule execution receipt unavailable")
    return bool(data)


def _window_has_receipt(client: Any, schedule: dict, window: str) -> bool:
    org, sid = str(schedule["org_id"]), str(schedule["id"])
    env = str(schedule.get("environment") or "production")
    wf = str(schedule["workflow_id"])
    # Historical runs predate canonical UUIDs. Try both the canonical key and
    # the raw timestamp representation saved by the previous dispatcher.
    for key in dict.fromkeys((window, window.replace("+00:00", "Z"), f'{sid}:{schedule["next_run_at"]}')):
        if schedule_run_exists_for_window(client, org, sid, key, environment=env, workflow_id=wf):
            return True
    return False


def _current_schedule(client: Any, schedule: dict) -> dict | None:
    rows = (client.table("workflow_schedules").select("*")
            .eq("id", schedule["id"]).eq("org_id", schedule["org_id"])
            .eq("environment", schedule.get("environment") or "production")
            .limit(2).execute().data)
    if not isinstance(rows, list) or len(rows) > 1:
        raise RuntimeError("Schedule authority unavailable")
    if not rows:
        return None
    current = rows[0]
    if not _schedule_enabled(current) or any(current.get(k) != schedule.get(k) for k in
        ("workflow_id", "next_run_at", "updated_at", "created_by")):
        return None
    return current


def _admission_ready(client: Any, org_id: str) -> bool:
    rows = client.table("organizations").select("settings").eq("id", org_id).limit(2).execute().data
    if not isinstance(rows, list) or len(rows) != 1:
        return False
    settings = rows[0].get("settings")
    if settings is None:
        return True
    if not isinstance(settings, dict):
        return False
    enterprise = settings.get("enterprise")
    if enterprise is None:
        return True
    if not isinstance(enterprise, dict):
        return False
    policy = enterprise.get("workflowScheduling")
    if policy is None:
        return True
    if not isinstance(policy, dict):
        return False
    try:
        return client.rpc("enterprise_schedule_admission_ready", {}).execute().data is True
    except Exception:
        return False


def _advance_schedule(
    client: Any,
    schedule: dict[str, Any],
    *,
    now: datetime,
    last_run_at: str | None,
    updated_by: str | None,
) -> str | None:
    org_id = str(schedule["org_id"])
    schedule_id = str(schedule["id"])
    environment = str(schedule.get("environment") or "production")
    cron_expression = str(schedule.get("cron_expression") or "")
    schedule_type = str(schedule.get("schedule_type") or "recurring")
    tz_name = str(schedule.get("timezone") or "UTC")
    ends_at = schedule.get("ends_at")
    run_at = schedule.get("run_at")

    # One-shot: disable after fire (or after idempotent skip of the same window).
    if is_once_schedule(schedule_type=schedule_type, cron_expression=cron_expression):
        next_run_at = None
        enabled = False
    else:
        next_run_at = compute_next_run_at(
            cron_expression,
            now,
            tz_name=tz_name,
            ends_at=ends_at,
            schedule_type=schedule_type,
            run_at=run_at,
        )
        enabled = bool(next_run_at)

    # Schema column is `enabled` only — do not write `is_enabled` (PGRST204).
    payload: dict[str, Any] = {
        "updated_at": now.isoformat(),
        "next_run_at": next_run_at,
        "enabled": enabled,
    }
    if last_run_at is not None:
        payload["last_run_at"] = last_run_at
    if updated_by:
        try:
            payload["updated_by"] = str(UUID(updated_by))
        except (ValueError, TypeError, AttributeError):
            # Background tick actor "system" is not an auth.users UUID.
            pass
    query = (client.table("workflow_schedules").update(payload).eq("id", schedule_id)
             .eq("org_id", org_id).eq("environment", environment).eq("enabled", True)
             .eq("next_run_at", schedule["next_run_at"]))
    if schedule.get("updated_at") is not None:
        query = query.eq("updated_at", schedule["updated_at"])
    query.execute()  # an acknowledged zero-row update means another edit won
    return next_run_at


def _why_its_maker_cannot_run_it(exc: Exception) -> str | None:
    """Only a membership that was read and says no. A failed read is another error, and is tried again."""
    from app.workflows.policy import MembershipNotFound, PolicyResolutionError

    cause = exc if isinstance(exc, PolicyResolutionError) else exc.__cause__
    if isinstance(cause, MembershipNotFound):
        return "creator_left"
    return "creator_role_changed" if isinstance(cause, PolicyResolutionError) else None


def _turn_off(client: Any, schedule: dict[str, Any], reason: str, *, now: datetime) -> None:
    """A schedule runs as the person who made it. Once they can't run it, it stops asking and says so.

    Only the poll that turns it off tells anyone. An edit made meanwhile wins and is judged at the next poll.
    """
    org_id, schedule_id = str(schedule["org_id"]), str(schedule["id"])
    query = (client.table("workflow_schedules").update({"enabled": False, "updated_at": now.isoformat()}).eq("id", schedule_id)
             .eq("org_id", org_id).eq("enabled", True).eq("next_run_at", schedule["next_run_at"]))
    if schedule.get("updated_at") is not None:
        query = query.eq("updated_at", schedule["updated_at"])
    if not query.execute().data:
        return
    logger.warning("workflow_schedule_turned_off reason=%s schedule_id=%s org_id=%s", reason, schedule_id, org_id)
    from app.services.ops_notifications import notify_schedule_turned_off

    try:
        notify_schedule_turned_off(client, org_id=org_id, schedule_id=schedule_id, workflow_id=str(schedule["workflow_id"]), reason=reason)
    except Exception as exc:  # noqa: BLE001 - it is off either way
        logger.warning("workflow_schedule_turned_off_notice_failed schedule_id=%s error=%s", schedule_id, type(exc).__name__)


def dispatch_single_schedule(
    client: Any,
    settings: Settings,
    schedule: dict[str, Any],
    *,
    actor_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Dispatch one due schedule with idempotency per fire window."""
    now = now or _now()
    schedule_id = str(schedule["id"])
    org_id = str(schedule["org_id"])
    environment = str(schedule.get("environment") or "production")
    workflow_id = str(schedule["workflow_id"])
    fire_at = str(schedule.get("next_run_at") or "")
    window_key = schedule_window_key(schedule_id, fire_at)
    if datetime.fromisoformat(fire_at.replace("Z", "+00:00")) > now:
        return {"schedule_id": schedule_id, "status": "skipped", "reason": "not_due", "window": window_key}

    if _current_schedule(client, schedule) is None:
        return {"schedule_id": schedule_id, "status": "skipped", "reason": "schedule_changed", "window": window_key}
    if _window_has_receipt(client, schedule, window_key):
        _advance_schedule(client, schedule, now=now, last_run_at=None, updated_by=actor_id)
        return {"schedule_id": schedule_id, "status": "skipped", "reason": "idempotent", "window": window_key}

    if not _admission_ready(client, org_id):
        return {"schedule_id": schedule_id, "status": "deferred", "reason": "admission_unavailable", "window": window_key}
    run_actor = str(schedule.get("created_by") or actor_id)
    if run_actor == "system":  # Its maker's account was deleted, and the poll itself is nobody a run can belong to.
        _turn_off(client, schedule, "creator_left", now=now)
        return {"schedule_id": schedule_id, "status": "skipped", "reason": "creator_left", "window": window_key}
    parameters = {"schedule_window": window_key}
    try:
        response = _execute_scheduled_workflow(
            client=client, settings=settings, org_id=org_id, environment_name=environment,
            workflow_id=workflow_id, parameters=parameters, actor_id=run_actor,
            trigger_type="schedule", schedule_id=schedule_id,
        )
        # The durable row, not an optimistic response, acknowledges acceptance.
        if not _window_has_receipt(client, schedule, window_key):
            raise RuntimeError("Scheduled run was not acknowledged")
        _advance_schedule(client, schedule, now=now, last_run_at=now.isoformat(), updated_by=actor_id)
        return {"schedule_id": schedule_id, "status": "ok", "run_id": response.get("run_id"),
                "workflow_status": response.get("status"), "window": window_key}
    except Exception as exc:
        # A duplicate-key, timeout, or crash after creation may already have a
        # receipt. Leave the original run to governed recovery, never replay it.
        logger.warning("workflow_schedule_dispatch_interrupted schedule_id=%s org_id=%s error=%s",
                       schedule_id, org_id, type(exc).__name__)
        try:
            if _window_has_receipt(client, schedule, window_key):
                _advance_schedule(client, schedule, now=now, last_run_at=None, updated_by=actor_id)
                return {"schedule_id": schedule_id, "status": "skipped", "reason": "receipt_reconciled", "window": window_key}
        except Exception:
            logger.warning("workflow_schedule_receipt_unavailable schedule_id=%s", schedule_id)
        from app.billing.entitlement_service import PlanRequiredError

        if isinstance(exc, PlanRequiredError):
            # Missed, not waiting: a later payment must not start weeks-old windows.
            _advance_schedule(client, schedule, now=now, last_run_at=None, updated_by=actor_id)
            return {"schedule_id": schedule_id, "status": "skipped", "reason": "plan_required", "window": window_key}
        if why := _why_its_maker_cannot_run_it(exc):
            _turn_off(client, schedule, why, now=now)
            return {"schedule_id": schedule_id, "status": "skipped", "reason": why, "window": window_key}
        # No established run means no advancement. Transient capacity, policy,
        # and database failures remain visible and eligible for a later poll.
        return {"schedule_id": schedule_id, "status": "deferred", "reason": "dispatch_unconfirmed", "window": window_key}


def _fair_order(due: list[dict[str, Any]], *, client: Any = None, now: datetime | None = None):
    """Oldest window first per tenant, one tenant per round."""
    groups = defaultdict(deque)
    for row in sorted(due, key=lambda r: (str(r["next_run_at"]), str(r["id"]))):
        groups[str(row["org_id"])].append(row)
    if client is not None and now is not None:
        from app.services.operational_resource_forecast import adaptive_order, load_duration_estimates, scheduler_priorities

        for tenant, queue in groups.items():
            if len(queue) < 2:
                continue
            try:
                priorities = scheduler_priorities(client, tenant)
                if priorities is None:
                    continue
                estimates = {}
                for env in {str(row["environment"]) for row in queue}:
                    for workflow, estimate in load_duration_estimates(client, tenant, env, now).items():
                        estimates[(env, workflow)] = estimate
                groups[tenant] = deque(adaptive_order(list(queue), priorities, estimates, now))
            except Exception:
                # Operational estimates are never required for execution authority.
                logger.warning("adaptive_schedule_order_unavailable org_id=%s", tenant)
    while groups:
        for tenant in list(groups):
            yield groups[tenant].popleft()
            if not groups[tenant]:
                del groups[tenant]


def dispatch_due_workflow_schedules(
    settings: Settings,
    *,
    client: Any | None = None,
    actor_id: str = "system",
    org_id: str | None = None,
    environment_name: str | None = None,
) -> dict[str, Any]:
    """Poll all due schedules and start workflow runs via the merged executor."""
    from supabase import create_client

    client = client or shared_service_client(settings, create_client)
    now = _now()
    due = list_due_workflow_schedules(
        client,
        now=now,
        org_id=org_id,
        environment_name=environment_name,
    )
    outcomes: list[dict[str, Any]] = []
    for schedule in _fair_order(due, client=client, now=now):
        try:
            outcomes.append(dispatch_single_schedule(client, settings, schedule, actor_id=actor_id, now=now))
        except Exception as exc:
            # One tenant's malformed or unavailable schedule cannot stop the fleet.
            logger.warning("workflow_schedule_poll_error schedule_id=%s error=%s", schedule.get("id"), type(exc).__name__)
            outcomes.append({"schedule_id": schedule.get("id"), "status": "deferred", "reason": "schedule_unavailable"})
    return {"due_count": len(due), "processed": len(outcomes), "outcomes": outcomes}


def dispatch_org_workflow_schedules(
    settings: Settings,
    *,
    org_id: str,
    environment_name: str,
    actor_id: str,
    client: Any | None = None,
) -> dict[str, Any]:
    return dispatch_due_workflow_schedules(
        settings,
        client=client,
        actor_id=actor_id,
        org_id=org_id,
        environment_name=environment_name,
    )
