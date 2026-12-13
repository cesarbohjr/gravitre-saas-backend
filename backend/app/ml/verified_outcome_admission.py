"""NEXUS-DG-001 learning admission: only verified, receipt-bound decision outcomes.

Reads the existing outcome ledger (intelligence_outcome_events). A row is
admitted only when it is a source-of-record VERIFIED SUCCESS or VERIFIED
FAILURE that links to an org-scoped ACTIONED result carrying the same governed
receipt. Activity, INCONCLUSIVE results, unbound evidence and correlational
agent_action_outcomes rows are never admitted.

Provenance is checked against Core's governed write ledger, not only the
outcome ledger: the receipt must be the one committed receipt for that run and
action (``objective_outcome_receipts.committed_run_receipt``). Metric identity
(metric key, unit, currency, entity type and source record type) is explicit on
every admitted row, and training uses one identity at a time: unlike outcomes
are never pooled.

Reads only. Used by bounded outcome training while
``nexus_verified_outcome_admission`` is enabled (the default, by owner approval);
when it is disabled, outcome training pauses rather than falling back.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Callable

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


def metric_identity(row: dict[str, Any]) -> dict[str, str] | None:
    """The explicit identity of a measured result, or None when any part is missing."""
    meta = _meta(row)
    metric = str(meta.get("metric_key") or "").strip()
    unit = str(meta.get("unit") or "").strip().lower()
    currency = str(meta.get("currency") or "").strip().upper()
    entity = str(row.get("entity_type") or "").strip()
    refs = meta.get("source_records")
    first = refs[0] if isinstance(refs, list) and refs and isinstance(refs[0], dict) else {}
    record_type = str(first.get("record_type") or "").strip()
    if not (metric and unit and entity and record_type):
        return None
    if unit in MONETARY_UNITS and not (len(currency) == 3 and currency.isalpha()):
        return None
    return {"metric_key": metric, "unit": unit, "currency": currency,
            "entity_type": entity, "record_type": record_type}


def identity_key(identity: dict[str, str]) -> tuple[str, ...]:
    return tuple(identity[k] for k in ("metric_key", "unit", "currency", "entity_type", "record_type"))


def single_identity_cohort(admitted: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, str] | None]:
    """The largest same-identity cohort (ties broken by identity), never a pool of unlike outcomes."""
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for item in admitted:
        groups.setdefault(identity_key(item["metric_identity"]), []).append(item)
    if not groups:
        return [], None
    key = sorted(groups, key=lambda k: (-len(groups[k]), k))[0]
    return groups[key], dict(groups[key][0]["metric_identity"])


def admit_verified_decision_outcomes(
    org_id: str, verified_rows: list[dict[str, Any]], actioned_rows: list[dict[str, Any]],
    *, receipt_committed: Callable[[str, str, str], bool],
) -> list[dict[str, Any]]:
    """Return admitted outcomes in chronological order, one per action and claim.

    ``receipt_committed(run_id, action, receipt_id)`` must confirm the receipt is
    the run's one committed receipt in Core's write ledger; it is required.
    """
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
        run_id = str(row.get("workflow_run_id") or "")
        if not run_id or run_id != str(source.get("workflow_run_id") or ""):
            continue
        identity = metric_identity(row)
        if identity is None:
            continue  # metric, unit, currency, entity or record type not explicit
        try:
            committed = receipt_committed(run_id, receipt[1], receipt[0]) is True
        except Exception:  # noqa: BLE001 - an unreadable write ledger never admits
            committed = False
        if not committed:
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
            "actioned_outcome_id": key[0], "metric_identity": identity,
        })
    admitted.sort(key=lambda item: item["measured"])
    return admitted


def read_verified_decision_outcomes(org_id: str, settings: Any) -> list[dict[str, Any]]:
    """Org-scoped ledger read for admission; no writes."""
    from app.workflows.repository import get_supabase_client

    from app.services.objective_outcome_receipts import committed_run_receipt

    columns = "id,org_id,outcome_event,entity_type,workflow_run_id,before_value,after_value,measured_at,metadata"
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
    cache: dict[tuple[str, str], str | None] = {}

    def receipt_committed(run_id: str, action: str, receipt_id: str) -> bool:
        if (run_id, action) not in cache:
            found = committed_run_receipt(db, org_id, run_id, action)
            cache[(run_id, action)] = str(found.get("receiptId")) if isinstance(found, dict) else None
        return cache[(run_id, action)] == receipt_id

    return admit_verified_decision_outcomes(org_id, verified, actioned, receipt_committed=receipt_committed)
