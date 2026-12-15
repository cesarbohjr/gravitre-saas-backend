"""Reduce only complete, corroborated source reads into an advisory target."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re

from app.services.objective_comparable_windows import Slice, compare_windows
from app.services.objective_target_proposal import propose_recovery_target

# Data contracts for metric recipes, not separate planning or execution flows.
# Unsupported recipes report unknown until their dated basis and units are declared.
BASIS = {
    ("crm-deal-progress", "won_revenue"): {
        "closed_on": "closedate", "amount": "amount", "currency": "currency",
        "state": "stage_outcome", "contributing": "won", "noncontributing": {"open", "lost"},
    },
}


def _day(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value)
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return ts.astimezone(timezone.utc).date() if ts.utcoffset() is not None else None
    except ValueError:
        return None


def comparison_advisory(older: Slice, latest: Slice) -> dict | None:
    """Separate independently observed change from a governed execution offer."""
    result = compare_windows(older, latest)
    if result["status"] != "observed" or result["direction"] == "flat":
        return None
    return {
        "kind": "observed_metric_change",
        "state": "recommendation_only",
        "metricKey": latest.metric,
        "sourceSystem": latest.source,
        "measurementRecipe": latest.method,
        "unit": latest.unit,
        "earlier": {"start": older.start.isoformat(), "endExclusive": older.end_exclusive.isoformat(),
                    "value": result["earlier"]},
        "latest": {"start": latest.start.isoformat(), "endExclusive": latest.end_exclusive.isoformat(),
                   "value": result["later"]},
        "direction": result["direction"],
        "nextStep": "Review which underlying records contributed to the change before choosing an action.",
        "notCausal": True,
    }


def verified_baseline_proposal(*, source, observations, complete, scope, connector, contract, as_of):
    def unknown(reason):
        return {"status": "unknown", "reason": reason}
    if complete is not True or not observations:
        return unknown("source_census_incomplete")
    if not scope or not connector:
        return unknown("source_scope_unverified")
    metric = contract.get("metricKey")
    measurement = contract.get("measurement") or {}
    recipe = measurement.get("recipe")
    shape = BASIS.get((recipe, metric))
    if (not shape or source.get("recipe") != recipe or source.get("metricKey") != metric
            or not source.get("system") or source.get("system") != measurement.get("sourceSystem")):
        return unknown("dated_metric_source_not_registered")
    target = contract.get("target") or {}
    dates = target.get("window") or {}
    first, last = _day(dates.get("start")), _day(dates.get("end"))
    if not first or not last or last < first or first < as_of:
        return unknown("comparable_target_window_missing")
    span = last - first + timedelta(days=1)
    if not 0 < span.days <= 366:
        return unknown("comparable_target_window_missing")
    split = as_of - span
    older_start = split - span
    totals = [Decimal(0), Decimal(0)]
    refs = [[], []]
    amounts_currency = set()
    seen = set()
    for item in observations:
        record_id, routed_connector, evidence = item["record"], item["connector"], item["evidence"]
        if (routed_connector != connector or not record_id or record_id in seen
                or evidence.get("record_id") != record_id or evidence.get("system") != source["system"]
                or evidence.get("record_type") != source.get("recordType")):
            return unknown("record_or_connector_scope_unverified")
        seen.add(record_id)
        state = evidence.get(shape["state"])
        if isinstance(state, str) and state in shape["noncontributing"]:
            continue
        if state != shape["contributing"] or item["decision"] != "success":
            return unknown("record_measurement_unverified")
        closed = _day(evidence.get(shape["closed_on"]))
        if closed is None or closed > as_of:
            return unknown("record_date_unverified")
        if not older_start <= closed < as_of:
            continue
        unit = evidence.get(shape["currency"])
        try:
            amount = Decimal(str(evidence.get(shape["amount"])))
            verified = Decimal(str(item["value"]))
        except (InvalidOperation, ValueError, TypeError):
            return unknown("record_measurement_unverified")
        if not amount.is_finite() or not verified.is_finite() or amount != verified or abs(amount) > Decimal("1000000000000000"):
            return unknown("record_measurement_unverified")
        if not isinstance(unit, str) or not re.fullmatch("[A-Z]{3}", unit):
            return unknown("currency_unverified")
        amounts_currency.add(unit)
        bucket = 0 if closed < split else 1
        totals[bucket] += amount
        # In-memory fingerprints of corroborated reads, not fabricated durable receipts.
        payload = json.dumps([scope,connector,record_id,closed.isoformat(),str(amount),unit], separators=(",",":"))
        refs[bucket].append(sha256(payload.encode()).hexdigest())

    if len(amounts_currency) != 1 or not all(refs):
        return unknown("two_comparable_observed_windows_required")
    currency = next(iter(amounts_currency))
    base = dict(source=source["system"],scope=scope,metric=metric,method=recipe,unit=currency,
                complete=True,denominator=Decimal(1))
    older = Slice(**base,start=older_start,end_exclusive=split,numerator=totals[0],receipt_ids=tuple(refs[0]))
    baseline = Slice(**base,start=split,end_exclusive=as_of,numerator=totals[1],receipt_ids=tuple(refs[1]))
    proposal = propose_recovery_target(older, baseline, scope=scope, metric=metric, measurement=recipe,
        direction=str(contract.get("direction") or ""), target_start=first,
        target_end_exclusive=last+timedelta(days=1), as_of=as_of)
    comparative = comparison_advisory(older, baseline)
    if proposal.get("status") != "proposal":
        return {**proposal, **({"observedChange": comparative} if comparative else {})}

    def public_window(window):
        value = Decimal(window["numerator"]) / Decimal(window["denominator"])
        return {"value":str(value), "start":window["start"], "endExclusive":window["endExclusive"],
                "verifiedRecordCount":len(window["readReceiptIds"])}
    return {
        "status":"proposal", "method":proposal["method"], "metricKey":metric, "currency":currency,
        "sourceSystem":source["system"], "measurementRecipe":recipe,
        "baseline":public_window(proposal["baseline"]),
        "target":public_window(proposal["target"]),
        "referencePeriod":{"start":proposal["target"]["evidenceStart"],
                           "endExclusive":proposal["target"]["evidenceEndExclusive"]},
        "requiresConfirmation":True,"notAForecast":True,
        **({"observedChange": comparative} if comparative else {}),
    }
