"""Canvas / workflow-execute adapter around catalog write authority.

Classification of write vs read is NOT implemented here. This module only:
1. Maps workflow steps → invoke action keys
2. Asks ``catalog_write_authority.invoke_action_requires_write_approval``
   (same schema-derived source of truth as chat/ReAct)
3. Enforces run-level approval requirements before those writes execute

Chat/ReAct previously gated writes via catalog_write_authority; canvas execute
relied on optional BE-20 policies and in-graph approval nodes — a parallel,
weaker path. This adapter closes that gap without a second classification.
"""
from __future__ import annotations

from typing import Any

from app.services.catalog_write_authority import invoke_action_requires_write_approval
from app.services.tool_types import ToolContext
from app.services.conversation_turn_controller import bind_canvas_step_args
from app.services.tool_service import STEP_TYPE_TO_ACTION

CANVAS_WRITE_AUTHORITY_BLOCKED = "canvas_write_authority_blocked"

# Legacy external step types (always treated as writes for the approval floor).
EXTERNAL_WRITE_STEP_TYPES = frozenset({"slack_post_message", "email_send", "webhook_post"})


def _invoke_action_from_step(step: dict[str, Any]) -> str | None:
    stype = str(step.get("type") or "").strip()
    if stype in STEP_TYPE_TO_ACTION:
        return STEP_TYPE_TO_ACTION[stype]
    if stype == "invoke_tool":
        cfg = step.get("config") if isinstance(step.get("config"), dict) else {}
        action = cfg.get("action") or cfg.get("tool_action")
        text = str(action or "").strip()
        return text or None
    return None


