"""Shared dated completion guard. No target invention or execution authority."""
from __future__ import annotations
from datetime import date, datetime, timezone
from decimal import Decimal
import re
from typing import Any
from app.outcome_packs.monetary import currency_code, finite_number
from app.services.objective_target_window import source_record_day


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def agreed_dated_target(contract: dict, workspace: str | None) -> tuple[date, date] | None:
    """Only the supported receipt-backed dated contribution contract."""
    target = _obj(contract.get("target"))
    window = _obj(target.get("window"))
    value = target.get("value")
    unit = contract.get("unit")
    if (not workspace or contract.get("environmentId") != workspace
            or contract.get("definitionConfirmed") is not True
            or contract.get("definitionSource") != "platform" or contract.get("constraints")
            or not contract.get("metricKey") or contract.get("direction") != "increase"
            or unit not in {"count", "currency"} or not finite_number(value) or value <= 0
            or (unit == "currency" and not currency_code(target.get("currency")))
            or window.get("kind") != "dated" or window.get("timezone") != "UTC"
            or ("period" in window and window["period"] != target.get("period"))
            or target.get("period") not in {"week", "month", "quarter", "year"}
            or (contract.get("targetConfirmationRequired") is True and not contract.get("targetConfirmation"))):
        return None
    start, end = source_record_day(window.get("start")), source_record_day(window.get("end"))
    if not start or not end or start > end or end == date.max or str(start) != window.get("start") or str(end) != window.get("end"):
        return None
    return start, end


def validated_dated_outcome(progress: dict | None, contract: dict, workspace: str, *,
                            objective_id: str, revision_id: str, now: datetime) -> dict | None:
    """Reject stale, foreign, malformed or logically inconsistent measurement packets."""
    dates = agreed_dated_target(contract, workspace)
    if not dates or now.utcoffset() is None or not isinstance(progress, dict):
        return None
    start, end = dates
    today = now.astimezone(timezone.utc).date()
    if today < start:
        return None
    target = _obj(contract.get("target"))
    outcome = _obj(progress.get("datedOutcome"))
    amount = target["value"]
    measured = outcome.get("measured")
    expected = float(Decimal(str(amount)) * min((today-start).days+1, (end-start).days+1) / ((end-start).days+1))
    if (not objective_id or not revision_id or progress.get("objectiveId") != objective_id
            or progress.get("revisionId") != revision_id or progress.get("metricKey") != contract.get("metricKey")
            or not finite_number(progress.get("target")) or progress.get("target") != amount or progress.get("period") != target.get("period")
            or progress.get("currentStatus") != "verified"
            or progress.get("measurementScope") != "receipted_objective_contribution"
            or outcome.get("basis") != "receipted_objective_contribution"
            or outcome.get("environmentId") != workspace or outcome.get("metricKey") != contract.get("metricKey")
            or outcome.get("windowStart") != str(start) or outcome.get("windowEnd") != str(end)
            or outcome.get("currency") != currency_code(target.get("currency"))
            or not all(finite_number(v) for v in (measured, outcome.get("expected"), outcome.get("target"), progress.get("current")))
            or measured < 0 or outcome["target"] != amount or progress["current"] != measured
            or outcome["expected"] != expected
            or type(outcome.get("evidenceCount")) is not int or outcome["evidenceCount"] <= 0
            or not isinstance(outcome.get("evidenceFingerprint"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", outcome["evidenceFingerprint"])):
        return None
    status = "met" if measured >= amount else "missed" if today > end else "behind" if measured < expected else "on_pace"
    return outcome if outcome.get("status") == status else None


def dated_completion_lifecycle(goal: dict, progress: dict | None, *, now: datetime) -> dict | None:
    """Read-only status used by scheduling and manual dispatch, with no implied success."""
    contract = _obj(_obj(goal.get("success_metrics")).get("contract"))
    target = _obj(contract.get("target"))
    window = _obj(target.get("window"))
    if not window:
        return None
    plan = _obj(goal.get("plan"))
    result = {"executionAuthorized": False, "targetChangedAutomatically": False,
              "revisionId": plan.get("id"), "window": window}
    workspace = contract.get("environmentId")
    dates = agreed_dated_target(contract, workspace)
    if not dates or now.utcoffset() is None:
        return {**result, "status": "target_not_established" if not finite_number(target.get("value"))
                else "target_confirmation_or_scope_required"}
    start, end = dates
    today = now.astimezone(timezone.utc).date()
    outcome = validated_dated_outcome(progress, contract, workspace,
        objective_id=goal.get("id"), revision_id=plan.get("id"), now=now)
    if today < start:
        status = "confirmed_not_started"
    elif today > end:
        prior = _obj(_obj(plan.get("estimated_impact")).get("datedVerdict"))
        if outcome and outcome["status"] == "met":
            status = "window_closed_target_met"
        elif (not outcome and prior.get("verdict") == "succeeded"
              and prior.get("scope") == "receipted_objective_contribution"
              and prior.get("window") == window and prior.get("target") == target.get("value")
              and prior.get("currency") == target.get("currency")
              and isinstance(prior.get("evidenceFingerprint"), str)
              and re.fullmatch(r"[a-f0-9]{64}", prior["evidenceFingerprint"])):
            status = "window_closed_prior_verified_target_met"
        else:
            status = "window_closed_review_required"
    elif not outcome:
        status = "monitoring_evidence_unavailable"
    else:
        status = {"met": "verified_target_met", "behind": "verified_behind_pace", "on_pace": "verified_on_pace"}[outcome["status"]]
    return {**result, "status": status,
            "evidenceFingerprint": outcome.get("evidenceFingerprint") if outcome else None}


CLOSED_OR_MET = frozenset({"verified_target_met", "window_closed_target_met",
                            "window_closed_prior_verified_target_met", "window_closed_review_required"})
