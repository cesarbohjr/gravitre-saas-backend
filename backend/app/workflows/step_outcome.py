"""Per-step outcome rollup shared by the graph runtime and the linear executor.

A run may only claim what its consequential steps proved: each write, send or
delegated step is judged on its own source-of-record evidence.
"""
from __future__ import annotations

import json
from typing import Any

from app.workflows.constants import (
    RUN_STATUS_COMPLETED,
    RUN_STATUS_FAILED,
    STEP_STATUS_COMPLETED,
    STEP_STATUS_SKIPPED,
)


def snapshot_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _agent_runs(output: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The agent runs an agent step recorded: the step itself, or both sides of a handoff.

    None when the record is incomplete (a missing source, or a receiver that is not a record).
    """
    if "source_output" not in output:
        return [output]
    source, receiver = output.get("source_output"), output.get("receiver_output")
    if not isinstance(source, dict) or (receiver is not None and not isinstance(receiver, dict)):
        return None
    if output.get("handoff") is not None and receiver is None:
        return None  # a handoff happened but the receiver's run was not recorded
    return [source] if receiver is None else [source, receiver]


def agent_step_made_no_writes(output: dict[str, Any]) -> bool:
    """True only when every recorded agent run lists its tool calls and none of them is a write.

    An agent step is consequential because it may act through tools. When its own record
    proves it called no write, it claims no external effect and needs no source-of-record
    proof. Anything else (no record, a missing or malformed tool-call list, any write or
    ambiguous call, an incomplete handoff record) keeps the step consequential.
    """
    from app.services.outcome_verification import child_from_tool_call

    runs = _agent_runs(output)
    if not runs:
        return False
    for run in runs:
        calls = run.get("tool_calls")
        if not isinstance(calls, list) or any(not isinstance(call, dict) for call in calls):
            return False
        if any(child_from_tool_call(call)["consequential"] or is_uncertain_call(call) for call in calls):
            return False
        own = run.get("outcome")
        if own is not None and (not isinstance(own, dict) or own.get("consequential") != 0):
            return False  # the agent's own rollup must agree that it made no change
    return True


def is_uncertain_call(call: dict[str, Any]) -> bool:
    from app.services.outcome_verification import is_uncertain

    result = call.get("result") if isinstance(call.get("result"), dict) else {}
    return is_uncertain(call) or is_uncertain(result)


def step_outcome_rollup(step_rows: list[dict[str, Any]]):
    """Rollup over the consequential steps of a run, each judged on its own evidence."""
    from app.services.outcome_verification import (
        rollup,
        step_action,
        step_is_consequential,
    )

    children: list[dict[str, Any]] = []
    for row in step_rows or []:
        if not isinstance(row, dict):
            continue
        status = str(row.get("status") or "").lower()
        if status == STEP_STATUS_SKIPPED:
            continue
        output = snapshot_dict(row.get("output_snapshot"))
        step_type = str(row.get("step_type") or row.get("type") or "")
        action = step_action({**row, "output_snapshot": output})
        if not step_is_consequential(step_type, action):
            continue
        if step_type.strip().lower() == "agent" and agent_step_made_no_writes(output):
            continue
        child: dict[str, Any] = {
            "consequential": True,
            "success": status == STEP_STATUS_COMPLETED,
            "step_id": row.get("step_id"),
            "action": action,
        }
        if isinstance(output.get("verification"), dict):
            child["verification"] = output["verification"]
        elif output.get("outcome_verified") is True or output.get("outcomeVerified") is True:
            child["verification"] = {"verified": True, "method": "delegated_outcome", "kind": step_type}
        if str(row.get("error_code") or "").lower() == "outcome_uncertain":
            child["outcome_uncertain"] = True
        children.append(child)
    return rollup(children)


def status_from_rollup(status: str, outcome: Any) -> str:
    """Never let a run claim more than its steps proved."""
    if not outcome.consequential:
        return status
    if status == RUN_STATUS_COMPLETED:
        return outcome.status
    if status == RUN_STATUS_FAILED and (outcome.verified or outcome.unverified):
        if not outcome.verified and not outcome.succeeded:
            # Only an ambiguous write may have landed: unknown, not failed.
            return "verification_inconclusive"
        # Some changes landed before the failure: the objective is partly done.
        return "partial_success"
    return status


def rollup_summary(outcome: Any, status: str) -> str:
    if not outcome.consequential:
        return ""
    if status == RUN_STATUS_COMPLETED:
        if outcome.consequential == 1:
            return "The change was confirmed in the source system."
        return f"All {outcome.consequential} changes confirmed in the source systems."
    if status == "verification_inconclusive":
        return (
            f"{outcome.verified} of {outcome.consequential} changes confirmed; "
            f"{outcome.unverified} could not be confirmed in the source system."
        )
    if status == "partial_success":
        return (
            f"{outcome.verified} of {outcome.consequential} changes confirmed; "
            f"{outcome.failed} failed and {outcome.unverified} are unconfirmed."
        )
    return ""
