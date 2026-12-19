"""Single logical-action lifecycle mapped onto existing ExecutionPlan / PendingAction.

Semantic stages reuse persisted enums; this module does not add a second state store.
Guarantees borrowed from HITL pause/resume, Stripe-style keys (when the provider
supports them), Temporal-style reconcile-before-retry, and outbox-style persist of
the Observation independently from the HTTP provider call.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from app.core.safe_dict import safe_normalize_stored_dict
from app.services.chat_connector_models import ConnectorActionPlan
from app.services.execution_plan_adapters import execution_plan_from_connector_action
from app.services.execution_plan_service import (
    ExecutionObservation,
    ExecutionPlan,
    apply_observations_to_plan,
    execution_plan_patch,
    observations_patch,
)

SemanticStage = Literal[
    "PREPARED",
    "AWAITING_APPROVAL",
    "APPROVED",
    "EXECUTING",
    "VERIFYING",
    "EXECUTED_UNVERIFIED",
    "VERIFIED",
    "COMPLETED",
    "REJECTED",
    "CANCELLED",
    "FAILED",
    "OUTCOME_UNCERTAIN",
    "AWAITING_RECONCILIATION",
]

_AWAITING = frozenset({"awaiting_confirm", "awaiting_admin_approval", "awaiting_user"})
_CLAIMED = frozenset({"executing", "claimed"})
_DONE = frozenset({"executed", "completed", "verified"})


def _observation_verified(obs: dict[str, Any] | None) -> bool:
    if not isinstance(obs, dict):
        return False
    structured = obs.get("structured") if isinstance(obs.get("structured"), dict) else {}
    from app.services.outcome_verification import evidence_is_verified

    return evidence_is_verified(obs) or evidence_is_verified(structured)


def semantic_stage_from_state(task_state: dict[str, Any] | None) -> SemanticStage:
    state = task_state if isinstance(task_state, dict) else {}
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
    params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    status = str(pending.get("status") or "").strip().lower()
    plan = ExecutionPlan.from_dict(state.get("execution_plan"))
    terminal = str(plan.terminal_status if plan else "")
    if status in {"rejected", "declined"} or terminal == "cancelled":
        return "REJECTED" if status in {"rejected", "declined"} else "CANCELLED"
    if status == "cancelled":
        return "CANCELLED"
    if status == "failed" or terminal == "failed":
        return "FAILED"
    if status == "outcome_uncertain":
        return "OUTCOME_UNCERTAIN"
    if status == "awaiting_reconciliation":
        return "AWAITING_RECONCILIATION"
    if status == "verifying" or str(pending.get("lifecycle") or "").strip().upper() == "VERIFYING":
        return "VERIFYING"
    pending_invoke = str(params.get("invoke_action") or pending.get("invoke_action") or "").strip()
    obs = _latest_observation(state)
    obs_structured = obs.get("structured") if isinstance(obs, dict) and isinstance(obs.get("structured"), dict) else {}
    if not pending_invoke and obs:
        pending_invoke = str(obs.get("capability_id") or obs_structured.get("invoke_action") or "").strip()
    matching_write = bool(
        pending_invoke and existing_successful_write(state, invoke_action=pending_invoke)
    )
    verified = _observation_verified(obs)
    if matching_write:
        if obs and obs.get("success") and verified:
            return "COMPLETED"
        return "EXECUTED_UNVERIFIED"
    if status in _AWAITING or terminal == "waiting_for_approval":
        return "AWAITING_APPROVAL"
    if status in _CLAIMED:
        return "EXECUTING"
    if status in _DONE or terminal == "completed":
        if verified:
            return "COMPLETED"
        if obs:
            return "VERIFIED" if verified else "EXECUTED_UNVERIFIED"
        return "EXECUTED_UNVERIFIED"
    if terminal == "running":
        return "EXECUTING"
    return "PREPARED"


def _latest_observation(state: dict[str, Any]) -> dict[str, Any] | None:
    rows = state.get("execution_observations")
    if not isinstance(rows, list) or not rows:
        return None
    last = rows[-1]
    return last if isinstance(last, dict) else None


def provider_record_id(structured: dict[str, Any] | None) -> str | None:
    from app.services.entity_get_verify import extract_entity_id

    data = structured if isinstance(structured, dict) else {}
    return (
        extract_entity_id(data)
        or extract_entity_id(data.get("contact") if isinstance(data.get("contact"), dict) else None)
        or str(data.get("id") or "").strip()
        or None
    )


def logical_action_id(
    *,
    org_id: str,
    conversation_id: str,
    invoke_action: str,
    pending_action_id: str | None,
    args: dict[str, Any] | None,
) -> str:
    import hashlib
    import json

    payload = {
        "org_id": org_id,
        "conversation_id": conversation_id,
        "invoke_action": invoke_action,
        "pending_action_id": pending_action_id or "",
        "args": safe_normalize_stored_dict(args),
    }
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def existing_successful_write(
    task_state: dict[str, Any] | None,
    *,
    invoke_action: str,
) -> dict[str, Any] | None:
    """Replay-safe: connector_session step output already recorded a success."""
    state = task_state if isinstance(task_state, dict) else {}
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
    # A new write staged after an earlier one (the same email to a new
    # recipient) names that earlier write; its success is not this one's.
    earlier = str(pending.get("follows_write") or "").strip()

    def _is_earlier(row: dict[str, Any]) -> bool:
        structured = row.get("structured") if isinstance(row.get("structured"), dict) else {}
        if earlier.startswith("to:"):
            # A send with no provider id (Microsoft 365) is named by its recipient.
            sent = structured.get("to_recipients") or structured.get("to") or []
            sent = [sent] if isinstance(sent, str) else sent if isinstance(sent, list) else []
            return earlier[3:] in {str(x).strip().lower() for x in sent}
        return bool(earlier) and str(provider_record_id(structured) or row.get("resource") or "") == earlier

    session = state.get("connector_session") if isinstance(state.get("connector_session"), dict) else {}
    outputs = session.get("stepOutputs") or session.get("step_outputs") or {}
    if isinstance(outputs, dict):
        for row in outputs.values():
            if not isinstance(row, dict):
                continue
            action = str(row.get("invokeAction") or row.get("invoke_action") or "")
            if action == invoke_action and row.get("success") is True and not _is_earlier(row):
                return row
    obs = _latest_observation(state)
    if obs and obs.get("success") and not _is_earlier(obs):
        structured = obs.get("structured") if isinstance(obs.get("structured"), dict) else {}
        keys = {
            str(obs.get("action_key") or ""),
            str(obs.get("capability_id") or ""),
            str(structured.get("invoke_action") or ""),
        }
        if invoke_action in keys:
            return obs
    if str(pending.get("status") or "") in _DONE and isinstance(pending.get("result"), dict):
        return pending["result"]
    return None


def replay_verification_status(pending: dict[str, Any] | None) -> str:
    """What a replayed ``already_done`` reply may claim (C04 b2): the stored stage, never more.

    ``verified`` only when the stored write reached COMPLETED (positive readback) or was stored
    as verified; an EXECUTED_UNVERIFIED write, or one with no recorded stage, is ``unverified``.
    """
    blob = pending if isinstance(pending, dict) else {}
    lifecycle = str(blob.get("lifecycle") or "").strip().upper()
    status = str(blob.get("status") or "").strip().lower()
    if lifecycle == "COMPLETED" or (not lifecycle and status == "verified"):
        return "verified"
    return "unverified"


def claim_pending_write(
    pending: dict[str, Any] | None,
    *,
    actor_id: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Atomically-intended claim. Returns claimed | already_done | conflict."""
    blob = dict(pending) if isinstance(pending, dict) else {}
    bound = str(blob.get("actor_id") or "").strip()
    requester = str(actor_id or "").strip()
    if bound and bound != requester:
        return "unauthorized", blob
    status = str(blob.get("status") or "").strip().lower()
    if status in _DONE:
        return "already_done", blob
    if status in _CLAIMED and blob.get("execution_claim_id"):
        return "already_claimed", blob
    if status not in _AWAITING and status != "awaiting_user":
        return "conflict", blob
    claim_id = str(uuid4())
    blob["status"] = "executing"
    blob["execution_claim_id"] = claim_id
    blob["claimed_at"] = datetime.now(timezone.utc).isoformat()
    return "claimed", blob


