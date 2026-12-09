"""Tenant-scoped verification of derived business-outcome evidence."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from math import isfinite
from typing import Any

MEASURED_EVENTS = frozenset({
    "business_metric_improved", "business_metric_declined", "prediction_validated",
    "prediction_missed", "crm_won", "crm_lost", "crm_booked", "crm_replied", "crm_contacted",
})
RESULT_EVENTS = {"VERIFIED SUCCESS": "business_metric_improved", "VERIFIED FAILURE": "business_metric_declined"}
NAMESPACE = uuid.UUID("6f1d3c52-8a8e-4c1b-9a51-0b7c3f7d2e10")


def recommendation_learning_id(source_id: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"play_result:{source_id}"))


def _numeric_measurement(value: Any) -> bool:
    # PostgREST supplies JSON numbers; the PostgreSQL adapter supplies Decimal.
    # Neither booleans nor encoded strings are measurements.
    if type(value) is Decimal:
        return value.is_finite()
    return type(value) is int or (type(value) is float and isfinite(value))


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
        and row.get("measurement_status") == "recorded" and _timestamp(row.get("measured_at")) is not None
        and _numeric_measurement(row.get("before_value")) and _numeric_measurement(row.get("after_value"))
        and isinstance(refs, list) and any(isinstance(ref, dict) and all(
            ref.get(key) for key in ("system", "record_type", "record_id")) for ref in refs)
        and (event != "business_metric_improved" or meta.get("counted_in_total") is not False)
    )


def verified_business_outcome(client: Any, org_id: str, row: dict[str, Any]) -> bool:
    """Resolve the source row; never accept a derived row's self-asserted verification."""
    if not org_id or row.get("org_id") != org_id or client is None:
        return False
    event = row.get("outcome_event")
    if event in CRM_EVENTS:
        return verified_crm_outcome(client, org_id, row)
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
    if (row.get("measurement_status") != "recorded"
            or not _numeric_measurement(row.get("before_value"))
            or not _numeric_measurement(row.get("after_value"))
            or any(row.get(key) != source.get(key) for key in ("before_value", "after_value", "measured_at"))):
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


PREDICTION_EVENTS = frozenset({"prediction_validated", "prediction_missed"})
CRM_EVENTS = frozenset({"crm_won", "crm_lost"})
PREDICTION_NAMESPACE = uuid.UUID("b0b8f0a4-0f55-4a43-9a8e-5d3e2f6c7a91")


def _lookup(client: Any, table: str, org_id: str, record_id: str) -> dict[str, Any] | None:
    if not org_id or not isinstance(record_id, str) or not record_id:
        return None
    try:
        rows = (client.table(table).select("*").eq("org_id", org_id)
                .eq("id", record_id).limit(1).execute().data or [])
    except Exception:
        return None
    if len(rows) != 1 or not isinstance(rows[0], dict):
        return None
    row = rows[0]
    return row if row.get("org_id") == org_id and str(row.get("id")) == record_id else None


def _timestamp(value: Any) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return stamp if stamp.tzinfo is not None else None
    except (ValueError, TypeError):
        return None


