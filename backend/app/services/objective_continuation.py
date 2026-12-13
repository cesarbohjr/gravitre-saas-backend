"""Per-objective unattended continuation (C07 / D09).

A submitter may consent, at the moment they confirm an objective, to Core
continuing it without them: research reads run and approval is requested where
policy requires it, with no follow-up prompt. Nothing here plans or dispatches
on its own. Each continuation calls the canonical Objective execute path as the
consenting member, so claims, Play readiness, approval gates, write authority
and idempotency are exactly those of a person pressing Execute.

Consent lives in ``goals.success_metrics.continuation``. Canonical objective rows
are written only through Core (``reject_direct_canonical_goal_mutation``), so a
client cannot forge it. Every continuation re-checks that the consenting member
still belongs to the organization in a role that may execute, and that the
objective's workspace is still the active one. A failed check records why and
starts nothing. One execution per plan revision: the implicit revision slot is
shared with a manual Execute, so the event and the schedule cannot double-run it.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from app.auth.platform_admin import ORG_MEMBER_ROLES
from app.core.logging import get_logger

logger = get_logger(__name__)

CONTINUATION_MODE = "unattended_with_approval"
AUDIT_ACTION = "objective.continuation"
# The roles Execute admits: every organization member role except viewer.
EXECUTING_ROLES = ORG_MEMBER_ROLES - {"viewer"}
Trigger = Literal["event", "schedule"]


def consent_record(actor_id: str, environment_id: str, *, now: datetime | None = None) -> dict[str, str]:
    """What the confirming member agreed to, stored with the objective."""
    return {
        "mode": CONTINUATION_MODE,
        "actorId": actor_id,
        "environmentId": environment_id,
        "consentedAt": (now or datetime.now(UTC)).isoformat(),
    }


def auto_confirm_blockers(
    client: Any, org_id: str, environment_id: str, brief: dict[str, Any], *,
    statement: str, period: str | None, metric_key: str | None,
) -> list[str]:
    """Why intake's own resolution does not allow confirming without the member; [] when it does.

    Core confirms only when every condition holds; otherwise the objective stays a
    draft and the member is asked, as today:
    - intake resolved exactly one metric without a clarifying question;
    - the period came from the statement or the request, not intake's default;
    - the metric's source system is connected and not blocked;
    - no active objective in this workspace already targets that metric and period;
    - a plan step is runnable, i.e. its Play is in an act mode (OBSERVE runs nothing).
    """
    from app.services.objective_capability_composer import (
        GOAL_CATEGORY,
        execution_requests,
        parse_objective,
    )

    contract = brief.get("contract") if isinstance(brief.get("contract"), dict) else {}
    context = brief.get("_context") if isinstance(brief.get("_context"), dict) else {}
    plan = brief.get("plan") if isinstance(brief.get("plan"), dict) else {}
    blockers: list[str] = []
    key = str(contract.get("metricKey") or "")
    if contract.get("status") != "proposed" or not key or (metric_key is None and contract.get("alternatives")):
        blockers.append("metric_not_uniquely_resolved")
    if period is None and parse_objective(statement).get("period") is None:
        blockers.append("period_not_resolved")
    source = str(contract.get("sourceSystem") or "")
    blocked = {getattr(b, "vendor", None) for b in context.get("blocks") or [] if getattr(b, "action", None) == "*"}
    if not source or source not in set(context.get("connected") or []) or source in blocked:
        blockers.append("metric_source_not_readable")
    resolved_period = str((contract.get("target") or {}).get("period") or "")
    active = (client.table("goals").select("id,success_metrics").eq("org_id", org_id)
              .eq("category", GOAL_CATEGORY).eq("status", "active").limit(200).execute().data or [])
    for goal in active:
        other = ((goal.get("success_metrics") or {}).get("contract") or {})
        if (other.get("environmentId") == environment_id and other.get("metricKey") == key
                and str((other.get("target") or {}).get("period") or "") == resolved_period):
            blockers.append("conflicting_active_objective")
            break
    requests = execution_requests(plan.get("steps") or [], context.get("playInstallations") or {}, "pending")
    if not any(r.get("state") == "runnable" for r in requests):
        blockers.append("no_play_in_act_mode")
    return blockers


def member_role(client: Any, org_id: str, user_id: str) -> str | None:
    """The member's current role in this organization; platform admin grants nothing here."""
    rows = (client.table("organization_members").select("role").eq("org_id", org_id)
            .eq("user_id", user_id).limit(2).execute().data or [])
    if len(rows) != 1:
        return None
    return str(rows[0].get("role") or "").strip().lower() or None


