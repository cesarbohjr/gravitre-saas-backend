"""Graph execution runtime: parallel batches, approval pause, per-node policies (STA-136/139/140)."""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.config import Settings
from app.connectors.rate_limit import RateLimitError
from app.core.async_bridge import call_with_resource_retry
from app.core.logging import get_logger, request_id_ctx
from app.services.agent_interrupt_service import AgentExecutionInterrupted, enforce_interrupt
from app.services.council_workflow_service import resolve_active_branch, should_skip_for_branch
from app.workflows.agent_dependency import AgentAnalysisFailed, uses_agent_output
from app.workflows.audit import by_itself, write_audit_event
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
    RUN_STATUS_RUNNING,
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
_PASSTHROUGH_NODE_TYPES = frozenset({"source", "trigger"})


from app.workflows.registry import StepContext, get_handler
from app.workflows.repository import (
    StepClaimConflict,
    claim_pending_step,
    create_step,
    emit_execute_step_completed,
    emit_execute_step_failed,
    get_run_with_steps,
    merge_run_parameters,
    set_step_running,
    try_resume_run,
    try_transition_run,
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


def _start_step_row(ctx: _GraphRunContext, *, step_id: str, step_index: int, step_name: str,
                    step_type: str, started_at: str) -> str:
    """The step row this node runs on: the run's pre-created pending row, else a new one.

    Raises ``StepClaimConflict`` when another executor already claimed the
    pre-created row; the caller must not run the step.
    """
    claimed = claim_pending_step(ctx.client, run_id=ctx.run_id, org_id=ctx.org_id, step_id=step_id,
                                 step_type=step_type, started_at=started_at)
    if claimed is not None:
        return str(claimed["id"])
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
    set_step_running(ctx.client, step_uuid, started_at)
    return step_uuid


def _claim_conflict(node_id: str, step_index: int, step_id: str, exc: StepClaimConflict) -> _NodeRunResult:
    logger.warning("workflow_step_claim_conflict step_id=%s error=%s", step_id, str(exc))
    return _NodeRunResult(node_id, step_index, halt="failed", error="step_claim_conflict")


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
    lock: threading.Lock = field(default_factory=threading.Lock)
    handed_back: bool = False  # the run's Objective was already returned to a member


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


_GATE_STEP_TYPE = "approval_gate"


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
    from app.services.outcome_recovery_policy import AMBIGUOUS_MUTATION_CODES
    code = str(getattr(exc, "code", None) or getattr(exc, "reason_code", "") or "").lower()
    if code in AMBIGUOUS_MUTATION_CODES:
        return True
    if _is_receipt_reconciliation(exc):
        return True
    return isinstance(exc, (TimeoutError, ConnectionError))


def _is_receipt_reconciliation(exc: Exception) -> bool:
    """This run's own durable receipt is uncertain: reconcile it, never re-dispatch."""
    from app.services.write_invoke_idempotency import WriteReconciliationRequired

    details = getattr(exc, "details", None)
    return (isinstance(exc, WriteReconciliationRequired) and isinstance(details, dict)
            and bool(details.get("idempotency_key")) and bool(details.get("action")))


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
        error_code=getattr(exc, "reason_code", None) or getattr(exc, "code", None) or error_code,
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
    from app.services.outcome_reconciliation import ReconciliationResult
    from app.services.outcome_verification import step_action

    details = getattr(exc, "details", None) if isinstance(getattr(exc, "details", None), dict) else {}
    action = str(details.get("action") or step_action({"config": config}) or "")
    if not action:
        return ReconciliationResult("unknown", "no_action_to_reconcile")
    try:
        # A create discovered by natural key needs the committed dispatch timestamp;
        # exception/config arguments alone never prove a previous write. Use the
        # run's durable recovery context, not a caller-supplied payload.
        from app.services.stale_run_recovery import _committed_in_own_generation, _run_receipts, _reconcile_from_recovery_context
        key = details.get("idempotency_key")
        if not key:
            return ReconciliationResult("unknown", "durable_recovery_key_missing")
        matches = [row for row in _run_receipts(ctx.client, str(ctx.org_id), str(ctx.run_id))
                   if row.get("invoke_action") == action and row.get("status") == "uncertain"
                   and _committed_in_own_generation(row)
                   and row.get("idempotency_key") == key]
        if len(matches) != 1 or not matches[0].get("recovery_context_bound_at"):
            return ReconciliationResult("unknown", "durable_recovery_context_unavailable")
        return _reconcile_from_recovery_context(
            {"id": ctx.run_id, "org_id": ctx.org_id, "triggered_by": ctx.user_id,
             "environment": ctx.environment_name},
            {"step_type": step_type}, matches[0], ctx.client, ctx.settings,
        )
    except Exception as rec_exc:  # noqa: BLE001
        logger.info("workflow step reconcile failed run_id=%s err=%s", ctx.run_id, rec_exc)
        return ReconciliationResult("unknown", f"reconcile_error:{type(rec_exc).__name__}")


def _reconciled_step_output(ctx: Any, recon: Any, config: dict[str, Any], upstream: Any, exc: Exception) -> dict[str, Any]:
    """Step output for a write reconciliation proved applied; settles its run receipt."""
    from app.services.outcome_verification import step_action
    from app.services.write_invoke_idempotency import settle_reconciled_run_write

    details = getattr(exc, "details", None) if isinstance(getattr(exc, "details", None), dict) else {}
    action = str(details.get("action") or step_action({"config": config}) or config.get("action") or "")
    from app.services.stale_run_recovery import _sealed_readback_evidence, _valid_settlement_evidence, _receipt, _record_recovered_create

    evidence = _sealed_readback_evidence(recon, action)
    if not _valid_settlement_evidence(evidence, action) or not details.get("idempotency_key"):
        return {"receipt_settlement": "unconfirmed"}
    # Derive result lineage from the same durable receipt that was read back,
    # not exception details (which may contain stale or substituted parameters).
    try:
        bound = _receipt(ctx.client, str(ctx.org_id), str(ctx.run_id), str(details["idempotency_key"]))
        if not bound or bound.get("invoke_action") != action:
            return {"receipt_settlement": "unconfirmed"}
    except Exception:
        return {"receipt_settlement": "unconfirmed"}
    receipt = settle_reconciled_run_write(
        ctx.client, org_id=ctx.org_id, run_id=getattr(ctx, "run_id", None),
        invoke_action=action, evidence=evidence,
        idempotency_key=str(details.get("idempotency_key") or "") or None,
    )
    if receipt == "settled":
        _record_recovered_create(ctx.client, str(ctx.org_id), bound, recon)
    output = {
        "reconciled": True,
        "success": receipt == "settled",
        "entity_id": recon.resource_id,
        "receipt_settlement": receipt,
        "invoke_action": (recon.evidence or {}).get("action") or action or config.get("action"),
        "resource_id": recon.resource_id,
        "verification": {**dict(recon.evidence or {}), "method": "reconcile_lookup"}
        if not (recon.evidence or {}).get("method")
        else dict(recon.evidence),
        "outcome_verified": True,
        "upstream_outputs": upstream,
    }
    # Keep the request's record ids so outcome recipes can re-read the same record.
    from app.services.connector_output_refs import _param_record_ids

    ids = _param_record_ids({k: v for k, v in safe_normalize_stored_dict(bound, key="original_args").items()
                             if k not in ("connector_id", "connectorId", "_approved_measurement_source")})
    if ids:
        output["params_ids"] = ids
    return output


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


@by_itself()
def _finalize_run(
    ctx: _GraphRunContext,
    *,
    final_status: str,
    errors: list[str],
    run_error_message: str | None,
    rate_limited: bool,
) -> tuple[str, list[dict], list[str], bool]:
    run_with_steps = get_run_with_steps(ctx.client, ctx.org_id, ctx.run_id, ctx.environment_name)
    step_rows = run_with_steps["steps"] if run_with_steps else []
    workflow_id = str((run_with_steps or {}).get("workflow_id") or "") or None

    from app.services.execution_outcome import (
        VerifiedOutputRef,
        finalize_execution_outcome,
        require_workflow_terminal_outcome,
        is_terminal_run_status,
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
    elif final_status not in {RUN_STATUS_PAUSED, RUN_STATUS_AWAITING_APPROVAL}:
        update_run(
            client=ctx.client,
            run_id=ctx.run_id,
            status=final_status,
            completed_at=None,
            error_message=run_error_message,
        )
    # A paused or approval-waiting run already has its status from the halt's own
    # conditional transition. Writing it again here could undo a resume that claimed
    # the run in between (GOV-Q1 #7).
    return final_status, step_rows, errors, rate_limited


def _save_graph_checkpoint(
    ctx: _GraphRunContext,
    *,
    paused_at_node: str,
    batch_index: int,
    approval_context: dict[str, Any] | None = None,
    pause_reason: str | None = None,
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
) -> bool:
    """Save the approval checkpoint and move the run to awaiting approval; False if it was not running."""
    _save_graph_checkpoint(
        ctx,
        paused_at_node=paused_at_node,
        batch_index=batch_index,
        approval_context=approval_context,
    )
    # Conditional: an approver can only claim the run once it is awaiting approval,
    # and nothing later rewrites the status over that claim (GOV-Q1 #7).
    return bool(
        try_transition_run(ctx.client, ctx.run_id, ctx.org_id, RUN_STATUS_RUNNING, RUN_STATUS_AWAITING_APPROVAL)
    )


def _run_status(ctx: _GraphRunContext) -> str:
    rows = (ctx.client.table("workflow_runs").select("status").eq("id", ctx.run_id).eq("org_id", ctx.org_id)
            .limit(1).execute().data or [])
    return str(rows[0].get("status") or "") if rows else ""


def _halt_after_lost_approval_claim(ctx: _GraphRunContext, gate: str, batch_index: int) -> str:
    """The approval halt found the run no longer running (GOV-Q1 round 2 B).

    An admin pause that landed between the interrupt check and the approval
    checkpoint leaves the run paused. Its checkpoint becomes the operator-pause
    halt's own, without the gate's waiting marker, so the pause resume reaches the
    gate again and opens a fresh approval. Any other status is left as it is.
    """
    status = _run_status(ctx)
    if status == RUN_STATUS_PAUSED:
        with ctx.lock:
            ctx.node_outputs.pop(gate, None)
        _save_graph_checkpoint(ctx, paused_at_node=gate, batch_index=batch_index, pause_reason="operator_interrupt")
        return RUN_STATUS_PAUSED
    logger.warning("approval_halt_lost_claim run_id=%s gate=%s status=%s", ctx.run_id, gate, status)
    return RUN_STATUS_CANCELLED if status == RUN_STATUS_CANCELLED else RUN_STATUS_FAILED


def _record_gate_decision(ctx: _GraphRunContext, gate: str, decision: dict[str, Any], *, skipped: bool) -> None:
    """Write the gate's decision as a settled step row (GOV-Q1 round 2 A).

    This is the durable record a later checkpoint that carries the decision is
    checked against (``_verify_carried_state``), the same record carried step
    outputs are held to. Called only after the resume claim, so one resume writes it.
    """
    node = ctx.graph.nodes_by_id[gate]
    step_def = _node_to_step(node, ctx.graph.nodes_by_id, ctx.edge_dicts)
    step_type = str(step_def["type"]) if step_def else _GATE_STEP_TYPE
    now = datetime.now(timezone.utc).isoformat()
    step_uuid = _start_step_row(ctx, step_id=gate, step_index=ctx.step_index,
                                step_name=str(node.get("name") or node.get("title") or gate),
                                step_type=step_type, started_at=now)
    update_step(client=ctx.client, step_uuid=step_uuid,
                status=STEP_STATUS_SKIPPED if skipped else STEP_STATUS_COMPLETED,
                input_snapshot={}, output_snapshot=decision, completed_at=now)
    ctx.step_index += 1
    from app.workflows.repository import emit_step_decision

    emit_step_decision(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, gate, str(decision.get("decision") or ""), decision.get("comment"))


def _gate_record_failed(ctx: _GraphRunContext, exc: Exception) -> tuple[str, list[dict], list[str], bool]:
    logger.error("gate_decision_record_failed run_id=%s error=%s", ctx.run_id, exc)
    message = "Approval decision could not be recorded"
    return _finalize_run(ctx, final_status=RUN_STATUS_FAILED, errors=[message], run_error_message=message,
                         rate_limited=False)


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
    now = datetime.now(timezone.utc).isoformat()
    try:
        step_uuid = _start_step_row(ctx, step_id=step_id, step_index=step_index,
                                    step_name=str(step_def.get("name") or step_id),
                                    step_type=str(step_def["type"]), started_at=now)
    except StepClaimConflict as exc:
        return _claim_conflict(node_id, step_index, step_id, exc)
    update_step(
        client=ctx.client,
        step_uuid=step_uuid,
        status=STEP_STATUS_SKIPPED,
        input_snapshot={},
        output_snapshot=untaken,
        completed_at=now,
    )
    emit_execute_step_completed(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, step_index, step_id)
    return _NodeRunResult(node_id, step_index + 1)


GATE_NOT_OFFERED = "approval_not_requested_no_resolved_writes"


def _gate_not_offered(ctx: _GraphRunContext, node_id: str, step_index: int,
                      unresolved: list[str]) -> _NodeRunResult:
    """Stop before a gate that would show no write: its writes' inputs ran but resolved to nothing.

    Approving it could authorise nothing, so it is never offered. Nothing is sealed and the run
    fails with the exact reason. The analysis did run (it selected nothing, e.g. nothing
    qualified this period), so an Objective keeps its continuation consent (Nexus ruling).
    """
    message = (f"Approval not requested: no write after this gate has resolved inputs "
               f"({', '.join(unresolved)}); nothing was written")
    with ctx.lock:
        ctx.node_outputs[node_id] = {"approval_not_requested": True, "reason": GATE_NOT_OFFERED,
                                     "unresolved_writes": list(unresolved)}
    logger.warning("approval_gate_not_offered run_id=%s node_id=%s unresolved=%s",
                   ctx.run_id, node_id, ",".join(unresolved))
    return _NodeRunResult(node_id, step_index, halt="failed", error=message)


def _needs_graph_dispatch_journal(step_type: str, config: dict[str, Any]) -> bool:
    if _recovery_kind(step_type, config) in {"write", "workflow"}:
        return True
    if step_type != "invoke_tool":
        return False
    # Capability routing, a retired action or an unknown catalog entry must not
    # be mistaken for a known harmless read.
    from app.services.outcome_verification import step_action
    action = step_action({"config": config})
    if not action or action.startswith("capability.") or config.get("capability_id"):
        return True
    try:
        from app.connectors.action_catalog.registry import get_action_spec
        from app.services.catalog_write_authority import find_matrix_entry_for_invoke_action
        from app.connectors.sdk.registry import get_public_partner_action
        return (get_action_spec(action) is None and find_matrix_entry_for_invoke_action(action) is None
                and get_public_partner_action(action) is None)
    except Exception:
        return True


class _GraphDispatchOwnershipLost(RuntimeError):
    pass


def _journal_graph_dispatch(
    ctx: _GraphRunContext, *, node_id: str, step_id: str, step_uuid: str, step_index: int,
    step_type: str, config: dict[str, Any], merged_parameters: dict[str, Any],
) -> None:
    """Persist an acknowledged selector and graph checkpoint before an external effect.

    This is recovery context, never approval or evidence that a write occurred.
    Run-owned provider receipts remain the sole source for governed recovery.
    """
    from app.services.outcome_verification import step_action
    from app.services.tool_service import params_for_step

    with ctx.lock:
        prepared = (params_for_step(step_type, config, merged_parameters,
                                   step_outputs=dict(ctx.node_outputs)) if step_type == "invoke_tool" else {})
        selectors = {k: v for k, v in (prepared or {}).items()
                     if k in {"id", "record_id", "object_id", "contact_id", "company_id", "deal_id",
                              "ticket_id", "entity_id", "email", "domain", "external_id", "externalId",
                              "sku", "phone", "connector_id"}
                     and type(v) in (str, int)}
        recovery_config = {"action": step_action({"config": config}), "params": selectors}
        if isinstance(config.get("connector_id"), str):
            recovery_config["connector_id"] = config["connector_id"]
        # One SQL transaction locks the run, checks recovery ownership, and
        # acknowledges both the claimed step selector and its graph journal.
        # Do not copy connector configuration: the approved graph is authoritative.
        checkpoint = {
            "paused_at_node": node_id,
            "batch_index": _batch_index_for_node(_graph.topological_batches(ctx.graph), node_id),
            "step_index": ctx.step_index,
            "node_outputs": dict(ctx.node_outputs),
            "skipped_nodes": list(ctx.skipped_nodes),
            "approval_context": {},
            "pause_reason": "executor_in_flight",
            "recovery_owner": "graph_lease" if _recovery_kind(step_type, config) == "workflow" else "run_receipt",
        }
        data = ctx.client.rpc("journal_graph_dispatch", {
            "p_run_id": ctx.run_id, "p_org_id": ctx.org_id, "p_step_uuid": step_uuid,
            "p_input_snapshot": {"config": recovery_config}, "p_checkpoint": checkpoint,
            "p_recovery_token": ctx.recovery_token,
        }).execute().data
        if isinstance(data, dict) and data.get("reason") in {"run_not_running", "recovery_ownership_lost"}:
            raise _GraphDispatchOwnershipLost(data["reason"])
        persisted = data.get("checkpoint") if isinstance(data, dict) else None
        if (not isinstance(data, dict) or data.get("accepted") is not True
                or not isinstance(persisted, dict)
                or str(persisted.get("journal_step_uuid")) != step_uuid
                or persisted.get("journal_step_id") != step_id
                or any(persisted.get(k) != v for k, v in checkpoint.items())):
            raise GraphValidationError("Graph dispatch journal was not acknowledged")


def _execute_graph_node(ctx: _GraphRunContext, node_id: str, step_index: int) -> _NodeRunResult:
    if ctx.recovery_token:
        try:
            valid = ctx.client.rpc("assert_graph_recovery_lease", {
                "p_run_id": ctx.run_id, "p_token": ctx.recovery_token,
            }).execute().data
        except Exception:
            valid = False
        if valid is not True:
            return _NodeRunResult(node_id, step_index, halt="failed",
                                  error="Recovery lease lost; provider action refused")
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
        from app.services.gate_write_seal import proposed_writes, unresolved_writes

        # What each write after this gate will send, exactly; approving seals it (#638 option a).
        with ctx.lock:
            writes = proposed_writes(ctx.graph, ctx.edge_dicts, node_id, dict(ctx.node_outputs), ctx.parameters)
            unresolved = [] if writes else unresolved_writes(
                ctx.graph, ctx.edge_dicts, node_id, dict(ctx.node_outputs), ctx.parameters)
        if unresolved:
            return _gate_not_offered(ctx, node_id, step_index, unresolved)
        if writes:
            approval_context["proposed_writes"] = writes
            from app.services.objective_in_run_confirmation import KEY, gate_offer
            try:
                offer = gate_offer(ctx.client, ctx.settings, ctx.org_id, ctx.environment_name,
                                   ctx.run_id, ctx.parameters, node_id)
            except Exception:
                logger.warning("objective_target_offer_unavailable run_id=%s", ctx.run_id)
                offer = {"status": "unavailable", "gateId": node_id}
            if offer is not None:
                approval_context[KEY] = offer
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

    step_started = datetime.now(timezone.utc).isoformat()
    try:
        step_uuid = _start_step_row(ctx, step_id=step_id, step_index=step_index, step_name=step_name,
                                    step_type=step_type, started_at=step_started)
    except StepClaimConflict as exc:
        return _claim_conflict(node_id, step_index, step_id, exc)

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

    # Branch skips never journal a provider dispatch. The claimed step and the
    # checkpoint must both survive process loss before any consequential handler runs.
    journal_required = _needs_graph_dispatch_journal(step_type, config)
    if journal_required:
        try:
            _journal_graph_dispatch(
                ctx, node_id=node_id, step_id=step_id, step_uuid=step_uuid, step_index=step_index,
                step_type=step_type, config=config, merged_parameters=merged_parameters,
            )
        except _GraphDispatchOwnershipLost:
            return _NodeRunResult(node_id, step_index, halt="ownership_lost", error="graph_dispatch_ownership_lost")
        except Exception as exc:  # noqa: BLE001 - no handler was invoked
            logger.warning("graph_dispatch_journal_unavailable run_id=%s step_id=%s error_type=%s",
                           ctx.run_id, step_id, type(exc).__name__)
            return _NodeRunResult(node_id, step_index, halt="failed", error="graph_dispatch_journal_unavailable")

    attempts = 0
    max_attempts = policy["max_retries"] if policy["on_failure"] == "retry" else 1
    last_exc: Exception | None = None
    while attempts < max_attempts:
        attempts += 1
        if journal_required:
            try:
                from app.workers.workflow_queue import assert_current_workflow_claim_live

                assert_current_workflow_claim_live()
                if attempts > 1:
                    _journal_graph_dispatch(
                        ctx, node_id=node_id, step_id=step_id, step_uuid=step_uuid, step_index=step_index,
                        step_type=step_type, config=config, merged_parameters=merged_parameters,
                    )
            except Exception:
                # No new handler attempt was sent. Never overwrite a new owner's
                # status or checkpoint when a claim/lease cannot be established.
                return _NodeRunResult(node_id, step_index, halt="ownership_lost", error="graph_dispatch_ownership_lost")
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
            )
            output = call_with_resource_retry(handler.execute, context)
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
            update_step(
                client=ctx.client,
                step_uuid=step_uuid,
                status=STEP_STATUS_COMPLETED,
                input_snapshot={"upstream_outputs": upstream, "config": config},
                output_snapshot=output,
                logs=_build_execution_log(
                    node_id=node_id,
                    step_type=step_type,
                    upstream=upstream,
                    config=config,
                    output=output,
                    duration_ms=duration_ms,
                    attempts=attempts,
                ),
                completed_at=completed_at,
            )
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
        except AgentAnalysisFailed as exc:
            required = any(
                uses_agent_output(step, node_id, immediate=child in ctx.graph.successors.get(node_id, ()))
                for child in _downstream_node_ids(ctx.graph, node_id)
                if (step := _node_to_step(ctx.graph.nodes_by_id[child], ctx.graph.nodes_by_id, ctx.edge_dicts))
            )
            code = "agent_analysis_required" if required else "agent_analysis_optional"
            update_step(client=ctx.client, step_uuid=step_uuid, status=STEP_STATUS_FAILED,
                        error_code=code, error_message=str(exc), output_snapshot=exc.output,
                        completed_at=datetime.now(timezone.utc).isoformat())
            emit_execute_step_failed(ctx.client, ctx.org_id, ctx.user_id, ctx.run_id, step_index, step_id, code)
            if required:
                # The analysis never ran and the run cannot go on: a member decides what happens next.
                _hand_objective_back(ctx, _agent_failure_reason(exc.output))
                return _NodeRunResult(node_id, step_index, halt="failed", error=str(exc))
            with ctx.lock:
                ctx.node_outputs[node_id] = exc.output
            return _NodeRunResult(node_id, step_index + 1)
        except RateLimitError as exc:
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
            last_exc = exc
            if policy["on_failure"] == "skip" and not _is_ambiguous_failure(exc):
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
                if recon.state == "not_applied" and not (
                    recon.evidence.get("verified") is True and recon.evidence.get("authoritative_absence") is True
                ):
                    recon = type(recon)("unknown", "absence_not_authoritative")
                output = _reconciled_step_output(ctx, recon, config, upstream, exc) if recon.state == "applied" else None
                if output is not None and output.get("receipt_settlement") != "settled":
                    # The blocked receipt succeeds only by settling it; anything
                    # less leaves it uncertain and the step fails closed below.
                    output = None
                    recon = type(recon)("unknown", f"receipt_not_settled:{recon.state}")
                if output is not None:
                    # The change is in the source of record: the step succeeded,
                    # and its durable receipt is settled from that read-back.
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
                if (recon.state == "not_applied" and recon.evidence.get("authoritative_absence") is True
                        and recon.evidence.get("verified") is True and attempts < max_attempts):
                    # Authoritative absence is required, never a generic empty list.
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
                from app.services.run_stop_reason import step_stop
                from app.services.tool_types import ToolConnectorNotConnectedError
                from app.workflows.handlers import ToolStepFailedError

                # A write's commit turns any later error into an uncertain outcome, so one that arrives as this was before anything was sent.
                stop = step_stop(exc.reason_code if isinstance(exc, ToolStepFailedError) else exc.code if isinstance(exc, ToolConnectorNotConnectedError) else None)
                if stop:
                    code, message = stop
                elif isinstance(exc, ToolStepFailedError) and exc.reason_code:
                    # Non-sensitive cause for operators and clients: the connector's
                    # reason code only, never its message or the call's arguments.
                    message = f"Step execution failed ({exc.reason_code})"
                logger.warning(
                    "workflow_step_failed run_id=%s step_id=%s step_type=%s action=%s reason=%s error_type=%s",
                    ctx.run_id, step_id, step_type, getattr(exc, "action", None),
                    getattr(exc, "reason_code", None), type(exc).__name__,
                )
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
    if policy["on_failure"] == "skip" and code != "outcome_uncertain":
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
    # These have a sentence written for people; the exception's own text is for operators.
    said = message if code in ("outcome_uncertain", "connector_unavailable", "connector_not_connected") else str(exc)
    result = _NodeRunResult(node_id, step_index, halt="failed", error=said)
    result.rate_limited = rate_limited
    return result


def _batch_requires_serial(ctx: _GraphRunContext, batch: list[str]) -> bool:
    if len(batch) <= 1:
        return True
    # One shared in-flight checkpoint cannot safely represent parallel effects.
    for nid in batch:
        node = ctx.graph.nodes_by_id[nid]
        if _is_approval_node(node):
            return True
        step = _node_to_step(node, ctx.graph.nodes_by_id, ctx.edge_dicts)
        if step and _needs_graph_dispatch_journal(
            str(step.get("type") or ""), safe_normalize_stored_dict(step, key="config")
        ):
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


def _agent_failure_reason(output: Any) -> str:
    """``providers_unavailable`` when the failed agent's typed code says no model provider answered."""
    for part in ("source_output", "receiver_output"):
        record = output.get(part) if isinstance(output, dict) else None
        if isinstance(record, dict) and str(record.get("status")).lower() == "error":
            if str(record.get("error_code") or "") == "providers_unavailable":
                return "providers_unavailable"
            break
    return "agent_step_error"


def _optional_agent_failure(row: dict[str, Any]) -> bool:
    return (row.get("step_type") == "agent" and row.get("status") == STEP_STATUS_FAILED
            and row.get("error_code") == "agent_analysis_optional")


def _paused_gate_state(run: dict[str, Any]) -> tuple[ExecutionGraph, list[list[str]], int, str, set[str]]:
    """``(graph, batches, batch_index, gate, done)`` for the run's paused gate, bound to the approved
    definition. Raises on anything unreadable; callers treat that as releasing a write."""
    params = safe_normalize_stored_dict(run, key="parameters")
    checkpoint = params.get(_CHECKPOINT_KEY) if isinstance(params.get(_CHECKPOINT_KEY), dict) else {}
    gate = str(checkpoint.get("paused_at_node") or params.get("paused_at_node") or "")
    if not gate:
        raise GraphValidationError("no paused gate")
    graph, batches, batch_index = _bind_checkpoint_to_definition(run, checkpoint, paused_at=gate)
    if gate not in graph.nodes_by_id:
        raise GraphValidationError("unknown gate")
    done = set(safe_normalize_stored_dict(checkpoint, key="node_outputs")) | {
        str(n) for n in (checkpoint.get("skipped_nodes") or [])}
    return graph, batches, batch_index, gate, done


def _reachable_past_open_gates(graph: ExecutionGraph, undecided: set[str]) -> set[str]:
    """Nodes reachable from the graph's entry nodes along any edge (every branch of a condition
    counts) without passing through an undecided gate. A node reached only through such a gate
    waits for that gate; one reachable around it (a merge after a conditional gate) does not
    (Nexus 7683618325, F1)."""
    seen: set[str] = set()
    pending = [str(n) for n in graph.entry_nodes]
    while pending:
        node_id = pending.pop()
        if node_id in seen:
            continue
        seen.add(node_id)
        if node_id in undecided:
            continue
        pending.extend(str(n) for n in graph.successors.get(node_id, []))
    return seen


def _any_write(graph: ExecutionGraph, candidates: list[str], undecided: set[str]) -> bool:
    from app.services.outcome_verification import step_action, step_is_consequential

    reachable = _reachable_past_open_gates(graph, undecided)
    edges = _graph.graph_edge_dicts(graph)
    for node_id in candidates:
        node = graph.nodes_by_id.get(node_id)
        if node is None:
            return True
        if node_id not in reachable or _is_approval_node(node):
            continue
        try:
            step = _node_to_step(node, graph.nodes_by_id, edges)
        except Exception:  # noqa: BLE001
            return True
        if step is not None and step_is_consequential(step.get("type"), step_action(step)):
            return True
    return False


def _approval_nodes(graph: ExecutionGraph) -> set[str]:
    return {nid for nid, node in graph.nodes_by_id.items() if _is_approval_node(node)}


def paused_gate_releases_write(run: dict[str, Any]) -> bool:
    """Whether resuming past the run's paused gate (approval, or a ``skip`` rejection) lets a
    consequential step run.

    A resume runs every later batch, not only the gate's descendants, and skipped nodes do not
    propagate. Released: every node of a later batch that has not run and is reachable without
    passing an undecided gate (Nexus 7683183061 M2, 7683618325 F1). Anything unreadable counts as
    a write, so requester consent fails closed (owner, #638 7682337319).
    """
    try:
        graph, batches, batch_index, gate, done = _paused_gate_state(run)
    except Exception:  # noqa: BLE001 - unreadable means a write
        return True
    later = [str(n) for batch in batches[batch_index + 1:] for n in batch if str(n) not in done]
    undecided = (_approval_nodes(graph) - done) - {gate}
    return _any_write(graph, later, undecided)


def _route_rerun_releases_write(graph: ExecutionGraph, batches: list[list[str]], batch_index: int,
                                gate: str, done: set[str], route_node: str | None) -> bool:
    """A route-upstream rerun (``_resume_graph_from_node``) clears the route node and everything
    downstream of it, then runs from the route node's batch: these are the nodes it reruns before
    reaching the paused gate again (Nexus 7683618325, F2)."""
    if not route_node or route_node not in graph.nodes_by_id:
        return True
    cleared = {route_node} | _downstream_node_ids(graph, route_node)
    start = _batch_index_for_node(batches, route_node)
    rerun = [str(n) for batch in batches[start:batch_index + 1] for n in batch
             if str(n) in cleared or str(n) not in done]
    undecided = (_approval_nodes(graph) - done) | (_approval_nodes(graph) & cleared) | {gate}
    return _any_write(graph, [n for n in rerun if n != gate], undecided)


def paused_gate_rejection_releases_write(run: dict[str, Any], *, route_node: str | None = None,
                                         partial: bool = False) -> bool:
    """Whether rejecting the run's paused gate lets a consequential step run.

    ``skip`` resumes the later batches like an approval. ``route_upstream``, or a partial batch
    decision, reruns from the route node (``route_node`` when the batch names one, else the gate's
    ``reject_route_node_id``). ``fail_workflow`` ends the run. Unreadable counts as a write.
    """
    try:
        graph, batches, batch_index, gate, done = _paused_gate_state(run)
        policy = _node_policy(graph.nodes_by_id[gate])
    except Exception:  # noqa: BLE001
        return True
    on_reject = policy["on_reject"]
    if not partial and on_reject == "skip":
        return paused_gate_releases_write(run)
    if partial or on_reject == "route_upstream":
        route = route_node or policy.get("reject_route_node_id")
        try:
            rerun = _route_rerun_releases_write(graph, batches, batch_index, gate, done,
                                                str(route) if route else None)
        except Exception:  # noqa: BLE001
            return True
        # The rerun clears the paused gate's output too; that it pauses again is the gate's
        # behaviour, not something this check can vouch for, so what lies past it counts as well.
        return rerun or paused_gate_releases_write(run)
    return False


def _node_outputs_from_completed_steps(steps: list[dict[str, Any]]) -> dict[str, Any]:
    outputs: dict[str, Any] = {}
    for step in steps:
        status = str(step.get("status") or "")
        if status not in {STEP_STATUS_COMPLETED, STEP_STATUS_SKIPPED} and not _optional_agent_failure(step):
            continue
        node_id = str(step.get("step_id") or "")
        snapshot = step.get("output_snapshot")
        if node_id and isinstance(snapshot, dict):
            outputs[node_id] = snapshot
    return outputs


def _prior_attempt_progress(client: Any, run_id: str, graph: ExecutionGraph) -> tuple[dict[str, Any], int, bool]:
    """Recorded outputs of this run's completed nodes, the next free step index, and whether the rows were read.

    Empty for a run's first execution. Unreadable step rows also give empty
    progress: an ordinary run then executes from the start, as before, while a
    stale-recovery continuation is held (``execute_workflow_graph``).
    """
    try:
        rows = (
            client.table("workflow_steps")
            .select("step_id,step_type,step_index,status,error_code,output_snapshot")
            .eq("run_id", run_id)
            .execute()
        ).data or []
    except Exception as exc:  # noqa: BLE001
        logger.info("workflow_prior_progress_unreadable run_id=%s err=%s", run_id, exc)
        return {}, 0, False
    rows = [r for r in rows if isinstance(r, dict)]
    outputs = {
        node_id: out
        for node_id, out in _node_outputs_from_completed_steps(rows).items()
        if node_id in graph.nodes_by_id
    }
    if not outputs:
        return {}, 0, True
    indices = [int(r.get("step_index") or 0) for r in rows]
    return outputs, (max(indices) + 1) if indices else 0, True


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


_UNTRUSTED_RESUME = "Resume checkpoint does not match the run's approved definition"


def _edge_signature(graph: ExecutionGraph) -> set[tuple[str, str, tuple[str, ...]]]:
    return {
        (src, dst, tuple(sorted(graph.edge_branches.get((src, dst)) or ())))
        for src, dst in graph.edges
    }


def _approved_graph(run: dict[str, Any]) -> tuple[ExecutionGraph, list[list[str]]]:
    """The graph the run's first execution ran, rebuilt from ``definition_snapshot`` alone.

    Mirrors ``_execute_workflow_steps``: a graph with executable ``steps`` gets their
    bindings overlaid onto its nodes. Nothing here comes from the stored checkpoint.
    """
    definition = run.get("definition_snapshot")
    if isinstance(definition, dict):
        graph_block = definition.get("graph")
        steps = definition.get("steps")
        nodes = graph_block.get("nodes") if isinstance(graph_block, dict) else None
        edges = graph_block.get("edges") if isinstance(graph_block, dict) else None
        if isinstance(nodes, list) and nodes and isinstance(edges, list) and isinstance(steps, list) and steps:
            from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes

            run = {**run, "definition_snapshot": {
                **definition, "graph": {**graph_block, "nodes": _overlay_step_bindings_onto_graph_nodes(nodes, steps)},
            }}
    return _graph_from_run(run)


def _bind_checkpoint_to_definition(
    run: dict[str, Any],
    checkpoint: dict[str, Any],
    *,
    paused_at: str,
    operator_pause: bool = False,
    executor_pause: bool = False,
) -> tuple[ExecutionGraph, list[list[str]], int]:
    """The approved graph, batches and batch index to resume, or a refusal.

    Run creation drops planted resume keys (``strip_resume_state``), so only
    ``_save_graph_checkpoint`` writes one. A resume never runs node content from the
    checkpoint: it runs the run's ``definition_snapshot`` graph (``_approved_graph``),
    and the checkpoint's node ids and edges must equal it. The pause node must be in
    the checkpoint's batch, and carried outputs and skipped nodes must be the
    runtime's own record of work that ran (``_verify_carried_state``), so a
    checkpoint cannot mark a later gate as done or steer routing. The pause node
    itself may carry only the approval halt's own waiting marker, which the resume
    replaces; an operator pause carries none, since it would skip the paused node.
    An operator-pause resume must also carry the marker only the runtime's pause
    path writes.
    """
    if not isinstance(checkpoint, dict) or not checkpoint:
        raise GraphValidationError(_UNTRUSTED_RESUME)
    if operator_pause and checkpoint.get("pause_reason") != "operator_interrupt":
        raise GraphValidationError(_UNTRUSTED_RESUME)
    if executor_pause and checkpoint.get("pause_reason") != "executor_in_flight":
        raise GraphValidationError(_UNTRUSTED_RESUME)
    if not paused_at or str(checkpoint.get("paused_at_node") or "") != paused_at:
        raise GraphValidationError(_UNTRUSTED_RESUME)
    try:
        approved, batches = _approved_graph(run)
    except GraphValidationError as exc:
        raise GraphValidationError(_UNTRUSTED_RESUME) from exc
    stored_nodes, stored_edges = checkpoint.get("nodes"), checkpoint.get("edges")
    if stored_nodes is not None or stored_edges is not None:
        if not isinstance(stored_nodes, list) or not isinstance(stored_edges, list):
            raise GraphValidationError(_UNTRUSTED_RESUME)
        try:
            stored = _graph.build_execution_graph(stored_nodes, stored_edges)
        except (GraphValidationError, KeyError, TypeError, AttributeError) as exc:
            raise GraphValidationError(_UNTRUSTED_RESUME) from exc
        if set(stored.node_ids) != set(approved.node_ids) or _edge_signature(stored) != _edge_signature(approved):
            raise GraphValidationError(_UNTRUSTED_RESUME)
    if paused_at not in approved.nodes_by_id:
        raise GraphValidationError(_UNTRUSTED_RESUME)
    raw_index = checkpoint.get("batch_index")
    if type(raw_index) is not int:
        raise GraphValidationError(_UNTRUSTED_RESUME)
    batch_index = raw_index
    if not (0 <= batch_index < len(batches)) or paused_at not in batches[batch_index]:
        raise GraphValidationError(_UNTRUSTED_RESUME)
    if type(checkpoint.get("step_index", 0)) is not int:
        raise GraphValidationError(_UNTRUSTED_RESUME)
    outputs = checkpoint.get("node_outputs") or {}
    skipped = checkpoint.get("skipped_nodes") or []
    if not isinstance(outputs, dict) or not isinstance(skipped, list):
        raise GraphValidationError(_UNTRUSTED_RESUME)
    if (operator_pause or executor_pause) and paused_at in outputs:
        # An operator pause halts before the paused node runs; an output for it would skip it.
        raise GraphValidationError(_UNTRUSTED_RESUME)
    if not (operator_pause or executor_pause) and paused_at in outputs:
        # An approval halt records exactly this marker for its gate; every approval
        # resume replaces it with the decision before running anything.
        marker = outputs.get(paused_at)
        if not isinstance(marker, dict) or marker.get("awaiting_approval") is not True:
            raise GraphValidationError(_UNTRUSTED_RESUME)
    _verify_carried_state(run, approved, batches, batch_index, paused_at, outputs, skipped)
    return approved, batches, batch_index


def _same_json(left: Any, right: Any) -> bool:
    try:
        return json.loads(json.dumps(left, sort_keys=True, default=str)) == json.loads(
            json.dumps(right, sort_keys=True, default=str)
        )
    except (TypeError, ValueError):
        return False


def _recorded_step_outputs(run: dict[str, Any]) -> dict[str, tuple[str, dict[str, Any]]]:
    """Each node's last settled step row: the runtime's durable record of what it produced."""
    recorded: dict[str, tuple[str, dict[str, Any]]] = {}
    rows = [row for row in (run.get("steps") or []) if isinstance(row, dict)]
    for row in sorted(rows, key=lambda r: int(r.get("step_index") or 0)):
        status = str(row.get("status") or "")
        node_id = str(row.get("step_id") or "")
        if node_id and (status in {STEP_STATUS_COMPLETED, STEP_STATUS_SKIPPED} or _optional_agent_failure(row)) and row.get("output_snapshot") is not None:
            recorded[node_id] = (status, _snapshot_dict(row.get("output_snapshot")))
    return recorded


def _row_indexes(run: dict[str, Any]) -> tuple[dict[str, int], dict[str, int]]:
    """Per node: the step index of its last settled row, and of its latest row of any status."""
    settled: dict[str, int] = {}
    latest: dict[str, int] = {}
    for row in (run.get("steps") or []):
        if not isinstance(row, dict) or not row.get("step_id"):
            continue
        node_id, index = str(row["step_id"]), int(row.get("step_index") or 0)
        latest[node_id] = max(latest.get(node_id, index), index)
        if str(row.get("status") or "") in {STEP_STATUS_COMPLETED, STEP_STATUS_SKIPPED} and row.get(
                "output_snapshot") is not None:
            settled[node_id] = max(settled.get(node_id, index), index)
    return settled, latest


def _ancestor_node_ids(graph: ExecutionGraph, node_id: str) -> set[str]:
    seen: set[str] = set()
    stack = list(graph.predecessors.get(node_id, []))
    while stack:
        current = stack.pop()
        if current not in seen:
            seen.add(current)
            stack.extend(graph.predecessors.get(current, []))
    return seen


def _gate_row_is_current(approved: ExecutionGraph, gate: str, run: dict[str, Any]) -> bool:
    """A gate's decision row counts only when it is newer than every row of every node upstream of it.

    A reject that routes upstream re-runs earlier nodes after an earlier gate was decided;
    that gate's old decision covered the old upstream output, not the new one (Nexus 0e5fef24b A).
    """
    settled, latest = _row_indexes(run)
    if gate not in settled:
        return False
    upstream = [latest[node] for node in _ancestor_node_ids(approved, gate) if node in latest]
    return all(settled[gate] > index for index in upstream)


def _gate_decision_carried(approved: ExecutionGraph, node_id: str, output: Any, skipped: set[str]) -> bool:
    """An earlier gate's decision as only a resume writes it, under the approved node's policy."""
    if not isinstance(output, dict):
        return False
    if output.get("approved") is True and output.get("decision") == "approved":
        return node_id not in skipped
    if output.get("approved") is False and output.get("decision") == "rejected":
        return node_id in skipped and _node_policy(approved.nodes_by_id[node_id])["on_reject"] == "skip"
    return False


def _without_seal_binding(value: Any) -> Any:
    """A gate decision without the seal's spend binding (Nexus 7677396862).

    ``gate_write_seal`` binds an approval to its one write attempt on the gate's decision row
    after the decision is carried, so the binding is the seal's bookkeeping, not part of the
    decision. Only its own keys are set aside; every other part must still match exactly.
    """
    from app.services.gate_write_seal import SEAL_SPENT_KEY, SPENDING_KEYS

    if isinstance(value, dict) and SEAL_SPENT_KEY in value:
        return {k: v for k, v in value.items() if k not in SPENDING_KEYS}
    return value


def _verify_carried_state(
    run: dict[str, Any],
    approved: ExecutionGraph,
    batches: list[list[str]],
    batch_index: int,
    paused_at: str,
    outputs: dict[str, Any],
    skipped: list[Any],
) -> None:
    """Carried outputs must be the runtime's own record of work that ran (GOV-Q1 #2, #3).

    Walks the approved batches in order up to the pause batch. A node that writes a
    step row may carry only that row's settled output. A node without one (a
    source/trigger passthrough, or a gate or passthrough on an untaken branch) may
    carry only what the runtime itself derives, recomputed here from the outputs
    already verified, so a forged ``branch_not_taken`` on an earlier node cannot
    make a later gate look untaken. A gate's decision is accepted only from an
    earlier batch, in the shape a resume writes and consistent with the approved
    node's ``on_reject``. Nothing in the pause batch is accepted unless it has a
    durable record, so an operator-pause checkpoint cannot mark a later node of
    that batch (such as a gate) as done. Skipped nodes must be verified skips.
    """
    recorded = _recorded_step_outputs(run)
    skipped_set = {str(node) for node in skipped}
    allowed = {node for batch in batches[: batch_index + 1] for node in batch} - {paused_at}
    required = {node for batch in batches[:batch_index] for node in batch}
    carried = {str(node) for node in outputs} - {paused_at}
    # Every node of an earlier batch ran before the halt, so each must be carried:
    # leaving an earlier gate out would resume past it unapproved.
    if not carried <= allowed or not required <= carried or not skipped_set <= carried:
        raise GraphValidationError(_UNTRUSTED_RESUME)
    verified: dict[str, Any] = {}
    for idx, batch in enumerate(batches[: batch_index + 1]):
        for node_id in batch:
            if node_id == paused_at or node_id not in carried:
                continue
            output = outputs.get(node_id)
            node = approved.nodes_by_id[node_id]
            untaken = _graph.untaken_branch_reason(approved, node_id, verified, ())
            if _is_approval_node(node) and untaken is None:
                # A decided gate carries only the decision its resume recorded as a step row.
                status, snapshot = recorded.get(node_id, ("", None))
                expected = STEP_STATUS_SKIPPED if node_id in skipped_set else STEP_STATUS_COMPLETED
                decision = _without_seal_binding(output)
                ok = (idx < batch_index and status == expected
                      and _same_json(decision, _without_seal_binding(snapshot))
                      and _gate_row_is_current(approved, node_id, run)
                      and _gate_decision_carried(approved, node_id, decision, skipped_set))
            elif node_id in recorded:
                status, snapshot = recorded[node_id]
                ok = _same_json(output, snapshot) and (
                    node_id not in skipped_set or status == STEP_STATUS_SKIPPED
                )
            elif untaken is not None:
                ok = _same_json(output, untaken) and node_id in skipped_set
            elif _node_to_step(node, approved.nodes_by_id, _graph.graph_edge_dicts(approved)) is None:
                ok = node_id not in skipped_set and _same_json(
                    output, {"passthrough": True, "node_type": node.get("node_type")}
                )
            else:
                ok = False  # a step-backed node with no settled step row did not run
            if not ok:
                raise GraphValidationError(_UNTRUSTED_RESUME)
            verified[node_id] = output


def _settled_graph_journal_progress(
    run: dict[str, Any], checkpoint: dict[str, Any], *, receipt_continuation: bool,
) -> tuple[ExecutionGraph, list[list[str]], int, dict[str, Any], list[str], int]:
    """Continue only from a verified, durable completion of the journaled node.

    A running step or a selector-only/negative provider readback never grants
    permission to repeat a write. Development's stale-run service owns actual
    receipt settlement. The legacy lease path may only reuse settled rows.
    """
    from app.services.outcome_verification import evidence_is_verified

    owner = checkpoint.get("recovery_owner")
    if receipt_continuation and owner != "run_receipt":
        raise GraphValidationError("Graph journal is not owned by receipt recovery")
    if not receipt_continuation and owner == "run_receipt":
        raise GraphValidationError("Graph journal requires governed receipt recovery")
    paused_at = str(checkpoint.get("paused_at_node") or "")
    graph, batches, batch_index = _bind_checkpoint_to_definition(
        run, checkpoint, paused_at=paused_at, executor_pause=True,
    )
    rows = [row for row in run.get("steps", []) if isinstance(row, dict)]
    if any(row.get("status") == "running" for row in rows):
        raise GraphValidationError("Interrupted graph step is not durably settled; resume refused")
    step_id = str(checkpoint.get("journal_step_id") or paused_at)
    selector = str(checkpoint.get("journal_step_uuid") or "")
    candidates = [row for row in rows if str(row.get("step_id")) == step_id]
    if len(candidates) != 1 or (selector and str(candidates[0].get("id")) != selector):
        raise GraphValidationError("Graph journal does not identify one settled step")
    row = candidates[0]
    index = int(row.get("step_index") or 0)
    if "journal_step_index" in checkpoint and checkpoint["journal_step_index"] != index:
        raise GraphValidationError("Graph journal step index does not match its receipt")
    output = _snapshot_dict(row.get("output_snapshot"))
    if row.get("status") != STEP_STATUS_COMPLETED or not evidence_is_verified(output):
        raise GraphValidationError("Interrupted graph step lacks verified completion; resume refused")
    if receipt_continuation and not (
        selector and output.get("receipt_settlement") == "settled"
        and output.get("recovered_by") == "stale_run_recovery" and output.get("outcome_verified") is True
    ):
        raise GraphValidationError("Graph journal lacks the governed settlement receipt")
    # Do not silently discard a later settled effect that the checkpoint did not
    # carry. Such a case needs a newer durable checkpoint or human review.
    carried = safe_normalize_stored_dict(checkpoint, key="node_outputs")
    if any(other.get("status") in {STEP_STATUS_COMPLETED, STEP_STATUS_SKIPPED}
           and str(other.get("step_id")) not in carried and other is not row for other in rows):
        raise GraphValidationError("Graph journal omits another settled step")
    outputs = {**carried, paused_at: output}
    return graph, batches, batch_index, outputs, list(checkpoint.get("skipped_nodes") or []), max(
        int(checkpoint.get("step_index") or 0), index + 1,
    )


def _claim_resume(client: Any, org_id: str, run_id: str, from_status: str) -> None:
    if not try_resume_run(client, run_id, org_id, from_status):
        raise GraphValidationError("Run was already resumed or changed status")
    if from_status == RUN_STATUS_AWAITING_APPROVAL:
        from app.services.approval_notices import no_longer_waiting

        no_longer_waiting(client, org_id=org_id, entity_id=run_id)


def _trusted_approval_context(
    approved: ExecutionGraph, paused_at: str, checkpoint: dict[str, Any], params: dict[str, Any]
) -> dict[str, Any]:
    """The gate's approval context with its policy taken from the approved node (GOV-Q1 #1).

    The stored context is display data only (prompt, upstream outputs). ``on_reject``
    and the reject route come from the run's ``definition_snapshot`` node, and the
    batch id is never read from it: callers look the batch up by org, run and node.
    """
    stored = safe_normalize_stored_dict(checkpoint, key="approval_context") or safe_normalize_stored_dict(
        params, key="approval_context"
    )
    policy = _node_policy(approved.nodes_by_id[paused_at])
    context = {k: v for k, v in stored.items() if k not in {"on_reject", "reject_route_node_id", "batch_id", "node_id"}}
    context.update(
        node_id=paused_at,
        on_reject=policy["on_reject"],
        reject_route_node_id=policy.get("reject_route_node_id"),
    )
    return context


def _gate_batch(client: Any, org_id: str, run_id: str, paused_at: str) -> dict[str, Any] | None:
    """This gate's latest approval batch, whatever its status (Nexus 7683816345, condition 1).

    A batch whose items were all decided is ``resolved``; a rejected item in it still stops a
    shown write from being sealed, so the lookup never filters on status.
    """
    from app.workflows.approval_batch_service import get_batch_for_gate

    batch = get_batch_for_gate(client, org_id, run_id, paused_at)
    if not batch or str(batch.get("node_id") or "") != paused_at:
        return None
    return batch


def _resolve_gate_batch(client: Any, org_id: str, run_id: str, batch_id: str) -> None:
    client.table("approval_batches").update(
        {"status": "resolved", "updated_at": datetime.now(timezone.utc).isoformat()}
    ).eq("id", batch_id).eq("org_id", org_id).eq("run_id", run_id).execute()


def _route_is_upstream(graph: ExecutionGraph, route_node: Any, gate: str) -> bool:
    """A reject route may only re-run work before the gate, never jump past a later one (GOV-Q1 #4)."""
    route = str(route_node or "")
    return route in graph.nodes_by_id and route != gate and gate in _downstream_node_ids(graph, route)


@by_itself()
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
        if _batch_requires_serial(ctx, node_ids):
            outcomes = []
            for offset, node_id in enumerate(node_ids):
                outcome = call_with_resource_retry(_execute_graph_node, ctx, node_id, base_index + offset)
                outcomes.append(outcome)
                ctx.step_index = max(ctx.step_index, outcome.step_index)
                # Never replace an unresolved journal with a sibling write after
                # a pause, failed claim, failed journal, or approval halt.
                if outcome.halt:
                    break
        else:
            outcomes = []
            with ThreadPoolExecutor(max_workers=min(len(node_ids), 8)) as pool:
                futures = {
                    pool.submit(
                        copy_context().run,  # So what a step records still says who did it.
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
            if outcome.halt == "awaiting_approval":
                approval_context = json.loads(outcome.error or "{}")
                if not _save_checkpoint(ctx, paused_at_node=outcome.node_id, batch_index=batch_idx,
                                        approval_context=approval_context):
                    return _halt_after_lost_approval_claim(ctx, outcome.node_id, batch_idx), errors, rate_limited
                from app.services.approval_notices import tell_paused

                # A fresh ID: the run only gets here once per stop, and a step index can repeat after a step is retried.
                tell_paused(ctx.client, org_id=ctx.org_id, run_id=ctx.run_id, gate=f"{outcome.node_id}:{uuid4()}")
                return RUN_STATUS_AWAITING_APPROVAL, errors, rate_limited
            if outcome.halt == "ownership_lost":
                # A different executor or recovery lease owns the run. Do not
                # write a terminal outcome or replace its checkpoint.
                errors.append(outcome.error or "Graph execution ownership lost")
                return RUN_STATUS_PAUSED, errors, rate_limited
            if outcome.halt == "paused":
                # The pause request already moved the run running -> paused before the
                # worker saw it (request_interrupt), and enforce_interrupt honours a
                # workflow pause only then. The worker writes no status: a resume can
                # claim the run only once this checkpoint exists, so an unconditional
                # PAUSED write here could undo that claim (GOV-Q1 #7).
                _save_graph_checkpoint(
                    ctx,
                    paused_at_node=outcome.node_id,
                    batch_index=batch_idx,
                    pause_reason="operator_interrupt",
                )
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
    from app.workflows.recovery_continuation import RECOVERY_CONTINUATION, hold_continuation

    prior_outputs, next_step_index = {}, 0
    restored_skips: list[str] = []
    start_batch = 0
    if RECOVERY_CONTINUATION.get():
        checkpoint = (parameters or {}).get(_CHECKPOINT_KEY)
        if isinstance(checkpoint, dict) and checkpoint.get("pause_reason") == "executor_in_flight":
            try:
                source = get_run_with_steps(client, org_id, run_id, environment_name)
                if not source or source.get("status") != RUN_STATUS_RUNNING:
                    raise GraphValidationError("Graph continuation run is not running")
                trusted = safe_normalize_stored_dict(source, key="parameters").get(_CHECKPOINT_KEY)
                if not _same_json(trusted, checkpoint):
                    raise GraphValidationError("Graph journal changed before continuation")
                graph, batches, start_batch, prior_outputs, restored_skips, next_step_index = (
                    _settled_graph_journal_progress(source, trusted, receipt_continuation=True)
                )
            except Exception:
                return hold_continuation(client, org_id, run_id)
        else:
            prior_outputs, next_step_index, progress_read = _prior_attempt_progress(client, run_id, graph)
            if not progress_read or not prior_outputs:
                return hold_continuation(client, org_id, run_id)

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
        node_outputs=prior_outputs,
        skipped_nodes=restored_skips,
        step_index=next_step_index,
    )

    def _run_batches() -> tuple[str, list[str], bool]:
        return _run_graph_batches(
            ctx, batches, start_batch=start_batch, skip_nodes_with_outputs=bool(ctx.node_outputs)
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
) -> tuple[str, list[dict], list[str], bool]:
    downstream = _downstream_node_ids(ctx.graph, start_node_id)
    for downstream_id in downstream:
        ctx.node_outputs.pop(downstream_id, None)
    ctx.node_outputs.pop(start_node_id, None)
    if node_output_patch:
        ctx.node_outputs.update(node_output_patch)
    if parameter_patch:
        ctx.parameters.update(parameter_patch)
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
) -> tuple[str, list[dict], list[str], bool]:
    route_node = approval_context.get("reject_route_node_id")
    if not route_node or not _route_is_upstream(ctx.graph, route_node, str(paused_at)):
        refused = {"approved": False, "decision": "rejected", "comment": comment, "approval_context": approval_context}
        try:
            _record_gate_decision(ctx, str(paused_at), refused, skipped=False)
        except Exception as exc:  # noqa: BLE001 - the run stops either way
            return _gate_record_failed(ctx, exc)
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
    target_confirmation: dict[str, str] | None = None,
    resolved_in_this_request: bool = False,
) -> tuple[str, list[dict], list[str], bool]:
    """Resolve a batch approval gate after per-item decisions (STA-290).

    Deciding the last pending item marks the batch ``resolved``. Only the decide request that
    resolved it passes ``resolved_in_this_request``: that batch is then loaded by its id
    whatever its status (Nexus 7683816345, condition 2). Every resume below claims the run
    from ``awaiting_approval`` by compare-and-set, so a second resume of the run is refused.
    """
    from app.workflows.approval_batch_service import (
        get_active_batch_for_run,
        get_batch_by_id,
        summarize_batch_items,
    )

    if resolved_in_this_request:
        batch = get_batch_by_id(client, org_id, run_id, batch_id)
        if batch and str(batch.get("status") or "") != "resolved":
            batch = None
    else:
        batch = get_active_batch_for_run(client, org_id, run_id)
    if not batch or str(batch["id"]) != str(batch_id):
        raise GraphValidationError("Approval batch not found for run")
    summary = summarize_batch_items(batch.get("items") or [])
    if summary["pending"]:
        raise GraphValidationError("All batch items must be decided before resume")

    if summary["all_approved"]:
        return resume_workflow_graph(
            settings,
            org_id,
            user_id,
            run_id,
            decision="approved",
            client=client,
            environment_name=environment_name,
            **({"target_confirmation": target_confirmation} if target_confirmation is not None else {}),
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
        )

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

    graph, batches, batch_index = _bind_checkpoint_to_definition(run, checkpoint, paused_at=str(paused_at))
    if str(batch.get("node_id") or "") != str(paused_at):
        raise GraphValidationError("Approval batch does not belong to the paused gate")
    approval_context = _trusted_approval_context(graph, str(paused_at), checkpoint, params)
    from app.services.objective_in_run_confirmation import KEY, confirm_gate
    try:
        if KEY in approval_context or confirm_gate(client, settings, org_id, environment_name, run,
                                                    user_id, str(paused_at), None, None) is not None:
            raise GraphValidationError("Research target requires a complete gate decision")
    except GraphValidationError:
        raise
    except Exception as exc:
        raise GraphValidationError("Research target requires a complete gate decision") from exc
    on_reject = approval_context["on_reject"]

    rejected = summary["rejected"]
    route_candidates = [
        str(item.get("route_to_node_id") or item.get("source_node_id") or "")
        for item in rejected
        if item.get("route_to_node_id") or item.get("source_node_id")
    ]
    route_node = next(
        (node_id for node_id in route_candidates if _route_is_upstream(graph, node_id, str(paused_at))), None
    )
    if not route_node and on_reject != "route_upstream":
        raise GraphValidationError("Partial rejection requires route_to_node_id on rejected items or route_upstream policy")
    if not route_node:
        route_node = approval_context.get("reject_route_node_id")
    if not _route_is_upstream(graph, route_node, str(paused_at)):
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
    )
    ctx.node_outputs[str(paused_at)] = {
        "approved": False,
        "decision": "partial",
        "approval_context": approval_context,
        "batch_id": str(batch["id"]),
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
    _claim_resume(client, org_id, run_id, RUN_STATUS_AWAITING_APPROVAL)
    _resolve_gate_batch(client, org_id, run_id, str(batch["id"]))
    start_batch = _batch_index_for_node(batches, str(route_node))
    return _resume_graph_from_node(
        ctx,
        batches,
        start_node_id=str(route_node),
        batch_index=start_batch,
        parameter_patch={"batch_approved_items": approved_items},
    )


class _ApprovedWritesChanged(RuntimeError):
    """The writes Core would seal differ from the writes the approver was shown."""


def _batch_has_rejected_item(client: Any, batch: dict[str, Any] | None) -> bool:
    from app.workflows.approval_batch_service import list_items_for_batch

    if not batch:
        return False
    return any(str(item.get("status") or "") == "rejected" for item in list_items_for_batch(client, str(batch["id"])))


def _seal_approved_gate_writes(ctx: _GraphRunContext, gate: str, approval_context: dict[str, Any],
                               stored_context: dict[str, Any], *, rejected_item: bool = False) -> dict[str, Any]:
    """Seal the approved gate's writes from the run's verified outputs; the approval context gains them.

    The writes are recomputed from the carried node outputs that ``_bind_checkpoint_to_definition``
    verified, never taken from the stored approval context. If they differ from what the gate
    showed the approver, nothing is sealed and the run fails: an approval covers only what was shown.
    """
    from app.services.gate_write_seal import proposed_writes, seal_gate_writes

    writes = proposed_writes(ctx.graph, ctx.edge_dicts, gate, dict(ctx.node_outputs), ctx.parameters)
    shown = stored_context.get("proposed_writes") or []
    if not _same_json(writes, shown):
        raise _ApprovedWritesChanged("The approved write differs from the write the approver was shown")
    if not writes:
        return approval_context
    if rejected_item:
        raise _ApprovedWritesChanged("An item of this approval was rejected, so its write is not sealed")
    scope = seal_gate_writes(ctx.client, ctx.run_id, ctx.parameters, gate, writes)
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

    ctx.parameters = {**ctx.parameters, APPROVAL_SCOPE_KEY: scope}
    return {**approval_context, "proposed_writes": writes}


GATE_EXPIRED = "expired"
GATE_EXPIRED_MESSAGE = "Approval gate expired; nothing was written"


def _hand_objective_back(ctx: _GraphRunContext, reason: str) -> None:
    """An Objective's Play run returns its objective to a member; a failure is logged, not raised."""
    play = ctx.parameters.get("play") if isinstance(ctx.parameters.get("play"), dict) else {}
    if not play.get("objective_id"):
        return
    if getattr(ctx, "handed_back", False):  # once per run: a resource retry must not hand back again
        return
    ctx.handed_back = True
    from app.services.objective_continuation import return_objective_to_member

    try:
        return_objective_to_member(ctx.client, ctx.org_id, str(play["objective_id"]), run_id=ctx.run_id,
                                   reason=reason)
    except Exception as exc:  # noqa: BLE001 - the run still stops; the handback failure is logged
        logger.error("objective_handback_failed run_id=%s error=%s", ctx.run_id, exc)


def _expire_gate(ctx: _GraphRunContext, gate: str, approval_context: dict[str, Any],
                 reason: str | None) -> tuple[str, list[dict], list[str], bool]:
    """An unanswered gate expires: the decision is recorded, nothing after it runs, the run fails.

    Whatever the gate's reject route, an expiry never skips past the gate or re-runs work:
    no one decided. The recorded decision is not an approval, so no seal can be backed by it.
    An Objective's Play run hands the objective back to a member (Nexus condition 4).
    """
    decision = {"approved": False, "decision": GATE_EXPIRED, "comment": reason, "approval_context": approval_context}
    ctx.node_outputs[gate] = decision
    try:
        _record_gate_decision(ctx, gate, decision, skipped=False)
    except Exception as exc:  # noqa: BLE001 - the decision must not be carried unrecorded
        # The run stops either way; the objective still goes back to a member, so its
        # unattended consent cannot outlive a gate nobody answered (Nexus N6).
        _hand_objective_back(ctx, "approval_gate_expired")
        return _gate_record_failed(ctx, exc)
    merge_run_parameters(ctx.client, ctx.run_id, {_CHECKPOINT_KEY: None, "paused_at_node": None})
    _hand_objective_back(ctx, "approval_gate_expired")
    return _finalize_run(ctx, final_status=RUN_STATUS_FAILED, errors=[GATE_EXPIRED_MESSAGE],
                         run_error_message=GATE_EXPIRED_MESSAGE, rate_limited=False)


def expire_stale_approval_gates(settings: Settings, client: Any, org_id: str, *, older_than: Any,
                                environment_name: str | None = None, limit: int = 50) -> list[str]:
    """Expire this org's runs that have waited at an approval gate since before ``older_than``.

    No default age and no schedule are set here: how long a gate may wait is an owner
    decision. Each run is expired through the trusted resume path, which claims it first, in
    the run's own environment (``environment_name`` narrows the sweep to one). One run's
    failure never stops the sweep, and every run left waiting is logged with its reason: a
    run-level approval (no graph gate checkpoint) is not expired by this path (Nexus N6).
    """
    cutoff = older_than.isoformat() if hasattr(older_than, "isoformat") else str(older_than)
    query = (client.table("workflow_runs").select("id,environment,parameters").eq("org_id", org_id)
             .eq("status", RUN_STATUS_AWAITING_APPROVAL).lt("updated_at", cutoff))
    if environment_name is not None:
        query = query.eq("environment", environment_name)
    rows = query.limit(limit).execute().data or []
    expired: list[str] = []
    for row in rows:
        run_id = str(row.get("id") or "")
        run_env = str(row.get("environment") or environment_name or "default")
        params = safe_normalize_stored_dict(row, key="parameters")
        checkpoint = params.get(_CHECKPOINT_KEY) if isinstance(params.get(_CHECKPOINT_KEY), dict) else {}
        if not (checkpoint.get("paused_at_node") or params.get("paused_at_node")):
            logger.warning("approval_gate_expiry_not_supported run_id=%s environment=%s reason=run_level_approval",
                           run_id, run_env)
            continue
        try:
            expire_approval_gate(settings, org_id, run_id, client=client, environment_name=run_env)
            expired.append(run_id)
        except GraphValidationError as exc:  # answered or changed meanwhile: nothing to expire
            logger.info("approval_gate_expiry_skipped run_id=%s environment=%s reason=%s", run_id, run_env, exc)
        except Exception as exc:  # noqa: BLE001 - one run's failure must not stop the sweep
            logger.error("approval_gate_expiry_failed run_id=%s environment=%s error=%s", run_id, run_env, exc)
    return expired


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
    target_confirmation: dict[str, str] | None = None,
) -> tuple[str, list[dict], list[str], bool]:
    """Resume a graph run paused at an approval node (STA-139): a member approves or rejects.

    Only ``approved`` and ``rejected`` come through here. Expiry revokes an Objective's
    unattended consent, so a caller cannot ask for it: only ``expire_approval_gate``, the
    system path, expires a gate (Nexus 7676939960, N2).
    """
    if str(decision or "").lower() not in {"approved", "rejected"}:
        raise GraphValidationError("decision must be approved or rejected")
    return _resume_gate(settings, org_id, user_id, run_id, decision=decision, client=client,
                        environment_name=environment_name, comment=comment,
                        target_confirmation=target_confirmation)


