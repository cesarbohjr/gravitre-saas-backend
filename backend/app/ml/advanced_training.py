"""Data adapters for bounded models, using the existing org registry and gates."""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import numpy as np

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.ml.base import ModelMetrics
from app.workflows.repository import get_supabase_client

logger = get_logger(__name__)


_VERIFICATION_PAGE = 250
_RECEIPT_IDENTITY = ("receiptId", "runId", "action", "dispatchGeneration", "committedAt", "source")


def _verified_receipt_records(client: Any, org_id: str, run_ids: set[str]) -> set[tuple[str, str]] | None:
    """(run id, source record id) pairs that hold a VERIFIED, receipt-bound Play decision.

    Evaluation custody section 2 item 2, with the Play-learning path's own rule and no new
    definition: a ``play_business_result`` decision that is source-of-record verified, is a
    counted VERIFIED SUCCESS or a decisive VERIFIED FAILURE (``deliver_verified_play_learning``),
    passes ``source_verified_action_receipt`` against its ACTIONED owner, and whose receipt is
    still the one committed receipt of that run in the governed write ledger
    (``committed_run_receipt``). ``None`` means verification could not be established; the
    caller then trains on nothing. Nothing is repaired or inferred.
    """
    from app.plays.impact import VERIFIED_FAILURE, VERIFIED_SUCCESS, counts_in_total
    from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT
    from app.services.approved_measurement_source import measurement_source
    from app.services.objective_outcome_receipts import committed_run_receipt, source_verified_action_receipt

    def ledger():
        return (client.table("intelligence_outcome_events").select("*").eq("org_id", org_id)
                .eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT))

    def owned(row: Any) -> bool:
        return (isinstance(row, dict) and str(row.get("org_id")) == org_id and bool(row.get("id"))
                and row.get("outcome_event") == PLAY_BUSINESS_RESULT_EVENT)

    try:
        decisions: list[dict[str, Any]] = []
        wanted = sorted(run_ids)
        for offset in range(0, len(wanted), 100):
            batch, cursor = wanted[offset:offset + 100], None
            while True:
                query = (ledger().eq("metadata->>source_of_record_verified", "true")
                         .in_("workflow_run_id", batch).order("id"))
                if cursor is not None:
                    query = query.gt("id", cursor)
                page = query.limit(_VERIFICATION_PAGE).execute().data
                if not isinstance(page, list) or len(page) > _VERIFICATION_PAGE:
                    return None
                ids = [str(row.get("id") or "") if isinstance(row, dict) else "" for row in page]
                if any(not key for key in ids) or ids != sorted(set(ids)) or (cursor is not None and ids and ids[0] <= cursor):
                    return None
                decisions.extend(page)
                if len(page) < _VERIFICATION_PAGE:
                    break
                cursor = ids[-1]

        eligible = []
        for row in decisions:
            meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            state = meta.get("verification_state")
            if (not owned(row) or str(row.get("workflow_run_id") or "") not in run_ids
                    or meta.get("source_of_record_verified") is not True
                    or state not in {VERIFIED_SUCCESS, VERIFIED_FAILURE}
                    or (state == VERIFIED_SUCCESS and not counts_in_total(meta))
                    or not meta.get("verified_from_actioned_outcome_id")):
                continue
            eligible.append((row, str(meta["verified_from_actioned_outcome_id"])))

        owners: dict[str, dict[str, Any]] = {}
        owner_ids = sorted({owner for _row, owner in eligible})
        for offset in range(0, len(owner_ids), 100):
            batch = owner_ids[offset:offset + 100]
            rows = ledger().in_("id", batch).limit(len(batch) + 1).execute().data or []
            if len(rows) > len(batch):
                return None
            for row in rows:
                if not owned(row) or str(row["id"]) not in batch or str(row["id"]) in owners:
                    return None
                owners[str(row["id"])] = row

        committed: dict[tuple[str, str], dict[str, Any] | None] = {}
        verified: set[tuple[str, str]] = set()
        for row, owner in eligible:
            actioned = owners.get(owner)
            receipt = source_verified_action_receipt(row, actioned) if actioned else None
            action = receipt.get("action") if receipt else None
            if not isinstance(action, str) or not action:
                continue
            run_id = str(row["workflow_run_id"])
            if (run_id, action) not in committed:
                committed[(run_id, action)] = committed_run_receipt(client, org_id, run_id, action)
            current = committed[(run_id, action)]
            if not current or any(receipt.get(k) != current.get(k) for k in _RECEIPT_IDENTITY):
                continue
            source = measurement_source(receipt.get("source"))
            if source is not None:
                verified.add((run_id, str(source["record_id"])))
        return verified
    except Exception as exc:  # noqa: BLE001 - an unreadable ledger is unknown, never "verified"
        logger.warning("catalog_training_verification_unavailable org=%s error=%s", org_id, type(exc).__name__)
        return None


