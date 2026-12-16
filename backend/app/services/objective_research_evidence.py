"""Bounded, advisory source research for a dated objective.

Source observations are not execution receipts, causal attribution, or a
confirmed target. The same recipe evaluates measurement and research.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from app.outcome_packs.monetary import currency_code, finite_number
from app.services.objective_target_window import source_record_day

MAX_RECORDS = 20


def requires_research_confirmation(research: Any) -> bool:
    """Both a proposal and an unresolved qualified research result withhold dispatch."""
    return isinstance(research, dict) and research.get("status") in ("proposal", "unknown")


def _unknown(reason: str) -> dict:
    return {"status": "unknown", "reason": reason, "requiresConfirmation": True,
            "executionAuthorized": False}


def _digest(payload: Any) -> str:
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def qualification_enabled(settings: Any, org: str, workspace: str, environment: str) -> bool:
    """Explicit disposable test scope only: never enable research in production."""
    try:
        if (getattr(settings, "objective_source_research_qualification_enabled", False) is not True
                or settings.app_env != "test" or environment not in {"synthetic", "staging"}
                or org != settings.objective_source_research_org_id
                or workspace != settings.objective_source_research_environment_id
                or str(UUID(org)) != org or str(UUID(workspace)) != workspace):
            return False
        url = urlsplit(settings.supabase_url)
        return bool(url.scheme == "http" and url.hostname in {"127.0.0.1", "::1"}
                    and url.port and url.username is None and url.password is None
                    and url.path in {"", "/"} and not url.query and not url.fragment)
    except (AttributeError, TypeError, ValueError):
        return False


def complete_census(data: Any) -> list[dict] | None:
    """Only an explicitly complete, internally consistent provider census."""
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return None
    rows = data["results"]
    if len(rows) > MAX_RECORDS or any(not isinstance(row, dict) for row in rows):
        return None
    coverage = data.get("coverage")
    if (not isinstance(coverage, dict) or coverage.get("complete") is not True
            or type(data.get("total")) is not int or data["total"] != len(rows)
            or type(coverage.get("returned")) is not int or coverage["returned"] != len(rows)
            or data.get("truncated") is not False
            or any(data.get(k) is not None for k in ("next", "next_cursor", "nextCursor"))
            or any(k in data and data[k] is not False for k in ("has_more", "hasMore"))
            or (data.get("paging") is not None and data["paging"] != {})):
        return None
    if type(coverage.get("total_reported")) is not int or coverage["total_reported"] != len(rows):
        return None
    if "truncated" in coverage and coverage["truncated"] is not False:
        return None
    return rows


@dataclass(frozen=True)
class Observation:
    record_id: str
    connector_id: str
    account: str
    state: str
    decision: str
    day: str | None
    amount: Any
    currency: str | None


def recovery_proposal(*, contract: dict, org: str, workspace: str, connector: str,
                      account: str, recipe: str, source: str, observations: list[Observation],
                      complete: bool, as_of: date) -> dict:
    """Compare two complete, equal-duration historical windows.

    A proposed level merely recovers a previously observed sales level. It
    is not a prediction or proof that a Play caused historical revenue.
    """
    target = contract.get("target") or {}
    window = target.get("window") or {}
    if (contract.get("metricKey") != "won_revenue" or contract.get("unit") != "currency"
            or contract.get("direction") != "increase" or contract.get("constraints")
            or contract.get("definitionSource") != "platform" or contract.get("environmentId") not in (None, workspace)
            or contract.get("sourceSystem") != source or contract.get("verificationRecipe") != recipe
            or (contract.get("baseline") or {}).get("environmentId") not in (None, workspace)):
        return _unknown("unsupported_or_changed_measurement_contract")
    if target.get("value") is not None or target.get("requested") is not None or target.get("relative"):
        return _unknown("target_already_specified")
    if not all((org, workspace, connector, account, recipe, source)):
        return _unknown("source_scope_unverified")
    if complete is not True or not observations or len(observations) > MAX_RECORDS:
        return _unknown("source_census_incomplete")
    start, end = source_record_day(window.get("start")), source_record_day(window.get("end"))
    if (window.get("kind") != "dated" or window.get("timezone") != "UTC"
            or start is None or end is None or str(start) != window.get("start")
            or str(end) != window.get("end") or not as_of <= start <= end
            or end == date.max):
        return _unknown("future_calendar_window_required")
    span = end - start + timedelta(days=1)
    if span.days > 366:
        return _unknown("window_too_large")
    try:
        split, older_start = as_of - span, as_of - 2 * span
    except OverflowError:
        return _unknown("window_out_of_range")
    totals = [Decimal(0), Decimal(0)]
    proof = [[], []]
    currencies, seen = set(), set()
    for obs in observations:
        if (not obs.record_id or obs.record_id in seen or obs.connector_id != connector
                or obs.account != account):
            return _unknown("record_or_account_scope_unverified")
        seen.add(obs.record_id)
        if obs.state in {"open", "lost"}:
            if obs.decision == "success":
                return _unknown("contradictory_recipe_state")
            continue
        if obs.state != "won" or obs.decision != "success":
            return _unknown("record_measurement_unverified")
        day = source_record_day(obs.day)
        if day is None or day > as_of:
            return _unknown("business_date_unverified")
        code = currency_code(obs.currency)
        if not finite_number(obs.amount):
            return _unknown("record_measurement_unverified")
        try:
            amount = Decimal(str(obs.amount))
        except (InvalidOperation, ValueError, TypeError):
            return _unknown("record_measurement_unverified")
        if not code or not amount.is_finite() or amount < 0 or amount > Decimal("1000000000000000"):
            return _unknown("currency_or_amount_unverified")
        if older_start <= day < as_of:
            bucket = int(day >= split)
            currencies.add(code)
            totals[bucket] += amount
            proof[bucket].append(_digest([org, workspace, connector, account, obs.record_id, str(day), str(amount), code]))
    if len(currencies) != 1 or not all(proof):
        return _unknown("two_comparable_same_currency_windows_required")
    currency = next(iter(currencies))
    if target.get("currency") and currency != currency_code(target["currency"]):
        return _unknown("target_currency_mismatch")
    baseline = {"value": str(totals[1]), "start": str(split), "endExclusive": str(as_of),
                "observedRecordCount": len(proof[1])}
    prior = {"value": str(totals[0]), "start": str(older_start), "endExclusive": str(split),
             "observedRecordCount": len(proof[0])}
    provenance = _digest([org, workspace, connector, account, recipe, source, window, prior, baseline,
                          sorted(proof[0]), sorted(proof[1])])
    common = {"metricKey": "won_revenue", "currency": currency, "sourceSystem": source,
              "measurementRecipe": recipe, "environmentId": workspace,
              "baseline": baseline, "referencePeriod": prior, "evidenceFingerprint": provenance,
              "basis": "complete_observed_crm_census_not_objective_attribution",
              "requiresConfirmation": True, "executionAuthorized": False, "notAForecast": True}
    if totals[0] <= totals[1] or totals[0] <= 0:
        return {**common, "status": "unknown", "reason": "no_previously_observed_better_level"}
    return {**common, "status": "proposal", "method": "recover_previously_observed_level",
            "target": {"value": str(totals[0]), "start": str(start), "endExclusive": str(end + timedelta(days=1))}}


def strategic_candidates(research: dict, plan: dict) -> list[dict]:
    """Identify already eligible routes, without changing rank or granting consent."""
    if research.get("status") != "proposal":
        return []
    source = research.get("sourceSystem")
    return [{"playKey": step["playKey"], "requiresNormalGovernance": True,
             "executionAuthorized": False}
            for step in plan.get("steps", [])
            if step.get("playKey") and step.get("status") == "ready"
            and step.get("movesPrimary") is True
            and source in (step.get("capabilityVendors") or {}).values()]

