"""Read-only coordination view of saved, workspace-bound objective revisions.

The portfolio never changes targets or grants execution authority. Saved progress
is a planning-time observation, not a fresh measurement or predicted outcome.
"""
from __future__ import annotations

import math
from typing import Any

from app.core.safe_dict import safe_normalize_stored_dict
from app.services.objective_capability_composer import GOAL_CATEGORY, _holds_confirmed_inputs, _revision_id, load_objective
from app.services.objective_execution_scope import active_environment_id, objective_environment_id


class PortfolioUnavailable(Exception):
    """The active workspace could not be established or changed during the read."""


def _finite(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _objective_entry(goal: dict[str, Any]) -> dict[str, Any]:
    metrics = goal["success_metrics"]
    contract = metrics["contract"]
    target = contract.get("target") or {}
    plan = goal["plan"]
    impact = plan.get("estimated_impact") or {}
    steps = plan.get("proposed_steps") or []
    observed = impact.get("verifiedProgress") or {}
    review_only = bool(metrics.get("promotion"))
    current, remaining = observed.get("current"), observed.get("remaining")
    target_value, direction = target.get("value"), contract.get("direction")
    verified = (not review_only and not contract.get("constraints") and observed.get("currentStatus") == "verified"
                and _finite(current) and _finite(remaining) and _finite(target_value)
                and direction in {"increase", "decrease"}
                and remaining == max(0, target_value-current if direction == "increase" else current-target_value))
    ready = [s["playKey"] for s in steps if s.get("status") == "ready" and s.get("movesPrimary")]
    prepared = _holds_confirmed_inputs(plan)
    scenario = safe_normalize_stored_dict(impact.get("scenarioIntelligence"))
    outages = scenario.get("providerOutages")
    assessed = isinstance(outages, list) and all(isinstance(c, dict) and isinstance(c.get("provider"), str) for c in outages)
    if review_only or not contract.get("definitionConfirmed"):
        next_review = "confirm_definition_or_scope"
    elif prepared:
        next_review = "review_confirmed_execution_inputs"
    elif contract.get("constraints"):
        next_review = "verify_audience_measurement"
    elif verified and remaining == 0:
        next_review = "target_met_at_last_planning"
    elif not ready:
        next_review = "resolve_capability_gaps"
    elif not verified:
        next_review = "measure_current_progress"
    else:
        next_review = "review_verified_shortfall"
    return {
        "objectiveId": goal["id"], "statement": goal.get("objective"), "department": goal.get("department"),
        "revisionId": _revision_id(plan), "metricKey": contract.get("metricKey"),
        "unit": contract.get("unit"), "direction": direction, "target": target_value,
        "period": target.get("period"), "audience": contract.get("constraints") or {},
        "definition": contract.get("definition"), "sourceSystem": contract.get("sourceSystem"),
        "verificationRecipe": contract.get("verificationRecipe"),
        "definitionConfirmed": bool(contract.get("definitionConfirmed")), "reviewOnly": review_only,
        "planningObservation": {"current": current, "remaining": remaining,
                                "plannedAt": impact.get("planned_at")} if verified else None,
        "readyPrimaryPlays": [] if review_only or prepared else ready,
        "confirmedInputsHeld": prepared,
        "scenarioAssessment": {
            "plannedAt": impact.get("planned_at"), "status": "partial" if scenario.get("untestedProviders") else "assessed",
            "criticalProviders": sorted({c["provider"] for c in outages if c.get("allPrimaryPathsLost") is True}),
        } if assessed and not review_only else None,
        "requiresApproval": any(a.get("approval") == "always" for a in plan.get("approval_gates") or []),
        "nextReview": next_review,
    }


def _alignment_conflicts(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flag only incompatible numeric bounds for the same confirmed measurement definition."""
    fields = ("metricKey", "period", "unit", "audience", "definition", "sourceSystem", "verificationRecipe")
    conflicts = []
    comparable = [e for e in entries if e["definitionConfirmed"] and not e["reviewOnly"]
                  and e["unit"] != "currency"  # targets do not yet specify a currency
                  and e["direction"] in {"increase", "decrease"} and _finite(e["target"])
                  and all(e.get(k) for k in fields if k != "audience")]
    for i, left in enumerate(comparable):
        for right in comparable[i+1:]:
            if left["direction"] == right["direction"] or any(left[k] != right[k] for k in fields):
                continue
            lower, upper = (left, right) if left["direction"] == "increase" else (right, left)
            if lower["target"] > upper["target"]:
                conflicts.append({"metricKey": lower["metricKey"], "period": lower["period"],
                                  "lowerBoundObjectiveId": lower["objectiveId"],
                                  "upperBoundObjectiveId": upper["objectiveId"],
                                  "lowerBound": lower["target"], "upperBound": upper["target"],
                                  "reason": "incompatible_target_bounds"})
    return conflicts


def strategic_portfolio(client: Any, org_id: str, environment_name: str, *,
                        after: str | None = None, limit: int = 20) -> dict[str, Any]:
    """Bounded keyset page. Shared Plays are possible coordination opportunities,
    not proof that execution or outcome credit can be shared.
    """
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("portfolio limit must be between 1 and 50")
    workspace = active_environment_id(client, org_id, environment_name)
    if not workspace:
        raise PortfolioUnavailable()
    query = (client.table("goals").select("id").eq("org_id", org_id)
             .eq("category", GOAL_CATEGORY).eq("status", "active")
             .eq("success_metrics->contract->>environmentId", workspace))
    if after:
        query = query.gt("id", after)
    rows = query.order("id").limit(limit + 1).execute().data or []
    entries = []
    shared: dict[str, list[str]] = {}
    critical: dict[str, list[str]] = {}
    for row in rows[:limit]:
        goal = load_objective(client, org_id, str(row["id"]))
        if (not goal or goal.get("org_id") != org_id or goal.get("status") != "active"
                or objective_environment_id(client, org_id, environment_name, goal) != workspace
                or not _revision_id(goal.get("plan"))):
            continue
        entry = _objective_entry(goal)
        entries.append(entry)
        if entry["definitionConfirmed"]:
            for play in set(entry["readyPrimaryPlays"]):
                shared.setdefault(play, []).append(entry["objectiveId"])
            for vendor in (entry["scenarioAssessment"] or {}).get("criticalProviders", []):
                critical.setdefault(vendor, []).append(entry["objectiveId"])
    if active_environment_id(client, org_id, environment_name) != workspace:
        raise PortfolioUnavailable()
    # A goal may be on different pages; don't imply the page is an exhaustive portfolio.
    return {
        "environmentId": workspace,
        "objectives": entries,
        "nextCursor": str(rows[limit - 1]["id"]) if len(rows) > limit else None,
        "coordinationCandidates": [{"playKey": key, "objectiveIds": ids}
                                   for key, ids in sorted(shared.items()) if len(ids) > 1],
        "alignmentConflicts": _alignment_conflicts(entries),
        "sharedCriticalProviderScenarios": [{"provider": vendor, "objectiveIds": ids}
                                           for vendor, ids in sorted(critical.items()) if len(ids) > 1],
        "decisionAuthority": "review_only",
        "scope": "current_page",
        "limitations": "Saved planning observations are not live metrics. Targets of different metrics are not additive. Shared Plays do not authorize combined execution or duplicate credit.",
    }
