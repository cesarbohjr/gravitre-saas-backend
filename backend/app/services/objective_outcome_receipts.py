"""Bind an Objective's measured outcome to the durable receipt of its authorized write.

Chain (GVT-CORE-01 / M1): a separately approved Objective run dispatches one
write; the governed write ledger (``write_invoke_idempotency``) commits a
durable receipt for that run; the ACTIONED Play result for the write carries a
reference to exactly that receipt; an independent re-read of the source record
later appends VERIFIED results that inherit the reference; and Objective
progress credits only VERIFIED results whose receipt belongs to the same run.

Dispatch alone earns nothing: an ACTIONED row is never credited, a receipt
that was claimed but not committed is ignored, and replays add no credit (the outcome ledger counts one result per
metric and source record).
Results with no receipt stay visible as uncredited instead of disappearing.
"""
from __future__ import annotations

from typing import Any

RECEIPT_LEDGER = "write_invoke_idempotency"
CREDIT_BASIS_RECEIPT = "durable_receipt"


def committed_run_receipt(client: Any, org_id: str, run_id: str, action: str) -> dict[str, Any] | None:
    """The one committed, completed receipt for ``action`` on ``run_id``, else None.

    A receipt is committed when its dispatch was recorded under the claim
    generation that completed it. Zero or several matches are not a binding.
    """
    rows = (
        client.table(RECEIPT_LEDGER)
        .select("id,org_id,invoke_action,status,claim_generation,dispatch_claim_generation,"
                "dispatch_committed_at,authority_run_id")
        .eq("org_id", org_id)
        .eq("authority_run_id", run_id)
        .eq("invoke_action", action)
        .execute()
        .data
        or []
    )
    committed = [
        row for row in rows
        if row.get("status") == "completed"
        and row.get("dispatch_committed_at")
        and row.get("dispatch_claim_generation") is not None
        and row.get("dispatch_claim_generation") == row.get("claim_generation")
        and str(row.get("authority_run_id")) == str(run_id)
        and str(row.get("org_id")) == str(org_id)
    ]
    if len(committed) != 1:
        return None
    row = committed[0]
    return {
        "receiptId": str(row["id"]),
        "runId": str(run_id),
        "action": action,
        "dispatchGeneration": row["dispatch_claim_generation"],
        "committedAt": str(row["dispatch_committed_at"]),
    }


def bound_record_ids(definition: Any, action: str) -> set[str] | None:
    """Record ids a prepared Objective run was sealed to write, or None if it is not prepared."""
    marker = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
    if not isinstance(marker, dict):
        return None
    arguments = marker.get("arguments") if isinstance(marker.get("arguments"), dict) else {}
    if marker.get("action") != action or arguments.get("ticket_id") in (None, ""):
        return set()
    return {str(arguments["ticket_id"])}


def objective_receipt_metadata(
    client: Any,
    org_id: str,
    run_id: str,
    action: str,
    candidates: list[dict[str, Any]],
    definition: Any,
    parameters: Any = None,
) -> dict[str, Any]:
    """Metadata for one ACTIONED write of an Objective run: its receipt, or why there is none.

    Only a run the Objective path opened (``parameters._core_objective_environment``,
    which callers cannot supply) is governed by Objective review. A Play run that
    merely names an objective keeps its results visible but earns no credit.
    """
    from app.services.objective_review_eligibility import is_objective_run

    if not is_objective_run({"parameters": parameters}):
        return {"governed_receipt": None, "objective_credit_basis": "not_governed_objective_run"}
    bound = bound_record_ids(definition, action)
    if bound is not None and (not candidates or any(str(c.get("record_id")) not in bound for c in candidates)):
        return {"governed_receipt": None, "objective_credit_basis": "bound_record_mismatch"}
    receipt = committed_run_receipt(client, org_id, run_id, action)
    if receipt is None:
        return {"governed_receipt": None, "objective_credit_basis": "no_durable_receipt"}
    return {"governed_receipt": receipt, "objective_credit_basis": CREDIT_BASIS_RECEIPT}


def credit_objective_results(rows: list[dict[str, Any]], objective_id: str) -> dict[str, Any]:
    """Credit verified movement to an Objective only through same-run durable receipts."""
    from app.plays.impact import counts_in_total

    attributed: dict[str, float] = {}
    credited: set[tuple[str, str]] = set()
    pending = uncredited = 0
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        if str(meta.get("objective_id") or "") != objective_id:
            continue
        state = str(meta.get("verification_state") or "")
        if state == "ACTIONED":
            pending += 1
            continue
        if state != "VERIFIED SUCCESS" or not counts_in_total(meta) or not isinstance(meta.get("delta_value"), (int, float)):
            continue
        receipt = meta.get("governed_receipt") if isinstance(meta.get("governed_receipt"), dict) else None
        run_id = str(row.get("workflow_run_id") or "")
        key = str(meta.get("metric_key") or "")
        if not receipt or not receipt.get("receiptId") or not run_id or str(receipt.get("runId")) != run_id:
            uncredited += 1
            continue
        # The outcome ledger's claim index already allows one counted result
        # per metric and source record, so a replay cannot add credit here.
        credited.add((str(receipt["receiptId"]), key))
        attributed[key] = attributed.get(key, 0.0) + float(meta["delta_value"])
    return {
        "attributedToObjective": attributed,
        "actionsAwaitingVerification": pending,
        "verifiedWithoutReceipt": uncredited,
        "creditedReceipts": len({receipt for receipt, _ in credited}),
    }
