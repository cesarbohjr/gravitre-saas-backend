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



def batch_begin_checkpoint(batch_id: str, approved_checkpoint: dict[str, Any]) -> dict[str, Any]:
    """Exact identifier-only predecessor emitted by atomic SQL begin."""
    return {
        "version": 1,
        "pause_reason": "batch_begin_unconfirmed",
        **{key: value for key in ("batch_index", "step_index")
           if (value := approved_checkpoint.get(key)) is not None},
        **({"paused_at_node": str(node)} if (node := approved_checkpoint.get("paused_at_node")) is not None else {}),
        "approval_context": {"batch_id": batch_id},
    }


def persist_batch_executor_checkpoint(ctx: Any, checkpoint: dict[str, Any]) -> bool:
    if not ctx.batch_id or ctx.batch_checkpoint_predecessor is None:
        return False
    return ctx.client.rpc("persist_scoped_batch_graph_checkpoint", {
        **effect_scope_params(ctx),
        "p_batch_id": ctx.batch_id,
        # The original begin is generation zero. Do not read the current
        # generation here: an old worker would adopt a successor's authority.
        "p_generation": 0,
        "p_expected": ctx.batch_checkpoint_predecessor,
        "p_checkpoint": checkpoint,
    }).execute().data is True


def batch_retry_requires_reconciliation(run: dict[str, Any]) -> bool:
    params = run.get("parameters")
    marker = params.get("_workflow_batch_continuation") if isinstance(params, dict) else None
    if not isinstance(marker, dict) or marker.get("version") != 1 or marker.get("phase") != "dispatch_started":
        return False
    # A worker can be interrupted after begin authorizes dispatch but before
    # any executor checkpoint is durable. Its absence does not prove no effect.
    return run.get("status") in {
        "running", "verifying", "paused", "cancelled", "failed",
        "partial_success", "verification_inconclusive",
    }
