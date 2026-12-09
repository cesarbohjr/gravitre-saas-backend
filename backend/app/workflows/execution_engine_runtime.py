"""Graph execution runtime: parallel batches, approval pause, per-node policies (STA-136/139/140)."""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Callable

from app.config import Settings
from app.connectors.rate_limit import RateLimitError
from app.core.async_bridge import call_with_resource_retry
from app.core.logging import get_logger, request_id_ctx
from app.services.agent_interrupt_service import AgentExecutionInterrupted, enforce_interrupt
from app.services.council_workflow_service import resolve_active_branch, should_skip_for_branch
from app.workflows.audit import write_audit_event
from app.workflows.builder_sync import _node_to_step
from app.workflows.constants import (
    ERROR_CODE_EMAIL_FAILED,
    ERROR_CODE_RAG_UNAVAILABLE,
    ERROR_CODE_RATE_LIMITED,
    ERROR_CODE_SLACK_FAILED,
    ERROR_CODE_STEP_FAILED,
    ERROR_CODE_VALIDATION,
    ERROR_CODE_WEBHOOK_FAILED,
    RESOURCE_TYPE_WORKFLOW_RUN,
    RUN_STATUS_AWAITING_APPROVAL,
    RUN_STATUS_CANCELLED,
    RUN_STATUS_COMPLETED,
    RUN_STATUS_FAILED,
    RUN_STATUS_PAUSED,
    STEP_STATUS_COMPLETED,
    STEP_STATUS_FAILED,
    STEP_STATUS_SKIPPED,
)
from app.workflows import graph_model as _graph
from app.workflows.graph_model import ExecutionGraph, GraphValidationError
from app.workflows.step_outcome import rollup_summary as _rollup_summary
from app.workflows.step_outcome import snapshot_dict as _snapshot_dict
from app.workflows.step_outcome import status_from_rollup as _status_from_rollup
from app.workflows.step_outcome import step_outcome_rollup as _step_outcome_rollup

_APPROVAL_NODE_TYPES = frozenset({"approval", "human_approval"})
_CHECKPOINT_KEY = "_graph_execution"
_BATCH_READBACK_PENDING = "batch_readback_pending"
_PASSTHROUGH_NODE_TYPES = frozenset({"source", "trigger"})


from app.workflows.registry import StepContext, get_handler
from app.workflows.repository import (
    create_step,
    emit_execute_step_completed,
    emit_execute_step_failed,
    get_run_with_steps,
    merge_run_parameters,
    set_step_running,
    update_run,
    update_step,
)
from app.core.safe_dict import safe_normalize_stored_dict

logger = get_logger(__name__)


@dataclass
class _NodeRunResult:
    node_id: str
    step_index: int
    halt: str | None = None  # failed | paused | cancelled | awaiting_approval
    error: str | None = None
    rate_limited: bool = False


@dataclass
class _GraphRunContext:
    settings: Settings
    org_id: str
    user_id: str
    run_id: str
    graph: "ExecutionGraph"
    edge_dicts: list[dict[str, Any]]
    parameters: dict[str, Any]
    client: Any
    environment_name: str
    node_outputs: dict[str, Any]
    skipped_nodes: list[str]
    step_index: int = 0
    recovery_token: str | None = None
    batch_environment_id: str | None = None
    batch_id: str | None = None
    batch_checkpoint_predecessor: dict[str, Any] | None = None
    terminal_tail_node: str | None = None
    terminal_tail_snapshot: dict[str, Any] | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


def _require_batch_effect_scope(ctx: _GraphRunContext) -> None:
    if getattr(ctx, "batch_environment_id", None) is None:
        return
    from app.workflows.batch_graph_effect_scope import batch_effect_allowed

    try:
        valid = batch_effect_allowed(ctx)
    except Exception:
        valid = False
    if not valid:
        raise GraphValidationError("Original batch environment or recovery ownership changed")


def _node_policy(node: dict[str, Any]) -> dict[str, Any]:
    config = node.get("config") if isinstance(node.get("config"), dict) else {}
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
    on_failure = str(config.get("on_failure") or metadata.get("onFailure") or "fail_workflow").lower()
    if on_failure not in {"retry", "skip", "fail_workflow"}:
        on_failure = "fail_workflow"
    on_reject = str(config.get("on_reject") or metadata.get("onReject") or "fail_workflow").lower()
    if on_reject not in {"fail_workflow", "skip", "route_upstream"}:
        on_reject = "fail_workflow"
    return {
        "on_failure": on_failure,
        "max_retries": max(1, int(config.get("max_retries") or metadata.get("maxRetries") or 1)),
        "retry_backoff_ms": max(0, int(config.get("retry_backoff_ms") or metadata.get("retryBackoffMs") or 200)),
        "on_reject": on_reject,
        "reject_route_node_id": metadata.get("reject_route_node_id") or metadata.get("rejectRouteNodeId"),
    }


def _is_approval_node(node: dict[str, Any]) -> bool:
    node_type = str(node.get("node_type") or node.get("type") or "")
    return node_type in _APPROVAL_NODE_TYPES or bool(node.get("has_approval_gate"))


def _recovery_kind(step_type: str, config: dict[str, Any]) -> str:
    """Classify a step for recovery by catalog identity, not action-name substrings."""
    from app.services.outcome_verification import (
        DELEGATING_STEP_TYPES,
        MUTATING_STEP_TYPES,
        is_write_action,
        step_action,
    )

    lowered = str(step_type or "").lower()
    if lowered in MUTATING_STEP_TYPES:
        return "write"
    if lowered in DELEGATING_STEP_TYPES or "agent" in lowered:
        return "agent_delegation"
    action = step_action({"config": config})
    if action and is_write_action(action):
        return "write"
    if "workflow" in lowered:
        return "workflow"
    return "read"


def _is_ambiguous_failure(exc: Exception) -> bool:
    """The call may have reached the provider; its effect is unknown."""
    code = str(getattr(exc, "code", "") or "").lower()
    if code in {"outcome_uncertain", "connector_timeout"}:
        return True
    return isinstance(exc, (TimeoutError, ConnectionError))


def _recovery_decision_for_failure(
    *,
    step_type: str,
    config: dict[str, Any],
    error_code: str | None,
    exc: Exception,
    retries_used: int,
    retry_budget: int,
):
    from app.services.outcome_recovery_policy import decide_recovery

    kind = _recovery_kind(step_type, config)
    # A timeout/connection break after a mutating request leaves the provider
    # effect unknown. Never blindly replay it; reconcile source state first.
    uncertain = kind in {"write", "workflow", "agent_delegation"} and _is_ambiguous_failure(exc)
    return decide_recovery(
        kind=kind,
        error_code=error_code,
        outcome_uncertain=uncertain,
        retries_used=retries_used,
        retry_budget=retry_budget,
        alternate_capability_available=bool(config.get("alternate_capability_available")),
    )


def _reconcile_step(
    ctx: "_GraphRunContext",
    *,
    step_type: str,
    config: dict[str, Any],
    exc: Exception,
):
    """Settle an ambiguous write against the source of record (never raises)."""
    from app.services.outcome_reconciliation import ReconciliationResult, reconcile_uncertain_write
    from app.services.outcome_verification import step_action
    from app.services.tool_service import tool_context_from_step

    details = getattr(exc, "details", None) if isinstance(getattr(exc, "details", None), dict) else {}
    action = str(details.get("action") or step_action({"config": config}) or "")
    args = (
        safe_normalize_stored_dict(details, key="params")
        if isinstance(details.get("params"), dict)
        else safe_normalize_stored_dict(config, key="params")
    )
    if not action:
        return ReconciliationResult("unknown", "no_action_to_reconcile")
    try:
        step_ctx = StepContext(
            settings=ctx.settings,
            org_id=ctx.org_id,
            user_id=ctx.user_id,
            run_id=ctx.run_id,
            environment_name=ctx.environment_name,
            step_id="reconcile",
            step_type=step_type,
            step_index=0,
            config=config,
            parameters=ctx.parameters,
            step_outputs={},
            client=ctx.client,
            is_dry_run=False,
        )
        tool_ctx = tool_context_from_step(step_ctx)
        if getattr(ctx, "batch_environment_id", None):
            from app.workflows.batch_graph_effect_scope import batch_effect_allowed

            if not batch_effect_allowed(ctx) or not tool_ctx.connector_id:
                return ReconciliationResult("unknown", "original_recovery_scope_unavailable")
            tool_ctx = replace(tool_ctx, batch_environment_id=ctx.batch_environment_id)
        return reconcile_uncertain_write(
            ctx=tool_ctx, invoke_action=action, args=args,
            **({"sealed_record_id": config.get("_recovery_record_id")} if tool_ctx.batch_environment_id else {}),
        )
    except Exception as rec_exc:  # noqa: BLE001
        logger.info("workflow step reconcile failed run_id=%s err=%s", ctx.run_id, rec_exc)
        return ReconciliationResult("unknown", f"reconcile_error:{type(rec_exc).__name__}")


def _build_execution_log(
    *,
    node_id: str,
    step_type: str,
    upstream: dict[str, Any],
    config: dict[str, Any],
    output: dict[str, Any] | None,
    duration_ms: int,
    error_code: str | None = None,
    error_message: str | None = None,
    attempts: int = 1,
) -> str:
    payload = {
        "node_id": node_id,
        "step_type": step_type,
        "duration_ms": duration_ms,
        "attempts": attempts,
        "input": {"upstream_outputs": upstream, "config": config},
        "output": output,
        "model": (output or {}).get("model"),
        "tokens": (output or {}).get("tokens") or (output or {}).get("usage"),
        "error_code": error_code,
        "error_message": error_message,
    }
    return json.dumps(payload, default=str)[:8000]


_EMAIL_STATUSES = frozenset(
    {RUN_STATUS_COMPLETED, "verification_inconclusive", "partial_success", "flagged_for_review"}
)


def _outcome_memory_insight(run_id: Any, final_status: str, errors: list[str] | None) -> str:
    """Keep only run metadata, not possibly proprietary provider error text.

    This derived memory cannot identify a single connector for revocation:
    multiple providers can contribute to one run. The non-retention default is
    independent of the optional per-source lineage feature flag.
    """
    insight = f"Run {run_id} finished with status {final_status}."
    if errors:
        insight += f" {len(errors)} step error(s); details are on the run."
    return insight


