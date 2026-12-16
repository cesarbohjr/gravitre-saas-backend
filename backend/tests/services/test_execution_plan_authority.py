"""ECO-013 / DEC-005: stale producers cannot replace terminal write truth."""
from dataclasses import replace

import pytest

from app.services.execution_plan_authority import is_terminal_write_plan, prefer_persisted_write_plan
from app.services.execution_plan_service import ExecutionPlan, ExecutionStep
from app.services.execution_plan_adapters import enrich_task_state_patch


def _terminal(status="cancelled", revision=5):
    return ExecutionPlan(
        plan_id="write-plan", summary="Approved write", source="connector_write",
        terminal_status=status, revision=revision,
        steps=[ExecutionStep(step_id="write", title="Write", kind="write", status="completed")],
    )


@pytest.mark.parametrize("status", ["completed", "partial", "failed", "blocked", "cancelled", "verification_inconclusive"])
@pytest.mark.parametrize("incoming_status", ["pending", "running", "waiting_for_approval", "completed", "failed"])
def test_older_same_plan_revision_cannot_overwrite_terminal_truth(status, incoming_status):
    current = _terminal(status)
    incoming = replace(current, terminal_status=incoming_status, revision=4, turn_id="late-turn")
    assert prefer_persisted_write_plan(current, incoming) is current
    assert current.terminal_status == status
    assert current.revision == 5
    assert current.turn_id is None


def test_inconclusive_write_is_terminal_without_claiming_success():
    current = _terminal("verification_inconclusive")
    assert is_terminal_write_plan(current)
    compose = replace(current, source="default_compose", terminal_status="running", revision=6)
    result = prefer_persisted_write_plan(current, compose)
    assert result is current
    assert result.terminal_status == "verification_inconclusive"


def test_newer_verified_outcome_can_resolve_inconclusive_write():
    current = _terminal("verification_inconclusive")
    verified = replace(current, terminal_status="completed", revision=6)
    assert prefer_persisted_write_plan(current, verified) is verified


def test_distinct_action_can_request_approval_after_previous_action_finishes():
    current = _terminal()
    next_action = replace(current, plan_id="next-write", terminal_status="waiting_for_approval", revision=1)
    assert prefer_persisted_write_plan(current, next_action) is next_action


@pytest.mark.parametrize("incoming_status", ["waiting_for_approval", "completed"])
def test_state_patch_adapter_preserves_newer_cancellation(incoming_status):
    current = _terminal()
    stale = replace(current, terminal_status=incoming_status, revision=4)
    patch = enrich_task_state_patch(
        {"execution_plan": stale.as_dict()},
        current_state={"execution_plan": current.as_dict()},
    )
    assert patch["execution_plan"]["terminal_status"] == "cancelled"
    assert patch["execution_plan"]["revision"] == 5


@pytest.mark.parametrize("legacy_status", ["awaiting_confirm", "awaiting_params", "executing"])
def test_canonical_clarification_cannot_be_projected_as_approval(legacy_status):
    plan = replace(_terminal(), terminal_status="clarification_required", pending_action_id=None)
    patch = enrich_task_state_patch(
        {"pending_task": {"status": legacy_status}},
        current_state={"execution_plan": plan.as_dict()},
    )
    assert patch["pending_task"]["status"] == "awaiting_params"
    assert patch["pending_task"]["execution_plan_id"] == plan.plan_id


def test_new_bound_approval_is_not_removed_when_old_plan_is_replaced():
    old = _terminal()
    new = replace(old, plan_id="new-write", revision=1, terminal_status="waiting_for_approval",
                  pending_action_id="new-approval")
    old_approval = {"plan_id": old.plan_id, "revision": old.revision, "pending_action_id": "old-approval"}
    new_approval = {"plan_id": new.plan_id, "revision": new.revision, "pending_action_id": new.pending_action_id}
    patch = enrich_task_state_patch(
        {"execution_plan": new.as_dict(), "pending_action": new_approval,
         "pending_task": {"execution_plan_id": new.plan_id, "status": "awaiting_confirm"}},
        current_state={"execution_plan": old.as_dict(), "pending_action": old_approval},
    )
    assert patch["pending_action"] == new_approval
    assert patch["pending_task"]["status"] == "awaiting_confirm"


def test_stale_approval_is_cleared_not_transferred_to_new_plan_or_revision():
    old = _terminal()
    new = replace(old, plan_id="new-write", revision=2, terminal_status="waiting_for_approval")
    old_task = {"execution_plan_id": old.plan_id, "status": "awaiting_confirm", "params": {"to": "old@example.com"}}
    state = {"execution_plan": old.as_dict(), "pending_task": old_task,
             "pending_action": {"plan_id": old.plan_id, "revision": old.revision}}
    patch = enrich_task_state_patch({"execution_plan": new.as_dict()}, current_state=state)
    assert patch["pending_action"] is None
    assert patch["pending_task"] is None
    wrong_revision = {"plan_id": new.plan_id, "revision": 1}
    patch = enrich_task_state_patch(
        {"pending_action": wrong_revision}, current_state={"execution_plan": new.as_dict()},
    )
    assert patch["pending_action"] is None


def test_stale_terminal_patch_cannot_replace_saved_receipt():
    current = _terminal("completed")
    old = replace(current, revision=4, terminal_status="waiting_for_approval")
    receipt = {"execution_plan_id": current.plan_id, "status": "completed",
               "params": {"to": "approved@example.com"}, "result": {"success": True}}
    patch = enrich_task_state_patch(
        {"execution_plan": old.as_dict(), "pending_task": {
            "execution_plan_id": old.plan_id, "status": "awaiting_confirm", "params": {"to": "other@example.com"},
        }},
        current_state={"execution_plan": current.as_dict(), "pending_task": receipt},
    )
    assert patch["pending_task"]["params"] == receipt["params"]
    assert patch["pending_task"]["result"] == receipt["result"]
    assert patch["pending_task"]["status"] == "completed"


@pytest.mark.parametrize("status", ["completed", "cancelled", "failed", "partial", "blocked", "verification_inconclusive"])
def test_terminal_write_stops_new_dispatch_even_if_legacy_projection_is_pending(status):
    from app.services.react_execution_strategy import ReactPlanRuntime
    plan = _terminal(status)
    plan.steps = [replace(plan.steps[0], status="pending")]
    runtime = ReactPlanRuntime(plan)
    with pytest.raises(RuntimeError, match="react_dispatch_blocked:"):
        runtime.next_step_id("gmail_send", 0, is_write=True)
    assert runtime.plan.terminal_status == status
    assert not runtime.dispatched_steps


@pytest.mark.parametrize("status", ["executing", "executed", "verifying", "awaiting_admin_approval",
                                    "awaiting_step_confirm", "awaiting_plan_confirm", "awaiting_params"])
def test_waiting_plan_does_not_reopen_or_downgrade_a_claim_or_specialized_approval(status):
    from app.services.execution_plan_adapters import project_pending_task_from_plan
    plan = replace(_terminal(), terminal_status="waiting_for_approval")
    legacy = {"execution_plan_id": plan.plan_id, "status": status}
    assert project_pending_task_from_plan(plan, legacy_pending=legacy)["status"] == status
