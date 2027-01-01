"""Events that met a busy workflow: kept in order, and started one at a time once it's free.

A workflow may have one run open, running or waiting for approval. An event that arrived then was refused, so whether it was
ever handled depended on the sender. It is now saved, and starts through the same path as any event
(event_triggered_runs), with the version, policy, plan and accountable person looked up again at that moment.

A saved event's id is the id its run will have, so the database refuses a second run of it whatever happened to an answer.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)

TABLE = "workflow_held_events"
SAVED, BEHIND, FREE, UNREAD = "saved", "behind", "free", "unread"
DISCARDED = "discarded"
MAX_TRIES = 5
AT_ONCE_PER_WORKSPACE = 2
UNANSWERED_AFTER = timedelta(minutes=10)
KEEP_CLOSED = timedelta(days=30)
# Trying again wouldn't change these. Anything else gets its tries.
FINAL = frozenset({"not_published_in_this_environment", "published_version_empty"})
# What PostgreSQL and PostgREST call their own refusals. A gateway's HTTP status isn't one: the row may be there.
_DATABASE_REFUSAL = re.compile(r"[0-9A-Z]{5}|PGRST\w+")


def holding(settings: Any) -> bool:
    """Events are held only where something will start them again."""
    seconds = getattr(settings, "workflow_held_events_interval_seconds", 0)
    return isinstance(seconds, int) and seconds > 0


def _no_table(exc: Exception) -> bool:
    return str(getattr(exc, "code", "") or "") in {"42P01", "PGRST205"}


def place_in_line(client: Any, org_id: str, workflow_id: str, held_id: str) -> str:
    """Whether this event was saved before, or others of its workflow wait ahead of it."""
    try:
        if client.table(TABLE).select("id").eq("id", held_id).limit(1).execute().data:
            return SAVED
        return BEHIND if (client.table(TABLE).select("id").eq("org_id", org_id).eq("workflow_id", workflow_id)
                          .in_("status", ["waiting", "starting"]).limit(1).execute().data) else FREE
    except Exception as exc:  # noqa: BLE001
        if _no_table(exc):
            return FREE
        logger.warning("held_events_unread org_id=%s workflow_id=%s error=%s", org_id, workflow_id, type(exc).__name__)
        return UNREAD


def hold(client: Any, *, held_id: str, org_id: str, workflow_id: str, environment_name: str, trigger_type: str, source: str,
         event_id: str | None, actor_id: str, parameters: dict[str, Any]) -> bool | None:
    """Save the event for its turn. False if the database refused it, None if whether it was saved can't be told."""
    try:
        client.table(TABLE).insert({
            "id": held_id, "org_id": org_id, "workflow_id": workflow_id, "environment": environment_name, "trigger_type": trigger_type,
            "source": source, "event_id": event_id, "actor_id": actor_id, "parameters": parameters,
        }).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        code = str(getattr(exc, "code", "") or "")
        if code == "23505":  # Saved before, under the same id.
            return True
        logger.warning("held_event_not_saved org_id=%s workflow_id=%s error=%s", org_id, workflow_id, code or type(exc).__name__)
        if _DATABASE_REFUSAL.fullmatch(code):
            return False
    try:
        return bool(client.table(TABLE).select("id").eq("id", held_id).limit(1).execute().data) or None
    except Exception:  # noqa: BLE001
        return None


def _settle(client: Any, held: dict[str, Any], status: str, **fields: Any) -> None:
    """Move an event on from this claim of it. Its content goes once it needs no other start."""
    done = {"parameters": None, "finished_at": datetime.now(timezone.utc).isoformat()} if status in ("started", "not_started") else {}
    (client.table(TABLE).update({"status": status, **done, **fields}).eq("id", held["id"]).eq("status", "starting")
     .eq("claimed_at", held["claimed_at"]).execute())


def _has_its_run(client: Any, held: dict[str, Any]) -> bool:
    return bool(client.table("workflow_runs").select("id").eq("org_id", str(held["org_id"])).eq("id", str(held["id"])).limit(1).execute().data)


def _close(client: Any, held: dict[str, Any], reason: str) -> None:
    from app.workflows.repository import write_audit_event

    if _has_its_run(client, held):  # A start whose answer was lost had worked.
        return _settle(client, held, "started")
    _settle(client, held, "not_started", reason=reason)
    logger.warning("held_event_not_started org_id=%s workflow_id=%s reason=%s", held["org_id"], held["workflow_id"], reason)
    write_audit_event(
        client, org_id=str(held["org_id"]), action="workflow.event.not_started", actor_id=str(held["actor_id"]),
        resource_type="workflow", resource_id=str(held["workflow_id"]),
        metadata={"reason": reason, "trigger_type": held["trigger_type"], "event_id": held.get("event_id")},
    )
    return None


