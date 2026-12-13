"""NEXUS-DG-001 learning admission: only verified, receipt-bound decision outcomes.

Reads the existing outcome ledger (intelligence_outcome_events). A row is
admitted only when it is a source-of-record VERIFIED SUCCESS or VERIFIED
FAILURE that links to an org-scoped ACTIONED result carrying the same governed
receipt. Activity, INCONCLUSIVE results, unbound evidence and correlational
agent_action_outcomes rows are never admitted.

Reads only. Used by bounded outcome training while
``nexus_verified_outcome_admission`` is enabled (the default, by owner approval).
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any

PLAY_BUSINESS_RESULT_EVENT = "play_business_result"
ADMITTED_STATES = frozenset({"VERIFIED SUCCESS", "VERIFIED FAILURE"})
MONETARY_UNITS = frozenset({"currency", "money", "revenue"})
_ACTIONED_CHUNK = 200


def _meta(row: dict[str, Any]) -> dict[str, Any]:
    meta = row.get("metadata")
    return meta if isinstance(meta, dict) else {}


def _receipt(meta: dict[str, Any]) -> tuple[str, str] | None:
    receipt = meta.get("governed_receipt")
    if not isinstance(receipt, dict):
        return None
    receipt_id, action = receipt.get("receiptId"), receipt.get("action")
    if not (isinstance(receipt_id, str) and receipt_id.strip() and isinstance(action, str) and action.strip()):
        return None
    return receipt_id, action


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _when(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo is not None else None


def admit_verified_decision_outcomes(
    org_id: str, verified_rows: list[dict[str, Any]], actioned_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return admitted outcomes in chronological order, one per action and claim."""
    actioned = {
        str(row.get("id")): row for row in actioned_rows
        if row.get("id") and row.get("org_id") == org_id
        and row.get("outcome_event") == PLAY_BUSINESS_RESULT_EVENT
        and _meta(row).get("verification_state") == "ACTIONED"
    }
    admitted: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in verified_rows:
        meta = _meta(row)
        state = meta.get("verification_state")
        if (row.get("org_id") != org_id or row.get("outcome_event") != PLAY_BUSINESS_RESULT_EVENT
                or state not in ADMITTED_STATES or meta.get("source_of_record_verified") is not True
                or not str(meta.get("verification_method") or "").strip()
                or str(meta.get("unit") or "").lower() not in MONETARY_UNITS):
            continue
        source = actioned.get(str(meta.get("verified_from_actioned_outcome_id") or ""))
        if source is None:
            continue
        receipt, source_receipt = _receipt(meta), _receipt(_meta(source))
        if receipt is None or receipt != source_receipt:
            continue  # not bound to the original decision's durable receipt
        if row.get("workflow_run_id") != source.get("workflow_run_id"):
            continue
        before, after = _number(row.get("before_value")), _number(row.get("after_value"))
        measured = _when(row.get("measured_at") or meta.get("occurred_at"))
        if before is None or after is None or measured is None:
            continue
        key = (str(source["id"]), str(meta.get("claim_key") or meta.get("metric_key") or ""))
        if key in seen:
            continue
        seen.add(key)
        admitted.append({
            "action_type": receipt[1], "before": before, "after": after, "measured": measured,
            "verified_success": state == "VERIFIED SUCCESS", "receipt_id": receipt[0],
            "actioned_outcome_id": key[0],
        })
    admitted.sort(key=lambda item: item["measured"])
    return admitted


def read_verified_decision_outcomes(org_id: str, settings: Any) -> list[dict[str, Any]]:
    """Org-scoped ledger read for admission; no writes."""
    from app.workflows.repository import get_supabase_client

    columns = "id,org_id,outcome_event,workflow_run_id,before_value,after_value,measured_at,metadata"
    db = get_supabase_client(settings)
    verified = (db.table("intelligence_outcome_events").select(columns)
                .eq("org_id", org_id).eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT)
                .in_("metadata->>verification_state", sorted(ADMITTED_STATES))
                .order("measured_at").limit(10000).execute().data or [])
    ids = sorted({str(_meta(r).get("verified_from_actioned_outcome_id") or "") for r in verified} - {""})
    actioned: list[dict[str, Any]] = []
    for start in range(0, len(ids), _ACTIONED_CHUNK):
        actioned += (db.table("intelligence_outcome_events").select(columns)
                     .eq("org_id", org_id).in_("id", ids[start:start + _ACTIONED_CHUNK])
                     .execute().data or [])
    return admit_verified_decision_outcomes(org_id, verified, actioned)