def expire_approval_gate(
    settings: Settings,
    org_id: str,
    run_id: str,
    *,
    client: Any,
    environment_name: str = "default",
    comment: str | None = "approval_gate_expired",
) -> tuple[str, list[dict], list[str], bool]:
    """The system expiry of one unanswered gate, through the same trusted resume path.

    Not reachable from any route: the actor is always ``system``.
    """
    return _resume_gate(settings, org_id, "system", run_id, decision=GATE_EXPIRED, client=client,
                        environment_name=environment_name, comment=comment)


def _resume_gate(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    *,
    decision: str,
    client: Any,
    environment_name: str = "default",
    comment: str | None = None,
    target_confirmation: dict[str, str] | None = None,
) -> tuple[str, list[dict], list[str], bool]:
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

    graph, batches, batch_index = _bind_checkpoint_to_definition(run, checkpoint, paused_at=str(paused_at))

    stored_context = safe_normalize_stored_dict(checkpoint, key="approval_context") or safe_normalize_stored_dict(
        params, key="approval_context"
    )
    approval_context = _trusted_approval_context(graph, str(paused_at), checkpoint, params)
    on_reject = approval_context["on_reject"]
    normalized = str(decision or "").lower()
    if normalized not in {"approved", "rejected", GATE_EXPIRED}:
        raise GraphValidationError("decision must be approved, rejected or expired")
    from app.services.objective_in_run_confirmation import KEY, confirm_gate, record_gate_confirmation
    target_receipt = None
    if normalized == "approved" and (stored_context.get("proposed_writes") or KEY in stored_context
                                      or target_confirmation is not None):
        try:
            target_receipt = confirm_gate(client, settings, org_id, environment_name, run, user_id,
                                          str(paused_at), stored_context.get(KEY), target_confirmation)
        except Exception as exc:
            from app.services.objective_research_confirmation import ResearchConfirmationBlocked
            message = str(exc) if isinstance(exc, ResearchConfirmationBlocked) else "Target confirmation unavailable"
            raise GraphValidationError(message) from exc
    _claim_resume(client, org_id, run_id, RUN_STATUS_AWAITING_APPROVAL)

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
    )

    if normalized == GATE_EXPIRED:
        return _expire_gate(ctx, str(paused_at), approval_context, comment)

    if normalized == "rejected":
        ctx.node_outputs[str(paused_at)] = {
            "approved": False,
            "decision": "rejected",
            "comment": comment,
            "approval_context": approval_context,
        }
        if on_reject == "skip":
            ctx.skipped_nodes.append(str(paused_at))
            try:
                _record_gate_decision(ctx, str(paused_at), ctx.node_outputs[str(paused_at)], skipped=True)
            except Exception as exc:  # noqa: BLE001 - the decision must not be carried unrecorded
                return _gate_record_failed(ctx, exc)
            merge_run_parameters(client, run_id, {_CHECKPOINT_KEY: None, "paused_at_node": None})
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
            )
        # The trusted, atomically claimed terminal decision needs an audit row too.
        try:
            _record_gate_decision(ctx, str(paused_at), ctx.node_outputs[str(paused_at)], skipped=False)
        except Exception as exc:  # noqa: BLE001 — no later steps run if persistence fails
            return _gate_record_failed(ctx, exc)
        return _finalize_run(
            ctx,
            final_status=RUN_STATUS_FAILED,
            errors=["Approval rejected"],
            run_error_message="Approval rejected",
            rate_limited=False,
        )

    if normalized != "approved":
        raise GraphValidationError("decision must be approved or rejected")

    gate_batch = None
    rejected_item = False
    if stored_context.get("batch_id") or stored_context.get("proposed_writes"):
        # The stored id is only a hint that the gate opened a batch; the batch used is the
        # one the database holds for this org, run and gate. A shown write is sealed only if
        # no item of that batch was rejected (Nexus finding 8), read before it is resolved.
        try:
            gate_batch = _gate_batch(client, org_id, run_id, str(paused_at))
            # A gate that recorded a batch the database no longer holds for it cannot vouch that
            # no item was rejected (Nexus 7683964102). A gate without a batch is unaffected.
            missing = bool(stored_context.get("batch_id")) and gate_batch is None
            rejected_item = bool(stored_context.get("proposed_writes")) and (
                missing or _batch_has_rejected_item(client, gate_batch))
        except Exception as exc:  # noqa: BLE001 - an unreadable batch cannot vouch for a write
            return _gate_record_failed(ctx, exc)
    if stored_context.get("batch_id") and gate_batch:
        _resolve_gate_batch(client, org_id, run_id, str(gate_batch["id"]))

    try:
        if target_receipt is not None:
            record_gate_confirmation(client, settings, org_id, environment_name, user_id, run_id, target_receipt)
        approval_context = _seal_approved_gate_writes(ctx, str(paused_at), approval_context, stored_context,
                                                      rejected_item=rejected_item)
    except _ApprovedWritesChanged as exc:
        return _finalize_run(ctx, final_status=RUN_STATUS_FAILED, errors=[str(exc)],
                             run_error_message=str(exc), rate_limited=False)
    except Exception as exc:  # noqa: BLE001 - never run a write whose seal was not recorded
        return _gate_record_failed(ctx, exc)
    ctx.node_outputs[str(paused_at)] = {
        "approved": True,
        "decision": "approved",
        "comment": comment,
        "approval_context": approval_context,
    }
    if target_receipt is not None:
        ctx.node_outputs[str(paused_at)][KEY] = target_receipt
    try:
        _record_gate_decision(ctx, str(paused_at), ctx.node_outputs[str(paused_at)], skipped=False)
    except Exception as exc:  # noqa: BLE001 - the decision must not be carried unrecorded
        return _gate_record_failed(ctx, exc)
    merge_run_parameters(client, run_id, {_CHECKPOINT_KEY: None, "paused_at_node": None, "approval_context": None})

    final_status, errors, rate_limited = _run_graph_batches(
        ctx,
        batches,
        start_batch=batch_index + 1,
    )
    run_error_message = errors[0] if errors else None
    return _finalize_run(ctx, final_status=final_status, errors=errors, run_error_message=run_error_message, rate_limited=rate_limited)