def _again(client: Any, held: dict[str, Any], reason: str) -> None:
    """Keep its place and try later, unless it has had its tries. If its run is there after all, that try finds it."""
    tries = int(held.get("attempts") or 0)
    if tries >= MAX_TRIES:
        return _close(client, held, reason)
    later = datetime.now(timezone.utc) + timedelta(minutes=min(2 ** tries, 15))
    return _settle(client, held, "waiting", reason=reason, next_try_at=later.isoformat())


async def start_held(settings: Settings, client: Any, held: dict[str, Any]) -> None:
    from app.services.automation_actor import NO_ACTOR_REASON, resolve_automation_actor
    from app.services.event_triggered_runs import _another_run_is_open, _start_event_triggered_run, _this_run_exists

    org_id, workflow_id = str(held["org_id"]), str(held["workflow_id"])
    try:
        rows = (client.table("workflow_defs").select("id,status,definition,created_by").eq("id", workflow_id)
                .eq("org_id", org_id).limit(1).execute().data) or []
        if not rows or rows[0].get("status") != "active":
            # Switched off since: it isn't started now, nor by surprise when it is switched on again.
            return _close(client, held, "workflow_not_active")
        actor = resolve_automation_actor(client, org_id, configured_by=str(held["actor_id"]), workflow_created_by=rows[0].get("created_by"))
        if not actor:
            return _close(client, held, NO_ACTOR_REASON)
        result = await _start_event_triggered_run(
            settings, client, org_id=org_id, workflow_id=workflow_id, definition=rows[0].get("definition") or {"schema_version": "v1", "steps": []},
            parameters=held.get("parameters") or {}, actor_id=actor, trigger_type=held["trigger_type"], source=held["source"],
            environment_name=held["environment"], event_run_id=str(held["id"]),
        )
    except Exception as exc:  # noqa: BLE001
        if _this_run_exists(exc):
            return _settle(client, held, "started")
        if _another_run_is_open(exc):
            # Someone started it first. The event keeps its place, and that wasn't one of its tries.
            return _settle(client, held, "waiting", attempts=max(int(held.get("attempts") or 1) - 1, 0))
        logger.warning("held_event_start_failed org_id=%s workflow_id=%s error=%s", org_id, workflow_id, type(exc).__name__)
        return _again(client, held, "could_not_start")
    if result.get("run_id"):
        return _settle(client, held, "started")
    if result.get("status") == "blocked":
        return _close(client, held, "policy_denied")
    reason = str(result.get("reason") or "")
    if reason in FINAL or result.get("status") == "refused":
        return _close(client, held, reason)
    return _again(client, held, reason if re.fullmatch(r"[a-z_]{1,60}", reason) else "could_not_start")


def settle_unanswered(client: Any) -> int:
    """Move on starts that never reported back, such as when the server stopped. One that fails doesn't hold up the others."""
    before = (datetime.now(timezone.utc) - UNANSWERED_AFTER).isoformat()
    rows = client.table(TABLE).select("*").eq("status", "starting").lt("claimed_at", before).order("claimed_at").limit(100).execute().data or []
    for held in rows:
        try:
            if _has_its_run(client, held):  # A long read-only run is still inside its start.
                _settle(client, held, "started")
            else:
                _again(client, held, "could_not_start")
        except Exception as exc:  # noqa: BLE001
            logger.error("held_event_unsettled org_id=%s workflow_id=%s error=%s", held["org_id"], held["workflow_id"], type(exc).__name__)
    return len(rows)


def claim_next(client: Any, limit: int) -> list[dict[str, Any]]:
    return client.rpc("claim_held_workflow_events", {"p_limit": limit, "p_per_workspace": AT_ONCE_PER_WORKSPACE}).execute().data or []


def forget_closed(client: Any) -> None:
    """Closed events hold no content; they are kept a while so the page and a late second delivery can find them."""
    client.table(TABLE).delete().lt("finished_at", (datetime.now(timezone.utc) - KEEP_CLOSED).isoformat()).execute()


def held_summary(client: Any, org_id: str, workflow_id: str, since: datetime) -> dict[str, int]:
    def count(status: str, after: datetime | None = None) -> int:
        asked = client.table(TABLE).select("id", count="exact").eq("org_id", org_id).eq("workflow_id", workflow_id).eq("status", status)
        if after:
            asked = asked.gte("finished_at", after.isoformat()).neq("reason", DISCARDED)
        return int(asked.limit(1).execute().count or 0)

    try:
        return {"waiting": count("waiting"), "not_started": count("not_started", since)}
    except Exception as exc:
        if _no_table(exc):  # Nothing can be waiting yet.
            return {"waiting": 0, "not_started": 0}
        raise


def discard_waiting(client: Any, org_id: str, workflow_id: str) -> int:
    """Drop the ones still waiting. One that is starting now goes on."""
    rows = (client.table(TABLE).update({"status": "not_started", "reason": DISCARDED, "parameters": None,
                                        "finished_at": datetime.now(timezone.utc).isoformat()})
            .eq("org_id", org_id).eq("workflow_id", workflow_id).eq("status", "waiting").execute().data)
    return len(rows or [])