def _measured_revenue(org_id: str, settings: Settings) -> list[dict[str, Any]]:
    """Measured ``deal_amount`` rows whose write traces to a VERIFIED, receipt-bound outcome.

    Fail closed: a row with no run or record, a run with no verified receipt-bound decision for
    that record, or a verification ledger that cannot be read, contributes nothing.
    """
    client = get_supabase_client(settings)
    rows = (client.table("agent_action_outcomes")
            .select("metric_value_before,metric_value_after,action_type,measured_at,workflow_run_id,target_entity_id")
            .eq("org_id", org_id).eq("metric_name", "deal_amount")
            .not_.is_("measured_at", "null").order("measured_at").limit(10000).execute().data or [])
    valid = []
    for row in rows:
        try:
            before, after = float(row["metric_value_before"]), float(row["metric_value_after"])
            measured = datetime.fromisoformat(str(row["measured_at"]).replace("Z", "+00:00"))
        except (TypeError, KeyError, ValueError):
            continue
        if not np.isfinite([before, after]).all() or not isinstance(row.get("action_type"), str) or measured.tzinfo is None:
            continue
        if not row.get("workflow_run_id") or row.get("target_entity_id") in (None, ""):
            continue
        valid.append({**row, "before": before, "after": after, "measured": measured})
    if not valid:
        return []
    verified = _verified_receipt_records(client, str(org_id), {str(row["workflow_run_id"]) for row in valid})
    if not verified:
        return []
    return [row for row in valid if (str(row["workflow_run_id"]), str(row["target_entity_id"])) in verified]


async def train_bounded_outcome_model(org_id: str, model_name: str, *, settings: Settings | None = None) -> dict[str, Any]:
    from app.ml.intelligence_training import CATALOG_MODEL_NAMES, register_trained_artifact_detailed, registration_summary
    from app.ml.model_catalog import get_model_instance

    active = settings or get_settings()
    rows = await asyncio.to_thread(_measured_revenue, org_id, active)
    required = 500 if model_name == "world_model" else 100
    if len(rows) < required:
        return {"trained": False, "reason": "insufficient_measured_revenue_outcomes", "current": len(rows), "required": required}
    if model_name == "world_model":
        if (rows[-1]["measured"] - rows[0]["measured"]).days < 180:
            return {"trained": False, "reason": "six_months_measured_history_required"}
        actions = sorted({row["action_type"] for row in rows})
        if len(actions) > 32:
            return {"trained": False, "reason": "action_vocabulary_exceeds_bounded_model"}
        inputs = [{"deal_amount_before": row["before"],
                   **{f"action:{action}": float(row["action_type"] == action) for action in actions}} for row in rows]
        labels = [row["after"]-row["before"] for row in rows]
    elif model_name == "agentic_planning":
        inputs = [{"action": row["action_type"], "deal_amount_before": row["before"]} for row in rows]
        labels = [int(row["after"] > row["before"]) for row in rows]
    else:
        raise ValueError("Unsupported bounded outcome model")
    instance = get_model_instance(model_name)
    try:
        metrics: ModelMetrics = await instance.train(inputs, labels)
    except ValueError as exc:
        return {"trained": False, "reason": "validation_gate", "detail": str(exc)}
    registration = await register_trained_artifact_detailed(
        org_id, name=CATALOG_MODEL_NAMES[model_name], model_type=instance.model_type,
        base_model=model_name, artifact=instance.save(), metrics=metrics,
        description="Org-local observed deal_amount outcomes; advisory, not causal proof",
    )
    return {**registration_summary(registration), "metric_name": "deal_amount",
            "causal_proof": False, "training_samples": metrics.training_samples}