def resume_paused_workflow_graph(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    *,
    client: Any,
    environment_name: str = "default",
    recovery_token: str | None = None,
) -> tuple[str, list[dict], list[str], bool]:
    """Resume a graph run paused by operator interrupt (STA-170)."""
    run = get_run_with_steps(client, org_id, run_id, environment_name)
    if not run:
        raise GraphValidationError("Run not found")
    if run.get("status") != RUN_STATUS_PAUSED:
        raise GraphValidationError(f"Run is not paused (status={run.get('status')})")

    # Fail closed if recovery ownership cannot be verified. Normal operator
    # resumes remain available when the migration is not yet deployed.
    if recovery_token:
        try:
            valid = client.rpc("assert_graph_recovery_lease", {
                "p_run_id": run_id, "p_token": recovery_token,
            }).execute().data
        except Exception as exc:
            raise GraphValidationError("Recovery lease verification unavailable") from exc
        if valid is not True:
            raise GraphValidationError("Recovery claim missing or expired")
    else:
        try:
            active = client.rpc("graph_recovery_lease_active", {
                "p_run_id": run_id,
            }).execute().data
        except Exception as exc:
            # Missing migration must not silently bypass a possibly active lease
            # once recovery is enabled.
            if getattr(settings, "workflow_orphan_recovery_enabled", False):
                raise GraphValidationError("Recovery lease verification unavailable") from exc
            active = False
        if active is True:
            raise GraphValidationError("A recovery worker already owns this workflow")

    params = safe_normalize_stored_dict(run, key='parameters')
    checkpoint = params.get(_CHECKPOINT_KEY) or {}
    if not checkpoint:
        raise GraphValidationError("Missing pause checkpoint — cannot resume this run")

    leased_journal = checkpoint.get("pause_reason") == "executor_in_flight"
    if leased_journal:
        if not recovery_token:
            raise GraphValidationError("Executor-in-flight checkpoint requires fenced recovery")
        graph, batches, batch_index, carried, skipped_nodes, next_index = _settled_graph_journal_progress(
            run, checkpoint, receipt_continuation=False,
        )
    else:
        graph, batches, batch_index = _bind_checkpoint_to_definition(
            run, checkpoint, paused_at=str(checkpoint.get("paused_at_node") or ""), operator_pause=True,
        )
        if any(row.get("status") == "running" for row in run.get("steps", []) if isinstance(row, dict)):
            raise GraphValidationError("Interrupted step is still running; resume refused")
        carried = safe_normalize_stored_dict(checkpoint, key="node_outputs")
        skipped_nodes = list(checkpoint.get("skipped_nodes") or [])
        next_index = int(checkpoint.get("step_index") or 0)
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
        node_outputs=carried,
        skipped_nodes=skipped_nodes,
        step_index=next_index,
        recovery_token=recovery_token,
    )
    _claim_resume(client, org_id, run_id, RUN_STATUS_PAUSED)
    if not leased_journal:
        merge_run_parameters(
            client,
            run_id,
            {_CHECKPOINT_KEY: None, "paused_at_node": None, "approval_context": None},
        )
    # A lease recovery retains its journal until a subsequent checkpoint or
    # terminal outcome, so a crash cannot open normal queue redelivery.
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


