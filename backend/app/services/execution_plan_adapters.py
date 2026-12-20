"""Phase E5 — compatibility adapters projecting legacy plan producers into ExecutionPlan."""
from __future__ import annotations

from typing import Any
from uuid import uuid4

from app.core.safe_dict import safe_normalize_stored_dict
from app.services.chat_connector_models import ConnectorActionPlan
from app.services.execution_plan_service import ExecutionPlan, ExecutionStep, StepKind
from app.services.pending_action_service import (
    PendingAction,
    pending_action_from_offered,
    pending_action_from_pending_task,
    pending_action_patch,
)


def _step_kind_from_connector(plan: ConnectorActionPlan) -> StepKind:
    kind = str(plan.kind or "").strip().lower()
    if kind in {"read", "query", "retrieve"}:
        return "read"
    if kind in {"clarify", "clarification"}:
        return "clarify"
    if kind in {"compose", "synthesis"}:
        return "compose"
    return "write"


def execution_plan_from_connector_action(
    plan: ConnectorActionPlan,
    *,
    plan_id: str | None = None,
    source: str = "connector_action",
    objective: str | None = None,
) -> ExecutionPlan:
    step_kind = _step_kind_from_connector(plan)
    return ExecutionPlan(
        plan_id=plan_id or str(uuid4()),
        summary=objective or plan.label or plan.invoke_action,
        objective=objective or plan.label or plan.invoke_action,
        steps=[
            ExecutionStep(
                step_id="connector_primary",
                title=plan.label or plan.invoke_action,
                kind=step_kind,
                connector_id=plan.integration,
                action_key=plan.invoke_action,
                status="pending",
                meta={
                    "tool_name": plan.tool_name,
                    "requires_approval": plan.requires_approval,
                    "destructive": plan.destructive,
                    "args": dict(plan.args),
                },
            )
        ],
        source=source,
        terminal_status="waiting_for_approval" if plan.requires_approval else "pending",
    )


def execution_plan_from_orchestration_steps(
    steps: list[Any],
    *,
    plan_id: str | None = None,
    summary: str = "Orchestrated multi-step plan",
    source: str = "orchestration",
) -> ExecutionPlan:
    exec_steps: list[ExecutionStep] = []
    for idx, row in enumerate(steps):
        plan_obj = getattr(row, "plan", None)
        if plan_obj is not None and isinstance(plan_obj, ConnectorActionPlan):
            kind = _step_kind_from_connector(plan_obj)
            exec_steps.append(
                ExecutionStep(
                    step_id=str(getattr(row, "step_id", None) or f"orch_{idx}"),
                    title=str(getattr(row, "label", None) or plan_obj.label or f"Step {idx + 1}"),
                    kind=kind,
                    connector_id=plan_obj.integration,
                    action_key=plan_obj.invoke_action,
                    status="pending",
                    meta={
                        "orchestration_kind": getattr(row, "kind", None),
                        "requires_approval": bool(getattr(row, "requires_approval", False)),
                        "supported": bool(getattr(row, "supported", True)),
                    },
                )
            )
            continue
        exec_steps.append(
            ExecutionStep(
                step_id=str(getattr(row, "step_id", None) or f"orch_{idx}"),
                title=str(getattr(row, "label", None) or f"Step {idx + 1}"),
                kind="read" if str(getattr(row, "kind", "")).lower() == "read" else "write",
                status="pending",
                meta={"legacy_orchestration": True},
            )
        )
    return ExecutionPlan(
        plan_id=plan_id or str(uuid4()),
        summary=summary,
        objective=summary,
        steps=exec_steps,
        source=source,
        execution_strategy="SEQUENTIAL",
    )


