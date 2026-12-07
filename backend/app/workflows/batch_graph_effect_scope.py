"""Scope shared by batch graph handlers, provider readback, and durable receipts."""
from typing import Any


def effect_scope_params(ctx: Any) -> dict[str, Any]:
    return {
        "p_org_id": ctx.org_id, "p_run_id": ctx.run_id, "p_environment_name": ctx.environment_name,
        "p_environment_id": ctx.batch_environment_id,
        "p_actor_id": getattr(ctx, "actor_id", None) or getattr(ctx, "user_id", None),
        "p_lease": getattr(ctx, "recovery_token", None),
    }


def batch_effect_allowed(ctx: Any) -> bool:
    if not getattr(ctx, "batch_environment_id", None):
        return True
    return ctx.client.rpc("scoped_batch_graph_effect_allowed", effect_scope_params(ctx)).execute().data is True



def batch_retry_requires_reconciliation(run: dict[str, Any]) -> bool:
    params = run.get("parameters")
    marker = params.get("_workflow_batch_continuation") if isinstance(params, dict) else None
    if not isinstance(marker, dict) or marker.get("version") != 1 or marker.get("phase") != "dispatch_started":
        return False
    if run.get("status") in {"running", "verifying", "paused"}:
        return True
    checkpoint = params.get("_graph_execution")
    return (run.get("status") in {"cancelled", "failed", "partial_success", "verification_inconclusive"}
            and isinstance(checkpoint, dict) and checkpoint.get("pause_reason") == "executor_in_flight")