# A paused run is not retryable: it resumes through its checkpoint and the resume
# claim, and a retry that deleted its steps would race that claim (GOV-Q1 #6).
_RETRYABLE_RUN_STATUSES = frozenset({RUN_STATUS_FAILED, "partial_success", "verification_inconclusive"})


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
    if (recon.state == "not_applied" and recon.evidence.get("authoritative_absence") is True
            and recon.evidence.get("verified") is True):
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
    from_status = str(run.get("status") or "")
    if from_status not in _RETRYABLE_RUN_STATUSES:
        raise GraphValidationError(f"Run cannot retry step in status={run.get('status')}")

    steps = list(run.get("steps") or [])
    target = next((step for step in steps if str(step.get("id")) == str(step_uuid)), None)
    if not target:
        raise GraphValidationError("Step not found")
    if str(target.get("status") or "") != STEP_STATUS_FAILED and not target.get("is_retryable"):
        raise GraphValidationError("Step is not retryable")

    node_id = str(target.get("step_id") or "")
    if not node_id:
        raise GraphValidationError("Step is missing node reference")

    graph, batches = _graph_from_run(run)
    batch_index = _batch_index_for_node(batches, node_id)
    step_index = int(target.get("step_index") or 0)
    downstream = _downstream_node_ids(graph, node_id)
    # Finished work that doesn't depend on this step stays, wherever it ran: a step beside
    # this one may have finished after it failed, and must not be run a second time.
    kept = [step for step in steps if str(step.get("step_id") or "") not in {node_id, *downstream} and (
        int(step.get("step_index") or 0) < step_index or step.get("status") == STEP_STATUS_COMPLETED)]
    node_outputs = _node_outputs_from_completed_steps(kept)
    to_run = [nid for batch in batches[batch_index:] for nid in batch if nid not in node_outputs]
    replaced = [step for step in steps if str(step.get("step_id") or "") in to_run]

    from app.services.execution_outcome import overwritten_inputs, without_recorded_outcome
    from app.services.run_stop_reason import step_unconfirmed, unsettled_writes

    stored = safe_normalize_stored_dict(run, key='parameters')
    definitions = {nid: _node_to_step(graph.nodes_by_id[nid], graph.nodes_by_id, _graph.graph_edge_dicts(graph)) or {}
                   for nid in to_run}
    configs = {nid: safe_normalize_stored_dict(definitions[nid], key="config") for nid in to_run}
    writes = {nid for nid in to_run if definitions[nid] and _needs_graph_dispatch_journal(
        str(definitions[nid].get("type") or ""), configs[nid])}
    absent = 0
    for step in replaced:
        nid = str(step.get("step_id"))
        if str(step.get("error_code") or "").lower() == "outcome_uncertain" or (nid in writes and step_unconfirmed(step)):
            _require_absent_before_retry(settings, org_id, user_id, run_id, run, step, client, environment_name)
            absent += 1
        elif nid != node_id and nid in writes and step.get("status") == STEP_STATUS_COMPLETED:
            raise GraphValidationError(
                f"This step can't be retried: “{step.get('step_name') or nid}” comes after it and already ran, "
                "so retrying could make its change twice. Start a new run instead, and check which changes were already made."
            )
    # A step on a branch this run didn't take won't run, so it needs no inputs.
    lost, expected = set(), dict(node_outputs)
    for nid in to_run:
        if _graph.untaken_branch_reason(graph, nid, expected, []) is not None:
            expected[nid] = {"skipped": True, "reason": "branch_not_taken"}
        elif not (branch := resolve_active_branch(expected)) or not should_skip_for_branch(configs[nid], branch):
            lost.update(overwritten_inputs(configs[nid], stored, node_outputs))
    if lost:
        raise GraphValidationError(
            f"This step can't be retried: the run's result replaced the value it was given for {', '.join(sorted(lost))}. "
            "Start a new run instead, and check which changes were already made so none is made twice."
        )
    if writes and unsettled_writes(client, org_id, run_id) > absent:
        raise GraphValidationError(
            "Gravitre cannot yet confirm whether one of this run's changes was applied. "
            "Check the connected system first; retrying now could create a duplicate."
        )

    # Claim the run before deleting anything: only one retry (or other caller) moves it
    # out of the status it was read in, and a lost claim leaves every step row intact.
    if not try_transition_run(client, run_id, org_id, from_status, RUN_STATUS_RUNNING, error_message=None):
        raise GraphValidationError("Run was already retried or changed status")
    client.table("workflow_steps").delete().eq("run_id", run_id).in_("id", [str(step["id"]) for step in replaced]).execute()

    from app.workflows.repository import RESUME_STATE_KEYS

    params = {key: value for key, value in without_recorded_outcome(stored).items() if key not in RESUME_STATE_KEYS}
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
        step_index=max([step_index, *(int(step.get("step_index") or 0) + 1 for step in kept)]),
    )
    merge_run_parameters(
        client,
        run_id,
        {_CHECKPOINT_KEY: None, "paused_at_node": None, "approval_context": None},
    )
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