def verified_prediction_outcome(client: Any, org_id: str, row: dict[str, Any]) -> bool:
    """Validate execution forecasts only; never promote them to business impact."""
    if row.get("org_id") != org_id or row.get("outcome_event") not in PREDICTION_EVENTS:
        return False
    meta = row.get("metadata")
    pid = row.get("prediction_id")
    if not isinstance(meta, dict) or not isinstance(pid, str) or not pid:
        return False
    if (row.get("entity_type") != "prediction" or row.get("entity_id") != pid
            or row.get("id") != str(uuid.uuid5(PREDICTION_NAMESPACE, f"prediction:{pid}"))
            or row.get("measurement_status") != "recorded"):
        return False
    pred = _lookup(client, "model_predictions", org_id, pid)
    run = _lookup(client, "workflow_runs", org_id, meta.get("workflow_run_id"))
    if pred is None or run is None:
        return False
    subject = pred.get("subject_type")
    target = run.get("id") if subject == "workflow_run" else run.get("workflow_id") if subject == "workflow" else None
    if not target or str(pred.get("subject_id")) != str(target):
        return False
    observed = {"completed": "success", "failed": "failure"}.get(run.get("status"))
    label = str(pred.get("predicted_label") or "").lower().strip()
    predicted = ("success" if label in {"success", "succeeded", "completed", "complete", "pass", "passed"}
                 else "failure" if label in {"failure", "failed", "fail", "error"} else None)
    made, completed, measured = map(_timestamp, (pred.get("created_at"), run.get("completed_at"), row.get("measured_at")))
    try:
        horizon = pred.get("horizon_days")
        score = pred.get("predicted_score")
        # Preserve the existing fallback for a forecast with a label but no
        # recorded confidence. Do not coerce malformed scores or horizons.
        score = 1 if score is None else score
        before, after = row.get("before_value"), row.get("after_value")
        if not (type(horizon) is int and 0 < horizon <= 36500
                and all(_numeric_measurement(value) for value in (score, before, after))
                and 0 <= score <= 1 and made and completed and measured
                and made < completed <= made + timedelta(days=horizon)
                and completed <= measured):
            return False
        matched = predicted == observed
        return bool(observed and predicted and meta.get("observed") == observed
                    and pred.get("model_id") and str(pred["model_id"]) == row.get("model_name")
                    # Match JSON floating-point numbers and SQL numeric values
                    # without binary-float/Decimal comparison artifacts.
                    and Decimal(str(before)) == Decimal(str(score)) and after == int(matched)
                    and row.get("outcome_event") == ("prediction_validated" if matched else "prediction_missed"))
    except (TypeError, ValueError, OverflowError):
        return False


def verified_crm_outcome(client: Any, org_id: str, row: dict[str, Any]) -> bool:
    """Resolve a protected HubSpot readback attestation and its captured label."""
    if row.get("org_id") != org_id or row.get("outcome_event") not in CRM_EVENTS:
        return False
    meta = row.get("metadata")
    if not isinstance(meta, dict):
        return False
    source = _lookup(client, "crm_recommendation_outcomes", org_id, meta.get("crm_outcome_id"))
    evidence = _lookup(client, "nexus_crm_verified_readbacks", org_id, meta.get("crm_outcome_id"))
    if source is None or evidence is None:
        return False
    outcome = row["outcome_event"].removeprefix("crm_")
    external = source.get("external_record_id")
    recommendation = source.get("recommendation_id")
    identity = recommendation or external
    return bool(
        external and source.get("connector_type") == evidence.get("connector_type") == "hubspot"
        and source.get("outcome_type") == evidence.get("outcome_type") == outcome
        and evidence.get("external_record_id") == external
        and evidence.get("verification_method") == "hubspot_deal_readback"
        and _timestamp(evidence.get("observed_at")) and _timestamp(source.get("occurred_at"))
        and row.get("measurement_status") == "recorded"
        and _timestamp(row.get("measured_at")) == _timestamp(source.get("occurred_at"))
        and row.get("entity_type") == ("recommendation" if recommendation else "crm_deal")
        and row.get("entity_id") == identity and row.get("recommendation_id") == identity
        and meta.get("connector_type") == "hubspot"
    )


def business_evidence_key(row: dict[str, Any]) -> str | None:
    """Canonical replay identity shared by raw and projected Play outcomes."""
    meta = row.get("metadata")
    if not isinstance(meta, dict):
        return None
    if row.get("outcome_event") in CRM_EVENTS:
        source = meta.get("crm_outcome_id")
        return f"crm:{source}" if isinstance(source, str) and source else None
    if row.get("outcome_event") in RESULT_EVENTS.values():
        source = meta.get("verified_result_id") or meta.get("source_play_result_id")
        return f"play:{source}" if isinstance(source, str) and source else None
    return None
