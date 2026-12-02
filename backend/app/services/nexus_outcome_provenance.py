"""Tenant-scoped verification of derived business-outcome evidence."""
from __future__ import annotations

import uuid
from typing import Any

MEASURED_EVENTS = frozenset({
    "business_metric_improved", "business_metric_declined", "prediction_validated",
    "prediction_missed", "crm_won", "crm_lost", "crm_booked", "crm_replied", "crm_contacted",
})
RESULT_EVENTS = {"VERIFIED SUCCESS": "business_metric_improved", "VERIFIED FAILURE": "business_metric_declined"}
NAMESPACE = uuid.UUID("6f1d3c52-8a8e-4c1b-9a51-0b7c3f7d2e10")


def recommendation_learning_id(source_id: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"play_result:{source_id}"))


def verified_play_result(row: dict[str, Any], org_id: str, event: str) -> bool:
    meta = row.get("metadata")
    if not isinstance(meta, dict):
        return False
    refs = meta.get("source_records")
    return bool(
        org_id and row.get("org_id") == org_id
        and row.get("outcome_event") == "play_business_result" and row.get("id")
        and row.get("workflow_run_id")
        and event in RESULT_EVENTS.values()
        and RESULT_EVENTS.get(meta.get("verification_state")) == event
        and meta.get("verified") is True and meta.get("source_of_record_verified") is True
        and meta.get("provider_acceptance_is_business_verification") is False
        and meta.get("verified_from_actioned_outcome_id")
        and meta.get("verification_method") and meta.get("metric_key")
        and meta.get("play_key") and meta.get("play_version")
        and meta.get("outcome_type") == "business_metric"
        and row.get("measurement_status") == "recorded" and row.get("measured_at")
        and row.get("before_value") is not None and row.get("after_value") is not None
        and isinstance(refs, list) and any(isinstance(ref, dict) and all(
            ref.get(key) for key in ("system", "record_type", "record_id")) for ref in refs)
        and (event != "business_metric_improved" or meta.get("counted_in_total") is not False)
    )


def verified_business_outcome(client: Any, org_id: str, row: dict[str, Any]) -> bool:
    """Resolve the source row; never accept a derived row's self-asserted verification."""
    if not org_id or row.get("org_id") != org_id or client is None:
        return False
    event = row.get("outcome_event")
    if event not in RESULT_EVENTS.values():
        return False
    meta = row.get("metadata")
    if not isinstance(meta, dict):
        return False
    source_id = meta.get("verified_result_id") or meta.get("source_play_result_id")
    if not isinstance(source_id, str) or not source_id:
        return False
    try:
        rows = (client.table("intelligence_outcome_events").select("*")
                .eq("org_id", org_id).eq("id", source_id)
                .eq("outcome_event", "play_business_result").limit(1).execute().data or [])
    except Exception:
        return False
    if len(rows) != 1 or not isinstance(rows[0], dict):
        return False
    source = rows[0]
    if source.get("id") != source_id or not verified_play_result(source, org_id, event):
        return False
    if row.get("measurement_status") != "recorded" or any(
        row.get(key) != source.get(key) for key in ("before_value", "after_value", "measured_at")
    ):
        return False
    source_meta = source["metadata"]
    run_id = source["workflow_run_id"]
    if meta.get("source_play_result_id"):
        # Recommendation identity is a canonical projection of the source Play,
        # not the underlying business entity (account, deal, etc.).
        key = f"play:{source_meta['play_key']}"
        return bool(
            not meta.get("verified_result_id")
            and row.get("entity_type") == "recommendation"
            and row.get("entity_id") == key and row.get("recommendation_id") == key
            and row.get("id") == recommendation_learning_id(source_id)
            and meta.get("workflow_run_id") == run_id
            and row.get("workflow_run_id") in (None, run_id)
        )
    return bool(
        meta.get("learning_source") == "source_of_record_verified_play_result"
        and row.get("workflow_run_id") == run_id
        and row.get("entity_id") == source.get("entity_id")
        and row.get("entity_type") == source.get("entity_type")
        and meta.get("metric_key") == source_meta.get("metric_key")
        and meta.get("play_key") == source_meta.get("play_key")
    )