def _finalize_run(
    ctx: _GraphRunContext,
    *,
    final_status: str,
    errors: list[str],
    run_error_message: str | None,
    rate_limited: bool,
    batch_snapshot: dict[str, Any] | None = None,
) -> tuple[str, list[dict], list[str], bool]:
    run_with_steps = get_run_with_steps(ctx.client, ctx.org_id, ctx.run_id, ctx.environment_name)
    step_rows = run_with_steps["steps"] if run_with_steps else []
    if final_status == _BATCH_READBACK_PENDING:
        return str((run_with_steps or {}).get("status") or "unknown"), step_rows, errors, rate_limited
    batch_scope = None
    if batch_snapshot is not None or getattr(ctx, "terminal_tail_snapshot", None) is not None:
        if not getattr(ctx, "batch_environment_id", None) or final_status != RUN_STATUS_COMPLETED:
            raise GraphValidationError("Sealed batch terminal recovery context is missing")
        batch_snapshot = batch_snapshot or ctx.terminal_tail_snapshot
        step_rows = batch_snapshot["steps"]
        batch_scope = {"environment_name": ctx.environment_name,
                       "environment_id": ctx.batch_environment_id, "intent_id": batch_snapshot["id"]}
    workflow_id = str((run_with_steps or {}).get("workflow_id") or "") or None

    from app.services.execution_outcome import (
        VerifiedOutputRef,
        finalize_execution_outcome,
        is_terminal_run_status,
        require_workflow_terminal_outcome,
    )

    if is_terminal_run_status(final_status):
        wf_name = "Workflow"
        try:
            if workflow_id:
                wf_row = (
                    ctx.client.table("workflow_defs")
                    .select("name")
                    .eq("org_id", ctx.org_id)
                    .eq("id", workflow_id)
                    .limit(1)
                    .execute()
                )
                if wf_row.data:
                    wf_name = str(wf_row.data[0].get("name") or wf_name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("workflow name lookup skipped run_id=%s error=%s", ctx.run_id, exc)

        outcome_source = "canvas" if (ctx.parameters or {}).get("source") == "canvas" else "api"
        from app.services.connector_output_refs import (
            collect_connector_output_refs,
            primary_vendor_url,
        )
        from app.services.list_populate_honesty import apply_connector_run_honesty

        output_refs = collect_connector_output_refs(step_rows)
        vendor_url = primary_vendor_url(output_refs)
        # Unproven mutating writes + intent-scoped list populate honesty (create ≠ membership).
        params = ctx.parameters if isinstance(ctx.parameters, dict) else {}
        coerced_status, honesty_reason = apply_connector_run_honesty(
            status=final_status,
            step_rows=step_rows,
            output_refs=output_refs,
            parameters=params,
            workflow_name=str(params.get("workflow_name") or wf_name or "") or None,
            workflow_slug=str(params.get("workflow_slug") or "") or None,
        )
        # Per-step identity: each consequential step (catalog write, send, post,
        # delegated agent) must carry its own source-of-record evidence. A count
        # of "verified refs" cannot stand in for which step was proven.
        outcome = _step_outcome_rollup(step_rows)
        coerced_status = _status_from_rollup(coerced_status, outcome)
        workflow_verified = bool(coerced_status == RUN_STATUS_COMPLETED and outcome.unverified == 0)

        finalize_summary = (
            run_error_message
            if coerced_status == RUN_STATUS_FAILED
            else (
                honesty_reason
                or _rollup_summary(outcome, coerced_status)
                or "; ".join(
                    str(ref.get("summary"))
                    for ref in output_refs
                    if ref.get("summary")
                )[:2000]
                or f"Run finished with status {coerced_status}."
            )
        )
        email_context = None
        channel_hints = {"bell": True, "email": False}
        if coerced_status in _EMAIL_STATUSES:
            channel_hints = {"bell": True, "email": True}
            email_context = {
                "kind": "workflow_completion",
                "run_id": ctx.run_id,
                "workflow_name": wf_name,
                "final_status": coerced_status,
            }
        finalize_meta: dict[str, Any] = {
            "path": "execution_engine_runtime",
            "environment": ctx.environment_name,
            "step_results": output_refs,
            "connector_output_refs": output_refs,
            "outcome_rollup": outcome.as_dict(),
            "requires_outcome_verification": outcome.consequential > 0,
            "verification": {
                "verified": workflow_verified,
                "method": "workflow_step_rollup",
                "verified_step_count": outcome.verified,
                "consequential_step_count": outcome.consequential,
                "unverified_step_count": outcome.unverified,
            },
        }
        if honesty_reason:
            finalize_meta["list_populate_honesty_reason"] = honesty_reason
            finalize_meta["outcome_honesty_reason"] = honesty_reason
        from app.services.work_loop_links import play_run_work_object_id

        play_work_object_id = play_run_work_object_id(ctx.settings, params)
        if play_work_object_id:
            finalize_meta["work_object_id"] = play_work_object_id
        finalized = finalize_execution_outcome(
            ctx.client,
            org_id=ctx.org_id,
            status=coerced_status,
            source=outcome_source,
            actor_id=ctx.user_id,
            run_id=ctx.run_id,
            workflow_id=workflow_id,
            error_summary=run_error_message,
            verified_output=VerifiedOutputRef(
                result_url=f"/runs/{ctx.run_id}",
                external_url=vendor_url,
                entity_type="workflow_run",
                entity_id=ctx.run_id,
                integration=next(
                    (str(ref.get("integration")) for ref in output_refs if ref.get("integration")),
                    None,
                ),
                summary=finalize_summary,
            ),
            channel_hints=channel_hints,
            email_context=email_context,
            metadata=finalize_meta,
            **({"batch_terminal_scope": batch_scope} if batch_scope else {}),
        )
        # The finalizer's gates have the last word on what was fanned out.
        coerced_status = require_workflow_terminal_outcome(
            ctx.client, finalized, run_id=ctx.run_id,
        )
        final_status = coerced_status
        if final_status == RUN_STATUS_COMPLETED:
            try:
                from app.marketplace.adoption import maybe_record_workflow_adoption

                maybe_record_workflow_adoption(
                    ctx.client,
                    org_id=ctx.org_id,
                    run_id=ctx.run_id,
                    final_status=final_status,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "marketplace adoption hook skipped org_id=%s run_id=%s error=%s",
                    ctx.org_id,
                    ctx.run_id,
                    str(exc),
                )
        if final_status in {RUN_STATUS_COMPLETED, RUN_STATUS_FAILED}:
            try:
                from app.services.agent_memory_service import create_agent_memory

                run_meta = run_with_steps or {}
                wf_id = str(run_meta.get("workflow_id") or "")
                params = run_meta.get("parameters") if isinstance(run_meta.get("parameters"), dict) else {}
                agent_id = str(params.get("agent_id") or params.get("agentId") or "")
                if wf_id and agent_id:
                    # Positive procedural learning must be backed by verified outcome
                    # evidence. Failed runs may still be retained as failure evidence;
                    # an executed-but-unverified run must never train a "successful"
                    # procedure merely because its graph reached a terminal node.
                    may_learn = final_status == RUN_STATUS_FAILED or workflow_verified
                    if may_learn:
                        insight = _outcome_memory_insight(ctx.run_id, final_status, errors)
                        create_agent_memory(
                            ctx.settings,
                            ctx.client,
                            ctx.org_id,
                            agent_id,
                            user_id=ctx.user_id or None,
                            content=f"Workflow {wf_id} outcome={final_status}: {insight}",
                            category="pattern",
                            provenance="outcome_learning",
                            confidence=70 if workflow_verified else 55,
                        )
            except Exception as exc:  # noqa: BLE001
                logger.debug(
                    "workflow_outcome_learning_skipped org_id=%s run_id=%s error=%s",
                    ctx.org_id,
                    ctx.run_id,
                    exc,
                )
    else:
        update_run(
            client=ctx.client,
            run_id=ctx.run_id,
            status=final_status,
            completed_at=None,
            error_message=run_error_message,
        )
    return final_status, step_rows, errors, rate_limited


def _save_graph_checkpoint(
    ctx: _GraphRunContext,
    *,
    paused_at_node: str,
    batch_index: int,
    approval_context: dict[str, Any] | None = None,
    pause_reason: str | None = None,
    terminal_tail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    checkpoint = {
        "paused_at_node": paused_at_node,
        "batch_index": batch_index,
        "step_index": ctx.step_index,
        "node_outputs": ctx.node_outputs,
        "skipped_nodes": ctx.skipped_nodes,
        "approval_context": approval_context or {},
        "nodes": list(ctx.graph.nodes_by_id.values()),
        "edges": _graph.graph_edge_dicts(ctx.graph),
    }
    if pause_reason:
        checkpoint["pause_reason"] = pause_reason
    if terminal_tail is not None:
        checkpoint["terminal_tail"] = terminal_tail
        # Neither the provider handler nor subsequent traversal can mutate
        # the checkpoint used as the SQL compare-and-set value.
        checkpoint = deepcopy(checkpoint)
    if getattr(ctx, "batch_environment_id", None) and pause_reason == "executor_in_flight":
        from app.workflows.batch_graph_effect_scope import persist_batch_executor_checkpoint

        checkpoint = deepcopy(checkpoint)
        if not persist_batch_executor_checkpoint(ctx, checkpoint):
            raise GraphValidationError("Batch executor checkpoint ownership changed")
        ctx.batch_checkpoint_predecessor = deepcopy(checkpoint)
        return checkpoint

    params: dict[str, Any] = {
        _CHECKPOINT_KEY: checkpoint,
        "paused_at_node": paused_at_node,
    }
    if approval_context is not None:
        params["approval_context"] = approval_context
    merge_run_parameters(ctx.client, ctx.run_id, params)
    return checkpoint


def _save_checkpoint(
    ctx: _GraphRunContext,
    *,
    paused_at_node: str,
    batch_index: int,
    approval_context: dict[str, Any],
) -> None:
    _save_graph_checkpoint(
        ctx,
        paused_at_node=paused_at_node,
        batch_index=batch_index,
        approval_context=approval_context,
    )
    update_run(ctx.client, ctx.run_id, status=RUN_STATUS_AWAITING_APPROVAL)


def _skip_untaken_branch_node(
    ctx: _GraphRunContext,
    node: dict[str, Any],
    node_id: str,
    step_index: int,
    untaken: dict[str, Any],
) -> _NodeRunResult:
    """Record a node on a branch the IF / Switch / Decision did not choose, without running it."""
    with ctx.lock:
        ctx.node_outputs[node_id] = untaken
        ctx.skipped_nodes.append(node_id)
    step_def = _node_to_step(node, ctx.graph.nodes_by_id, ctx.edge_dicts)
    if step_def is None or _is_approval_node(node):
        return _NodeRunResult(node_id, step_index)
    step_id = str(step_def["id"])
    created = create_step(
        client=ctx.client,
        run_id=ctx.run_id,
        org_id=ctx.org_id,
        step_id=step_id,
        step_index=step_index,
        step_name=str(step_def.get("name") or step_id),
        step_type=str(step_def["type"]),
    )
    now = datetime.now(timezone.utc).isoformat()
    update_step(
        client=ctx.client,
        step_uuid=str(created["id"]),
        status=STEP_STATUS_SKIPPED,
        input_snapshot={},
        output_snapshot=untaken,
        completed_at=now,
    )
    emit_execute_step_completed(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, step_index, step_id)
    return _NodeRunResult(node_id, step_index + 1)


def _execute_graph_node(ctx: _GraphRunContext, node_id: str, step_index: int) -> _NodeRunResult:
    if ctx.recovery_token:
        alive = ctx.client.rpc("assert_graph_recovery_lease", {
            "p_run_id": ctx.run_id, "p_token": ctx.recovery_token,
        }).execute().data
        if alive is not True:
            return _NodeRunResult(node_id, step_index, halt="failed",
                                  error="Recovery lease lost; new provider action refused")
    try:
        _require_batch_effect_scope(ctx)
    except GraphValidationError as exc:
        return _NodeRunResult(node_id, step_index, halt="failed", error=str(exc))
    try:
        enforce_interrupt(ctx.client, ctx.org_id, "workflow_run", ctx.run_id, actor_id=ctx.user_id)
    except AgentExecutionInterrupted as exc:
        return _NodeRunResult(node_id, step_index, halt="paused" if exc.signal == "pause" else "cancelled")

    node = ctx.graph.nodes_by_id[node_id]
    policy = _node_policy(node)

    with ctx.lock:
        untaken = _graph.untaken_branch_reason(ctx.graph, node_id, ctx.node_outputs, ctx.skipped_nodes)
    if untaken is not None:
        return _skip_untaken_branch_node(ctx, node, node_id, step_index, untaken)

    if _is_approval_node(node):
        upstream = _graph._upstream_outputs(ctx.graph, node_id, ctx.node_outputs)
        node_metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
        approval_context = {
            "node_id": node_id,
            "node_name": node.get("name") or node.get("title") or node_id,
            "upstream_outputs": upstream,
            "prompt": node_metadata.get("prompt") or node.get("description") or "Approve to continue",
            "on_reject": policy["on_reject"],
            "reject_route_node_id": policy.get("reject_route_node_id"),
        }
        try:
            from app.workflows.approval_batch_service import create_approval_batch

            batch = create_approval_batch(
                ctx.client,
                org_id=ctx.org_id,
                run_id=ctx.run_id,
                node_id=node_id,
                approval_context=approval_context,
                node_metadata=node_metadata,
            )
            if batch:
                approval_context["batch_id"] = str(batch["id"])
                approval_context["batch_items"] = [
                    {
                        "itemKey": item["item_key"],
                        "label": item["label"],
                        "status": item["status"],
                        "sourceNodeId": item.get("source_node_id"),
                    }
                    for item in (batch.get("items") or [])
                ]
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "approval batch creation skipped run_id=%s node_id=%s error=%s",
                ctx.run_id,
                node_id,
                str(exc),
            )
        with ctx.lock:
            ctx.node_outputs[node_id] = {"awaiting_approval": True, "approval_context": approval_context}
        return _NodeRunResult(node_id, step_index, halt="awaiting_approval", error=json.dumps(approval_context))

    step_def = _node_to_step(node, ctx.graph.nodes_by_id, ctx.edge_dicts)
    if step_def is None:
        with ctx.lock:
            ctx.node_outputs[node_id] = {"passthrough": True, "node_type": node.get("node_type")}
        return _NodeRunResult(node_id, step_index + 1)

    step_id = str(step_def["id"])
    step_name = str(step_def.get("name") or step_id)
    step_type = str(step_def["type"])
    config = safe_normalize_stored_dict(step_def, key='config')
    if isinstance(step_def.get("metadata"), dict):
        config["metadata"] = step_def["metadata"]

    upstream = _graph._upstream_outputs(ctx.graph, node_id, ctx.node_outputs)
    merged_parameters = {
        **ctx.parameters,
        "upstream_outputs": upstream,
        "skipped_nodes": list(ctx.skipped_nodes),
    }

    created = create_step(
        client=ctx.client,
        run_id=ctx.run_id,
        org_id=ctx.org_id,
        step_id=step_id,
        step_index=step_index,
        step_name=step_name,
        step_type=step_type,
    )
    step_uuid = str(created["id"])
    step_started = datetime.now(timezone.utc).isoformat()
    set_step_running(ctx.client, step_uuid, step_started)

    # A direct external write or nested workflow must not dispatch before a
    # durable pre-dispatch graph checkpoint exists. Delegated agent execution
    # remains under its own queue safeguards, not this recovery sweep.
    # A crash between provider commit
    # and the step receipt leaves a 'running' SQL step and this checkpoint,
    # which the orphan reconciler can identify and read back safely.
    terminal_checkpoint = None
    recovery_kind = _recovery_kind(step_type, config)
    if recovery_kind in {"write", "workflow"}:
        # Preserve narrow, deterministic lookup selectors before any outbound
        # call. Without them a process-loss readback could be inconclusive
        # even though the source resource is uniquely addressable.
        from app.services.tool_service import params_for_step

        prepared = (
            params_for_step(
                step_type, config, merged_parameters,
                step_outputs=dict(ctx.node_outputs),
            )
            if step_type == "invoke_tool" else {}
        )
        selectors = {
            k: v for k, v in (prepared or {}).items()
            if k in {"id", "record_id", "object_id", "contact_id", "company_id",
                     "deal_id", "ticket_id", "entity_id", "email", "domain",
                     "external_id", "externalId", "sku", "phone"}
            and isinstance(v, (str, int))
        }
        recovery_config = {**config, "params": selectors}
        update_step(
            client=ctx.client,
            step_uuid=step_uuid,
            status="running",
            input_snapshot={"config": recovery_config},
        )
        with ctx.lock:
            # Written only by the scoped serial executor after reaching the
            # actual last traversal slot. Settlement alone cannot mint it.
            terminal_tail = (
                {"version": 1, "node_id": node_id, "step_id": step_uuid, "step_index": step_index}
                if getattr(ctx, "terminal_tail_node", None) == node_id
                and step_type == "invoke_tool" and recovery_kind == "write" else None
            )
            saved = _save_graph_checkpoint(
                ctx,
                paused_at_node=node_id,
                batch_index=_batch_index_for_node(_graph.topological_batches(ctx.graph), node_id),
                pause_reason="executor_in_flight",
                terminal_tail=terminal_tail,
            )
            if terminal_tail is not None:
                terminal_checkpoint = saved

    active_branch = resolve_active_branch(ctx.node_outputs)
    if should_skip_for_branch(config, active_branch):
        skipped_output = {
            "skipped": True,
            "reason": "branch_mismatch",
            "when_branch": config.get("when_branch"),
            "active_branch": active_branch,
            "upstream_outputs": upstream,
        }
        with ctx.lock:
            ctx.node_outputs[node_id] = skipped_output
        update_step(
            client=ctx.client,
            step_uuid=step_uuid,
            status=STEP_STATUS_SKIPPED,
            input_snapshot={"upstream_outputs": upstream},
            output_snapshot=skipped_output,
            logs=_build_execution_log(
                node_id=node_id,
                step_type=step_type,
                upstream=upstream,
                config=config,
                output=skipped_output,
                duration_ms=0,
            ),
            completed_at=datetime.now(timezone.utc).isoformat(),
        )
        emit_execute_step_completed(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, step_index, step_id)
        return _NodeRunResult(node_id, step_index + 1)

    attempts = 0
    max_attempts = policy["max_retries"] if policy["on_failure"] == "retry" else 1
    last_exc: Exception | None = None
    while attempts < max_attempts:
        attempts += 1
        batch_effect_returned = False
        try:
            handler = get_handler(step_type)
            if not handler.supports_execute:
                raise ValueError(f"Invalid step type for execute: {step_type}")
            with ctx.lock:
                step_outputs_snapshot = dict(ctx.node_outputs)
            context = StepContext(
                settings=ctx.settings,
                org_id=ctx.org_id,
                user_id=ctx.user_id,
                run_id=ctx.run_id,
                environment_name=ctx.environment_name,
                step_id=step_id,
                step_type=step_type,
                step_index=step_index,
                config=config,
                parameters=merged_parameters,
                step_outputs=step_outputs_snapshot,
                client=ctx.client,
                is_dry_run=False,
                plan_id=(merged_parameters or {}).get("plan_id")
                or (merged_parameters or {}).get("parent_plan_id"),
                conversation_id=(merged_parameters or {}).get("conversation_id"),
                durable_checkpoint=(merged_parameters or {}).get("durable_checkpoint"),
                batch_environment_id=ctx.batch_environment_id,
                recovery_token=ctx.recovery_token,
                graph_step_uuid=step_uuid,
            )
            _require_batch_effect_scope(ctx)
            output = call_with_resource_retry(handler.execute, context)
            batch_effect_returned = bool(ctx.batch_environment_id and
                                         _recovery_kind(step_type, config) in {"write", "workflow", "agent_delegation"})
            if isinstance(output, dict):
                output = {**output, "upstream_outputs": upstream}
            else:
                output = {"result": output, "upstream_outputs": upstream}
            with ctx.lock:
                ctx.node_outputs[node_id] = output
            completed_at = datetime.now(timezone.utc).isoformat()
            duration_ms = int(
                (datetime.fromisoformat(completed_at) - datetime.fromisoformat(step_started)).total_seconds() * 1000
            )
            settled_input = {"upstream_outputs": upstream, "config": config}
            logs = _build_execution_log(
                node_id=node_id, step_type=step_type, upstream=upstream, config=config,
                output=output, duration_ms=duration_ms, attempts=attempts,
            )
            if terminal_checkpoint is not None:
                from app.workflows.batch_graph_effect_scope import effect_scope_params

                # JSON checkpoint + the exact pre-dispatch input are CAS
                # fences. A refusal must never fall back to an ordinary write.
                try:
                    snapshot = ctx.client.rpc("persist_scoped_batch_graph_tail_receipt", {
                        **effect_scope_params(ctx), "p_checkpoint": terminal_checkpoint,
                        "p_step_id": step_uuid, "p_step_input": {"config": recovery_config},
                        "p_input": settled_input, "p_output": output, "p_logs": logs, "p_completed_at": completed_at,
                    }).execute().data
                except Exception:  # The commit may already have happened.
                    snapshot = None
                if (not isinstance(snapshot, dict) or not snapshot.get("id")
                        or not isinstance(snapshot.get("steps"), list) or not snapshot["steps"]):
                    return _NodeRunResult(
                        node_id, step_index + 1, halt=_BATCH_READBACK_PENDING,
                        error="Original terminal receipt could not be confirmed; no action was retried",
                    )
                ctx.terminal_tail_snapshot = snapshot
            else:
                update_step(
                    client=ctx.client, step_uuid=step_uuid, status=STEP_STATUS_COMPLETED,
                    input_snapshot=settled_input, output_snapshot=output, logs=logs, completed_at=completed_at,
                )
            batch_effect_returned = False
            emit_execute_step_completed(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, step_index, step_id)
            try:
                from app.services.workflow_execution_strategy import workflow_observation
                from app.workflows.audit import write_audit_event as _write_child_obs
                from app.workflows.constants import RESOURCE_TYPE_WORKFLOW_RUN as _RT_RUN

                parent_plan = getattr(context, "plan_id", None)
                if parent_plan and bool(
                    getattr(ctx.settings, "convergence_p5_workflow_child_identity_v1", True)
                ):
                    obs = workflow_observation(
                        plan_id=str(parent_plan),
                        step_id=step_id,
                        workflow_id=str(ctx.run_id or ""),
                        result=output if isinstance(output, dict) else {"result": output},
                    )
                    _write_child_obs(
                        ctx.client,
                        ctx.org_id,
                        ctx.user_id,
                        action="workflow.child.observation",
                        resource_type=_RT_RUN,
                        resource_id=ctx.run_id,
                        metadata={
                            "plan_id": obs.plan_id,
                            "conversation_id": getattr(context, "conversation_id", None),
                            "durable_checkpoint": getattr(context, "durable_checkpoint", None),
                            "step_id": step_id,
                            "observation_id": obs.observation_id,
                            "success": obs.success,
                            "hmac_bypass": False,
                            "execution_mode": "graph",
                        },
                    )
            except Exception:  # noqa: BLE001
                pass
            write_audit_event(
                ctx.client,
                ctx.org_id,
                ctx.user_id,
                action="workflow.execute.step_timing",
                resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
                resource_id=ctx.run_id,
                metadata={
                    "step_id": step_id,
                    "node_id": node_id,
                    "step_type": step_type,
                    "duration_ms": duration_ms,
                    "execution_mode": "graph",
                    "parallel_batch": True,
                    "attempts": attempts,
                },
            )
            return _NodeRunResult(node_id, step_index + 1)
        except RateLimitError as exc:
            if terminal_checkpoint is not None and getattr(ctx, "terminal_tail_snapshot", None) is not None:
                return _NodeRunResult(node_id, step_index + 1)
            last_exc = exc
            if policy["on_failure"] == "skip":
                break
            recovery = _recovery_decision_for_failure(
                step_type=step_type,
                config=config,
                error_code="rate_limited",
                exc=exc,
                retries_used=attempts,
                retry_budget=max_attempts,
            )
            if attempts < max_attempts and recovery.may_retry:
                time.sleep(policy["retry_backoff_ms"] / 1000.0)
                continue
            return _handle_node_failure(
                ctx, node_id, step_uuid, step_started, step_index, step_id, step_type, upstream, config,
                ERROR_CODE_RATE_LIMITED, "Rate limit exceeded", exc, rate_limited=True, policy=policy,
            )
        except ValueError as exc:
            if terminal_checkpoint is not None and getattr(ctx, "terminal_tail_snapshot", None) is not None:
                return _NodeRunResult(node_id, step_index + 1)
            last_exc = exc
            if policy["on_failure"] == "skip":
                break
            recovery = _recovery_decision_for_failure(
                step_type=step_type,
                config=config,
                error_code="validation_error",
                exc=exc,
                retries_used=attempts,
                retry_budget=max_attempts,
            )
            if attempts < max_attempts and recovery.may_retry:
                time.sleep(policy["retry_backoff_ms"] / 1000.0)
                continue
            return _handle_node_failure(
                ctx, node_id, step_uuid, step_started, step_index, step_id, step_type, upstream, config,
                ERROR_CODE_VALIDATION, str(exc)[:500], exc, policy=policy,
            )
        except Exception as exc:
            if terminal_checkpoint is not None and getattr(ctx, "terminal_tail_snapshot", None) is not None:
                return _NodeRunResult(node_id, step_index + 1)
            last_exc = exc
            if (ctx.batch_environment_id and (batch_effect_returned or _is_ambiguous_failure(exc))
                    and _recovery_kind(step_type, config) in {"write", "workflow", "agent_delegation"}):
                return _NodeRunResult(node_id, step_index + 1, halt=_BATCH_READBACK_PENDING,
                                      error="External effect needs independent verification; no action was retried")
            if policy["on_failure"] == "skip":
                break
            recovery = _recovery_decision_for_failure(
                step_type=step_type,
                config=config,
                error_code="timeout" if isinstance(exc, TimeoutError) else "step_failed",
                exc=exc,
                retries_used=attempts,
                retry_budget=max_attempts,
            )
            if attempts < max_attempts and recovery.may_retry:
                time.sleep(policy["retry_backoff_ms"] / 1000.0)
                continue
            if recovery.requires_reconciliation:
                recon = _reconcile_step(ctx, step_type=step_type, config=config, exc=exc)
                if recon.state == "applied":
                    # The change is in the source of record: the step succeeded.
                    output = {
                        "reconciled": True,
                        "invoke_action": (recon.evidence or {}).get("action") or config.get("action"),
                        "resource_id": recon.resource_id,
                        "verification": {**dict(recon.evidence or {}), "method": "reconcile_lookup"}
                        if not (recon.evidence or {}).get("method")
                        else dict(recon.evidence),
                        "outcome_verified": True,
                        "upstream_outputs": upstream,
                    }
                    with ctx.lock:
                        ctx.node_outputs[node_id] = output
                    update_step(
                        client=ctx.client,
                        step_uuid=step_uuid,
                        status=STEP_STATUS_COMPLETED,
                        input_snapshot={"upstream_outputs": upstream, "config": config},
                        output_snapshot=output,
                        completed_at=datetime.now(timezone.utc).isoformat(),
                    )
                    emit_execute_step_completed(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, step_index, step_id)
                    return _NodeRunResult(node_id, step_index + 1)
                if recon.state == "not_applied" and attempts < max_attempts:
                    # Proven absent: one more attempt cannot duplicate it.
                    time.sleep(policy["retry_backoff_ms"] / 1000.0)
                    continue
                config = {
                    **config,
                    "outcome_recovery": {
                        "action": recovery.action,
                        "reason": recovery.reason,
                        "requires_reconciliation": recon.state != "not_applied",
                        "reconciliation": recon.as_dict(),
                    },
                }
                if recon.state == "unknown":
                    return _handle_node_failure(
                        ctx, node_id, step_uuid, step_started, step_index, step_id, step_type, upstream, config,
                        "outcome_uncertain",
                        "The connected system did not confirm this change, and Gravitre could not tell "
                        "whether it was applied. It was not retried, to avoid a duplicate.",
                        exc,
                        policy=policy,
                    )
            from app.services.canvas_write_gate import (
                CANVAS_WRITE_AUTHORITY_BLOCKED,
                user_facing_message_from_write_authority_error,
            )

            write_gate_msg = user_facing_message_from_write_authority_error(exc)
            if write_gate_msg:
                code, message = CANVAS_WRITE_AUTHORITY_BLOCKED, write_gate_msg
            else:
                code = ERROR_CODE_STEP_FAILED
                message = "Step execution failed"
                if "rag" in step_type.lower():
                    code, message = ERROR_CODE_RAG_UNAVAILABLE, "Retrieval temporarily unavailable"
                elif "slack" in step_type.lower():
                    code, message = ERROR_CODE_SLACK_FAILED, "Slack send failed"
                elif "email" in step_type.lower():
                    code, message = ERROR_CODE_EMAIL_FAILED, "Email send failed"
                elif "webhook" in step_type.lower():
                    code, message = ERROR_CODE_WEBHOOK_FAILED, "Webhook send failed"
            return _handle_node_failure(
                ctx, node_id, step_uuid, step_started, step_index, step_id, step_type, upstream, config,
                code, message, exc, policy=policy,
            )

    if policy["on_failure"] == "skip":
        skipped_output = {
            "skipped": True,
            "reason": "on_failure_skip",
            "error": str(last_exc) if last_exc else "unknown",
            "upstream_outputs": upstream,
        }
        with ctx.lock:
            ctx.node_outputs[node_id] = skipped_output
            ctx.skipped_nodes.append(node_id)
        update_step(
            client=ctx.client,
            step_uuid=step_uuid,
            status=STEP_STATUS_SKIPPED,
            input_snapshot={"upstream_outputs": upstream},
            output_snapshot=skipped_output,
            logs=_build_execution_log(
                node_id=node_id,
                step_type=step_type,
                upstream=upstream,
                config=config,
                output=skipped_output,
                duration_ms=0,
                error_message=str(last_exc) if last_exc else None,
                attempts=attempts,
            ),
            completed_at=datetime.now(timezone.utc).isoformat(),
        )
        emit_execute_step_completed(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, step_index, step_id)
        return _NodeRunResult(node_id, step_index + 1)

    return _NodeRunResult(node_id, step_index, halt="failed", error=str(last_exc) if last_exc else "Step failed")


def _handle_node_failure(
    ctx: _GraphRunContext,
    node_id: str,
    step_uuid: str,
    step_started: str,
    step_index: int,
    step_id: str,
    step_type: str,
    upstream: dict[str, Any],
    config: dict[str, Any],
    code: str,
    message: str,
    exc: Exception,
    *,
    rate_limited: bool = False,
    policy: dict[str, Any],
) -> _NodeRunResult:
    if policy["on_failure"] == "skip":
        skipped_output = {"skipped": True, "reason": "on_failure_skip", "error": message, "upstream_outputs": upstream}
        with ctx.lock:
            ctx.skipped_nodes.append(node_id)
            ctx.node_outputs[node_id] = skipped_output
        update_step(
            client=ctx.client,
            step_uuid=step_uuid,
            status=STEP_STATUS_SKIPPED,
            input_snapshot={"upstream_outputs": upstream},
            output_snapshot=skipped_output,
            logs=_build_execution_log(
                node_id=node_id,
                step_type=step_type,
                upstream=upstream,
                config=config,
                output=skipped_output,
                duration_ms=0,
                error_code=code,
                error_message=message,
            ),
            completed_at=datetime.now(timezone.utc).isoformat(),
        )
        emit_execute_step_completed(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, step_index, step_id)
        return _NodeRunResult(node_id, step_index + 1)

    duration_ms = int(
        (datetime.now(timezone.utc) - datetime.fromisoformat(step_started)).total_seconds() * 1000
    )
    update_step(
        client=ctx.client,
        step_uuid=step_uuid,
        status=STEP_STATUS_FAILED,
        # Keep the step's config so a later retry can reconcile the exact request.
        input_snapshot={"upstream_outputs": upstream, "config": config},
        error_code=code,
        error_message=message,
        is_retryable=code == ERROR_CODE_RAG_UNAVAILABLE,
        logs=_build_execution_log(
            node_id=node_id,
            step_type=step_type,
            upstream=upstream,
            config=config,
            output=None,
            duration_ms=duration_ms,
            error_code=code,
            error_message=message,
        ),
        completed_at=datetime.now(timezone.utc).isoformat(),
    )
    emit_execute_step_failed(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, step_index, step_id, code)
    write_audit_event(
        ctx.client,
        ctx.org_id,
        ctx.user_id,
        action="workflow.execute.step_timing",
        resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
        resource_id=ctx.run_id,
        metadata={
            "step_id": step_id,
            "node_id": node_id,
            "step_type": step_type,
            "duration_ms": duration_ms,
            "execution_mode": "graph",
            "error_code": code,
        },
    )
    result = _NodeRunResult(node_id, step_index, halt="failed", error=str(exc))
    result.rate_limited = rate_limited
    return result


def _batch_requires_serial(ctx: _GraphRunContext, batch: list[str]) -> bool:
    if len(batch) <= 1:
        return True
    # Shared run parameters contain a single graph checkpoint. Serialize
    # direct connector writes and nested workflows so their durable journals
    # cannot overwrite one another. Parallel agent delegation stays unchanged;
    # it is NOT yet eligible for automatic stale graph restart.
    for nid in batch:
        node = ctx.graph.nodes_by_id[nid]
        if _is_approval_node(node):
            return True
        step = _node_to_step(node, ctx.graph.nodes_by_id, ctx.edge_dicts)
        if step and _recovery_kind(
            str(step.get("type") or ""),
            safe_normalize_stored_dict(step, key="config"),
        ) in {"write", "workflow"}:
            return True
    return False


def _batch_index_for_node(batches: list[list[str]], node_id: str) -> int:
    for idx, batch in enumerate(batches):
        if node_id in batch:
            return idx
    raise GraphValidationError(f"Node {node_id} not found in execution graph")


def _downstream_node_ids(graph: ExecutionGraph, node_id: str) -> set[str]:
    from collections import deque

    seen: set[str] = set()
    queue: deque[str] = deque(graph.successors.get(node_id, []))
    while queue:
        current = queue.popleft()
        if current in seen:
            continue
        seen.add(current)
        queue.extend(graph.successors.get(current, []))
    return seen


def _node_outputs_from_completed_steps(steps: list[dict[str, Any]]) -> dict[str, Any]:
    outputs: dict[str, Any] = {}
    for step in steps:
        status = str(step.get("status") or "")
        if status not in {STEP_STATUS_COMPLETED, STEP_STATUS_SKIPPED}:
            continue
        node_id = str(step.get("step_id") or "")
        snapshot = step.get("output_snapshot")
        if node_id and isinstance(snapshot, dict):
            outputs[node_id] = snapshot
    return outputs


def _synthesize_nodes_from_definition_steps(
    definition: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Recover a linear graph from chat-orchestration ``definition.steps`` snapshots."""
    raw_steps = definition.get("steps") if isinstance(definition.get("steps"), list) else []
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    prev_id: str | None = None
    for idx, step in enumerate(raw_steps, start=1):
        if not isinstance(step, dict):
            continue
        nid = str(step.get("id") or step.get("step_id") or f"step_{idx}")
        action = str(step.get("invoke_action") or step.get("action") or "").strip()
        config = safe_normalize_stored_dict(step, key='config') if isinstance(step.get("config"), dict) else {}
        if action:
            config.setdefault("tool_action", action)
            config.setdefault("action", action)
        nodes.append(
            {
                "id": nid,
                "node_type": str(step.get("node_type") or step.get("type") or "connector"),
                "type": str(step.get("type") or "connector"),
                "name": str(step.get("name") or step.get("label") or f"Step {idx}"),
                "config": config,
            }
        )
        if prev_id:
            edges.append(
                {"from": prev_id, "to": nid, "from_node_id": prev_id, "to_node_id": nid}
            )
        prev_id = nid
    return nodes, edges


def _graph_from_run(run: dict[str, Any]) -> tuple[ExecutionGraph, list[list[str]]]:
    definition = run.get("definition_snapshot") or {}
    if not isinstance(definition, dict):
        definition = {}
    graph_payload = definition.get("graph") if isinstance(definition.get("graph"), dict) else {}
    nodes = graph_payload.get("nodes") or definition.get("nodes") or []
    edges = graph_payload.get("edges") or definition.get("edges") or []
    if not nodes:
        # Legacy chat_orchestration runs stored steps without graph.nodes — Retry
        # used to hard-fail with "Graph has no nodes". Synthesize a linear graph.
        nodes, edges = _synthesize_nodes_from_definition_steps(definition)
    if not nodes:
        source = str(
            definition.get("source")
            or (run.get("parameters") or {}).get("source")
            or ""
        )
        if source == "chat_orchestration":
            raise GraphValidationError(
                "This chat orchestration run has no executable graph for Retry step. "
                "Re-run the plan from Chat instead."
            )
    graph = _graph.build_execution_graph(nodes, edges)
    _graph.validate_execution_graph(graph)
    return graph, _graph.topological_batches(graph)


def _run_graph_batches(
    ctx: _GraphRunContext,
    batches: list[list[str]],
    *,
    start_batch: int = 0,
    skip_nodes_with_outputs: bool = False,
) -> tuple[str, list[str], bool]:
    errors: list[str] = []
    rate_limited = False

    for batch_idx, batch in enumerate(batches[start_batch:], start=start_batch):
        node_ids = batch
        if skip_nodes_with_outputs:
            node_ids = [node_id for node_id in batch if node_id not in ctx.node_outputs]
        if not node_ids:
            continue

        base_index = ctx.step_index
        if ctx.batch_environment_id or _batch_requires_serial(ctx, node_ids):
            outcomes = []
            for offset, node_id in enumerate(node_ids):
                if (ctx.batch_environment_id and batch_idx == len(batches) - 1
                        and offset == len(node_ids) - 1
                        and all(other == node_id or other in ctx.node_outputs for other in ctx.graph.nodes_by_id)):
                    ctx.terminal_tail_node = node_id
                try:
                    result = call_with_resource_retry(_execute_graph_node, ctx, node_id, base_index + offset)
                finally:
                    if ctx.batch_environment_id:
                        ctx.terminal_tail_node = None
                outcomes.append(result)
                if ctx.batch_environment_id and result.halt:
                    break  # never dispatch a sibling after a scoped halt
        else:
            outcomes = []
            with ThreadPoolExecutor(max_workers=min(len(node_ids), 8)) as pool:
                futures = {
                    pool.submit(
                        call_with_resource_retry,
                        _execute_graph_node,
                        ctx,
                        node_id,
                        base_index + offset,
                    ): node_id
                    for offset, node_id in enumerate(node_ids)
                }
                by_node = {}
                for future in as_completed(futures):
                    by_node[futures[future]] = future.result()
                outcomes = [by_node[nid] for nid in node_ids]

        ctx.step_index = max((o.step_index for o in outcomes), default=ctx.step_index)

        for outcome in outcomes:
            if outcome.rate_limited:
                rate_limited = True
            if outcome.halt == _BATCH_READBACK_PENDING:
                errors.append(outcome.error or "External effect needs independent verification")
                return _BATCH_READBACK_PENDING, errors, rate_limited
            if outcome.halt == "awaiting_approval":
                approval_context = json.loads(outcome.error or "{}")
                _save_checkpoint(ctx, paused_at_node=outcome.node_id, batch_index=batch_idx, approval_context=approval_context)
                return RUN_STATUS_AWAITING_APPROVAL, errors, rate_limited
            if outcome.halt == "paused":
                _save_graph_checkpoint(
                    ctx,
                    paused_at_node=outcome.node_id,
                    batch_index=batch_idx,
                    pause_reason="operator_interrupt",
                )
                update_run(ctx.client, ctx.run_id, status=RUN_STATUS_PAUSED)
                return RUN_STATUS_PAUSED, errors, rate_limited
            if outcome.halt == "cancelled":
                errors.append("Interrupted by operator")
                return RUN_STATUS_CANCELLED, errors, rate_limited
            if outcome.halt == "failed":
                errors.append(outcome.error or "Step failed")
                return RUN_STATUS_FAILED, errors, rate_limited

    return RUN_STATUS_COMPLETED, errors, rate_limited


def execute_workflow_graph(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    parameters: dict[str, Any],
    client: Any,
    environment_name: str = "default",
    steps_exist: bool = False,
) -> tuple[str, list[dict], list[str], bool]:
    """Execute a builder graph in topological batches with upstream context."""
    del steps_exist  # reserved for resume/idempotency
    graph = _graph.build_execution_graph(nodes, edges)
    _graph.validate_execution_graph(graph)
    batches = _graph.topological_batches(graph)

    ctx = _GraphRunContext(
        settings=settings,
        org_id=org_id,
        user_id=user_id,
        run_id=run_id,
        graph=graph,
        edge_dicts=_graph.graph_edge_dicts(graph),
        parameters=dict(parameters or {}),
        client=client,
        environment_name=environment_name,
        node_outputs={},
        skipped_nodes=[],
    )

    def _run_batches() -> tuple[str, list[str], bool]:
        return _run_graph_batches(
            ctx, batches, skip_nodes_with_outputs=bool(ctx.node_outputs)
        )

    try:
        final_status, errors, rate_limited = call_with_resource_retry(_run_batches)
    except Exception as exc:  # noqa: BLE001
        logger.exception("workflow_graph_execute_crashed run_id=%s", run_id)
        final_status, errors, rate_limited = RUN_STATUS_FAILED, [str(exc)], False
    run_error_message = errors[0] if errors else None
    return call_with_resource_retry(
        _finalize_run,
        ctx,
        final_status=final_status,
        errors=errors,
        run_error_message=run_error_message,
        rate_limited=rate_limited,
    )


def _resume_graph_from_node(
    ctx: _GraphRunContext,
    batches: list[list[str]],
    *,
    start_node_id: str,
    batch_index: int,
    node_output_patch: dict[str, Any] | None = None,
    parameter_patch: dict[str, Any] | None = None,
    already_claimed: bool = False,
) -> tuple[str, list[dict], list[str], bool]:
    downstream = _downstream_node_ids(ctx.graph, start_node_id)
    for downstream_id in downstream:
        ctx.node_outputs.pop(downstream_id, None)
    ctx.node_outputs.pop(start_node_id, None)
    if node_output_patch:
        ctx.node_outputs.update(node_output_patch)
    if parameter_patch:
        ctx.parameters.update(parameter_patch)
    if not already_claimed:
        merge_run_parameters(
            ctx.client,
            ctx.run_id,
            {_CHECKPOINT_KEY: None, "paused_at_node": None, "approval_context": None, **(parameter_patch or {})},
        )
        update_run(ctx.client, ctx.run_id, status="running")
    final_status, errors, rate_limited = _run_graph_batches(
        ctx,
        batches,
        start_batch=batch_index,
        skip_nodes_with_outputs=True,
    )
    run_error_message = errors[0] if errors else None
    return _finalize_run(
        ctx,
        final_status=final_status,
        errors=errors,
        run_error_message=run_error_message,
        rate_limited=rate_limited,
    )


def _route_upstream_on_reject(
    ctx: _GraphRunContext,
    batches: list[list[str]],
    *,
    batch_index: int,
    paused_at: str,
    approval_context: dict[str, Any],
    comment: str | None,
    already_claimed: bool = False,
) -> tuple[str, list[dict], list[str], bool]:
    route_node = approval_context.get("reject_route_node_id")
    if not route_node:
        return _finalize_run(
            ctx,
            final_status=RUN_STATUS_FAILED,
            errors=["Approval rejected; missing reject_route_node_id for route_upstream"],
            run_error_message="Approval rejected",
            rate_limited=False,
        )
    route_node = str(route_node)
    ctx.node_outputs[str(paused_at)] = {
        "approved": False,
        "decision": "rejected",
        "comment": comment,
        "approval_context": approval_context,
        "route_upstream": route_node,
    }
    start_batch = _batch_index_for_node(batches, route_node)
    return _resume_graph_from_node(
        ctx,
        batches,
        start_node_id=route_node,
        batch_index=start_batch,
        already_claimed=already_claimed,
    )


def resolve_approval_batch_and_resume(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    *,
    batch_id: str,
    client: Any,
    environment_name: str = "default",
    expected_environment_id: str | None = None,
) -> tuple[str, list[dict], list[str], bool]:
    """Resolve a batch approval gate after per-item decisions (STA-290)."""
    from app.workflows.approval_batch_service import ApprovalBatchError, access_scoped_batch, summarize_batch_items

    run = get_run_with_steps(client, org_id, run_id, environment_name)
    if not run:
        raise GraphValidationError("Run not found")
    if expected_environment_id is not None and str(run.get("environment_id")) != expected_environment_id:
        raise GraphValidationError("Original environment changed before continuation")
    try:
        batch = access_scoped_batch(
            client, run=run, org_id=org_id, run_id=run_id, environment_name=environment_name, actor_id=user_id, expected_batch_id=batch_id,
        )
    except ApprovalBatchError as exc:
        raise GraphValidationError(str(exc)) from exc
    if not batch or str(batch["id"]) != str(batch_id):
        raise GraphValidationError("Approval batch not found for run")
    items = batch["items"]
    summary = summarize_batch_items(items)
    if summary["pending"] or not items:
        raise GraphValidationError("All batch items must be decided before resume")

    def claim() -> tuple[str, dict[str, Any]]:
        for mode in ("claim", "begin"):
            try:
                claimed = access_scoped_batch(
                    client, run=run, org_id=org_id, run_id=run_id, environment_name=environment_name,
                    actor_id=user_id, mode=mode, expected_items=items, expected_batch_id=batch_id,
                )
            except ApprovalBatchError as exc:
                raise GraphValidationError(str(exc)) from exc
            if claimed is None:
                raise GraphValidationError("Approval batch changed before continuation")

        from app.workflows.batch_graph_effect_scope import batch_begin_checkpoint

        return batch_id, batch_begin_checkpoint(batch_id, run["parameters"][_CHECKPOINT_KEY])

    if summary["all_approved"]:
        return resume_workflow_graph(
            settings,
            org_id,
            user_id,
            run_id,
            decision="approved",
            client=client,
            environment_name=environment_name,
            claim_batch=claim,
        )
    if summary["all_rejected"]:
        return resume_workflow_graph(
            settings,
            org_id,
            user_id,
            run_id,
            decision="rejected",
            client=client,
            environment_name=environment_name,
            claim_batch=claim,
        )

    params = safe_normalize_stored_dict(run, key='parameters')
    checkpoint = params.get(_CHECKPOINT_KEY) or {}
    paused_at = checkpoint.get("paused_at_node") or params.get("paused_at_node")
    if not paused_at:
        raise GraphValidationError("Missing paused_at_node checkpoint")

    nodes = checkpoint.get("nodes") or (run.get("definition_snapshot") or {}).get("graph", {}).get("nodes") or []
    edges = checkpoint.get("edges") or (run.get("definition_snapshot") or {}).get("graph", {}).get("edges") or []
    graph = _graph.build_execution_graph(nodes, edges)
    batches = _graph.topological_batches(graph)
    batch_index = int(checkpoint.get("batch_index") or 0)
    approval_context = safe_normalize_stored_dict(checkpoint, key='approval_context') or safe_normalize_stored_dict(params, key='approval_context')
    if approval_context.get("batch_id") and claim_batch is None:
        raise GraphValidationError("Batch approval must use its scoped decision route")
    on_reject = str(approval_context.get("on_reject") or "fail_workflow")

    rejected = summary["rejected"]
    route_candidates = [
        str(item.get("route_to_node_id") or item.get("source_node_id") or "")
        for item in rejected
        if item.get("route_to_node_id") or item.get("source_node_id")
    ]
    route_node = next((node_id for node_id in route_candidates if node_id in graph.nodes_by_id), None)
    if not route_node and on_reject != "route_upstream":
        raise GraphValidationError("Partial rejection requires route_to_node_id on rejected items or route_upstream policy")
    if not route_node:
        route_node = approval_context.get("reject_route_node_id")
    if not route_node or str(route_node) not in graph.nodes_by_id:
        raise GraphValidationError("Partial rejection missing valid upstream route node")

    approved_items = [
        {
            "itemKey": item["item_key"],
            "label": item["label"],
            "sourceNodeId": item.get("source_node_id"),
            "payload": item.get("payload") or {},
        }
        for item in summary["approved"]
    ]
    ctx = _GraphRunContext(
        settings=settings,
        org_id=org_id,
        user_id=user_id,
        run_id=run_id,
        graph=graph,
        edge_dicts=_graph.graph_edge_dicts(graph),
        parameters=params,
        client=client,
        environment_name=environment_name,
        node_outputs=safe_normalize_stored_dict(checkpoint, key='node_outputs'),
        skipped_nodes=list(checkpoint.get("skipped_nodes") or []),
        step_index=int(checkpoint.get("step_index") or 0),
        batch_environment_id=str(run["environment_id"]),
    )
    ctx.node_outputs[str(paused_at)] = {
        "approved": False,
        "decision": "partial",
        "approval_context": approval_context,
        "batch_id": batch_id,
        "approved_items": approved_items,
        "rejected_items": [
            {
                "itemKey": item["item_key"],
                "label": item["label"],
                "sourceNodeId": item.get("source_node_id"),
                "rejectComment": item.get("reject_comment"),
            }
            for item in rejected
        ],
    }
    start_batch = _batch_index_for_node(batches, str(route_node))
    ctx.batch_id, ctx.batch_checkpoint_predecessor = claim()
    return _resume_graph_from_node(
        ctx,
        batches,
        start_node_id=str(route_node),
        batch_index=start_batch,
        parameter_patch={"batch_approved_items": approved_items},
        already_claimed=True,
    )


def resume_workflow_graph(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    *,
    decision: str,
    client: Any,
    environment_name: str = "default",
    comment: str | None = None,
    claim_batch: Callable[[], tuple[str, dict[str, Any]]] | None = None,
) -> tuple[str, list[dict], list[str], bool]:
    """Resume a graph run paused at an approval node (STA-139)."""
    run = get_run_with_steps(client, org_id, run_id, environment_name)
    if not run:
        raise GraphValidationError("Run not found")
    if run.get("status") != RUN_STATUS_AWAITING_APPROVAL:
        raise GraphValidationError(f"Run is not awaiting approval (status={run.get('status')})")

    params = safe_normalize_stored_dict(run, key='parameters')
    checkpoint = params.get(_CHECKPOINT_KEY) or {}
    paused_at = checkpoint.get("paused_at_node") or params.get("paused_at_node")
    if not paused_at:
        raise GraphValidationError("Missing paused_at_node checkpoint")

    nodes = checkpoint.get("nodes") or (run.get("definition_snapshot") or {}).get("graph", {}).get("nodes") or []
    edges = checkpoint.get("edges") or (run.get("definition_snapshot") or {}).get("graph", {}).get("edges") or []
    graph = _graph.build_execution_graph(nodes, edges)
    batches = _graph.topological_batches(graph)
    batch_index = int(checkpoint.get("batch_index") or 0)

    approval_context = safe_normalize_stored_dict(checkpoint, key='approval_context') or safe_normalize_stored_dict(params, key='approval_context')
    if approval_context.get("batch_id") and claim_batch is None:
        raise GraphValidationError("Batch approval must use its scoped decision route")
    on_reject = str(approval_context.get("on_reject") or "fail_workflow")
    normalized = str(decision or "").lower()

    ctx = _GraphRunContext(
        settings=settings,
        org_id=org_id,
        user_id=user_id,
        run_id=run_id,
        graph=graph,
        edge_dicts=_graph.graph_edge_dicts(graph),
        parameters=params,
        client=client,
        environment_name=environment_name,
        node_outputs=safe_normalize_stored_dict(checkpoint, key='node_outputs'),
        skipped_nodes=list(checkpoint.get("skipped_nodes") or []),
        step_index=int(checkpoint.get("step_index") or 0),
        batch_environment_id=str(run["environment_id"]) if claim_batch is not None else None,
    )

    if normalized not in {"approved", "rejected"}:
        raise GraphValidationError("decision must be approved or rejected")
    claimed = claim_batch is not None
    if claim_batch is not None:
        ctx.batch_id, ctx.batch_checkpoint_predecessor = claim_batch()

    if normalized == "rejected":
        ctx.node_outputs[str(paused_at)] = {
            "approved": False,
            "decision": "rejected",
            "comment": comment,
            "approval_context": approval_context,
        }
        if on_reject == "skip":
            ctx.skipped_nodes.append(str(paused_at))
            if not claimed:
                merge_run_parameters(client, run_id, {_CHECKPOINT_KEY: None, "paused_at_node": None})
                update_run(client, run_id, status="running")
            final_status, errors, rate_limited = _run_graph_batches(ctx, batches, start_batch=batch_index + 1)
            return _finalize_run(ctx, final_status=final_status, errors=errors, run_error_message=errors[0] if errors else None, rate_limited=rate_limited)
        if on_reject == "route_upstream":
            return _route_upstream_on_reject(
                ctx,
                batches,
                batch_index=batch_index,
                paused_at=str(paused_at),
                approval_context=approval_context,
                comment=comment,
                already_claimed=claimed,
            )
        return _finalize_run(
            ctx,
            final_status=RUN_STATUS_FAILED,
            errors=["Approval rejected"],
            run_error_message="Approval rejected",
            rate_limited=False,
        )

    batch_id = approval_context.get("batch_id")
    if batch_id and not claimed:
        client.table("approval_batches").update(
            {"status": "resolved", "updated_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", str(batch_id)).execute()

    ctx.node_outputs[str(paused_at)] = {
        "approved": True,
        "decision": "approved",
        "comment": comment,
        "approval_context": approval_context,
    }
    if not claimed:
        merge_run_parameters(client, run_id, {_CHECKPOINT_KEY: None, "paused_at_node": None, "approval_context": None})
        update_run(client, run_id, status="running")

    final_status, errors, rate_limited = _run_graph_batches(
        ctx,
        batches,
        start_batch=batch_index + 1,
    )
    run_error_message = errors[0] if errors else None
    return _finalize_run(ctx, final_status=final_status, errors=errors, run_error_message=run_error_message, rate_limited=rate_limited)



def _reconcile_interrupted_graph_steps(
    ctx: _GraphRunContext,
    *,
    steps: list[dict[str, Any]],
    terminal_checkpoint: dict[str, Any] | None = None,
) -> None:
    """Fail closed on an in-flight write before clearing a durable pause checkpoint.

    A worker can die after the external provider commits but before updating
    workflow_steps or the graph node_outputs checkpoint. A persisted 'running'
    step without an output is NOT evidence that the operation was absent.
    Provider reconciliation must settle the write before normal graph resume.
    """
    from app.workflows.repository import update_step as _persist_step_update

    def persist(step: dict[str, Any], state: str, output: dict[str, Any] | None = None) -> None:
        if getattr(ctx, "batch_environment_id", None):
            from app.workflows.batch_graph_effect_scope import effect_scope_params

            if terminal_checkpoint is not None:
                # Here the reached-tail checkpoint and independent readback
                # must be settled together with the existing terminal intent.
                # An unconfirmed reply never falls back to a normal receipt.
                sealed = ctx.client.rpc("persist_scoped_batch_graph_tail_readback", {
                    **effect_scope_params(ctx), "p_checkpoint": terminal_checkpoint,
                    "p_step_id": str(step["id"]), "p_step_input": step.get("input_snapshot"),
                    "p_proof": output,
                }).execute().data
                if (not isinstance(sealed, dict) or not sealed.get("id")
                        or not isinstance(sealed.get("steps"), list) or not sealed["steps"]):
                    raise GraphValidationError("Original scoped terminal readback could not be sealed")
                ctx.terminal_tail_snapshot = sealed
                return
            ok = ctx.client.rpc("persist_scoped_batch_graph_readback", {
                **effect_scope_params(ctx), "p_step_id": str(step["id"]),
                "p_step_input": step.get("input_snapshot"), "p_reconciled_status": state, "p_proof": output,
            }).execute().data
            if ok is not True:
                raise GraphValidationError("Original batch scope changed before readback was recorded")
            return
        if state == "applied":
            _persist_step_update(
                client=ctx.client, step_uuid=str(step["id"]), status=STEP_STATUS_COMPLETED,
                output_snapshot=output, completed_at=datetime.now(timezone.utc).isoformat(),
            )
        else:
            _persist_step_update(
                client=ctx.client, step_uuid=str(step["id"]), status=STEP_STATUS_FAILED,
                error_code="reconciled_not_applied", error_message="Provider readback proved the action absent before resume",
                completed_at=datetime.now(timezone.utc).isoformat(),
            )

    for step in steps:
        if str(step.get("status") or "") not in {"running", "pending"}:
            continue
        node_id = str(step.get("step_id") or "")
        if not node_id or node_id in ctx.node_outputs:
            continue
        node = ctx.graph.nodes_by_id.get(node_id)
        if not node:
            # If a row cannot be mapped back to a graph node, it cannot be
            # safely classified as non-mutating.
            raise GraphValidationError("Interrupted step is missing from the saved graph")
        step_def = _node_to_step(node, ctx.graph.nodes_by_id, ctx.edge_dicts)
        if step_def is None:
            raise GraphValidationError("Interrupted step cannot be reconstructed")
        step_type = str(step.get("step_type") or step_def.get("type") or "")
        saved_input = safe_normalize_stored_dict(step, key="input_snapshot")
        config = safe_normalize_stored_dict(saved_input, key="config")
        if not config:
            config = safe_normalize_stored_dict(step_def, key="config")
        if _recovery_kind(step_type, config) not in {"write", "agent_delegation", "workflow"}:
            continue
        # 'pending' is not a send receipt. Only running (or a step with
        # evidence of dispatch) could have sent the action.
        if str(step.get("status")) == "pending":
            continue
        evidence = safe_normalize_stored_dict(step, key="output_snapshot")
        if evidence.get("outcome_verified") is True and not getattr(ctx, "batch_environment_id", None):
            ctx.node_outputs[node_id] = evidence
            continue
        from app.services.outcome_reconciliation import ReconciliationResult

        if getattr(ctx, "batch_environment_id", None):
            from app.workflows.batch_graph_effect_scope import effect_scope_params

            linked = ctx.client.rpc("read_scoped_batch_graph_write", {
                **effect_scope_params(ctx), "p_step_id": str(step["id"]),
            }).execute().data
            if (not isinstance(linked, dict) or not linked.get("action") or not linked.get("connector_id")
                    or not isinstance(linked.get("args"), dict)):
                raise GraphValidationError("Original write ledger reference is missing; no action was retried")
            config = {"action": linked["action"], "connector_id": linked["connector_id"], "params": linked["args"],
                      "_recovery_record_id": linked.get("record_id")}
        recon = _reconcile_step(
            ctx,
            step_type=step_type,
            config=config,
            exc=TimeoutError("executor terminated before provider receipt"),
        )
        if not isinstance(recon, ReconciliationResult) or recon.state not in {"applied", "not_applied"}:
            raise GraphValidationError(
                "Interrupted external action could not be reconciled with the provider; "
                "resume is blocked to prevent duplicate writes"
            )
        # A state label alone is insufficient: provider-specific adapters
        # must supply evidence. Paginated or unfiltered search absence is
        # not authoritative and must never authorize a replay.
        proof = dict(recon.evidence or {})
        if recon.state == "applied" and proof.get("verified") is not True:
            raise GraphValidationError(
                "Provider reported applied without verified readback evidence"
            )
        if recon.state == "not_applied" and not (
            proof.get("complete_result_set") is True
            or (proof.get("method") in {"entity_get", "provider_authoritative_get"}
                and proof.get("verified") is False
                and recon.detail == "requested_values_absent")
        ):
            raise GraphValidationError(
                "Provider absence is not authoritative; interrupted write cannot be retried"
            )
        if getattr(ctx, "batch_environment_id", None) and (
            recon.state != "applied" or proof.get("method") not in {"entity_get+field_assert", "provider_authoritative_get"}
            or not recon.resource_id
        ):
            raise GraphValidationError("Batch recovery requires a verified exact-record effect; no write was retried")
        if recon.state == "not_applied":
            # Provider-verified absence permits *one* fresh, governed attempt
            # using the original approval and the existing graph runtime.
            persist(step, "not_applied")
            continue
        output = {
            "reconciled": True,
            "resource_id": recon.resource_id,
            "verification": dict(recon.evidence or {}),
            "outcome_verified": True,
            "recovery": "provider_readback",
        }
        persist(step, "applied", output)
        ctx.node_outputs[node_id] = output

def resume_paused_workflow_graph(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    *,
    client: Any,
    environment_name: str = "default",
    recovery_token: str | None = None,
    require_original_environment: bool = False,
    expected_environment_id: str | None = None,
) -> tuple[str, list[dict], list[str], bool]:
    """Resume a graph run paused by operator interrupt (STA-170)."""
    run = get_run_with_steps(client, org_id, run_id, environment_name)
    if not run:
        raise GraphValidationError("Run not found")
    if run.get("status") != RUN_STATUS_PAUSED:
        raise GraphValidationError(f"Run is not paused (status={run.get('status')})")

    # Recovery ownership is process-independent. A concurrent manual resume
    # cannot bypass an active SQL claim while the recovering worker is about
    # to reconcile an ambiguous provider effect.
    if recovery_token:
        valid = client.rpc("assert_graph_recovery_lease", {
            "p_run_id": run_id, "p_token": recovery_token,
        }).execute().data
        if valid is not True:
            raise GraphValidationError("Recovery claim missing or expired")
    else:
        active = client.rpc("graph_recovery_lease_active", {
            "p_run_id": run_id,
        }).execute().data
        if active is True:
            raise GraphValidationError("A recovery worker already owns this workflow")

    params = safe_normalize_stored_dict(run, key='parameters')
    checkpoint = params.get(_CHECKPOINT_KEY) or {}
    if not checkpoint:
        raise GraphValidationError("Missing pause checkpoint — cannot resume this run")
    batch_marker = params.get("_workflow_batch_continuation")
    batch_recovery = batch_marker is not None
    if batch_recovery and (
        not isinstance(batch_marker, dict) or type(batch_marker.get("version")) is not int
        or batch_marker["version"] != 1 or batch_marker.get("phase") != "dispatch_started"
        or checkpoint.get("pause_reason") != "executor_in_flight"
        or not recovery_token or "terminal_tail" not in checkpoint
    ):
        raise GraphValidationError("An interrupted batch action requires a scoped reached-tail recovery checkpoint")

    def scoped_resume(*, commit: bool) -> None:
        if client.rpc("claim_scoped_workflow_resume", {
            "p_org_id": org_id, "p_run_id": run_id, "p_environment_name": environment_name,
            "p_environment_id": original_environment_id, "p_checkpoint": checkpoint,
            "p_commit": commit, "p_recovery_token": recovery_token,
        }).execute().data is not True:
            raise GraphValidationError("Run, checkpoint, or original environment changed")

    original_environment_id = str(run.get("environment_id") or "")
    if expected_environment_id is not None and expected_environment_id != original_environment_id:
        raise GraphValidationError("Original environment changed before graph recovery")
    if require_original_environment:
        if not original_environment_id:
            raise GraphValidationError("Run has no original environment identity")
        scoped_resume(commit=False)

    graph, batches = _graph_from_run(run)
    batch_index = int(checkpoint.get("batch_index") or 0)
    ctx = _GraphRunContext(
        settings=settings,
        org_id=org_id,
        user_id=user_id,
        run_id=run_id,
        graph=graph,
        edge_dicts=_graph.graph_edge_dicts(graph),
        parameters=params,
        client=client,
        environment_name=environment_name,
        node_outputs=safe_normalize_stored_dict(checkpoint, key='node_outputs'),
        skipped_nodes=list(checkpoint.get("skipped_nodes") or []),
        step_index=int(checkpoint.get("step_index") or 0),
        recovery_token=recovery_token,
        batch_environment_id=original_environment_id if batch_recovery else None,
    )
    # A completed SQL step can have committed just before the worker died,
    # even when the checkpoint node_outputs snapshot predates its receipt.
    # Restore those outputs before deciding which nodes remain executable.
    step_rows = list(run.get("steps") or [])
    for node_id, output in _node_outputs_from_completed_steps(step_rows).items():
        ctx.node_outputs.setdefault(node_id, output)

    # Never consume the checkpoint before reconciling an in-flight external
    # write. Unknown readback must preserve the paused run and approval state.
    terminal_checkpoint = None
    if batch_recovery and "terminal_tail" in checkpoint:
        # This is a deliberately bounded exit, not a generic orphan traversal.
        # A completed row, most recent step, or mutable node output cannot mint
        # terminal authority. The original executor supplied the frozen marker.
        tail = checkpoint.get("terminal_tail")
        expected_node = checkpoint.get("paused_at_node")
        carried_outputs = safe_normalize_stored_dict(checkpoint, key="node_outputs")
        if (not require_original_environment or not recovery_token or not isinstance(tail, dict)
                or type(tail.get("version")) is not int or tail["version"] != 1
                or not isinstance(expected_node, str) or tail.get("node_id") != expected_node
                or not batches or batch_index != len(batches) - 1 or expected_node not in batches[-1]
                or set(carried_outputs) != set(graph.nodes_by_id) - {expected_node}
                or checkpoint.get("nodes") != list(graph.nodes_by_id.values())
                or checkpoint.get("edges") != _graph.graph_edge_dicts(graph)
                or expected_node in ctx.node_outputs):
            raise GraphValidationError("Original reached-tail checkpoint no longer matches graph traversal")
        candidates = [s for s in step_rows if str(s.get("status") or "") in {"pending", "running"}]
        if (len(candidates) != 1 or tail.get("step_id") != str(candidates[0].get("id"))
                or candidates[0].get("step_type") != "invoke_tool"
                or candidates[0].get("status") != "running"
                or candidates[0].get("step_id") != expected_node
                or type(tail.get("step_index")) is not int or tail["step_index"] != candidates[0].get("step_index")):
            raise GraphValidationError("Original reached-tail receipt is not the only unresolved step")
        terminal_checkpoint = checkpoint

    _reconcile_interrupted_graph_steps(
        ctx, steps=step_rows, **({"terminal_checkpoint": terminal_checkpoint} if terminal_checkpoint else {}),
    )
    if terminal_checkpoint is not None:
        if ctx.terminal_tail_snapshot is None:
            raise GraphValidationError("Original scoped terminal readback did not seal; graph was not replayed")
        return _finalize_run(ctx, final_status=RUN_STATUS_COMPLETED, errors=[], run_error_message=None,
                             rate_limited=False, batch_snapshot=ctx.terminal_tail_snapshot)
    if require_original_environment:
        scoped_resume(commit=True)
    else:
        merge_run_parameters(
            client,
            run_id,
            {_CHECKPOINT_KEY: None, "paused_at_node": None, "approval_context": None},
        )
        update_run(client, run_id, status="running", error_message=None)
    final_status, errors, rate_limited = _run_graph_batches(
        ctx,
        batches,
        start_batch=batch_index,
        skip_nodes_with_outputs=True,
    )
    run_error_message = errors[0] if errors else None
    return _finalize_run(
        ctx,
        final_status=final_status,
        errors=errors,
        run_error_message=run_error_message,
        rate_limited=rate_limited,
    )


_RETRYABLE_RUN_STATUSES = frozenset(
    {RUN_STATUS_FAILED, RUN_STATUS_PAUSED, "partial_success", "verification_inconclusive"}
)


def _require_absent_before_retry(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    run: dict[str, Any],
    target: dict[str, Any],
    client: Any,
    environment_name: str,
) -> None:
    """An ambiguous write may only be re-run once the source shows it is absent."""
    from types import SimpleNamespace

    from app.services.tool_types import ToolOutcomeUncertainError

    snapshot = _snapshot_dict(target.get("input_snapshot"))
    config = snapshot.get("config") if isinstance(snapshot.get("config"), dict) else {}
    shim = SimpleNamespace(
        settings=settings,
        org_id=org_id,
        user_id=user_id,
        run_id=run_id,
        environment_name=environment_name,
        parameters=safe_normalize_stored_dict(run, key="parameters"),
        client=client,
    )
    recon = _reconcile_step(
        shim,
        step_type=str(target.get("step_type") or ""),
        config=config,
        exc=ToolOutcomeUncertainError("retry requested"),
    )
    if recon.state == "not_applied":
        return
    if recon.state == "applied":
        raise GraphValidationError(
            "This step's change is already in the connected system, so retrying it would create a duplicate."
        )
    raise GraphValidationError(
        "Gravitre cannot yet confirm whether this step's change was applied. "
        "Check the connected system first; retrying now could create a duplicate."
    )


def retry_workflow_step(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    step_uuid: str,
    *,
    client: Any,
    environment_name: str = "default",
) -> tuple[str, list[dict], list[str], bool]:
    """Re-run a failed workflow step and its downstream nodes."""
    run = get_run_with_steps(client, org_id, run_id, environment_name)
    if not run:
        raise GraphValidationError("Run not found")
    from app.workflows.batch_graph_effect_scope import batch_retry_requires_reconciliation

    if batch_retry_requires_reconciliation(run):
        raise GraphValidationError("Resolve the original batch action before retrying")
    if str(run.get("status") or "") not in _RETRYABLE_RUN_STATUSES:
        raise GraphValidationError(f"Run cannot retry step in status={run.get('status')}")

    steps = list(run.get("steps") or [])
    target = next((step for step in steps if str(step.get("id")) == str(step_uuid)), None)
    if not target:
        raise GraphValidationError("Step not found")
    if str(target.get("status") or "") != STEP_STATUS_FAILED and not target.get("is_retryable"):
        raise GraphValidationError("Step is not retryable")
    if str(target.get("error_code") or "").lower() == "outcome_uncertain":
        _require_absent_before_retry(settings, org_id, user_id, run_id, run, target, client, environment_name)

    node_id = str(target.get("step_id") or "")
    if not node_id:
        raise GraphValidationError("Step is missing node reference")

    graph, batches = _graph_from_run(run)
    batch_index = _batch_index_for_node(batches, node_id)
    step_index = int(target.get("step_index") or 0)
    prior_steps = [step for step in steps if int(step.get("step_index") or 0) < step_index]
    node_outputs = _node_outputs_from_completed_steps(prior_steps)
    downstream = _downstream_node_ids(graph, node_id)
    for downstream_id in downstream:
        node_outputs.pop(downstream_id, None)
    node_outputs.pop(node_id, None)

    client.table("workflow_steps").delete().eq("run_id", run_id).gte("step_index", step_index).execute()

    params = safe_normalize_stored_dict(run, key='parameters')
    ctx = _GraphRunContext(
        settings=settings,
        org_id=org_id,
        user_id=user_id,
        run_id=run_id,
        graph=graph,
        edge_dicts=_graph.graph_edge_dicts(graph),
        parameters=params,
        client=client,
        environment_name=environment_name,
        node_outputs=node_outputs,
        skipped_nodes=[],
        step_index=step_index,
    )
    merge_run_parameters(
        client,
        run_id,
        {_CHECKPOINT_KEY: None, "paused_at_node": None, "approval_context": None},
    )
    update_run(client, run_id, status="running", error_message=None)
    final_status, errors, rate_limited = _run_graph_batches(
        ctx,
        batches,
        start_batch=batch_index,
        skip_nodes_with_outputs=True,
    )
    run_error_message = errors[0] if errors else None
    return _finalize_run(
        ctx,
        final_status=final_status,
        errors=errors,
        run_error_message=run_error_message,
        rate_limited=rate_limited,
    )
