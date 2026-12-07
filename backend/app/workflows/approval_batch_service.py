"""STA-290: Batch grouping and partial approval for in-graph approval gates."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


class ApprovalBatchError(Exception):
    def __init__(self, message: str, *, code: str = "APPROVAL_BATCH_ERROR") -> None:
        super().__init__(message)
        self.code = code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def extract_batch_items(
    upstream_outputs: dict[str, Any],
    *,
    node_metadata: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build batch items from upstream node outputs."""
    metadata = node_metadata or {}
    batch_items_key = metadata.get("batch_items_key") or metadata.get("batchItemsKey")
    explicit_items = metadata.get("batch_items") or metadata.get("batchItems")
    if isinstance(explicit_items, list) and explicit_items:
        items: list[dict[str, Any]] = []
        for index, entry in enumerate(explicit_items):
            if not isinstance(entry, dict):
                continue
            item_key = str(entry.get("item_key") or entry.get("itemKey") or f"item-{index}")
            items.append(
                {
                    "item_key": item_key,
                    "label": str(entry.get("label") or item_key),
                    "source_node_id": entry.get("source_node_id") or entry.get("sourceNodeId"),
                    "route_to_node_id": entry.get("route_to_node_id") or entry.get("routeToNodeId"),
                    "payload": entry.get("payload") or entry,
                }
            )
        return items

    items = []
    for source_node_id, output in upstream_outputs.items():
        label = source_node_id
        payload: Any = output
        if isinstance(output, dict):
            label = str(output.get("title") or output.get("name") or source_node_id)
            if batch_items_key and batch_items_key in output:
                nested = output[batch_items_key]
                if isinstance(nested, list):
                    for index, entry in enumerate(nested):
                        entry_payload = entry if isinstance(entry, dict) else {"value": entry}
                        items.append(
                            {
                                "item_key": f"{source_node_id}:{index}",
                                "label": str(entry_payload.get("label") or f"{label} #{index + 1}"),
                                "source_node_id": source_node_id,
                                "route_to_node_id": entry_payload.get("route_to_node_id")
                                or entry_payload.get("routeToNodeId"),
                                "payload": entry_payload,
                            }
                        )
                    continue
        route_to = None
        if isinstance(metadata.get("item_routes"), dict):
            route_to = metadata["item_routes"].get(source_node_id)
        items.append(
            {
                "item_key": source_node_id,
                "label": label,
                "source_node_id": source_node_id,
                "route_to_node_id": route_to,
                "payload": payload if isinstance(payload, dict) else {"value": payload},
            }
        )
    return items


def should_create_batch(
    upstream_outputs: dict[str, Any],
    node_metadata: dict[str, Any] | None = None,
) -> bool:
    metadata = node_metadata or {}
    if metadata.get("batch_mode") or metadata.get("batchMode"):
        return True
    explicit_items = metadata.get("batch_items") or metadata.get("batchItems")
    if isinstance(explicit_items, list) and explicit_items:
        return True
    return len(upstream_outputs) > 1


