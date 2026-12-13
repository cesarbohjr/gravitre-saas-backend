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


CONSENT_AUDIT_ACTION = "objective.continuation_consented"
CONTINUATION_UNIQUE_INDEX = "goals_one_active_continuation_uidx"
CONFIRMED_BY_AUTO = "auto"
CONFIRMED_BY_MEMBER = "member"


def consent_record(actor_id: str, environment_id: str, *, definition_confirmed_by: str = CONFIRMED_BY_MEMBER,
                   now: datetime | None = None) -> dict[str, str]:
    """What the consenting member agreed to, stored with the objective.

    The member is the consenting actor. ``definitionConfirmedBy`` says who confirmed
    the definition: ``auto`` when Core did, never the member in that case.
    """
    return {
        "mode": CONTINUATION_MODE,
        "actorId": actor_id,
        "environmentId": environment_id,
        "definitionConfirmedBy": definition_confirmed_by,
        "consentedAt": (now or datetime.now(UTC)).isoformat(),
    }


def continuation_blockers(client: Any, org_id: str, environment_id: str, brief: dict[str, Any], *,
                          settings: Any = None, environment_name: str = "") -> list[str]:
    """Why unattended consent must not be stored, whoever confirmed the definition; [] when it may.

    - a plan step is runnable, i.e. its Play is in an act mode (OBSERVE runs nothing);
    - every runnable step passes the Play run's own preflight (``play_start_preflight``):
      act mode, readiness, a linked workflow that requires approval, an active definition;
    - no active objective in this workspace already targets the same metric and period.
    The conflict is filtered in the query and needs one row. Until the proposed
    partial unique index is applied, two concurrent consenting creates can both
    pass this check; the index makes it atomic once it exists.
    """
    from app.services.objective_capability_composer import (
        GOAL_CATEGORY,
        execution_requests,
    )

    contract = brief.get("contract") if isinstance(brief.get("contract"), dict) else {}
    context = brief.get("_context") if isinstance(brief.get("_context"), dict) else {}
    plan = brief.get("plan") if isinstance(brief.get("plan"), dict) else {}
    blockers: list[str] = []
    requests = execution_requests(plan.get("steps") or [], context.get("playInstallations") or {}, "pending")
    runnable = [r for r in requests if r.get("state") == "runnable"]
    if not runnable:
        blockers.append("no_play_in_act_mode")
    else:
        # Runnable is not startable: Execute stops at the first step a Play run refuses. A step
        # whose Play needs a caller-supplied record id is set aside (needs_member_input), as
        # Execute sets it aside; it never blocks the steps that can start. Any other refusal does.
        refusals = mark_member_input_steps(client, settings, org_id, environment_name, runnable, context)
        blockers.extend(dict.fromkeys(refusals))
        if not any(r.get("state") == "runnable" for r in runnable):
            blockers.append("play_inputs_required")  # no step can start: still blocked
        _surface_member_input_steps(plan, requests)
    key = str(contract.get("metricKey") or "")
    period = str((contract.get("target") or {}).get("period") or "")
    conflict = (client.table("goals").select("id").eq("org_id", org_id).eq("category", GOAL_CATEGORY)
                .eq("status", "active").eq("success_metrics->contract->>environmentId", environment_id)
                .eq("success_metrics->contract->>metricKey", key)
                .eq("success_metrics->contract->target->>period", period).limit(1).execute().data or [])
    if conflict:
        blockers.append("conflicting_active_objective")
    return blockers


MEMBER_INPUT_STATE = "needs_member_input"


def mark_member_input_steps(client: Any, settings: Any, org_id: str, environment_name: str,
                            requests: list[dict[str, Any]], context: dict[str, Any]) -> list[str]:
    """Set aside each runnable step whose Play needs a caller-supplied start input.

    An Objective run never supplies a record id (ids are not fed from ambient parameters), so
    such a step can only start from its own trigger or a member. It becomes
    ``needs_member_input`` with the missing inputs as its reason, and is neither started by
    Execute nor counted against the steps that can start. The start refusal itself is
    unchanged: a direct start of the Play is still refused. Returns the other refusals.
    """
    other: list[str] = []
    for request in requests:
        if request.get("state") != "runnable":
            continue
        detail: dict[str, Any] = {}
        code = _start_refusal(client, settings, org_id, environment_name, request, context, detail_out=detail)
        if code == "play_inputs_required":
            missing = [str(name) for name in detail.get("missingInputs") or []]
            request["state"] = MEMBER_INPUT_STATE
            request["reason"] = {
                "code": "play_inputs_required",
                "message": ("This Play starts from a record its trigger or a member supplies"
                            + (f" ({', '.join(missing)})" if missing else "")
                            + "; an Objective run supplies none, so it is not started here."),
                "missingInputs": missing,
            }
        elif code:
            other.append(code)
    return other


