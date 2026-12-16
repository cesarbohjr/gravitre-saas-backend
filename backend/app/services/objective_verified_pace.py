"""Measure an additive Objective target from receipted, workspace-scoped evidence."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from math import isfinite
from typing import Any

from app.plays.impact import counts_in_total
from app.services.objective_outcome_receipts import source_verified_action_receipt


def scoped_target_pace(
    client: Any, org_id: str, goal: dict[str, Any], environment_name: str, now: datetime,
) -> dict[str, Any] | None:
    """Return a bounded observation for one count metric, or leave its pace unknown."""
    contract = (goal.get("success_metrics") or {}).get("contract") or {}
    target = contract.get("target") or {}
    window = target.get("window") or {}
    metric, environment_id = contract.get("metricKey"), contract.get("environmentId")
    value = target.get("value")
    if (
        not goal.get("id") or not metric or not environment_id or not environment_name
        or contract.get("unit") != "count" or contract.get("direction") != "increase"
        or type(value) not in (int, float) or not isfinite(value) or value <= 0
        or window.get("timezone") != "UTC" or now.utcoffset() is None
    ):
        return None
    try:
        start, end = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
    except (KeyError, TypeError, ValueError):
        return None
    today = now.astimezone(timezone.utc).date()
    if end < start or today < start:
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
        if measured.utcoffset() is None or not start_at <= measured < end_before or measured > now:
            continue
        delta = meta.get("delta_value")
        if status == "VERIFIED SUCCESS" and (
            not counts_in_total(meta) or type(delta) not in (int, float) or not isfinite(delta) or delta < 0
        ):
            continue
        key = str(receipt["receiptId"])
        record = (str(row["id"]), status, delta if status == "VERIFIED SUCCESS" else 0, meta.get("play_key"))
        if key in decisions and decisions[key] != record:
            return None  # conflicting dispositions cannot steer a plan
        decisions[key] = record
    if not decisions:
        return None
    measured = sum(record[2] for record in decisions.values())
    elapsed = min((today - start).days + 1, (end - start).days + 1)
    expected = value * elapsed / ((end - start).days + 1)
    status = "met" if measured >= value else (
        "missed" if today > end else "behind" if measured < expected else "on_pace"
    )
    fingerprint = sha256("\n".join(f"{key}:{row[0]}" for key,row in sorted(decisions.items())).encode()).hexdigest()
    return {
        "metricKey": metric, "environmentId": environment_id, "basis": "receipted_objective_contribution",
        "status": status, "measured": measured, "expected": expected, "target": value,
        "windowStart": str(start), "windowEnd": str(end), "evidenceFingerprint": fingerprint,
        "evidenceCount": len(decisions),
        "failedPlayKeys": sorted({row[3] for row in decisions.values() if row[1]=="VERIFIED FAILURE" and row[3]}),
    }