def execution_plan_from_offered_action(
    offered: dict[str, Any],
    *,
    plan_id: str | None = None,
    objective: str = "Business health inspection",
) -> ExecutionPlan:
    tools = [str(t) for t in (offered.get("tools") or []) if str(t).strip()]
    scope = [str(s) for s in (offered.get("scope") or []) if str(s).strip()]
    steps: list[ExecutionStep] = []
    parallel_group = "offered_read_tools"
    for idx, tool in enumerate(tools):
        steps.append(
            ExecutionStep(
                step_id=f"offered_read_{idx}_{tool}",
                title=f"Read {tool.replace('_', ' ')}",
                kind="read",
                action_key=tool,
                status="pending",
                meta={
                    "parallel_group": parallel_group,
                    "scope": scope,
                    "offered_tool": tool,
                },
            )
        )
    if steps:
        steps.append(
            ExecutionStep(
                step_id="offered_compose",
                title="Synthesize health findings",
                kind="compose",
                status="pending",
                meta={"depends_on_parallel_group": parallel_group},
            )
        )
    status = str(offered.get("status") or "")
    terminal = "pending"
    if status == "completed":
        terminal = "completed"
    elif status == "failed":
        terminal = "failed"
    elif status in {"awaiting_user_confirmation", "awaiting_confirm"}:
        terminal = "pending"

    return ExecutionPlan(
        plan_id=plan_id or str(uuid4()),
        summary=objective,
        objective=objective,
        steps=steps,
        source="offered_action",
        execution_strategy="PARALLEL" if len(tools) > 1 else "DIRECT",
        terminal_status=terminal,  # type: ignore[arg-type]
        pending_action_id=offered.get("pending_action_id"),
    )


