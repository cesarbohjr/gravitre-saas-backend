"""Persist chat multi-step orchestrations as workflow_runs so timeline + /runs/[id] work."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.core.logging import get_logger
from app.services.approval_record_service import create_contract_approval
from app.services.execution_outcome import (
    FinalizeExecutionOutcomeResult, VerifiedOutputRef, finalize_execution_outcome,
    require_workflow_terminal_outcome,
)
from app.workflows.repository import (
    create_run,
    create_step,
    patch_workflow_run,
    update_step,
)

logger = get_logger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_hash(conversation_id: str, goal: str) -> str:
    raw = f"chat-orch|{conversation_id}|{goal}|{uuid4()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]


def _chat_orch_graph_from_steps(
    steps: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Build definition steps + linear graph so Retry step is not an empty-graph crash.

    Chat orchestration historically stored only ``definition.steps`` (id/name/type)
    with no ``graph.nodes``. ``retry_workflow_step`` → ``_graph_from_run`` then
    raised ``Graph has no nodes`` for every Retry on these runs.
    """
    step_defs: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    prev_id: str | None = None
    for idx, step in enumerate(steps, start=1):
        nid = str(step.get("step_id") or f"step_{idx}")
        label = str(step.get("label") or f"Step {idx}")
        plan = step.get("plan") if isinstance(step.get("plan"), dict) else {}
        action = str(plan.get("invoke_action") or step.get("invoke_action") or "").strip()
        args = plan.get("args") if isinstance(plan.get("args"), dict) else {}
        step_defs.append(
            {
                "id": nid,
                "name": label,
                "type": "connector",
                "invoke_action": action or None,
            }
        )
        nodes.append(
            {
                "id": nid,
                "node_type": "connector",
                "type": "connector",
                "name": label,
                "config": {
                    "tool_action": action,
                    "action": action,
                    **dict(args or {}),
                },
            }
        )
        if prev_id:
            edges.append({"from": prev_id, "to": nid, "from_node_id": prev_id, "to_node_id": nid})
        prev_id = nid
    return step_defs, nodes, edges


