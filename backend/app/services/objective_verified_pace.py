"""Dated target evidence from the existing canonical receipt-backed join.

This module grants no execution authority and never treats advisory targets,
rolling metrics or provider acceptance as achieved business outcomes.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from app.core.asked_once import asked_again
from app.outcome_packs.monetary import currency_code, finite_number
from app.outcome_packs.registry import get_recipe, metric_definition
from app.services.objective_target_window import source_record_day
from app.services.objective_strategic_intelligence import _digest


def scoped_target_pace(client: Any, org_id: str, goal: dict, environment: str,
                       workspace: str, rows: list[dict], now: datetime) -> dict | None:
    from app.services.objective_performance_intelligence import qualified_objective_decisions, PerformanceUnavailable
    from app.services.objective_execution_scope import objective_environment_id
    from app.services.objective_capability_composer import load_objective, _revision_id

    contract = (goal.get("success_metrics") or {}).get("contract") or {}
    target = contract.get("target") or {}
    window = target.get("window") or {}
    metric, unit = contract.get("metricKey"), contract.get("unit")
    value = target.get("value")
    currency = currency_code(target.get("currency"))
    definition = metric_definition(metric) if isinstance(metric, str) else None
    if (not goal.get("id") or goal.get("org_id") != org_id or goal.get("status") != "active"
            or contract.get("environmentId") != workspace or contract.get("constraints")
            or not contract.get("definitionConfirmed") or contract.get("definitionSource") != "platform"
            or (goal.get("success_metrics") or {}).get("promotion")
            or not definition or definition.get("aggregation") not in {"count", "sum"}
            or definition.get("unit") != unit or unit not in {"count", "currency"}
            or contract.get("direction") != "increase" or not finite_number(value) or value <= 0
            or (unit == "currency" and currency is None)
            or window.get("kind") != "dated" or window.get("timezone") != "UTC"
            or now.utcoffset() is None or not _revision_id(goal.get("plan"))):
        return None
    # An explicitly research-confirmed target was established against one
    # registered system of record. Never treat a separately verified effect
    # from a different recipe/accounting source as progress on that contract.
    confirmed_source = None
    if "targetConfirmation" in contract or "targetConfirmation" in ((goal.get("plan") or {}).get("estimated_impact") or {}):
        from app.services.objective_research_confirmation import execution_blocker

        source_recipe = get_recipe(str(contract.get("verificationRecipe") or ""))
        if (execution_blocker(goal, _revision_id(goal.get("plan"))) or not source_recipe
                or source_recipe[1].source_system != contract.get("sourceSystem")):
            return None
        confirmed_source = (source_recipe[1].key, source_recipe[1].source_system)
    start, end = source_record_day(window.get("start")), source_record_day(window.get("end"))
    today = now.astimezone(timezone.utc).date()
    if (start is None or end is None or str(start) != window.get("start") or str(end) != window.get("end")
            or start > end or today < start or end == date.max):
        return None
    if objective_environment_id(client, org_id, environment, goal) != workspace:
        return None
    candidates = [r for r in rows if isinstance(r.get("metadata"), dict)
                  and r["metadata"].get("metric_key") == metric]
    try:
        decisions, excluded = qualified_objective_decisions(
            client, org_id, environment, workspace, {goal["id"]}, candidates,
            datetime.min.replace(tzinfo=timezone.utc), now)
        if any(n for reason, n in excluded.items() if reason != "assisted_success_not_counted"):
            return None
        # Current mutable qualification rules are not a versioned target contract.
        overrides = (client.table("org_metric_definitions").select("org_id,metric_key")
                     .eq("org_id", org_id).eq("metric_key", metric).limit(1).execute().data or [])
        if overrides:
            return None
    except (PerformanceUnavailable, ValueError, RuntimeError):
        return None
    selected = []
    for decision in decisions:
        recipe_key = decision.get("recipeKey")
        if confirmed_source and (recipe_key, str(decision.get("authorityAction") or "").split(".", 1)[0]) != confirmed_source:
            return None  # ambiguous cross-source evidence for a source-confirmed target
        recipe = get_recipe(recipe_key) if isinstance(recipe_key, str) else None
        matching = [c for c in recipe[1].contributions if c.metric_key == metric and c.effective_date_field] if recipe else []
        if len(matching) != 1:
            return None  # no unambiguous registered business-date measurement for this source
        contribution = matching[0]
        if contribution.effective_date_actions and decision.get("authorityAction") not in contribution.effective_date_actions:
            continue  # existing-record updates cannot establish a new creation date
        day = source_record_day(decision.get("businessEffectiveDate"))
        read_day = source_record_day(decision.get("measuredAt"))
        acted_day = source_record_day(decision.get("actionedAt"))
        if not day or not read_day or not acted_day or day > read_day:
            return None
        if day < acted_day:
            continue  # already achieved before this action; no objective contribution credit
        if day < start or day > min(end, today):
            continue
        if unit == "currency" and decision.get("currency") != currency:
            return None
        if decision["won"] and (not finite_number(decision.get("delta")) or decision["delta"] < 0):
            return None
        selected.append(decision)
    if not selected:
        return None  # zero is not a substitute for missing evidence
    measured = sum((Decimal(str(d["delta"])) for d in selected if d["won"]), Decimal(0))
    amount = Decimal(str(value))
    expected = amount * min((today-start).days+1, (end-start).days+1) / ((end-start).days+1)
    status = "met" if measured >= amount else "missed" if today > end else "behind" if measured < expected else "on_pace"
    evidence = sorted([d["receiptId"], d["resultId"], d["businessEffectiveDate"], d["won"], d["delta"]] for d in selected)
    if not finite_number(float(measured)):
        return None
    # Fence the read against changed objectives and replaced workspaces.
    with asked_again():
        fresh = load_objective(client, org_id, goal["id"])
        if (not fresh or fresh.get("status") != "active"
                or fresh.get("success_metrics") != goal.get("success_metrics")
                or _revision_id(fresh.get("plan")) != _revision_id(goal.get("plan"))
                or objective_environment_id(client, org_id, environment, fresh) != workspace):
            return None
    return {"metricKey": metric, "environmentId": workspace,
            "basis": "receipted_objective_contribution", "status": status,
            "measured": float(measured), "expected": float(expected), "target": float(amount),
            "currency": currency, "windowStart": str(start), "windowEnd": str(end),
            "evidenceFingerprint": _digest([workspace, goal["id"], metric, currency, window, value, evidence]),
            "evidenceCount": len(selected),
            "failedPlayKeys": sorted({d["playKey"] for d in selected if not d["won"]}),
            "successfulPlayKeys": sorted({d["playKey"] for d in selected if d["won"]}),
            "failedResultIds": {key: sorted(d["resultId"] for d in selected if d["playKey"] == key and not d["won"])
                                for key in sorted({d["playKey"] for d in selected if not d["won"]})},
            "evidenceRefs": [{"receiptId": d["receiptId"], "resultId": d["resultId"]} for d in selected]}