def project_pending_task_from_plan(
    plan: ExecutionPlan,
    *,
    legacy_pending: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compatibility projection: pending_task reflects plan, does not own execution truth."""
    pending = dict(legacy_pending or {})
    primary = plan.steps[0] if plan.steps else None
    pending.setdefault("type", "execution_plan_projection")
    pending["execution_plan_id"] = plan.plan_id
    # A legacy surface must not advertise an actionable confirmation after the
    # canonical plan has already reached a terminal outcome.
    terminal_projection = {
        "completed": "completed",
        "partial": "completed",
        "failed": "failed",
        "blocked": "cancelled",
        "cancelled": "cancelled",
        "verification_inconclusive": "executed",
    }
    if plan.terminal_status in terminal_projection:
        pending["status"] = terminal_projection[plan.terminal_status]
    elif plan.terminal_status == "waiting_for_approval":
        # Do not turn a claimed/in-flight, admin-only, or clarification
        # projection into a fresh user confirmation. The claim writer may
        # publish the richer status before the plan catches up.
        pending["status"] = pending.get("status") or "awaiting_confirm"
    elif plan.terminal_status == "clarification_required":
        # Canonical clarification outranks stale confirmation projections.
        # A recipient still being resolved cannot be approved for dispatch.
        pending["status"] = "awaiting_params"
    else:
        pending["status"] = pending.get("status") or "awaiting_confirm"
    if primary is not None:
        pending.setdefault("action", primary.action_key or primary.title)
        pending.setdefault("connector_id", primary.connector_id)
        pending.setdefault("params", safe_normalize_stored_dict(primary.meta, key="args"))
    pending["_projection"] = True
    pending["_projection_source"] = "execution_plan"
    pending["plan_summary"] = plan.summary or plan.objective or ""
    pending["plan_rationale"] = plan.replan_reason or plan.objective or plan.summary or ""
    pending["plan_steps"] = [
        {
            "label": step.title or step.action_key or step.step_id,
            "kind": step.kind,
            "connector_id": step.connector_id,
            "action_key": step.action_key,
            "status": step.status,
            "rationale": safe_normalize_stored_dict(step.meta).get("rationale"),
        }
        for step in plan.steps
    ]
    return pending


def bridge_offered_action_with_plan(
    offered: dict[str, Any],
    *,
    existing_plan: ExecutionPlan | None = None,
) -> tuple[ExecutionPlan, PendingAction, dict[str, Any]]:
    """Create or reuse ExecutionPlan + PendingAction for an offered READ continuation."""
    plan_id = str(
        offered.get("execution_plan_id")
        or (existing_plan.plan_id if existing_plan else "")
        or uuid4()
    )
    plan = existing_plan or execution_plan_from_offered_action(offered, plan_id=plan_id)

    pending_action = pending_action_from_offered(
        offered_id=str(offered.get("id") or uuid4()),
        plan_id=plan.plan_id,
        scope=offered.get("scope") if isinstance(offered.get("scope"), list) else [],
        tools=offered.get("tools") if isinstance(offered.get("tools"), list) else [],
    )
    pending_action.revision = plan.revision
    plan.pending_action_id = pending_action.pending_action_id

    bridged_offered = {
        **offered,
        "execution_plan_id": plan.plan_id,
        "pending_action_id": pending_action.pending_action_id,
    }
    return plan, pending_action, bridged_offered


def pending_task_write_identity(pending: dict[str, Any]) -> tuple[str, str | None, dict[str, Any]]:
    """Action, connector and arguments of a legacy pending task.

    A staged connector write keeps its identity only in ``params``
    (``invoke_action`` / ``integration`` / ``args``); reading the top level
    alone named the step "pending_action" on connector "connector", so the
    availability check and its refusal audit described a write that does not
    exist (Voice imperfect_aprove_pending).
    """
    params = safe_normalize_stored_dict(pending.get("params"))
    action = str(pending.get("action") or pending.get("tool") or params.get("invoke_action") or "pending_action")
    connector_id = str(pending.get("connector_id") or params.get("integration") or "") or None
    if params.get("invoke_action"):
        args = safe_normalize_stored_dict(params, key="args")
    else:
        args = params
    return action, connector_id, args


def bridge_pending_task_with_plan(
    pending: dict[str, Any],
    *,
    existing_plan: ExecutionPlan | None = None,
    objective: str | None = None,
) -> tuple[ExecutionPlan, PendingAction, dict[str, Any]]:
    """Project legacy pending_task into canonical ExecutionPlan + PendingAction."""
    plan_id = str(
        pending.get("execution_plan_id")
        or (existing_plan.plan_id if existing_plan else "")
        or uuid4()
    )
    if existing_plan is not None:
        plan = existing_plan
    else:
        action, connector_id, args = pending_task_write_identity(pending)
        plan = ExecutionPlan(
            plan_id=plan_id,
            summary=objective or action,
            objective=objective or action,
            steps=[
                ExecutionStep(
                    step_id="pending_primary",
                    title=action,
                    kind="write" if pending.get("requires_approval") else "read",
                    connector_id=connector_id,
                    action_key=action,
                    status="pending",
                    meta={"pending_status": pending.get("status"), "args": args},
                )
            ],
            source="pending_task_bridge",
            terminal_status="waiting_for_approval"
            if pending.get("requires_approval") or pending.get("status") == "awaiting_confirm"
            else "pending",
        )
    pending_action = pending_action_from_pending_task(pending, plan_id=plan.plan_id)
    pending_action.revision = plan.revision
    plan.pending_action_id = pending_action.pending_action_id
    projected = project_pending_task_from_plan(plan, legacy_pending=pending)
    projected["pending_action_id"] = pending_action.pending_action_id
    return plan, pending_action, projected


def enrich_task_state_patch(
    updates: dict[str, Any],
    *,
    current_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Transitional ingress + authoritative egress for ExecutionPlan.

    Ingress (legacy → canonical): only when no canonical plan exists yet.
    Egress (canonical → projection): when ExecutionPlan is authoritative,
    pending_task is projected from plan — never the reverse.
    """
    from app.services.execution_plan_authority import (
        authoritative_execution_plan,
        is_legacy_ingress_only,
        pending_task_is_projection,
    )

    patch = dict(updates)
    state = current_state if isinstance(current_state, dict) else {}

    def _finish(outgoing: dict[str, Any]) -> dict[str, Any]:
        from app.services.compiled_task_service import attach_compiled_task_to_patch

        return attach_compiled_task_to_patch(outgoing, current_state=state)

    canonical = authoritative_execution_plan(state)
    incoming_plan = ExecutionPlan.from_dict(patch.get("execution_plan"))
    if incoming_plan is not None:
        from app.services.execution_plan_authority import prefer_persisted_write_plan

        canonical = prefer_persisted_write_plan(canonical, incoming_plan)
        if canonical is not None:
            patch["execution_plan"] = canonical.as_dict()
    elif canonical is not None and canonical.source in {"default_compose", "compose"}:
        pending_in = patch.get("pending_task")
        params = (
            pending_in.get("params")
            if isinstance(pending_in, dict) and isinstance(pending_in.get("params"), dict)
            else {}
        )
        if (
            isinstance(pending_in, dict)
            and str(pending_in.get("status") or "") in {"executed", "executing", "failed"}
            and str(params.get("invoke_action") or pending_in.get("invoke_action") or "").strip()
        ):
            # Compose-only kernel plans must not remain SoT after a governed WRITE.
            canonical = None

    if canonical is not None:
        from app.services.execution_plan_authority import is_terminal_write_plan

        # Never relabel an approval-bearing legacy task from the preceding plan.
        # The explicit incoming projection wins over stored state only when it
        # belongs to the chosen canonical plan; a new plan can supply its own.
        pending = patch.get("pending_task", state.get("pending_task"))
        if isinstance(pending, dict):
            linked_id = pending.get("execution_plan_id")
            if linked_id and linked_id != canonical.plan_id:
                patch["pending_task"] = None
            elif ("pending_task" in patch or incoming_plan is not None
                  and (is_terminal_write_plan(canonical)
                       or canonical.terminal_status == "clarification_required")):
                # A discarded late producer cannot overwrite the receipt/args
                # of the terminal plan it tried to revive.
                if incoming_plan is not None and canonical is not incoming_plan and is_terminal_write_plan(canonical):
                    saved = state.get("pending_task")
                    pending = saved if isinstance(saved, dict) and saved.get("execution_plan_id") == canonical.plan_id else {}
                patch["pending_task"] = project_pending_task_from_plan(canonical, legacy_pending=pending)
        pending_action = patch.get("pending_action", state.get("pending_action"))
        if isinstance(pending_action, dict):
            revision = pending_action.get("revision")
            if (pending_action.get("plan_id") != canonical.plan_id
                    or (revision is not None and str(revision) != str(canonical.revision))
                    or (canonical.pending_action_id and pending_action.get("pending_action_id") != canonical.pending_action_id)
                    or (pending_action.get("status", "awaiting_user") == "awaiting_user"
                        and (is_terminal_write_plan(canonical)
                             or (canonical.terminal_status == "clarification_required"
                                 and pending_action.get("kind") != "clarification")))):
                # Do not transfer authorization across either plan or revision.
                # A correctly bound new approval in this patch remains valid.
                patch["pending_action"] = None
        return _finish(patch)

    offered = patch.get("offered_action")
    if offered is None and "offered_action" not in patch:
        offered = state.get("offered_action")
    if isinstance(offered, dict) and offered.get("status") in {
        "awaiting_user_confirmation",
        "awaiting_confirm",
    }:
        if not offered.get("execution_plan_id"):
            plan, pending_action, bridged = bridge_offered_action_with_plan(offered)
            patch.update(execution_plan_bundle_patch(plan, pending_action, offered=bridged))
            return _finish(patch)

    pending = patch.get("pending_task")
    if is_legacy_ingress_only(pending, canonical=None) and not pending_task_is_projection(pending):
        plan, pending_action, projected = bridge_pending_task_with_plan(pending)  # type: ignore[arg-type]
        patch.update(
            execution_plan_bundle_patch(
                plan,
                pending_action,
                pending_task=projected,
            )
        )
    return _finish(patch)


def execution_plan_bundle_patch(
    plan: ExecutionPlan,
    pending_action: PendingAction | None = None,
    *,
    offered: dict[str, Any] | None = None,
    pending_task: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from app.services.execution_plan_service import execution_plan_patch

    patch: dict[str, Any] = {**execution_plan_patch(plan)}
    if pending_action is not None:
        patch.update(pending_action_patch(pending_action))
    if offered is not None:
        patch["offered_action"] = offered
    if pending_task is not None:
        patch["pending_task"] = pending_task
    return patch