def start_orchestration_run(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    conversation_id: str,
    goal: str,
    steps: list[dict[str, Any]],
    environment_name: str = "production",
) -> str | None:
    """Create an execute run + steps for a chat orchestration. Returns run_id."""
    label = (goal or "Chat orchestration").strip()[:120] or "Chat orchestration"
    step_defs, graph_nodes, graph_edges = _chat_orch_graph_from_steps(steps)
    definition = {
        "name": label,
        "source": "chat_orchestration",
        "conversation_id": conversation_id,
        "steps": step_defs,
        # Dual shape: graph engine reads graph.nodes; legacy readers use top-level nodes.
        "nodes": graph_nodes,
        "edges": graph_edges,
        "graph": {"nodes": graph_nodes, "edges": graph_edges},
    }
    parameters = {
        "source": "chat_orchestration",
        "conversation_id": conversation_id,
        "goal": goal,
        "label": label,
        "requested_by": user_id,
    }
    try:
        created = create_run(
            client,
            org_id=org_id,
            triggered_by=user_id,
            definition_snapshot=definition,
            parameters=parameters,
            run_hash=_run_hash(conversation_id, goal),
            workflow_id=None,
            environment_name=environment_name,
            # trigger_type constrained in DB — keep allowed value; source is in parameters.
            trigger_type="api",
            run_type="execute",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat orchestration run create failed: %s", exc)
        return None

    run_id = str(created.get("id") or "")
    if not run_id:
        return None

    # Mark approval as self-approved at plan confirm (chat "yes" / Approve plan).
    try:
        patch_workflow_run(
            client,
            run_id,
            {
                "approval_status": "approved",
                "status": "running",
                "required_approvals": 0,
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat orchestration run approve stamp failed: %s", exc)

    for idx, step in enumerate(steps, start=1):
        step_key = str(step.get("step_id") or f"step_{idx}")
        step_name = str(step.get("label") or f"Step {idx}")
        try:
            create_step(
                client,
                run_id=run_id,
                org_id=org_id,
                step_id=step_key,
                step_index=idx - 1,
                step_name=step_name,
                step_type="connector",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("chat orchestration step create failed run=%s step=%s: %s", run_id, step_key, exc)

    try:
        create_contract_approval(
            client,
            org_id=org_id,
            title=f"Chat plan approved: {label}",
            description=(
                "Multi-step chat orchestration plan was approved in Chat. "
                f"Track execution on the run detail page."
            ),
            approval_type="connector_chat",
            priority="medium",
            status="approved",
            run_id=run_id,
            requested_by=user_id,
            context={
                "conversation_id": conversation_id,
                "gate_type": "chat_orchestration_plan",
                "entity": "Chat orchestration",
                "action": label,
                "run_id": run_id,
                "reviewed_by": user_id,
            },
            parameters=parameters,
        )
        # Stamp reviewer on the approvals row (create path may not set reviewed_*).
        client.table("approvals").update(
            {
                "reviewed_by": user_id,
                "reviewed_at": _now_iso(),
                "status": "approved",
            }
        ).eq("org_id", org_id).eq("run_id", run_id).execute()
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat orchestration approval audit failed run=%s: %s", run_id, exc)

    return run_id


def sync_orchestration_step(
    client: Any,
    *,
    org_id: str,
    run_id: str,
    step_id: str,
    success: bool,
    summary: str | None = None,
    result_url: str | None = None,
    skipped: bool = False,
    error_code: str | None = None,
) -> None:
    if not run_id or not step_id:
        return
    try:
        rows = (
            client.table("workflow_steps")
            .select("id")
            .eq("run_id", run_id)
            .eq("org_id", org_id)
            .eq("step_id", step_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            return
        step_uuid = str(rows[0]["id"])
        now = _now_iso()
        status = "skipped" if skipped else ("completed" if success else "failed")
        snapshot: dict[str, Any] = {"summary": summary}
        if result_url:
            snapshot["result_url"] = result_url
            if str(result_url).startswith(("http://", "https://")):
                snapshot["external_url"] = result_url
        update_step(
            client,
            step_uuid,
            status=status,
            output_snapshot=snapshot,
            started_at=now,
            completed_at=now,
            error_message=None if (success or skipped) else (summary or "Step failed"),
            # A retry must know the change may already have been made.
            error_code="outcome_uncertain" if str(error_code or "").lower() == "outcome_uncertain" else None,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat orchestration step sync failed run=%s step=%s: %s", run_id, step_id, exc)


def orchestration_run_fully_completed(step_results: list[dict[str, Any]] | None) -> bool:
    """True only when every non-skipped step succeeded and at least one step succeeded.

    Module A outcome semantics: any failed (non-skipped) step ⇒ not fully completed.
    """
    rows = list(step_results or [])
    if not rows:
        return False
    if any(not row.get("success") and not row.get("skipped") for row in rows):
        return False
    return any(bool(row.get("success")) for row in rows)


_ORCHESTRATION_TITLES = {
    "completed": "Orchestration run completed",
    "partial_success": "Orchestration run partly completed",
    "verification_inconclusive": "Orchestration run finished, changes unconfirmed",
    "flagged_for_review": "Orchestration run flagged for review",
}


def orchestration_outcome(step_results: list[dict[str, Any]] | None):
    """Rollup over orchestration steps: writes need proof, any failure is partial."""
    from app.services.outcome_verification import is_write_action, rollup

    children = []
    for row in step_results or []:
        if not isinstance(row, dict) or row.get("skipped"):
            continue
        structured = row.get("structured") if isinstance(row.get("structured"), dict) else {}
        action = str(row.get("invoke_action") or "")
        uncertain = (
            str(row.get("error_code") or "").upper() == "OUTCOME_UNCERTAIN"
            or structured.get("outcome") == "uncertain"
        )
        child: dict[str, Any] = {
            "consequential": bool(action and is_write_action(action)) or uncertain,
            "success": bool(row.get("success")),
            "outcome_uncertain": uncertain,
        }
        if isinstance(structured.get("verification"), dict):
            child["verification"] = structured["verification"]
        children.append(child)
    return rollup(children)


def orchestration_terminal_status(step_results: list[dict[str, Any]] | None) -> str:
    """completed | verification_inconclusive | partial_success | failed."""
    rows = [r for r in (step_results or []) if isinstance(r, dict) and not r.get("skipped")]
    if not rows:
        return "failed"
    return orchestration_outcome(rows).status


def _orchestration_outcome_metadata(
    *,
    conversation_id: str | None = None,
    step_label: str | None = None,
    integration: str | None = None,
    invoke_action: str | None = None,
    path: str = "chat_orchestration",
) -> dict[str, Any]:
    meta: dict[str, Any] = {"path": path}
    if conversation_id:
        meta["conversation_id"] = conversation_id
    if step_label:
        meta["step_label"] = step_label
    if integration:
        meta["integration"] = integration
    if invoke_action:
        meta["invoke_action"] = invoke_action
        meta["action_type"] = invoke_action
    return meta


def finalize_orchestration_failure(
    client: Any,
    *,
    org_id: str,
    user_id: str,
    conversation_id: str,
    summary: str,
    run_id: str | None = None,
    step_label: str | None = None,
    integration: str | None = None,
    invoke_action: str | None = None,
) -> None:
    """Terminal fanout for a failed orchestration step (with or without a Runs row)."""
    meta = _orchestration_outcome_metadata(
        conversation_id=conversation_id,
        step_label=step_label,
        integration=integration,
        invoke_action=invoke_action,
        path="chat_orchestration_step_failure",
    )
    body = (summary or "Orchestration step failed")[:2000]
    if run_id:
        finalize_orchestration_run(
            client,
            org_id=org_id,
            run_id=run_id,
            success=False,
            summary=body,
            user_id=user_id,
            conversation_id=conversation_id,
            metadata=meta,
        )
        return
    try:
        finalize_execution_outcome(
            client,
            org_id=org_id,
            status="failed",
            source="chat_orch",
            actor_id=user_id,
            persist_run=False,
            error_summary=body,
            verified_output=VerifiedOutputRef(
                summary=body,
                result_url=ai_conversation_url(conversation_id),
                entity_type="conversation",
                entity_id=conversation_id,
                integration=integration,
            ),
            notification_body=body,
            metadata=meta,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "chat orchestration orphan failure finalize skipped conv=%s error=%s",
            conversation_id,
            exc,
        )


def finalize_orchestration_run(
    client: Any,
    *,
    org_id: str,
    run_id: str,
    success: bool,
    summary: str | None = None,
    user_id: str | None = None,
    conversation_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    status: str | None = None,
) -> None:
    """Finalize a chat orchestration run via finalize_execution_outcome().

    ``status`` (from :func:`orchestration_terminal_status`) carries partial and
    unverified outcomes; ``success`` alone is kept for older callers.
    """
    if not run_id:
        return
    status = status or ("completed" if success else "failed")
    error_summary = None if status == "completed" else (summary or "Orchestration failed")
    outcome_meta = _orchestration_outcome_metadata(
        conversation_id=conversation_id,
        path="chat_orchestration",
    )
    if metadata:
        outcome_meta.update(metadata)
    try:
        receipt = finalize_execution_outcome(
            client,
            org_id=org_id,
            status=status,
            source="chat_orch",
            actor_id=user_id,
            run_id=run_id,
            error_summary=error_summary,
            approval_status="approved",
            verified_output=VerifiedOutputRef(
                summary=(summary or "")[:2000] or None,
                result_url=f"/runs/{run_id}",
                entity_type="workflow_run",
                entity_id=run_id,
                integration=(metadata or {}).get("integration"),
            ),
            notification_title=_ORCHESTRATION_TITLES.get(status, "Orchestration run failed"),
            notification_body=(summary or error_summary or "")[:2000] or None,
            metadata=outcome_meta,
        )
        if isinstance(receipt, FinalizeExecutionOutcomeResult):
            require_workflow_terminal_outcome(client, receipt, run_id=run_id)
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "MODULE_A_FINALIZE_FAILED_FALLBACK_STATUS_STAMP — terminal stamp suppressed; investigate "
            "finalize_execution_outcome failure run_id=%s exc=%s",
            run_id,
            exc,
        )
        # Alerting (not log-only): Sentry + durable audit dual-write so ops/UI can watch.
        try:
            import sentry_sdk

            sentry_sdk.capture_exception(exc)
        except Exception:  # noqa: BLE001
            pass
        try:
            from app.workflows.audit import write_audit_event

            write_audit_event(
                client,
                org_id,
                user_id or "00000000-0000-0000-0000-000000000000",
                "module_a.finalize.fallback",
                "workflow_run",
                run_id,
                {
                    "severity": "MODULE_A_FINALIZE_FAILED_FALLBACK_STATUS_STAMP",
                    "error": type(exc).__name__,
                    "intended_status": status,
                    "terminal_stamp_suppressed": True,
                    "path": "chat_orchestration_runs.finalize_orchestration_run",
                },
            )
        except Exception as alert_exc:  # noqa: BLE001
            logger.error(
                "MODULE_A_FINALIZE_FAILED_FALLBACK_STATUS_STAMP — audit alert also failed "
                "run_id=%s exc=%s",
                run_id,
                alert_exc,
            )
        # A fallback status write would bypass the canonical transaction's
        # proof/cancellation/projection guards. Preserve its durable truth;
        # recovery must retry that authority rather than invent a second writer.
        return


def resolve_orchestration_result_url(
    *,
    run_id: str | None,
    step_results: list[dict[str, Any]],
    conversation_id: str,
) -> str:
    """Primary CTA is always Gravitre — vendor URLs live on the run detail page."""
    if run_id:
        return f"/runs/{run_id}"
    for row in reversed(step_results or []):
        url = str(row.get("primary_url") or row.get("url") or "").strip()
        if not url or url in {"/ai", "/connectors"}:
            continue
        # Never use raw vendor http(s) as the orchestration primary CTA.
        if url.startswith("http://") or url.startswith("https://"):
            continue
        if url.startswith("/"):
            return url
    return ai_conversation_url(conversation_id)


def ai_conversation_url(conversation_id: str | None) -> str:
    """Canonical chat deep-link. Frontend hydrates via ``/ai?c=`` (not ``?conversation=``)."""
    cid = str(conversation_id or "").strip()
    if not cid:
        return "/ai"
    return f"/ai?c={cid}"


def first_external_step_url(step_results: list[dict[str, Any]] | None) -> str | None:
    """First portal/vendor http URL from step snapshots (secondary CTA)."""
    for row in reversed(step_results or []):
        for key in ("external_url", "url"):
            url = str(row.get(key) or "").strip()
            if url.startswith("http://") or url.startswith("https://"):
                return url
    return None
