"""Seal which catalog writes a workflow approval authorizes.

A run's ``definition_snapshot`` is frozen at creation. Execution must not run
invoke actions that were not present in that snapshot when approvers signed off.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from app.services.canvas_write_gate import EXTERNAL_WRITE_STEP_TYPES, _invoke_action_from_step, _iter_definition_steps
from app.services.catalog_write_authority import invoke_action_requires_write_approval
from app.services.tool_service import STEP_TYPE_TO_ACTION
from app.services.write_approval_fingerprints import (
    allowed_write_targets_from_definition,
    invoke_target_allowed,
    write_target_fingerprint,
)

APPROVAL_SCOPE_KEY = "approval_scope"


def definition_write_surface(definition: dict[str, Any] | None) -> dict[str, Any]:
    """Catalog invoke actions and legacy external step types in a definition."""
    invoke_actions: set[str] = set()
    external_types: set[str] = set()
    for step in _iter_definition_steps(definition):
        stype = str(step.get("type") or "").strip()
        if stype in EXTERNAL_WRITE_STEP_TYPES:
            external_types.add(stype)
            action = STEP_TYPE_TO_ACTION.get(stype)
            if action:
                invoke_actions.add(action)
            continue
        action = _invoke_action_from_step(step)
        if action and invoke_action_requires_write_approval(action):
            invoke_actions.add(action)
    payload = json.dumps(definition or {}, sort_keys=True, default=str)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    targets = allowed_write_targets_from_definition(definition)
    return {
        "definition_digest": digest,
        "allowed_invoke_actions": sorted(invoke_actions),
        "allowed_external_step_types": sorted(external_types),
        "allowed_write_targets": targets,
    }


def seal_approval_scope(definition: dict[str, Any] | None) -> dict[str, Any]:
    return definition_write_surface(definition)


def persist_run_approval_scope(client: Any, run_id: str, definition: dict[str, Any] | None) -> None:
    from app.workflows.repository import merge_run_parameters

    merge_run_parameters(
        client,
        run_id,
        {APPROVAL_SCOPE_KEY: seal_approval_scope(definition if isinstance(definition, dict) else {})},
    )


def scope_from_run_parameters(parameters: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(parameters, dict):
        return None
    scope = parameters.get(APPROVAL_SCOPE_KEY)
    return scope if isinstance(scope, dict) else None


def definition_digest_matches(scope: dict[str, Any] | None, definition: dict[str, Any] | None) -> bool:
    if not scope:
        return True
    expected = str(scope.get("definition_digest") or "").strip()
    if not expected:
        return False
    current = definition_write_surface(definition if isinstance(definition, dict) else {}).get("definition_digest")
    return str(current or "") == expected


def approval_scope_required(run_row: dict[str, Any] | None) -> bool:
    if not isinstance(run_row, dict):
        return False
    try:
        required = int(run_row.get("required_approvals") or 0)
    except (TypeError, ValueError):
        required = 0
    return required > 0


_REFUSALS = {
    "approval_scope_missing": "This run has no recorded approval for changes, so the change was not made.",
    "approval_scope_digest_mismatch": "The workflow does not match the version that was approved, so the change was not made. Request approval again.",
    "approval_scope_mismatch": "This change is not one the approver approved for this run, so it was not made.",
    "approval_scope_args_unsealed": "The approval does not say which record or values to change, so the change was not made.",
    "approval_scope_args_mismatch": "The record or values differ from the ones approved, so the change was not made.",
    "approval_scope_seal_unverified": "The recorded approval could not be confirmed, so the change was not made.",
}


def refusal_explanation(code: str) -> str:
    """What a person needs to know about a refused change; never the blocked values."""
    return _REFUSALS.get(code, "This change is outside what was approved, so it was not made.")


def block_invoke_by_approval_scope(
    *,
    invoke_action: str,
    run_row: dict[str, Any] | None,
    run_parameters: dict[str, Any] | None,
    definition: dict[str, Any] | None,
    invoke_params: dict[str, Any] | None = None,
    step_id: str | None = None,
    seal_backed: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any] | None:
    """Return a block payload when a catalog write is outside the sealed approval scope.

    A gate seal (#638 option a) is considered only for a workflow step dispatching itself
    (``step_id``) with a ``seal_backed`` check; callers without one (agent ReAct calls) never
    use a seal.
    """
    from app.services.catalog_write_authority import invoke_action_requires_write_approval

    if not invoke_action_requires_write_approval(invoke_action):
        return None
    if not approval_scope_required(run_row):
        return None
    params = run_parameters
    if params is None and isinstance(run_row, dict):
        raw = run_row.get("parameters")
        params = raw if isinstance(raw, dict) else None
    scope = scope_from_run_parameters(params)
    if not scope:
        return {
            "success": False,
            "error_code": "approval_scope_missing",
            "reason": "approval_scope_missing",
            "action": invoke_action,
        }
    if not definition_digest_matches(scope, definition):
        return {
            "success": False,
            "error_code": "approval_scope_digest_mismatch",
            "reason": "approval_scope_digest_mismatch",
            "action": invoke_action,
        }
    seal_block = _gate_seal_decision(scope, definition, invoke_action, invoke_params, step_id, seal_backed)
    if seal_block is not None:
        return seal_block or None
    if not step_allowed_by_scope(
        step_type="invoke_tool",
        config={"action": invoke_action},
        scope=scope,
    ):
        return {
            "success": False,
            "error_code": "approval_scope_mismatch",
            "reason": "approval_scope_mismatch",
            "action": invoke_action,
        }
    allowed_targets = scope.get("allowed_write_targets") if isinstance(scope.get("allowed_write_targets"), list) else []
    runtime_params = invoke_params if isinstance(invoke_params, dict) else {}
    scoped_targets = [row for row in allowed_targets if row.get("invoke_action") == invoke_action]
    if not scoped_targets:
        return {
            "success": False,
            "error_code": "approval_scope_args_unsealed",
            "reason": "approval_scope_args_unsealed",
            "action": invoke_action,
        }
    if not invoke_target_allowed(
        invoke_action=invoke_action,
        params=runtime_params,
        allowed_targets=allowed_targets,
    ):
        fp = write_target_fingerprint(invoke_action=invoke_action, payload=runtime_params)
        return {
            "success": False,
            "error_code": "approval_scope_args_mismatch",
            "reason": "approval_scope_args_mismatch",
            "action": invoke_action,
            "fingerprint": fp,
        }
    return None


def step_allowed_by_scope(
    *,
    step_type: str,
    config: dict[str, Any] | None,
    scope: dict[str, Any] | None,
) -> bool:
    if not scope:
        return True
    stype = str(step_type or "").strip()
    allowed_external = {str(x) for x in (scope.get("allowed_external_step_types") or [])}
    if stype in allowed_external:
        return True
    allowed = {str(x) for x in (scope.get("allowed_invoke_actions") or [])}
    if not allowed:
        return stype not in EXTERNAL_WRITE_STEP_TYPES
    action: str | None = None
    if stype in EXTERNAL_WRITE_STEP_TYPES:
        action = STEP_TYPE_TO_ACTION.get(stype)
    elif stype == "invoke_tool":
        cfg = config if isinstance(config, dict) else {}
        action = str(cfg.get("action") or cfg.get("tool_action") or "").strip() or None
    if not action:
        return True
    if not invoke_action_requires_write_approval(action):
        return True
    return action in allowed


def _gate_seal_decision(scope: dict[str, Any], definition: dict[str, Any] | None, invoke_action: str,
                        invoke_params: dict[str, Any] | None, step_id: str | None,
                        seal_backed: Callable[[dict[str, Any]], bool] | None) -> dict[str, Any] | None:
    """For a write its approval gate sealed (#638 option a): ``{}`` to admit, a block to refuse,
    or None when no seal covers it, so the definition checks below decide as before.

    The seal never widens the definition: its action must pass the allowlist, the definition's
    step ``step_id`` must be that write, and the seal must be on the settled gate decision.
    """
    from app.services.gate_write_seal import matching_gate_seal

    if seal_backed is None:
        return None
    seal = matching_gate_seal(scope, invoke_action, invoke_params if isinstance(invoke_params, dict) else {}, step_id)
    if seal is None:
        return None
    sealed_action = str(seal.get("invoke_action") or "")
    step = next((s for s in _iter_definition_steps(definition if isinstance(definition, dict) else {})
                 if isinstance(s, dict) and str(s.get("id") or "") == step_id), None)
    config = step.get("config") if isinstance(step, dict) and isinstance(step.get("config"), dict) else {}
    if (not step_allowed_by_scope(step_type="invoke_tool", config={"action": sealed_action}, scope=scope)
            or str(config.get("action") or config.get("tool_action") or "") != sealed_action):
        return {"success": False, "error_code": "approval_scope_mismatch", "reason": "approval_scope_mismatch",
                "action": invoke_action}
    if not seal_backed(seal):
        return {"success": False, "error_code": "approval_scope_seal_unverified",
                "reason": "approval_scope_seal_unverified", "action": invoke_action}
    return {}