def observation_from_write(
    *,
    plan: ConnectorActionPlan,
    execution_plan: ExecutionPlan,
    success: bool,
    summary: str,
    structured: dict[str, Any],
    verification: dict[str, Any] | None,
    error: str | None = None,
) -> ExecutionObservation:
    step = next(
        (s for s in execution_plan.steps if s.action_key == plan.invoke_action or s.kind == "write"),
        execution_plan.steps[0] if execution_plan.steps else None,
    )
    step_id = step.step_id if step else "connector_primary"
    record_id = provider_record_id(structured)
    verify_status = "unverified"
    from app.services.outcome_verification import evidence_is_verified

    if evidence_is_verified(verification):
        verify_status = "verified"
    elif verification and verification.get("follow_up_attempted"):
        verify_status = "verification_pending"
    now = datetime.now(timezone.utc).isoformat()
    return ExecutionObservation(
        observation_id=str(uuid4()),
        step_id=step_id,
        connector_id=plan.integration,
        success=success,
        summary=summary,
        structured={
            **dict(structured or {}),
            "provider_record_id": record_id,
            "invoke_action": plan.invoke_action,
            "verification_status": verify_status,
            "verification": dict(verification or {}),
        },
        error=error,
        plan_id=execution_plan.plan_id,
        source="connector_execute_plan",
        capability_id=plan.invoke_action,
        resource=record_id,
        completed_at=now,
    )