def create_approval_batch(
    client: Any,
    *,
    org_id: str,
    run_id: str,
    node_id: str,
    approval_context: dict[str, Any],
    node_metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    upstream = approval_context.get("upstream_outputs") or {}
    if not isinstance(upstream, dict) or not should_create_batch(upstream, node_metadata):
        return None

    items = extract_batch_items(upstream, node_metadata=node_metadata)
    if len(items) <= 1 and not (node_metadata or {}).get("batch_mode"):
        return None

    batch_row = {
        "org_id": org_id,
        "run_id": run_id,
        "node_id": node_id,
        "status": "pending",
        "metadata": {
            "approval_context": approval_context,
            "node_metadata": node_metadata or {},
        },
        "updated_at": _now_iso(),
    }
    inserted = client.table("approval_batches").insert(batch_row).execute()
    batch = dict((inserted.data or [batch_row])[0])
    batch_id = str(batch["id"])

    item_rows = []
    default_route = (node_metadata or {}).get("reject_route_node_id") or (node_metadata or {}).get(
        "rejectRouteNodeId"
    )
    for item in items:
        item_rows.append(
            {
                "batch_id": batch_id,
                "org_id": org_id,
                "item_key": item["item_key"],
                "label": item["label"],
                "source_node_id": item.get("source_node_id"),
                "payload": item.get("payload") or {},
                "route_to_node_id": item.get("route_to_node_id") or default_route,
                "status": "pending",
                "updated_at": _now_iso(),
            }
        )
    if item_rows:
        client.table("approval_batch_items").insert(item_rows).execute()

    batch["items"] = list_items_for_batch(client, batch_id)
    return batch


def list_items_for_batch(client: Any, batch_id: str) -> list[dict[str, Any]]:
    result = (
        client.table("approval_batch_items")
        .select("*")
        .eq("batch_id", batch_id)
        .order("created_at")
        .execute()
    )
    return [dict(row) for row in (result.data or [])]


def access_scoped_batch(
    client: Any, *, run: dict[str, Any], org_id: str, run_id: str, environment_name: str,
    actor_id: str, mode: str = "read", decisions: list[dict[str, Any]] | None = None,
    expected_items: list[dict[str, Any]] | None = None, expected_batch_id: str | None = None,
) -> dict[str, Any] | None:
    parameters = run.get("parameters")
    checkpoint = parameters.get("_graph_execution") if isinstance(parameters, dict) else None
    context = checkpoint.get("approval_context") if isinstance(checkpoint, dict) else None
    batch_id = context.get("batch_id") if isinstance(context, dict) else None
    environment_id = run.get("environment_id")
    if expected_batch_id is not None and str(batch_id) != expected_batch_id:
        raise ApprovalBatchError("Approval batch changed", code="SCOPE_CHANGED")
    if not batch_id:
        return None
    if not environment_id:
        raise ApprovalBatchError("Run has no original environment identity", code="SCOPE_CHANGED")
    result = client.rpc("access_scoped_graph_approval_batch", {
        "p_org_id": org_id, "p_run_id": run_id, "p_environment_name": environment_name,
        "p_environment_id": str(environment_id), "p_batch_id": str(batch_id),
        "p_checkpoint": checkpoint, "p_mode": mode, "p_actor_id": actor_id,
        "p_decisions": decisions, "p_expected_items": expected_items,
    }).execute().data
    if (not isinstance(result, dict) or str(result.get("id")) != str(batch_id)
            or str(result.get("run_id")) != run_id or str(result.get("org_id")) != org_id
            or not isinstance(result.get("items"), list)):
        raise ApprovalBatchError("Approval batch or its original scope changed", code="SCOPE_CHANGED")
    return result


def normalize_batch_for_api(batch: dict[str, Any]) -> dict[str, Any]:
    items = batch.get("items") or []
    return {
        "batchId": str(batch["id"]),
        "runId": str(batch["run_id"]),
        "nodeId": batch["node_id"],
        "status": batch["status"],
        "items": [
            {
                "itemKey": item["item_key"],
                "label": item["label"],
                "sourceNodeId": item.get("source_node_id"),
                "routeToNodeId": item.get("route_to_node_id"),
                "status": item["status"],
                "rejectComment": item.get("reject_comment"),
                "payload": item.get("payload") or {},
            }
            for item in items
        ],
    }


def summarize_batch_items(items: list[dict[str, Any]]) -> dict[str, Any]:
    approved = [item for item in items if item.get("status") == "approved"]
    rejected = [item for item in items if item.get("status") == "rejected"]
    pending = [item for item in items if item.get("status") == "pending"]
    return {
        "approved": approved,
        "rejected": rejected,
        "pending": pending,
        "all_approved": bool(items) and not rejected and not pending,
        "all_rejected": bool(items) and not approved and not pending,
        "has_partial": bool(approved) and bool(rejected) and not pending,
    }
