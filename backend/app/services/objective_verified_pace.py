"""Measure an additive Objective target from receipted, workspace-scoped evidence."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from math import isfinite
from typing import Any

from app.plays.impact import counts_in_total
from app.services.objective_outcome_receipts import source_verified_action_receipt
from app.services.objective_target_window import source_record_day


_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _research_money_target(client: Any, org_id: str, goal: dict, contract: dict,
                           start: date, end: date) -> tuple[Decimal, str, str] | None:
    """Find one consistent, date-matched proposal from an already approved run."""
    workspace = contract["environmentId"]
    rows = (client.table("audit_events").select("resource_id,metadata").eq("org_id", org_id)
            .eq("resource_type", "workflow_run").eq("action", "objective.approved_research")
            .eq("metadata->>objectiveId", goal["id"]).eq("metadata->>environmentId", workspace)
            .limit(25).execute().data or [])
    if not rows or len(rows) >= 25:
        return None
    runs = sorted({row["resource_id"] for row in rows if row.get("resource_id")})
    if not runs:
        return None
    approved = (client.table("workflow_runs").select("id").eq("org_id", org_id).eq("environment_id", workspace)
                .eq("approval_status", "approved").eq("run_type", "execute").in_("id", runs).execute().data or [])
    approved_ids = {row.get("id") for row in approved}
    expected = contract.get("measurement") or {}
    choices = set()
    for row in rows:
        meta = row.get("metadata") or {}
        proposal = meta.get("targetProposal") or {}
        candidate = proposal.get("target") or {}
        unit, recipe = proposal.get("currency"), proposal.get("measurementRecipe")
        if (row.get("resource_id") not in approved_ids or meta.get("objectiveId") != goal["id"]
                or meta.get("environmentId") != workspace or proposal.get("status") != "proposal"
                or proposal.get("metricKey") != contract.get("metricKey") or not recipe or recipe != expected.get("recipe")
                or proposal.get("sourceSystem") != expected.get("sourceSystem")
                or not isinstance(unit, str) or not _CURRENCY.fullmatch(unit)
                or source_record_day(candidate.get("start")) != start
                or source_record_day(candidate.get("endExclusive")) != end + timedelta(days=1)):
            continue
        raw = candidate.get("value")
        if not isinstance(raw, str) or len(raw) > 24:
            continue
        try:
            value = Decimal(raw)
        except InvalidOperation:
            continue
        if value.is_finite() and 0 < float(value) < float("inf"):
            choices.add((value, unit, recipe))
    return choices.pop() if len(choices) == 1 else None


def scoped_target_pace(
    client: Any, org_id: str, goal: dict[str, Any], environment_name: str, now: datetime,
) -> dict[str, Any] | None:
    """Evaluate additive, receipted evidence only inside the Goal's own window."""
    contract = (goal.get("success_metrics") or {}).get("contract") or {}
    target = contract.get("target") or {}
    window = target.get("window") or {}
    metric, environment_id = contract.get("metricKey"), contract.get("environmentId")
    unit = contract.get("unit")
    if (
        not goal.get("id") or not metric or not environment_id or not environment_name
        or unit not in ("count", "currency") or contract.get("direction") != "increase"
        or window.get("timezone") != "UTC" or now.utcoffset() is None
    ):
        return None
    try:
        start, end = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
    except (KeyError, TypeError, ValueError):
        return None
    today = now.astimezone(timezone.utc).date()
    if end < start or end == date.max or today < start:
        return None
    currency = recipe = None
    advisory = False
    value = target.get("value")
    if unit == "currency" and value is None:
        proposed = _research_money_target(client, org_id, goal, contract, start, end)
        if proposed is None:
            return None
        amount, currency, recipe = proposed
        advisory = True
    else:
        if type(value) not in (int, float) or not isfinite(value) or value <= 0:
            return None
        amount = Decimal(str(value))
        if unit == "currency":
            currency, recipe = target.get("currency"), (contract.get("measurement") or {}).get("recipe")
            if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency) or not recipe:
                return None
    from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT

    # Fetch both the action and the decision. Bounded scans fail closed at the API cap.
    event_limit = 500
    events = (
        client.table("intelligence_outcome_events")
        .select("id,org_id,workflow_run_id,measured_at,metadata")
        .eq("org_id", org_id).eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT)
        .eq("metadata->>objective_id", goal["id"]).limit(event_limit).execute().data or []
    )
    if not events or len(events) >= event_limit:
        return None
    actions = {
        str(row["id"]): row for row in events
        if row.get("id") and row.get("org_id") == org_id
        and (row.get("metadata") or {}).get("objective_id") == goal["id"]
        and (row.get("metadata") or {}).get("verification_state") == "ACTIONED"
    }
    run_ids = sorted({r["workflow_run_id"] for r in actions.values() if r.get("workflow_run_id")})
    if not run_ids:
        return None
    workspace_runs = {
        row["id"] for row in (
            client.table("workflow_runs").select("id,org_id,environment_id")
            .eq("org_id", org_id).eq("environment_id", environment_id).in_("id", run_ids).execute().data or []
        )
        if row.get("id") and row.get("org_id") == org_id and row.get("environment_id") == environment_id
    }
    start_at = datetime.combine(start, time.min, timezone.utc)
    end_before = datetime.combine(end + timedelta(days=1), time.min, timezone.utc)
    decisions = {}
    for row in events:
        meta = row.get("metadata") or {}
        action = actions.get(str(meta.get("verified_from_actioned_outcome_id") or ""))
        status = meta.get("verification_state")
        if (
            not row.get("id") or row.get("org_id") != org_id or row.get("workflow_run_id") not in workspace_runs
            or not action or meta.get("metric_key") != metric
            or status not in ("VERIFIED SUCCESS", "VERIFIED FAILURE")
        ):
            continue
        receipt = source_verified_action_receipt(row, action)
        if not receipt or receipt["source"].get("environment") != environment_name:
            continue
        try:
            measured = datetime.fromisoformat(row.get("measured_at") or "")
        except (TypeError, ValueError):
            continue
        if measured.utcoffset() is None or measured > now:
            continue
        if unit == "currency":
            # Dated revenue belongs to the source-of-record business window,
            # not the scheduler/readback window. Late independent verification
            # must be eligible for a correction, but no readback can establish
            # a business date that had not occurred when it was observed.
            day = source_record_day(meta.get("business_effective_date"))
            read_day = measured.astimezone(timezone.utc).date()
            if not day or not start <= day <= min(end, today, read_day) or meta.get("recipe_key") != recipe:
                continue
            if status == "VERIFIED SUCCESS" and (meta.get("currency") != currency or meta.get("counted_in_total") is not True):
                continue
        elif not start_at <= measured < end_before:
            # Count metrics without source effective dates still use observation time.
            continue
        delta = meta.get("delta_value")
        if status == "VERIFIED SUCCESS" and (
            not counts_in_total(meta) or type(delta) not in (int, float) or not isfinite(delta) or delta < 0
        ):
            continue
        key = str(receipt["receiptId"])
        record = (str(row["id"]), status, Decimal(str(delta)) if status == "VERIFIED SUCCESS" else Decimal(0),
                  meta.get("play_key"))
        if key in decisions and decisions[key] != record:
            return None  # conflicting dispositions cannot steer a plan
        decisions[key] = record
    if not decisions:
        return None
    measured = sum(record[2] for record in decisions.values())
    elapsed = min((today - start).days + 1, (end - start).days + 1)
    expected = amount * elapsed / ((end - start).days + 1)
    status = "met" if measured >= amount else (
        "missed" if today > end else "behind" if measured < expected else "on_pace"
    )
    fingerprint = sha256("\n".join(f"{key}:{row[0]}" for key,row in sorted(decisions.items())).encode()).hexdigest()
    return {
        "metricKey": metric, "environmentId": environment_id, "basis": "receipted_objective_contribution",
        "status": status, "measured": float(measured), "expected": float(expected), "target": float(amount),
        **({"currency": currency, "targetAdvisory": advisory} if currency else {}),
        "windowStart": str(start), "windowEnd": str(end), "evidenceFingerprint": fingerprint,
        "evidenceCount": len(decisions),
        "failedPlayKeys": sorted({row[3] for row in decisions.values() if row[1]=="VERIFIED FAILURE" and row[3]}),
    }