def _environment_name(client: Any, org_id: str, environment_id: str) -> str | None:
    rows = (client.table("environments").select("id,name").eq("id", environment_id).eq("org_id", org_id)
            .limit(2).execute().data or [])
    if len(rows) != 1:
        return None
    return str(rows[0].get("name") or "") or None


def _consent(goal: dict[str, Any]) -> dict[str, Any] | None:
    metrics = goal.get("success_metrics") if isinstance(goal.get("success_metrics"), dict) else {}
    consent = metrics.get("continuation")
    if not isinstance(consent, dict) or consent.get("mode") != CONTINUATION_MODE:
        return None
    contract = metrics.get("contract") if isinstance(metrics.get("contract"), dict) else {}
    if not consent.get("actorId") or consent.get("environmentId") != contract.get("environmentId"):
        return None
    return consent


def _record(client: Any, org_id: str, actor_id: str, objective_id: str, outcome: dict[str, Any]) -> None:
    from app.workflows.audit import write_audit_event

    write_audit_event(client, org_id, actor_id, AUDIT_ACTION, "goal", objective_id, outcome)


async def continue_objective(
    client: Any, settings: Any, org_id: str, objective_id: str, *, trigger: Trigger, reviewer: Any = None,
) -> dict[str, Any]:
    """Run one continuation for one objective and record its outcome. Never raises."""
    from fastapi import HTTPException

    from app.routers.goals import execute_objective
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_execution_scope import active_environment_id

    outcome: dict[str, Any] = {"trigger": trigger, "objectiveId": objective_id}
    goal = load_objective(client, org_id, objective_id)
    consent = _consent(goal or {})
    if goal is None or consent is None:
        return {**outcome, "outcome": "no_consent"}
    actor_id = str(consent["actorId"])
    plan = goal.get("plan") if isinstance(goal.get("plan"), dict) else {}
    outcome["revisionId"] = plan.get("id")
    try:
        if str(goal.get("status") or "") != "active":
            outcome["outcome"] = "objective_not_active"
        elif (role := member_role(client, org_id, actor_id)) not in EXECUTING_ROLES:
            outcome["outcome"] = "consent_invalid"
            outcome["reason"] = "consenting member can no longer execute in this organization"
        elif not (environment_name := _environment_name(client, org_id, consent["environmentId"])) or (
                active_environment_id(client, org_id, environment_name) != consent["environmentId"]):
            outcome["outcome"] = "consent_invalid"
            outcome["reason"] = "objective workspace is not the active workspace"
        else:
            result = await execute_objective(
                objective_id, member=({"user_id": actor_id}, org_id, role), environment_name=environment_name,
                settings=settings, idempotency_key=None, reviewer=reviewer, body=None,
            )
            steps = result.get("steps") or []
            outcome["started"] = list(result.get("started") or [])
            outcome["steps"] = [{"playKey": s.get("playKey"), "state": s.get("state"),
                                 **({"runStatus": s["runStatus"]} if s.get("runStatus") else {})} for s in steps]
            if any(s.get("state") == "existing_execution" for s in steps):
                outcome["outcome"] = "already_continued"
            elif outcome["started"]:
                outcome["outcome"] = "started"
            else:
                outcome["outcome"] = "nothing_runnable"
    except HTTPException as exc:
        outcome["outcome"] = "refused"
        outcome["reason"] = exc.detail if isinstance(exc.detail, str) else "execution refused"
    except Exception as exc:  # noqa: BLE001
        logger.warning("objective_continuation_failed objective_id=%s err=%s", objective_id, exc)
        outcome["outcome"] = "failed"
    _record(client, org_id, actor_id, objective_id, outcome)
    return outcome


async def continue_due_objectives(client: Any, settings: Any, org_id: str, *, limit: int = 50) -> dict[str, int]:
    """Scheduled sweep: continue every consenting active objective in the organization."""
    from app.services.objective_capability_composer import GOAL_CATEGORY

    try:
        goals = (client.table("goals").select("id,success_metrics").eq("org_id", org_id)
                 .eq("category", GOAL_CATEGORY).eq("status", "active").limit(limit).execute().data or [])
    except Exception as exc:  # noqa: BLE001
        logger.warning("objective_continuation_scan_failed org_id=%s err=%s", org_id, exc)
        return {"scanned": 0, "started": 0}
    started = 0
    consenting = [g for g in goals if _consent(g) is not None]
    for goal in consenting:
        result = await continue_objective(client, settings, org_id, str(goal["id"]), trigger="schedule")
        started += 1 if result.get("outcome") == "started" else 0
    return {"scanned": len(consenting), "started": started}