def _surface_member_input_steps(plan: dict[str, Any], requests: list[dict[str, Any]]) -> None:
    """Record on the brief's plan steps which are set aside, and why."""
    held = {str(r.get("playKey")): r.get("reason") for r in requests if r.get("state") == MEMBER_INPUT_STATE}
    for step in plan.get("steps") or []:
        if isinstance(step, dict) and str(step.get("playKey")) in held:
            step["executionState"] = MEMBER_INPUT_STATE
            step["executionReason"] = held[str(step.get("playKey"))]


def _start_refusal(client: Any, settings: Any, org_id: str, environment_name: str, request: dict[str, Any],
                   context: dict[str, Any], *, detail_out: dict[str, Any] | None = None) -> str | None:
    """Why the Objective's Play run would refuse this step, or None when it would start.

    The Play run's own preflight with its Objective input check (``play_start_preflight``):
    an Objective run starts with no record ids, so a workflow that needs one as a start
    input is refused there with ``objective_inputs_required``, reported here as
    ``play_inputs_required``.
    """
    from fastapi import HTTPException

    from app.plays.catalog import get_platform_play
    from app.routers.plays import play_start_preflight

    key = str(request.get("playKey") or "")
    play = get_platform_play(key)
    installation = (context.get("playInstallations") or {}).get(key)
    if play is None or not isinstance(installation, dict):
        return "play_not_startable"
    try:
        play_start_preflight(client, settings, org_id=org_id, environment_name=environment_name, play=play,
                             installation=installation, require_active_definition=True,
                             require_objective_inputs=True)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        if detail_out is not None:
            detail_out.update(detail)
        return "play_inputs_required" if detail.get("code") == "objective_inputs_required" else "play_not_startable"
    return None


def _startable(client: Any, settings: Any, org_id: str, environment_name: str, request: dict[str, Any],
               context: dict[str, Any]) -> bool:
    return _start_refusal(client, settings, org_id, environment_name, request, context) is None


def _source_readable(client: Any, org_id: str, context: dict[str, Any], source: str) -> bool:
    """Connected in this workspace, and no active block on the vendor or on any action
    that is not classified as a write (unknown actions count as reads: fail closed).
    The refusals are re-read strictly: a failed read is not "no refusals"."""
    from app.connectors.action_catalog.registry import get_action_spec
    from app.services.capability_availability import load_blocks

    if not source or source not in set(context.get("connected") or []):
        return False
    try:
        blocks = load_blocks(client, org_id, vendor=source, strict=True)
    except Exception:  # noqa: BLE001
        return False
    for block in [*(context.get("blocks") or []), *blocks]:
        if getattr(block, "vendor", None) != source:
            continue
        action = str(getattr(block, "action", "") or "")
        if action == "*":
            return False
        spec = get_action_spec(action)
        if spec is None or spec.kind != "write":
            return False
    return True


def _evidence_unguarded(client: Any, settings: Any, org_id: str, environment_name: str,
                        brief: dict[str, Any]) -> bool:
    """True when a runnable step's workflow could write before a read that stops on no records.

    Owner decision 2 (#638) with Nexus's conditions replaces the ledger-baseline precondition:
    the run reads its own evidence and stops before any write when that read fails or is empty.
    A step the Play run would refuse anyway is reported by ``continuation_blockers``.
    """
    from fastapi import HTTPException

    from app.plays.catalog import get_platform_play
    from app.routers.plays import play_start_preflight
    from app.services.objective_capability_composer import execution_requests

    context = brief.get("_context") if isinstance(brief.get("_context"), dict) else {}
    plan = brief.get("plan") if isinstance(brief.get("plan"), dict) else {}
    requests = execution_requests(plan.get("steps") or [], context.get("playInstallations") or {}, "pending")
    for request in (r for r in requests if r.get("state") == "runnable"):
        key = str(request.get("playKey") or "")
        play = get_platform_play(key)
        installation = (context.get("playInstallations") or {}).get(key)
        if play is None or not isinstance(installation, dict):
            continue
        try:
            play_start_preflight(client, settings, org_id=org_id, environment_name=environment_name, play=play,
                                 installation=installation, require_active_definition=True,
                                 require_objective_inputs=True, require_evidence_read=True)
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            if detail.get("code") == "objective_evidence_read_required":
                return True
    return False


