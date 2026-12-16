"""Conservative proposed recovery targets, not an execution decision or forecast."""
from datetime import date
from fractions import Fraction
from app.services.objective_comparable_windows import Slice, compare_windows


def propose_recovery_target(
    older: Slice, baseline: Slice, *, scope: str, metric: str, measurement: str,
    direction: str, target_start: date, target_end_exclusive: date, as_of: date,
) -> dict:
    def unknown(reason):
        return {"status": "unknown", "reason": reason}

    if not scope or not metric or not measurement or (baseline.scope, baseline.metric, baseline.method) != (scope, metric, measurement):
        return unknown("objective_binding_mismatch")
    if direction not in {"increase", "decrease"}:
        return unknown("missing_objective_direction")
    if not (baseline.end_exclusive <= as_of <= target_start < target_end_exclusive):
        return unknown("baseline_or_target_not_time_bound")
    if target_end_exclusive - target_start != baseline.end_exclusive - baseline.start:
        return unknown("target_duration_not_comparable")
    compared = compare_windows(older, baseline)
    if compared["status"] != "observed":
        return unknown(compared["reason"])
    history_value = Fraction(older.numerator) / Fraction(older.denominator)
    baseline_value = Fraction(baseline.numerator) / Fraction(baseline.denominator)
    if not ((direction == "increase" and history_value > baseline_value)
            or (direction == "decrease" and history_value < baseline_value)):
        return unknown("no_previously_observed_better_level")
    return {
        "status": "proposal",
        "method": "recover_previously_verified_level",
        "measurement": measurement,
        "scope": scope,
        "source": baseline.source,
        "metric": metric,
        "unit": baseline.unit,
        "baseline": {"numerator": baseline_value.numerator, "denominator": baseline_value.denominator,
                     "start": baseline.start.isoformat(), "endExclusive": baseline.end_exclusive.isoformat(),
                     "readReceiptIds": baseline.receipt_ids},
        "target": {"numerator": history_value.numerator, "denominator": history_value.denominator,
                   "start": target_start.isoformat(), "endExclusive": target_end_exclusive.isoformat(),
                   "evidenceStart": older.start.isoformat(), "evidenceEndExclusive": older.end_exclusive.isoformat(),
                   "readReceiptIds": older.receipt_ids},
        "notAForecast": True,
        "requiresConfirmation": True,
    }
