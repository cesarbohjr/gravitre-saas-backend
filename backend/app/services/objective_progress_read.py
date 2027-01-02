"""Governed Objective progress read shared by the Goals route and the assistant tool.

One authorization gate serves both callers, so chat, Voice and the Goals page
can't disagree about which Objectives a workspace may read.

The assistant result is bound to the turn that read it. It is never cached,
and ``progress_read_is_current`` rejects it in any other turn or conversation,
so a spoken answer can't reuse an earlier turn's numbers. These result
states stay separate and are never summed:

* ``attributedToObjective``: verified in the source system and credited
  through a same-run durable receipt;
* ``actionsAwaitingVerification``: actions with a required measurement still due
  (``measurementsAwaitingVerification`` counts those measurements);
* ``measurementsClosedWithoutCredit``: decided with no credit, final;
* ``verifiedWithoutReceipt``: verified movement without a same-run receipt,
  never credited to this Objective.

``current`` is the independently measured business metric, which is not
attributed to the Objective.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from app.core.asked_once import asked_once

logger = logging.getLogger(__name__)

NOT_FOUND = "objective_not_found"
MEASUREMENT_UNAVAILABLE = "measurement_unavailable"
ACTOR_NOT_AUTHORIZED = "actor_not_authorized"
NO_CURRENT_TURN = "no_current_turn"

_REFUSALS = {
    NOT_FOUND: "That Objective isn't available in this workspace.",
    MEASUREMENT_UNAVAILABLE: "Progress for a promoted Objective can't be measured yet.",
    ACTOR_NOT_AUTHORIZED: "Objective progress needs a signed-in member of this organization.",
    NO_CURRENT_TURN: "Objective progress can only be read inside the current conversation turn.",
}

RESULT_STATES = {
    "attributedToObjective": "Verified in the source system and credited to this Objective by a same-run receipt.",
    "actionsAwaitingVerification": "Actions with at least one required measurement not decided yet. Not a result.",
    "measurementsAwaitingVerification": "Required measurements of those actions not decided yet.",
    "measurementsClosedWithoutCredit": "Measurements decided with no credit: failed, inconclusive, or already claimed by another action. Final, not pending.",
    "verifiedWithoutReceipt": "Verified movement without a same-run receipt. Not credited to this Objective.",
    "current": "Independently measured business metric. Not attributed to this Objective.",
}

_LIST_LIMIT = 10
_MATCH_LIMIT = 100  # Of goals made from a briefing, when one is looked up by its name.
BRIEFING_RULE = (
    "countedFromBriefing.text is the whole result. Say it as it is: a count so far isn't a final one, 'couldn't be told' is not a no, "
    "and a count doesn't say why it happened or that this goal caused it. Reading it starts and approves nothing."
)


class ObjectiveReadRefused(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _uuid(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError):
        return None


def authorize_objective_read(
    client: Any, org_id: str, environment_name: str, objective_id: str,
) -> dict[str, Any]:
    """Return the Objective if this workspace may read its progress; otherwise raise."""
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_execution_scope import objective_environment_id

    goal = load_objective(client, org_id, objective_id)
    metrics = (goal or {}).get("success_metrics") or {}
    if not goal or (
        ((metrics.get("contract") or {}).get("environmentId") or metrics.get("promotion"))
        and not objective_environment_id(client, org_id, environment_name, goal)
    ):
        raise ObjectiveReadRefused(NOT_FOUND)
    if isinstance(metrics.get("promotion"), dict):
        raise ObjectiveReadRefused(MEASUREMENT_UNAVAILABLE)
    return goal


def read_objective_progress(
    client: Any, org_id: str, environment_name: str, objective_id: str, viewer_id: str | None = None,
) -> dict[str, Any]:
    from app.services.objective_capability_composer import objective_progress

    goal = authorize_objective_read(client, org_id, environment_name, objective_id)
    progress = objective_progress(client, org_id, objective_id)
    if progress is None:
        raise ObjectiveReadRefused(NOT_FOUND)
    # The REST and assistant (including Voice) read the same authoritative
    # objective measurement. Supporting workspace metrics are not its value.
    restricted = bool(progress.get("targetWindow") or progress.get("measurementScope") == "workspace_aggregate_not_audience")
    progress["primaryMeasurement"] = {
        "value": progress.get("current"), "status": progress.get("currentStatus"),
        "currency": progress.get("currentCurrency"), "scope": progress.get("measurementScope"),
        "window": progress.get("targetWindow"),
        "supportingMetricsAreTargetEvidence": not restricted,
        "executionAuthorized": False,
    }
    if restricted:
        progress["truthRule"] = (
            "Use current/currentStatus and primaryMeasurement for this objective. "
            "Supporting rolling workspace metrics are context only, not evidence of this target. "
            "Unknown is never zero. A progress read grants no execution or approval authority."
        )
    if ((goal.get("success_metrics") or {}).get("contract") or {}).get("environmentId"):
        from app.services.objective_run_readback import linked_progress

        progress.update(linked_progress(client, org_id, environment_name, goal, viewer_id))
        if progress["attributionStatus"] == "available" and (
            progress.get("verifiedWithoutReceipt") or progress.get("attributionUnavailable")
        ):
            progress["attributionStatus"] = "partial"
    confirmed = _confirmed_input(goal, progress)
    if confirmed:
        progress["confirmedInput"] = confirmed
    # Offer only currently eligible choices. A failed optional discovery
    # must never change the persisted progress or its read authorization.
    from app.config import get_settings
    settings = get_settings()
    if (getattr(settings, "app_env", None) in {"dev", "test"} and not progress.get("researchLifecycle")
            and progress.get("revisionId") and progress["revisionId"] == (goal.get("plan") or {}).get("id")):
        from app.services.objective_member_selection import selection_options
        try:
            options, _ = selection_options(client, settings, org_id, environment_name, goal)
        except Exception:
            options = {}
        if options:
            progress["singlePlayDecisions"] = options
    return progress


def _confirmed_input(goal: dict[str, Any], progress: dict[str, Any]) -> dict[str, Any] | None:
    """The record and values a person confirmed for the plan shown, so they can check them before starting it."""
    plan = goal.get("plan") or {}
    impact = plan.get("estimated_impact")
    binding = impact.get("capabilityInputBinding") if isinstance(impact, dict) else None
    if not isinstance(binding, dict) or not plan.get("id") or progress.get("revisionId") != plan["id"]:
        return None
    record, status = binding.get("record_id"), binding.get("target_status")
    if record is None or status is None:
        return None
    return {"playKey": (binding.get("scope") or {}).get("play_key"), "action": binding.get("action"), "ticketId": record, "status": status}


def _require_member(client: Any, org_id: str, actor_id: str | None) -> None:
    if not _uuid(actor_id):
        raise ObjectiveReadRefused(ACTOR_NOT_AUTHORIZED)
    rows = (
        client.table("organization_members").select("user_id").eq("org_id", org_id)
        .eq("user_id", str(actor_id)).limit(1).execute().data
        or []
    )
    if not rows:
        raise ObjectiveReadRefused(ACTOR_NOT_AUTHORIZED)


def _readable_objectives(client: Any, org_id: str, environment_name: str) -> list[dict[str, Any]]:
    from app.services.objective_capability_composer import GOAL_CATEGORY

    rows = (
        client.table("goals").select("id,objective,status").eq("org_id", org_id)
        .eq("category", GOAL_CATEGORY).order("created_at", desc=True).limit(_LIST_LIMIT * 3).execute().data
        or []
    )
    listed: list[dict[str, Any]] = []
    for row in rows:
        try:
            authorize_objective_read(client, org_id, environment_name, str(row.get("id")))
        except ObjectiveReadRefused:
            continue
        listed.append({"objectiveId": row.get("id"), "statement": row.get("objective"), "status": row.get("status")})
        if len(listed) == _LIST_LIMIT:
            break
    return listed


def _listed_to_read(client: Any, org_id: str, environment_name: str, *, to_match: bool) -> dict[str, Any]:
    """These goals, and those made from a business briefing, which have a count of their own and no plan that could be started.
    Each kind has its own limit, so neither crowds out the other. ``listCut``: there may be more, so a name can't be told to be the only one."""
    from app.services.briefing_goals import tied_goals

    listed, limit, tied = _readable_objectives(client, org_id, environment_name), _MATCH_LIMIT if to_match else _LIST_LIMIT, None
    have = {str(goal["objectiveId"]) for goal in listed}
    try:
        tied = tied_goals(client, org_id, limit)
    except Exception as exc:  # noqa: BLE001 - the other goals can still be listed
        logger.warning("briefing_goals_not_listed org_id=%s error_type=%s", org_id, type(exc).__name__)
    return {"objectives": listed + [{"objectiveId": g["id"], "statement": g["objective"], "status": g["status"]} for g in tied or [] if str(g["id"]) not in have],
            "listCut": len(listed) >= _LIST_LIMIT or tied is None or len(tied) >= limit}


