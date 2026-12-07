"""Dark adapter for the verified Core receipt -> canonical Play ledger path."""
from __future__ import annotations

from typing import Any

from app.services.play_outcome_measurement import source_record_candidates


def prepare_trusted_play_action(client: Any, *, org_id: str, receipt_id: str) -> dict[str, Any] | None:
    """Read the bounded candidate from the original receipt; never publish it."""
    rows = (
        client.table("write_invoke_idempotency").select("invoke_action,result")
        .eq("id", receipt_id).eq("org_id", org_id).limit(1).execute().data or []
    )
    if len(rows) != 1:
        return None
    action, result = rows[0].get("invoke_action"), rows[0].get("result")
    output = result.get("data") if isinstance(result, dict) else None
    if not isinstance(action, str) or not isinstance(output, dict) or output.get("id") is None:
        return None
    candidates = [
        c for c in source_record_candidates(action, output=output)
        if c["system"] == action.split(".", 1)[0] and c["record_id"] == str(output["id"])
    ]
    if not candidates:
        return None
    return {"receiptId": receipt_id, "action": action, "candidates": candidates}


def record_trusted_play_action(
    client: Any, *, org_id: str, environment_id: str, environment: str, receipt_id: str,
) -> str | None:
    """Record ACTIONED once, deriving recipes from the durable receipt.

    Only for a trusted worker with server-resolved identifiers. No event
    metadata, caller-selected recipe, or learning authority is accepted.
    The RPC revalidates the exact receipt, Core step, and source under locks.
    """
    item = prepare_trusted_play_action(client, org_id=org_id, receipt_id=receipt_id)
    if item is None:
        return None
    value = client.rpc("record_nexus_trusted_play_action", {
        "p_org_id": org_id, "p_environment_id": environment_id, "p_environment": environment,
        "p_receipt_id": receipt_id, "p_action": item["action"], "p_candidates": item["candidates"],
    }).execute().data
    return value if isinstance(value, str) and value else None