def write_plan_for_action(
    plan: ConnectorActionPlan,
    *,
    existing: ExecutionPlan | None,
) -> ExecutionPlan:
    if existing is not None:
        write_steps = [
            s
            for s in existing.steps
            if s.kind in {"write", "read", "workflow"} and (s.action_key or s.kind == "write")
        ]
        matching_write = any(
            s.action_key == plan.invoke_action or s.kind == "write" for s in existing.steps
        )
        # Do not reuse an unrelated pending compile/react plan as the WRITE SoT.
        if (
            matching_write
            and existing.source in {"connector_write", "connector_action"}
            and (write_steps or existing.source not in {"default_compose", "compose"})
        ):
            return existing
    built = execution_plan_from_connector_action(
        plan,
        plan_id=existing.plan_id if existing else None,
        source="connector_write",
    )
    if existing is not None:
        built.parent_plan_id = existing.plan_id
        built.conversation_id = existing.conversation_id
        built.turn_id = existing.turn_id
        built.revision = int(existing.revision or 1) + 1
    return built


def _draft_identity(pending: dict[str, Any]) -> tuple[str, str, str]:
    """What the user asked for in a draft: its action and details.

    Plan projections and bookkeeping fields are re-derived on save, so they
    are left out: they change without the user changing anything.
    """
    params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    invoke = str(params.get("invoke_action") or pending.get("invoke_action") or "").strip()
    args = params.get("args") if isinstance(params.get("args"), dict) else {}
    filled = {k: v for k, v in args.items() if v not in (None, "", [], {}) and not str(k).startswith("_")}
    return (
        str(pending.get("status") or "").strip().lower(),
        invoke,
        json.dumps(filled, sort_keys=True, default=str),
    )


def pending_superseded_by_newer_task(
    task_state: dict[str, Any] | None,
    connector_plan: ConnectorActionPlan,
    *,
    pending_at_start: dict[str, Any] | None = None,
) -> bool:
    """True when the stored pending task is newer work than this write.

    A write's outcome lands after the provider call returns. If the user
    started or corrected a draft in the meantime, that draft is what they are
    working on now: the outcome is recorded, but it must not overwrite the
    draft with "executed" for the older write.

    ``pending_at_start`` is the pending task as it stood when the write began.
    A draft that still matches it is this write's own task. Without it, only a
    draft for a different action counts as newer.
    """
    state = task_state if isinstance(task_state, dict) else {}
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
    if not pending:
        return False
    status = str(pending.get("status") or "").strip().lower()
    if not status.startswith("awaiting") or status == "awaiting_reconciliation":
        return False
    if pending.get("execution_claim_id"):
        return False
    if isinstance(pending_at_start, dict):
        return _draft_identity(pending) != _draft_identity(pending_at_start)
    params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    invoke = str(params.get("invoke_action") or pending.get("invoke_action") or "").strip()
    return bool(invoke) and invoke != connector_plan.invoke_action


def _write_already_completed(state: dict[str, Any], connector_plan: ConnectorActionPlan) -> bool:
    """The stored task is this action's write, already executed and COMPLETED.

    A newer write of the same action claims the task first (status ``executing``),
    so a stored ``executed`` + ``COMPLETED`` task means no later claim intervened.
    """
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
    if str(pending.get("lifecycle") or "") != "COMPLETED":
        return False
    if str(pending.get("status") or "").strip().lower() != "executed":
        return False
    params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    invoke = str(params.get("invoke_action") or pending.get("invoke_action") or "").strip()
    return bool(invoke) and invoke == connector_plan.invoke_action


def _outcome_only_patch(state: dict[str, Any], obs: Any) -> dict[str, Any]:
    prior_obs = [
        row
        for row in (state.get("execution_observations") or [])
        if isinstance(row, dict) and str(row.get("step_id") or "") != obs.step_id
    ]
    return {"execution_observations": prior_obs + [obs.as_dict()]}


