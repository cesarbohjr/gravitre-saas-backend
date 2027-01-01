"""Goes on with an event's run whose server stopped after the run was created or approved and before its first step.

Such a run stays open, and a workflow has one open run at a time, so every later event of it waited behind a run nobody was
doing. The same run is now started again, by one server, so nothing is created, charged or approved twice. What an event's
start checks is checked again first: the workflow is still on, the plan allows work, and the same person answers for it.
A run that can't go on, or whose server stopped MAX_STARTS times, is closed as not started and its charge is taken back.

Only event runs: they are carried out where they are created or approved, never from the run queue, so one that has shown no
step for this long isn't waiting its turn. With events on the run queue this does nothing.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)

EVENT_TRIGGERS = ("webhook", "hubspot", "salesforce", "segment", "pagerduty", "freshservice")
IDLE = timedelta(minutes=10)
MAX_STARTS = 3
ACTOR = "system:unstarted_event_runs"
STARTED_AGAIN = "workflow.run.started_again"
_RUN = ("id,org_id,workflow_id,status,approval_status,required_approvals,triggered_by,environment,running_since,parameters,"
        "definition_snapshot,started_step_removed,completed_at")
# Goal runs have a recovery of their own, and saved progress means work has begun.
_NOT_THESE = ("_core_objective_environment", "_core_opportunity_environment", "_graph_execution")


def unstarted(client: Any, now: datetime) -> list[dict[str, Any]]:
    from app.services.objective_ticket_trigger import _ticket_play

    # The latest first: runs that stopped partway stay open until someone settles them, and mustn't crowd out the others.
    rows = (client.table("workflow_runs").select(_RUN).eq("status", "running").in_("trigger_type", list(EVENT_TRIGGERS))
            .lt("running_since", (now - IDLE).isoformat()).order("running_since", desc=True).limit(50).execute().data) or []
    begun = {str(s["run_id"]) for s in (client.table("workflow_steps").select("run_id").in_("run_id", [r["id"] for r in rows])
                                        .not_.is_("started_at", "null").execute().data or [])} if rows else set()
    return [r for r in rows if str(r["id"]) not in begun and not r.get("started_step_removed") and not r.get("completed_at")
            and _ticket_play(r) is None and not any((r.get("parameters") or {}).get(k) for k in _NOT_THESE)]


def _has_begun(client: Any, run: dict[str, Any]) -> bool:
    steps = client.table("workflow_steps").select("status,started_at").eq("run_id", run["id"]).execute().data or []
    return (any(s.get("status") != "pending" or s.get("started_at") for s in steps)
            or bool(client.table("write_invoke_idempotency").select("idempotency_key").eq("authority_run_id", run["id"]).limit(1).execute().data))


def _take(client: Any, run: dict[str, Any], now: datetime) -> bool:
    """One server wins: the time the run was set running must still be the one that was read."""
    return bool(client.table("workflow_runs").update({"running_since": now.isoformat()}).eq("id", run["id"]).eq("org_id", run["org_id"])
                .eq("status", "running").eq("running_since", run["running_since"]).execute().data)


def _why_not(client: Any, run: dict[str, Any]) -> str | None:
    from fastapi import HTTPException

    from app.billing.entitlement_service import assert_org_can_start_work
    from app.services.automation_actor import resolve_automation_actor

    org_id, actor = str(run["org_id"]), str(run.get("triggered_by") or "")
    flow = (client.table("workflow_defs").select("status,created_by").eq("id", run["workflow_id"]).eq("org_id", org_id).limit(1).execute().data) or []
    if not flow or flow[0].get("status") != "active":
        return "The server stopped before this run began, and the workflow has been switched off since."
    if resolve_automation_actor(client, org_id, configured_by=actor, workflow_created_by=flow[0].get("created_by")) != actor:
        return "The server stopped before this run began, and the person it ran for can't run it any more."
    try:
        assert_org_can_start_work(client, org_id)
    except HTTPException as exc:
        if exc.status_code != 402:
            raise
        return "The server stopped before this run began, and the workspace's plan doesn't allow new work now."
    tried = (client.table("audit_logs").select("id").eq("org_id", org_id).eq("action", STARTED_AGAIN).eq("resource_id", str(run["id"]))
             .limit(MAX_STARTS).execute().data) or []
    return f"The server stopped each of the {MAX_STARTS + 1} times this run was about to begin." if len(tried) >= MAX_STARTS else None


def _ready(client: Any, run: dict[str, Any]) -> bool:
    """Whether this server is to carry the run out now. One that can't go on is closed instead."""
    from app.services.interrupted_start_recovery import close_unstarted_run
    from app.workflows.audit import write_audit_event

    now = datetime.now(timezone.utc)
    if _has_begun(client, run):
        return False
    if reason := _why_not(client, run):
        close_unstarted_run(client, run, f"{reason} Nothing was changed.", ACTOR, now - IDLE)
        return False
    if not _take(client, run, now) or _has_begun(client, run):
        return False
    # Without this record the tries can't be counted, so it isn't started. It is looked at again later.
    return bool(write_audit_event(client, org_id=str(run["org_id"]), actor_id=ACTOR, action=STARTED_AGAIN, resource_type="workflow_run",
                                  resource_id=str(run["id"]), metadata={"reason": "server_stopped_before_first_step", "waiting_since": run["running_since"]}))


def _carry_out(settings: Settings, client: Any, run: dict[str, Any]) -> None:
    from app.services.trigger_run_finalize import finalize_trigger_exception
    from app.workflows.definition_resolver import resolve_executable_definition
    from app.workflows.execute import execute_workflow_steps

    try:
        definition, environment = run.get("definition_snapshot") or {}, str(run.get("environment") or "default")
        approved = int(run.get("required_approvals") or 0) > 0
        if not approved:  # As its first start did: steps nobody connected run one after another.
            definition = resolve_executable_definition(client, str(run["org_id"]), str(run["workflow_id"]), definition, environment)
        execute_workflow_steps(settings, str(run["org_id"]), str(run["triggered_by"]), str(run["id"]), definition,
                               run.get("parameters") or {}, client, environment, approved, "worker")
    except Exception as exc:  # noqa: BLE001
        logger.error("unstarted_event_run_failed run_id=%s error=%s", run["id"], type(exc).__name__)
        finalize_trigger_exception(client, org_id=str(run["org_id"]), run_id=str(run["id"]), actor_id=str(run["triggered_by"]),
                                   workflow_id=str(run["workflow_id"]), error=str(exc), source="worker")


async def start_again(settings: Settings, client: Any, run: dict[str, Any]) -> None:
    try:
        if await asyncio.to_thread(_ready, client, run):
            await asyncio.to_thread(_carry_out, settings, client, run)
    except Exception as exc:  # noqa: BLE001  (looked at again later)
        logger.error("unstarted_event_run_unsettled run_id=%s error=%s", run.get("id"), type(exc).__name__)


def find(settings: Settings, client: Any) -> list[dict[str, Any]]:
    if settings.disable_execute or settings.event_trigger_use_workflow_queue:
        return []
    return unstarted(client, datetime.now(timezone.utc))