def _iter_definition_steps(definition: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(definition, dict):
        return []
    steps = definition.get("steps")
    out: list[dict[str, Any]] = []
    if isinstance(steps, list):
        out.extend(s for s in steps if isinstance(s, dict))
    graph = definition.get("graph")
    if isinstance(graph, dict):
        nodes = graph.get("nodes")
        if isinstance(nodes, list):
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                out.append(
                    {
                        "id": node.get("id"),
                        "type": node.get("type") or node.get("node_type"),
                        "config": node.get("config") if isinstance(node.get("config"), dict) else {},
                    }
                )
    return out


def definition_has_catalog_write_steps(definition: dict[str, Any] | None) -> bool:
    """True when any step is a catalog (or legacy external) write."""
    for step in _iter_definition_steps(definition):
        stype = str(step.get("type") or "").strip()
        if stype in EXTERNAL_WRITE_STEP_TYPES:
            return True
        action = _invoke_action_from_step(step)
        if action and invoke_action_requires_write_approval(action):
            return True
    return False


def run_allows_catalog_write_execution(run_row: dict[str, Any] | None) -> bool:
    """Writes may proceed only when the run required and received approval.

    Auto-approved runs created with ``required_approvals=0`` must not execute writes.
    """
    if not isinstance(run_row, dict):
        return False
    try:
        required = int(run_row.get("required_approvals") or 0)
    except (TypeError, ValueError):
        required = 0
    status = str(run_row.get("approval_status") or "").strip().lower()
    run_status = str(run_row.get("status") or "").strip().lower()
    # Approval alone is not execution authority after cancellation, rejection,
    # failure or completion. Fail closed for any known terminal run state.
    if run_status in {"cancelled", "canceled", "rejected", "failed", "completed"}:
        return False
    if required < 1:
        return False
    return status == "approved"


def block_canvas_write_step(
    *,
    step_type: str,
    config: dict[str, Any] | None,
    run_row: dict[str, Any] | None,
    run_parameters: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return a failure payload when this write step must not execute."""
    from app.services.workflow_approval_scope import (
        approval_scope_required,
        definition_digest_matches,
        scope_from_run_parameters,
        step_allowed_by_scope,
    )

    stype = str(step_type or "").strip()
    action: str | None = None
    if stype in EXTERNAL_WRITE_STEP_TYPES:
        action = STEP_TYPE_TO_ACTION.get(stype)
    elif stype == "invoke_tool":
        cfg = config if isinstance(config, dict) else {}
        action = str(cfg.get("action") or cfg.get("tool_action") or "").strip() or None
    if not action or not invoke_action_requires_write_approval(action):
        return None
    params = run_parameters
    if params is None and isinstance(run_row, dict):
        raw = run_row.get("parameters")
        params = raw if isinstance(raw, dict) else None
    scope = scope_from_run_parameters(params)
    if approval_scope_required(run_row) and not scope:
        from app.services.gravitre_voice import format_operator_message

        return {
            "success": False,
            "error_code": CANVAS_WRITE_AUTHORITY_BLOCKED,
            "error": format_operator_message(
                "canvas_write_blocked",
                confidence_register="blocked",
                allow_humor=False,
            ),
            "action": action,
            "pending_approval": False,
            "reason": "approval_scope_missing",
        }
    definition = None
    if isinstance(run_row, dict):
        definition = run_row.get("definition_snapshot") or run_row.get("definition")
    if scope and not definition_digest_matches(scope, definition if isinstance(definition, dict) else None):
        from app.services.gravitre_voice import format_operator_message

        return {
            "success": False,
            "error_code": CANVAS_WRITE_AUTHORITY_BLOCKED,
            "error": format_operator_message(
                "canvas_write_blocked",
                confidence_register="blocked",
                allow_humor=False,
            ),
            "action": action,
            "pending_approval": False,
            "reason": "approval_scope_digest_mismatch",
        }
    if scope and not step_allowed_by_scope(step_type=stype, config=config, scope=scope):
        from app.services.gravitre_voice import format_operator_message

        return {
            "success": False,
            "error_code": CANVAS_WRITE_AUTHORITY_BLOCKED,
            "error": format_operator_message(
                "canvas_write_blocked",
                confidence_register="blocked",
                allow_humor=False,
            ),
            "action": action,
            "pending_approval": False,
            "reason": "approval_scope_mismatch",
        }
    if run_allows_catalog_write_execution(run_row):
        return None
    # User-facing copy owned by Module D gravitre_voice (same SoT as chat/ReAct).
    from app.services.gravitre_voice import format_operator_message

    return {
        "success": False,
        "error_code": CANVAS_WRITE_AUTHORITY_BLOCKED,
        "error": format_operator_message(
            "canvas_write_blocked",
            confidence_register="blocked",
            allow_humor=False,
        ),
        "action": action,
        "pending_approval": True,
    }


def user_facing_message_from_write_authority_error(exc: BaseException) -> str | None:
    """Return Module D voice copy when ``exc`` is a canvas write-authority block.

    Handlers raise ``PermissionError(f\"{CANVAS_WRITE_AUTHORITY_BLOCKED}: {voice}\")``.
    Execute paths must surface the voice suffix — not a generic \"Step execution failed\".
    """
    text = str(exc or "").strip()
    if not text or CANVAS_WRITE_AUTHORITY_BLOCKED not in text:
        return None
    if ": " in text:
        voice = text.split(": ", 1)[1].strip()
        return voice[:500] if voice else None
    return text[:500]


def load_run_for_write_gate(client: Any, org_id: str, run_id: str | None) -> dict[str, Any] | None:
    if not client or not run_id:
        return None
    try:
        rows = (
            client.table("workflow_runs")
            .select("id, status, approval_status, required_approvals, parameters, definition_snapshot")
            .eq("id", run_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
        )
        if rows.data:
            return dict(rows.data[0])
    except Exception:  # noqa: BLE001
        return None
    return None


def require_approved_authority_run(
    *, client: Any, org_id: str, run_id: str | None, authority_ref: str,
) -> dict[str, Any]:
    """Revalidate declared workflow authority against this tenant's live run.

    A ContextVar describes a caller's intent; it is not durable approval evidence.
    Never fall back to another authority if the run cannot be read or was revoked.
    """
    from app.services.tool_types import ToolValidationError

    if not org_id or not run_id or not authority_ref or str(run_id) != str(authority_ref):
        raise ToolValidationError("Workflow approval does not match this execution", code="workflow_approval_invalid")
    run = load_run_for_write_gate(client, org_id, str(run_id))
    if not run_allows_catalog_write_execution(run):
        raise ToolValidationError("Workflow approval is unavailable or no longer approved", code="workflow_approval_invalid")
    return run


def canvas_invoke_params(
    *,
    action: str,
    invoke_params: dict[str, Any],
    run_parameters: dict[str, Any],
) -> dict[str, Any]:
    """Keep inherited Play routing metadata out of catalog write arguments."""
    play_context = run_parameters.get("play")
    if (
        isinstance(play_context, dict)
        and play_context.get("execution_authority") == "canonical_workflow_runtime"
        and invoke_params.get("play") is play_context
        and invoke_action_requires_write_approval(action)
    ):
        return {key: value for key, value in invoke_params.items() if key != "play"}
    return invoke_params


def bind_f1_write_hmac_context(
    *,
    tool_ctx: ToolContext,
    action: str,
    params: dict[str, Any] | None,
    intent_text: str = "",
    task_state: dict[str, Any] | None = None,
) -> tuple[ToolContext, dict[str, Any]]:
    """Compile F1 WRITEs onto the canvas invoke context. Approval is separate."""
    from dataclasses import replace

    from app.connectors.action_catalog.f1_write_slice import is_f1_write_action
    from app.services.write_preflight import compile_write_for_context

    invoke_params = dict(params or {})
    if not is_f1_write_action(action):
        return tool_ctx, invoke_params
    proof = compile_write_for_context(
        ctx=tool_ctx,
        invoke_action=action,
        args=invoke_params,
        user_message=intent_text,
        task_state=task_state,
    )
    if not proof.ok:
        raise ValueError(proof.user_message() or "Write parameters could not be compiled.")
    return replace(tool_ctx, preflight_result=proof), dict(proof.compiled_parameters)


def enrich_canvas_step_config_from_ledger(
    *,
    invoke_action: str,
    config: dict[str, Any] | None,
    task_state: dict[str, Any] | None = None,
    intent_text: str | None = None,
) -> dict[str, Any]:
    """Module B — canvas NL→args via the same ledger/schema path as chat/ReAct."""
    return bind_canvas_step_args(
        invoke_action=invoke_action,
        step_config=config,
        task_state=task_state,
        intent_text=intent_text,
    )