async def train_world_model(org_id: str, *, settings: Settings | None = None) -> dict[str, Any]:
    return await train_bounded_outcome_model(org_id, "world_model", settings=settings)


async def train_agentic_planning(org_id: str, *, settings: Settings | None = None) -> dict[str, Any]:
    return await train_bounded_outcome_model(org_id, "agentic_planning", settings=settings)


async def train_bound_catalog_model(org_id: str, model_name: str, *, settings: Settings | None = None) -> dict[str, Any]:
    from app.core.safe_dict import safe_normalize_stored_dict
    from app.ml.bound_training_data import collect_bound_records
    from app.ml.intelligence_training import CATALOG_MODEL_NAMES, register_trained_artifact_detailed, registration_summary
    from app.ml.model_catalog import get_model_instance
    from app.ml.training_consent import training_is_approved

    active = settings or get_settings()
    if not await training_is_approved(org_id, model_name, active):
        return {"trained": False, "reason": "training_permission_inactive"}
    records = await asyncio.to_thread(collect_bound_records, org_id, model_name, active)
    required = 20 if model_name == "meta_learning" else 100
    if len(records) < required:
        return {"trained": False, "reason": "eligible_bound_training_records_required", "current": len(records), "required": required}
    instance = get_model_instance(model_name)
    if model_name == "graph_neural_network":
        inputs = [{**safe_normalize_stored_dict(row["input"]),
                   "target_definition": row.get("training_target_definition")} for row in records]
        try:
            inputs_and_labels = sorted(zip(inputs, [int(row["expected_output"]) for row in records]),
                                       key=lambda pair: datetime.fromisoformat(str(pair[0].get("observed_at", "")).replace("Z", "+00:00")))
        except (ValueError, TypeError):
            return {"trained": False, "reason": "invalid_graph_timestamps"}
        inputs, labels = map(list, zip(*inputs_and_labels))
    elif model_name == "meta_learning":
        inputs, labels = [safe_normalize_stored_dict(row["input"]) for row in records], None
    else:
        inputs, labels = [row["input"] for row in records], None
    try:
        metrics = await instance.train(inputs, labels)
    except ValueError as exc:
        return {"trained": False, "reason": "validation_gate", "detail": str(exc)}
    registration = await register_trained_artifact_detailed(
        org_id, name=CATALOG_MODEL_NAMES[model_name], model_type=instance.model_type,
        base_model=model_name, artifact=instance.save(), metrics=metrics,
        description="Organization-local, explicitly bound training dataset; independent production outcome validation remains required",
    )
    return {**registration_summary(registration), "training_samples": metrics.training_samples}


async def train_graph_neural_network(org_id: str, *, settings: Settings | None = None) -> dict[str, Any]:
    return await train_bound_catalog_model(org_id, "graph_neural_network", settings=settings)


async def train_self_supervised_embeddings(org_id: str, *, settings: Settings | None = None) -> dict[str, Any]:
    return await train_bound_catalog_model(org_id, "self_supervised_embeddings", settings=settings)


async def train_meta_learning(org_id: str, *, settings: Settings | None = None) -> dict[str, Any]:
    return await train_bound_catalog_model(org_id, "meta_learning", settings=settings)