def persist_uncertain_outcome_patch(
    *,
    task_state: dict[str, Any] | None,
    connector_plan: ConnectorActionPlan,
    summary: str,
    error: str | None = None,
    pending_at_start: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = task_state if isinstance(task_state, dict) else {}
    existing = ExecutionPlan.from_dict(state.get("execution_plan"))
    exec_plan = write_plan_for_action(connector_plan, existing=existing)
    exec_plan.terminal_status = "blocked"
    pending = safe_normalize_stored_dict(state, key="pending_task")
    pending["type"] = "connector_action"
    pending["status"] = "outcome_uncertain"
    pending["lifecycle"] = "OUTCOME_UNCERTAIN"
    pending["params"] = {
        **(pending.get("params") if isinstance(pending.get("params"), dict) else {}),
        "invoke_action": connector_plan.invoke_action,
        "integration": connector_plan.integration,
        "kind": connector_plan.kind,
        "args": dict(connector_plan.args or {}),
    }
    obs = observation_from_write(
        plan=connector_plan,
        execution_plan=exec_plan,
        success=False,
        summary=summary,
        structured={"outcome": "uncertain"},
        verification=None,
        error=error,
    )
    obs.structured["verification_status"] = "uncertain"
    if pending_superseded_by_newer_task(state, connector_plan, pending_at_start=pending_at_start):
        return _outcome_only_patch(state, obs)
    return {
        **execution_plan_patch(exec_plan),
        **observations_patch([obs]),
        "pending_task": pending,
        "action_lifecycle": "OUTCOME_UNCERTAIN",
    }


def recover_orphaned_executing(
    pending: dict[str, Any] | None,
    *,
    max_age_seconds: int = 600,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Bounded recovery: executing without a result after the lease expires."""
    blob = dict(pending) if isinstance(pending, dict) else {}
    if str(blob.get("status") or "") not in _CLAIMED:
        return None
    claimed_at = str(blob.get("claimed_at") or "")
    try:
        started = datetime.fromisoformat(claimed_at.replace("Z", "+00:00"))
    except ValueError:
        started = None
    clock = now or datetime.now(timezone.utc)
    if started is not None and (clock - started).total_seconds() < max_age_seconds:
        return None
    blob["status"] = "awaiting_reconciliation"
    blob["lifecycle"] = "AWAITING_RECONCILIATION"
    return blob


def persist_write_outcome_patch(
    *,
    task_state: dict[str, Any] | None,
    connector_plan: ConnectorActionPlan,
    success: bool,
    summary: str,
    structured: dict[str, Any],
    pending_task: dict[str, Any] | None,
    verification: dict[str, Any] | None = None,
    awaiting_durable_completion: bool = False,
    error: str | None = None,
    pending_at_start: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = task_state if isinstance(task_state, dict) else {}
    existing = ExecutionPlan.from_dict(state.get("execution_plan"))
    exec_plan = write_plan_for_action(connector_plan, existing=existing)
    obs = observation_from_write(
        plan=connector_plan,
        execution_plan=exec_plan,
        success=success,
        summary=summary,
        structured=structured,
        verification=verification,
        error=error,
    )
    if pending_superseded_by_newer_task(state, connector_plan, pending_at_start=pending_at_start):
        return _outcome_only_patch(state, obs)
    from app.services.outcome_verification import evidence_is_verified

    if not (success and evidence_is_verified(verification)) and _write_already_completed(state, connector_plan):
        # The lifecycle only moves forward (C04 b1). A weaker outcome for a write
        # already recorded COMPLETED arrived late, for example this handler's own
        # "awaiting durable completion" patch after the durable worker finished.
        # Keep the completed record and its evidence as they are.
        return {}
    exec_plan = apply_observations_to_plan(exec_plan, [obs])

    if awaiting_durable_completion:
        exec_plan.terminal_status = "running"
    elif success and evidence_is_verified(verification):
        exec_plan.terminal_status = "completed"
    elif success:
        exec_plan.terminal_status = "partial"
    pending = pending_task if isinstance(pending_task, dict) else safe_normalize_stored_dict(state, key="pending_task")
    pending = dict(pending)
    pending["type"] = "connector_action"
    if awaiting_durable_completion:
        pending["status"] = "verifying"
        pending["lifecycle"] = "VERIFYING"
    elif success and evidence_is_verified(verification):
        pending["status"] = "executed"
        pending["lifecycle"] = "COMPLETED"
    elif success and verification and verification.get("terminal_inconclusive"):
        pending["status"] = "executed"
        pending["lifecycle"] = "EXECUTED_UNVERIFIED"
    elif success:
        pending["status"] = "verifying"
        pending["lifecycle"] = "VERIFYING"
    else:
        pending["status"] = "failed"
        pending["lifecycle"] = "FAILED"
    pending["params"] = {
        **(pending.get("params") if isinstance(pending.get("params"), dict) else {}),
        "invoke_action": connector_plan.invoke_action,
        "integration": connector_plan.integration,
        "kind": connector_plan.kind,
        "args": dict(connector_plan.args or {}),
        "provider_record_id": provider_record_id(structured),
    }
    prior_params = (
        safe_normalize_stored_dict(state, key="pending_task").get("params")
        if isinstance(safe_normalize_stored_dict(state, key="pending_task").get("params"), dict)
        else {}
    )
    if prior_params:
        pending["params"] = {
            **prior_params,
            **pending["params"],
            "args": {
                **(prior_params.get("args") if isinstance(prior_params.get("args"), dict) else {}),
                **dict(connector_plan.args or {}),
            },
        }
    pending_action = state.get("pending_action") if isinstance(state.get("pending_action"), dict) else {}
    if pending_action:
        pending_action = {
            **pending_action,
            "status": "confirmed" if success else "cancelled",
            "step_id": obs.step_id,
            "plan_id": exec_plan.plan_id,
        }
    prior_obs = [
        row
        for row in (state.get("execution_observations") or [])
        if isinstance(row, dict) and str(row.get("step_id") or "") != obs.step_id
    ]
    patch = {
        **execution_plan_patch(exec_plan),
        "execution_observations": prior_obs + [obs.as_dict()],
        "pending_task": pending,
        "action_lifecycle": semantic_stage_from_state(
            {**state, "execution_plan": exec_plan.as_dict(), "execution_observations": [obs.as_dict()], "pending_task": pending}
        ),
    }
    if pending_action:
        patch["pending_action"] = pending_action
    from app.services.durable_work_session import bind_finished_work

    bound = bind_finished_work(
        {**state, **patch},
        body=summary,
        title=connector_plan.label or "Connector write",
    )
    if bound.get("durable_deliverable"):
        patch["durable_deliverable"] = bound["durable_deliverable"]
    if bound.get("work_artifacts"):
        patch["work_artifacts"] = bound["work_artifacts"]
    return patch


def reconcile_stale_pending_to_observation(
    task_state: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Terminalize leftover awaiting pending/plan from a verified Observation.

    Does not add, delete, or replace Observations. Does not mark unverified writes completed.
    """
    state = task_state if isinstance(task_state, dict) else {}
    pending_raw = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
    if not pending_raw:
        return None
    params = pending_raw.get("params") if isinstance(pending_raw.get("params"), dict) else {}
    invoke = str(params.get("invoke_action") or pending_raw.get("invoke_action") or "").strip()
    obs = _latest_observation(state)
    structured = obs.get("structured") if isinstance(obs, dict) and isinstance(obs.get("structured"), dict) else {}
    if not invoke and obs:
        invoke = str(obs.get("capability_id") or structured.get("invoke_action") or "").strip()
    if not invoke:
        return None
    replay = existing_successful_write(state, invoke_action=invoke)
    if not replay:
        return None
    status = str(pending_raw.get("status") or "").strip().lower()
    plan = ExecutionPlan.from_dict(state.get("execution_plan"))
    terminal = str(plan.terminal_status if plan else "")
    stale = status in _AWAITING or terminal in {"running", "waiting_for_approval", "pending"}
    if not stale:
        return None
    verified = _observation_verified(obs) and bool(obs and obs.get("success"))
    pending = dict(pending_raw)
    pending["status"] = "executed"
    pending["lifecycle"] = "COMPLETED" if verified else "EXECUTED_UNVERIFIED"
    record_id = provider_record_id(structured) or params.get("provider_record_id")
    pending["params"] = {
        **params,
        "invoke_action": invoke,
        "provider_record_id": record_id,
    }
    if plan is not None:
        plan.terminal_status = "completed" if verified else "partial"
        obs_step = str(obs.get("step_id") or "") if isinstance(obs, dict) else ""
        plan.steps = [
            replace(step, status="completed")
            if (
                (obs_step and step.step_id == obs_step)
                or step.action_key == invoke
                or step.kind == "write"
            )
            else step
            for step in plan.steps
        ]
    patch: dict[str, Any] = {
        "pending_task": pending,
        "action_lifecycle": "COMPLETED" if verified else "EXECUTED_UNVERIFIED",
    }
    if plan is not None:
        patch.update(execution_plan_patch(plan))
    pending_action = state.get("pending_action") if isinstance(state.get("pending_action"), dict) else {}
    if pending_action and verified:
        patch["pending_action"] = {
            **pending_action,
            "status": "confirmed",
            "plan_id": plan.plan_id if plan is not None else pending_action.get("plan_id"),
        }
    return patch


def composer_envelope_from_turn(
    *,
    task_state: dict[str, Any] | None,
    execution: Any | None,
) -> dict[str, Any]:
    """Composer input derived from canonical lifecycle, not conversation history."""
    state = task_state if isinstance(task_state, dict) else {}
    stage = semantic_stage_from_state(state)
    structured: dict[str, Any] = {}
    success = True
    verified = stage == "COMPLETED"
    if execution is not None:
        if isinstance(execution, dict):
            success = bool(execution.get("success", True))
            structured = execution.get("structured") if isinstance(execution.get("structured"), dict) else {}
        else:
            success = bool(getattr(execution, "success", True))
            raw = getattr(execution, "structured", None)
            structured = raw if isinstance(raw, dict) else {}
        verification = structured.get("verification") if isinstance(structured.get("verification"), dict) else {}
        verified = bool(
            verification.get("verified")
            or structured.get("verification_status") == "verified"
            or stage == "COMPLETED"
        )
    uncertain = stage in {"OUTCOME_UNCERTAIN", "AWAITING_RECONCILIATION"} or str(
        structured.get("verification_status") or ""
    ) == "uncertain"
    evidence = bool(state.get("execution_observations")) or verified or stage in {
        "COMPLETED",
        "VERIFYING",
        "EXECUTED_UNVERIFIED",
        "FAILED",
        "OUTCOME_UNCERTAIN",
    }
    identity_literals = identity_literals_from_state(state)
    return {
        "success": bool(success) and stage not in {"FAILED", "REJECTED", "CANCELLED"},
        "execution_verified": verified and stage == "COMPLETED",
        "canonical_lifecycle": stage,
        "provider_result_evidence": evidence,
        "pending_task": state.get("pending_task") if isinstance(state.get("pending_task"), dict) else None,
        "identity_literals": identity_literals,
        "data": {
            "canonical_lifecycle": stage,
            "execution_verified": verified and stage == "COMPLETED",
            "provider_result_evidence": evidence,
            "uncertain": uncertain,
            "identity_literals": identity_literals,
        },
    }


def composer_kind_for_stage(stage: SemanticStage, *, success: bool) -> str:
    if stage in {"AWAITING_APPROVAL", "PREPARED", "APPROVED"}:
        return "clarify"
    if stage in {"FAILED", "REJECTED", "CANCELLED"} or not success:
        return "error"
    if stage == "OUTCOME_UNCERTAIN":
        return "canned"
    if stage == "COMPLETED" and success:
        return "success"
    return "canned"


def composer_truth_headline(
    *,
    success: bool,
    verified: bool,
    uncertain: bool,
    label: str,
    body: str,
) -> str:
    title = (label or "that action").strip()
    detail = (body or "").strip()
    if uncertain:
        return (
            f"I tried **{title}**, but I can't confirm it worked yet, "
            f"so I haven't marked it as done.{(' ' + detail) if detail else ''}"
        ).strip()
    if not success:
        return f"I couldn't complete **{title}**. {detail}".strip()
    if not verified:
        if detail:
            return f"{detail} I'm still checking whether it worked before I call it done."
        return f"**{title}** is on its way. I'm still checking whether it worked before I call it done."
    if detail:
        return f"Done, and I've confirmed it. {detail}"
    return f"**{title}** is confirmed."


_WRITE_STATUS_Q = re.compile(
    r"(?is)\b("
    r"did (?:that|it|this|the)(?: \w+)?(?: already| actually)? (?:go through|work|get (?:created|sent|added|saved))|"
    r"did (?:that(?: contact| email| message| request| task)?|it|the contact|the email) "
    r"(?:already )?(?:get )?(?:created|done|sent|posted|finished|completed|work|finish|complete|go through)|"
    r"did you (?:already |actually )?(?:do (?:that|it)|"
    r"(?:send|create|update|delete|save|post|add|log|make|execute|cancel|publish|schedule|"
    r"book|forward|share|finish|complete|run) (?:it|that|(?:the|that|my|our) "
    r"(?:email|message|request|task|workflow|job|update|contact|record|report|invite|meeting|deal|note)))|"
    r"(?:it|that|they|was it) already (?:get )?(?:created|done|sent|posted)|"
    r"was (?:that|it) (?:created|sent|done|added|saved)|"
    r"is (?:that|it) (?:done|created|sent)"
    r")\b"
)
# Asks which record or address a finished write used. A bare "the email" is
# not one: "try again, the email now?" is about the draft in progress.
_WRITE_IDENTITY_Q = re.compile(
    r"(?is)\b("
    r"which contact|what(?:'s| is| was) the email(?: address)?|what email(?: address)?|"
    r"provider (?:record|id)|hubspot id|record id|contact id"
    r")\b"
)
_RETRY_Q = re.compile(r"(?is)\b(try (?:it |that )?again|retry|resend|send it again|one more time)\b")
_EXPLICIT_RESEND_Q = re.compile(r"(?is)\b(resend|send (?:it|that|the \w+) again)\b")


def identity_literals_from_state(task_state: dict[str, Any] | None) -> list[str]:
    """Exact identity-bearing values from frozen args and verified observations."""
    state = task_state if isinstance(task_state, dict) else {}
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
    params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    args = params.get("args") if isinstance(params.get("args"), dict) else {}
    obs = _latest_observation(state) or {}
    structured = obs.get("structured") if isinstance(obs.get("structured"), dict) else {}
    literals: list[str] = []
    for value in (
        args.get("email"),
        args.get("to"),
        args.get("firstname"),
        args.get("lastname"),
        args.get("name"),
        args.get("company"),
        params.get("provider_record_id"),
        structured.get("provider_record_id"),
        provider_record_id(structured),
    ):
        text = str(value or "").strip()
        if text and text not in literals:
            literals.append(text)
    return literals


def _not_yet_line(state: dict[str, Any]) -> str:
    """'Did you send it?' while a draft still needs details: say no, and what's next."""
    try:
        from app.services.pending_reply_classifier import (
            build_pending_snapshot,
            missing_details_line,
        )

        ask = missing_details_line(build_pending_snapshot(state))
    except Exception:  # noqa: BLE001
        ask = ""
    if ask:
        return f"Not yet. {ask}"
    return "Not yet. I still need a few details before I can do that."


def submit_write_status_audit(
    client: Any,
    *,
    org_id: str,
    user_id: str | None,
    conversation_id: str | None,
    follow: dict[str, Any] | None,
) -> None:
    """Audit a write-status answer with the pending state it was based on.

    Phase 2 probe evidence (Nexus ruling 3, 2447452bc): the probe checks the
    pending task's type and status against its seed. Conversation-scoped only.
    """
    evidence = follow.get("status_evidence") if isinstance(follow, dict) else None
    if not conversation_id or not org_id or not isinstance(evidence, dict):
        return
    from app.workflows import audit

    audit.submit_audit_off_loop(
        audit.write_audit_event,
        client,
        org_id=org_id,
        actor_id=user_id,
        action="action_lifecycle.write_status.answered",
        resource_type="conversation",
        resource_id=conversation_id,
        metadata=dict(evidence),
    )


def recent_write_status_turn(
    message: str,
    task_state: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Answer natural follow-ups from Observation — never a second provider WRITE."""
    text = message or ""
    retry = bool(_RETRY_Q.search(text))
    if not retry and not _WRITE_STATUS_Q.search(text) and not _WRITE_IDENTITY_Q.search(text):
        return None
    state = task_state if isinstance(task_state, dict) else {}
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
    obs = _latest_observation(state)
    # An identity question about an unfinished draft belongs to its current
    # task handler. Only an actual prior observation can anchor this shortcut.
    # A retry still goes on: an uncertain attempt may have left no observation.
    if not retry and not _WRITE_STATUS_Q.search(text) and not obs:
        return None
    stage = semantic_stage_from_state(state)
    # A bare "try again" after a finished write is not a request for a
    # duplicate; "send it again" / "resend" still take the normal path.
    done_retry = (
        retry
        and obs is not None
        and stage == "COMPLETED"
        and not _EXPLICIT_RESEND_Q.search(text)
    )
    if retry and not done_retry and stage not in {
        "OUTCOME_UNCERTAIN",
        "AWAITING_RECONCILIATION",
        "EXECUTING",
    }:
        # A retry continues the current task through the normal path, which
        # holds writes for approval. Only an uncertain earlier attempt is
        # answered here: resending it blind could send it twice.
        return None
    literals = identity_literals_from_state(state)
    email = next((item for item in literals if "@" in item), "")
    record = ""
    if isinstance(pending.get("params"), dict):
        record = str(pending["params"].get("provider_record_id") or "").strip()
    if not record:
        record = next((item for item in literals if item.isdigit()), "")
    pending_params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    pending_args = pending_params.get("args") if isinstance(pending_params.get("args"), dict) else {}
    recipient = str(pending_args.get("to") or "").strip()
    # Terminal tasks may be compacted out of the active conversation. The
    # latest verified write observation retains the approved target; do not
    # reconstruct it from stale clarified params, chat history or a newer draft.
    if not pending and stage == "COMPLETED" and obs and obs.get("success") and _observation_verified(obs):
        proof = obs.get("structured") if isinstance(obs.get("structured"), dict) else {}
        target = proof.get("to")
        if isinstance(target, str):
            recipient = target.strip()
            if not email and "@" in recipient:
                email = recipient

    # What this answer was based on, as read from state, for the scoped audit
    # (submit_write_status_audit). No arguments, recipient or message text.
    status_evidence = {
        "stage": stage,
        "pending_task_type": pending.get("type") or None,
        "pending_task_status": pending.get("status") or None,
        "pending_invoke_action": pending_params.get("invoke_action") or None,
        "observation_present": obs is not None,
    }

    def _reply(text: str) -> dict[str, Any]:
        return {
            "stop_pipeline": True,
            "dialogue_mode": "answer",
            "message": text,
            "task_state": state,
            "provider_write": False,
            "execution_path": "recent_write_observation",
            "status_evidence": status_evidence,
        }

    if done_retry:
        target = f" to {recipient}" if recipient else ""
        return _reply(
            f"That already went through{target}, so I won't send a duplicate. "
            "If you want something new, tell me what to change."
        )
    if stage in {"REJECTED", "CANCELLED"}:
        return _reply("That request was cancelled.")
    if stage == "FAILED":
        return _reply("I couldn't finish that request.")
    if retry and stage != "EXECUTING":
        return _reply(
            "I already tried that once and can't tell yet whether it went through, "
            "so I won't send it again until I've confirmed it didn't."
        )
    if stage in {"OUTCOME_UNCERTAIN", "AWAITING_RECONCILIATION"}:
        return _reply(
            "I can't confirm whether that went through yet. We need to check before trying again."
        )
    if stage == "AWAITING_APPROVAL":
        target = f" for {email}" if email else ""
        return _reply(f"Not yet. I still need your approval{target}.")
    if stage == "EXECUTING":
        return _reply("It's still in progress. I don't have a confirmed result yet.")
    if not obs and stage not in {"COMPLETED", "EXECUTED_UNVERIFIED", "VERIFIED"}:
        if pending:
            return _reply(_not_yet_line(state))
        return _reply("I can't confirm that it went through from what I have here.")
    if stage == "COMPLETED":
        if _WRITE_IDENTITY_Q.search(message or ""):
            bits = ["Yes, that's done, and I've confirmed it."]
            if email:
                bits.append(f"The email is {email}.")
            if record:
                bits.append(f"The record ID is {record}.")
            return _reply(" ".join(bits))
        if recipient:
            return _reply(f"Yes, it went to {recipient}, and I've confirmed it.")
        return _reply("Yes, that's done, and I've confirmed it.")
    if stage in {"EXECUTED_UNVERIFIED", "VERIFIED"}:
        return _reply(
            "The app accepted the request, but I haven't confirmed the result yet."
        )
    return _reply("I can't confirm that it went through from what I have here.")


def background_verification_patch(
    task_state: dict[str, Any] | None,
    *,
    invoke_action: str,
    provider_record: str | None,
    terminal: str,
    verification: dict[str, Any],
    run_id: str | None = None,
    summary: str | None = None,
) -> dict[str, Any] | None:
    """Patch for a conversation whose write was still VERIFYING when the turn ended.

    Background read-back used to update only workflow_runs, so the conversation
    stayed VERIFYING and "did it go through?" kept answering "can't confirm"
    after the source system had confirmed it. Returns None (change nothing) when
    the stored task is not that write any more: a different action, a different
    provider record, or no longer verifying (the user moved on).
    """
    state = task_state if isinstance(task_state, dict) else {}
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else {}
    if not pending:
        return None
    status = str(pending.get("status") or "").strip().lower()
    lifecycle = str(pending.get("lifecycle") or "").strip().upper()
    if status != "verifying" and lifecycle != "VERIFYING":
        return None
    params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    stored_invoke = str(params.get("invoke_action") or pending.get("invoke_action") or "").strip()
    if not stored_invoke or stored_invoke != str(invoke_action or "").strip():
        return None
    stored_record = str(params.get("provider_record_id") or "").strip()
    if provider_record and stored_record and stored_record != str(provider_record).strip():
        return None

    # Check the latest actual receipt, not just the action name. Consecutive
    # writes to the same provider record may have different run IDs.
    result = pending.get("result") if isinstance(pending.get("result"), dict) else {}
    result_structured = safe_normalize_stored_dict(result, key="structured")
    rows = state.get("execution_observations")
    last = dict(rows[-1]) if isinstance(rows, list) and rows and isinstance(rows[-1], dict) else {}
    structured = dict(safe_normalize_stored_dict(last, key="structured"))
    observed_action = str(last.get("capability_id") or structured.get("invoke_action") or "")
    if last and observed_action != stored_invoke:
        return None
    identities = {str(value) for value in (
        result_structured.get("durable_run_id"), structured.get("durable_run_id"),
    ) if value}
    durable_pending = any(row.get("durable_confirmation_pending") is True
                          for row in (result_structured, structured))
    if identities or durable_pending:
        if not run_id or identities != {run_id}:
            return None
    elif run_id and not (provider_record and stored_record == str(provider_record).strip()):
        # Legacy sessions without a durable run ID are eligible only with an
        # exact provider record match; a name-only callback is not identity.
        return None
    plan = ExecutionPlan.from_dict(state.get("execution_plan"))
    if plan and plan.terminal_status in {"cancelled", "blocked", "failed", "completed"}:
        return None

    from app.services.outcome_verification import evidence_is_verified

    verified = terminal == "completed" and evidence_is_verified(verification)
    new_pending = dict(pending)
    if verified:
        new_pending["status"] = "executed"
        new_pending["lifecycle"] = "COMPLETED"
        lifecycle_out = "COMPLETED"
    elif terminal == "failed":
        new_pending["status"] = "failed"
        new_pending["lifecycle"] = "FAILED"
        lifecycle_out = "FAILED"
    else:
        new_pending["status"] = "executed"
        new_pending["lifecycle"] = "EXECUTED_UNVERIFIED"
        lifecycle_out = "EXECUTED_UNVERIFIED"

    patch: dict[str, Any] = {"pending_task": new_pending, "action_lifecycle": lifecycle_out}
    status_word = "verified" if verified else ("failed" if terminal == "failed" else "inconclusive")
    settled_evidence = {**verification, "required": True, "verified": verified, "async": True}
    structured.update(verification=settled_evidence, verification_status=status_word)
    if identities:
        structured.update(durable_confirmation_pending=False, durable_run_status=terminal)
    last["structured"] = structured
    last["verification_status"] = status_word
    if summary:
        last["summary"] = summary
    if terminal == "failed":
        last["success"] = False
    if isinstance(rows, list) and rows and observed_action == stored_invoke:
        patch["execution_observations"] = [*rows[:-1], last]
    if result:
        updated_result = {**result, "outcome_verified": verified,
                          "structured": {**result_structured, **structured}}
        if summary:
            updated_result["body"] = summary
        updated_result["notification_type"] = "task_completed" if verified else "system"
        if terminal == "failed":
            updated_result["success"] = False
        new_pending["result"] = updated_result
    # The canonical plan and pending-task projection must agree. Only a
    # directly bound running plan may move with the durable callback.
    if (identities and plan and plan.terminal_status == "running" and last.get("plan_id") == plan.plan_id
            and last.get("step_id") and any(step.step_id == last["step_id"] and step.action_key == stored_invoke
                                           for step in plan.steps)):
        matching_step = last["step_id"]
        plan.steps = [replace(step, status="completed" if verified else ("failed" if terminal == "failed" else "running"))
                      if step.step_id == matching_step else step for step in plan.steps]
        if all(step.status == "completed" or step.kind in {"compose", "hypothesis"} for step in plan.steps):
            plan.terminal_status = "completed"
        elif terminal == "failed":
            plan.terminal_status = "failed"
        elif not verified:
            plan.terminal_status = "verification_inconclusive"
        patch.update(execution_plan_patch(plan))
    return patch