def _counted_from_briefing(client: Any, org_id: str, objective_id: str) -> dict[str, Any] | None:
    from app.services.briefing_goals import told_goal

    told = told_goal(client, org_id, objective_id)
    return {**told, "truthRule": BRIEFING_RULE} if told else None


def _latest_run(progress: dict[str, Any]) -> dict[str, Any]:
    """The newest run the Goals page links, so chat and Voice name the same one.

    Left out when some runs could not be linked: the newest one may be among them.
    """
    links = progress.get("linkedRecords") or {}
    runs = links.get("runs") or []
    if links.get("status") != "available" or progress.get("attributionStatus") != "available" or not runs:
        return {}
    return {"latestRun": {**{key: runs[0].get(key) for key in ("runId", "status", "approvalStatus")},
                          **{key: runs[0][key] for key in ("stage", "stopReason") if runs[0].get(key)}}}


def assistant_objective_progress(
    client: Any,
    *,
    org_id: str,
    environment_name: str,
    actor_id: str | None,
    conversation_id: str | None,
    turn_id: str | None,
    objective_id: str | None,
    to_match: bool = False,
) -> dict[str, Any]:
    """Read-only assistant tool body. Refusals come back as ``{"error", "refusal"}``. ``to_match``: the list is to find one by name, not to show."""
    turn = str(turn_id or "").strip()
    scope = {
        "environment": environment_name,
        "conversationId": str(conversation_id or "") or None,
        "turnId": turn or None,
        "readAt": datetime.now(timezone.utc).isoformat(),
        "cached": False,
    }
    try:
        if not turn:
            raise ObjectiveReadRefused(NO_CURRENT_TURN)
        _require_member(client, org_id, actor_id)
        objective = str(objective_id or "").strip()
        with asked_once():  # As the Goal page reads it. Each use of this tool starts over.
            if not objective:
                return {**_listed_to_read(client, org_id, environment_name, to_match=to_match), "scope": scope}
            if not _uuid(objective):
                # Model-supplied text never reaches the query as an id.
                raise ObjectiveReadRefused(NOT_FOUND)
            try:
                progress = read_objective_progress(client, org_id, environment_name, objective)
            except ObjectiveReadRefused as refused:
                if refused.code != NOT_FOUND or not (counted := _counted_from_briefing(client, org_id, objective)):
                    raise
                return {**counted, "scope": scope}
    except ObjectiveReadRefused as refused:
        return {"error": _REFUSALS[refused.code], "refusal": refused.code, "scope": scope}
    history = progress.get("planHistory") or []
    explanation = history[0].get("explanation") if history else None
    return {
        "objectiveId": progress["objectiveId"],
        **({"planRevisionExplanation": explanation} if explanation else {}),
        "statement": progress["statement"],
        "status": progress["status"],
        "metricKey": progress["metricKey"],
        "target": progress["target"],
        "period": progress["period"],
        "current": progress["current"],
        "currentStatus": progress["currentStatus"],
        "measurementScope": progress.get("measurementScope"),
        "primaryMeasurement": progress["primaryMeasurement"],
        **{key: progress[key] for key in ("targetWindow", "supportingMetricScope", "currentCurrency",
             "targetCurrency", "attributedCurrencies", "attributionUnavailable", "datedOutcome", "datedVerdict", "researchLifecycle", "interventionReview") if key in progress},
        **({"completionLifecycle": {k: v for k, v in progress["completionLifecycle"].items()
             if k in {"status", "window", "evidenceFingerprint", "executionAuthorized", "targetChangedAutomatically",
                      "currentEvidenceUnavailable", "priorEvidenceFingerprint"}}}
           if isinstance(progress.get("completionLifecycle"), dict) else {}),
        "remaining": progress["remaining"],
        "metrics": progress["metrics"],
        "attributedToObjective": progress["attributedToObjective"],
        **{k: progress[k] for k in ("attributedCurrencies", "attributionUnavailable", "currentCurrency", "targetCurrency") if k in progress},
        "actionsAwaitingVerification": progress["actionsAwaitingVerification"],
        "measurementsAwaitingVerification": progress["measurementsAwaitingVerification"],
        "measurementsClosedWithoutCredit": progress["measurementsClosedWithoutCredit"],
        "verifiedWithoutReceipt": progress["verifiedWithoutReceipt"],
        **_latest_run(progress),
        "resultStates": RESULT_STATES,
        "truthRule": progress["truthRule"],
        "scope": scope,
    }


def progress_read_is_current(
    result: Any, *, conversation_id: str | None, turn_id: str | None,
) -> bool:
    """True only for a successful read made in exactly this conversation turn."""
    if not isinstance(result, dict) or result.get("error") or "objectiveId" not in result:
        return False
    scope = result.get("scope") if isinstance(result.get("scope"), dict) else {}
    turn = str(turn_id or "").strip()
    return bool(turn) and scope.get("turnId") == turn and scope.get("conversationId") == (str(conversation_id or "") or None)