def auto_confirm_blockers(
    client: Any, org_id: str, environment_id: str, brief: dict[str, Any], *,
    statement: str, period: str | None, metric_key: str | None = None, settings: Any = None,
    environment_name: str = "",
) -> list[str]:
    """Why intake's own resolution does not allow confirming without the member; [] when it does.

    Core confirms only when every condition holds; otherwise the objective stays a
    draft and the member is asked, as today:
    - intake resolved exactly one metric with no alternatives (a client-named metric too);
    - the period came from the statement or the request, not intake's default;
    - the metric's source is readable in this workspace (see ``_source_readable``);
    - every runnable step's workflow reads evidence before its first write, with a read
      that stops the run when it returns nothing (see ``_evidence_unguarded``). No ledger
      baseline is required: the objective records its basis (``objective_baseline``);
    - and every ``continuation_blockers`` condition.
    """
    from app.services.objective_capability_composer import parse_objective

    del metric_key  # a client-named metric is not intake's own resolution
    contract = brief.get("contract") if isinstance(brief.get("contract"), dict) else {}
    context = brief.get("_context") if isinstance(brief.get("_context"), dict) else {}
    parsed = parse_objective(statement)
    blockers: list[str] = []
    # Intake's own reading of the statement must name exactly the contract's metric.
    candidates = [c.get("metricKey") for c in parsed.get("candidates") or []]
    if (contract.get("status") != "proposed" or not contract.get("metricKey") or contract.get("alternatives")
            or candidates != [contract.get("metricKey")]):
        blockers.append("metric_not_uniquely_resolved")
    if period is None and parsed.get("period") is None:
        blockers.append("period_not_resolved")
    if not _source_readable(client, org_id, context, str(contract.get("sourceSystem") or "")):
        blockers.append("metric_source_not_readable")
    if _evidence_unguarded(client, settings, org_id, environment_name, brief):
        blockers.append("evidence_read_not_before_write")
    return blockers + continuation_blockers(client, org_id, environment_id, brief, settings=settings,
                                            environment_name=environment_name)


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


def consent_audit(client: Any, org_id: str, actor_id: str, objective_id: str, consent: dict[str, Any]) -> None:
    """The member consented; ``definitionConfirmedBy`` records whether Core or the member confirmed."""
    from app.workflows.audit import write_audit_event

    write_audit_event(client, org_id, actor_id, CONSENT_AUDIT_ACTION, "goal", objective_id, {
        "mode": consent["mode"], "environmentId": consent["environmentId"],
        "definitionConfirmedBy": consent["definitionConfirmedBy"]})


def _record(client: Any, org_id: str, actor_id: str, objective_id: str, outcome: dict[str, Any]) -> None:
    from app.workflows.audit import write_audit_event

    write_audit_event(client, org_id, actor_id, AUDIT_ACTION, "goal", objective_id, outcome)


async def continue_objective(
    client: Any, settings: Any, org_id: str, objective_id: str, *, trigger: Trigger,
) -> dict[str, Any]:
    """Run one continuation for one objective and record its outcome. Never raises.

    The event and the schedule use the same process reviewer, so a continuation is
    reviewed the same way whichever trigger fires it.
    """
    from fastapi import HTTPException

    from app.routers.goals import execute_objective
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_execution_scope import active_environment_id
    from app.services.pending_goal_recommendation import process_reviewer

    outcome: dict[str, Any] = {"trigger": trigger, "objectiveId": objective_id}
    goal = load_objective(client, org_id, objective_id)
    consent = _consent(goal or {})
    if goal is None or consent is None:
        return {**outcome, "outcome": "no_consent"}
    actor_id = str(consent["actorId"])
    outcome["definitionConfirmedBy"] = consent.get("definitionConfirmedBy") or CONFIRMED_BY_MEMBER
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
                settings=settings, idempotency_key=None, reviewer=process_reviewer(), body=None,
            )
            steps = result.get("steps") or []
            outcome["started"] = list(result.get("started") or [])
            outcome["steps"] = [{"playKey": s.get("playKey"), "state": s.get("state"),
                                 **({"runStatus": s["runStatus"]} if s.get("runStatus") else {}),
                                 **({"reason": s["reason"]} if s.get("reason") else {})} for s in steps]
            refused = next((s for s in steps if s.get("reason") and s.get("state") != "started"), None)
            if any(s.get("state") == "existing_execution" for s in steps):
                outcome["outcome"] = "already_continued"
            elif outcome["started"]:
                outcome["outcome"] = "started"
            elif refused is not None:
                outcome["outcome"] = "not_started"
                outcome["reason"] = refused["reason"]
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


HANDBACK_AUDIT_ACTION = "objective.returned_to_member"


def return_objective_to_member(client: Any, org_id: str, objective_id: str, *, run_id: str, reason: str) -> None:
    """Stop unattended continuation and hand the objective back to a member (Nexus condition 4).

    The consent is removed, so no event or schedule continues it until a member confirms
    again; the objective itself stays as it is. Recorded with the run and the reason.
    """
    from app.services.objective_capability_composer import load_objective

    goal = load_objective(client, org_id, objective_id)
    if goal is None:
        return
    metrics = dict(goal.get("success_metrics") or {})
    consent = metrics.pop("continuation", None)
    if consent is not None:
        (client.table("goals").update({"success_metrics": metrics, "updated_at": datetime.now(UTC).isoformat()})
         .eq("id", objective_id).eq("org_id", org_id).execute())
    actor = str((consent or {}).get("actorId") or "system")
    from app.workflows.audit import write_audit_event

    write_audit_event(client, org_id, actor, HANDBACK_AUDIT_ACTION, "goal", objective_id,
                      {"runId": run_id, "reason": reason, "consentRevoked": consent is not None})
