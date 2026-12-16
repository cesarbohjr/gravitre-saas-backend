"""A background read-back result reaches the conversation, without clobbering newer work."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services.action_lifecycle import background_verification_patch, semantic_stage_from_state


def _verifying_state(invoke="hubspot.contacts.create", record="101"):
    return {
        "pending_task": {
            "type": "connector_action",
            "status": "verifying",
            "lifecycle": "VERIFYING",
            "params": {"invoke_action": invoke, "provider_record_id": record, "args": {"email": "a@b.co"}},
        },
        "execution_observations": [
            {"success": True, "capability_id": invoke, "structured": {"id": record, "invoke_action": invoke}}
        ],
    }


def _apply(state, patch_):
    return {**state, **patch_}


def test_verified_read_back_completes_the_conversation():
    state = _verifying_state()
    assert semantic_stage_from_state(state) == "VERIFYING"
    p = background_verification_patch(
        state, invoke_action="hubspot.contacts.create", provider_record="101", terminal="completed",
        verification={"verified": True, "method": "entity_get", "detail": "entity_found"},
    )
    assert p is not None and p["action_lifecycle"] == "COMPLETED"
    assert semantic_stage_from_state(_apply(state, p)) == "COMPLETED"


def test_completed_terminal_without_verifier_evidence_does_not_claim_completion():
    state = _verifying_state()
    patch_ = background_verification_patch(
        state, invoke_action="hubspot.contacts.create", provider_record="101",
        terminal="completed", verification={"verified": True},
    )
    assert patch_ is not None
    assert semantic_stage_from_state(_apply(state, patch_)) == "EXECUTED_UNVERIFIED"


def test_failed_read_back_fails_the_conversation():
    state = _verifying_state()
    p = background_verification_patch(
        state, invoke_action="hubspot.contacts.create", provider_record="101", terminal="failed",
        verification={"detail": "entity_id_mismatch"},
    )
    assert semantic_stage_from_state(_apply(state, p)) == "FAILED"


def test_inconclusive_is_unverified_not_done():
    state = _verifying_state()
    p = background_verification_patch(
        state, invoke_action="hubspot.contacts.create", provider_record="101",
        terminal="verification_inconclusive", verification={},
    )
    assert semantic_stage_from_state(_apply(state, p)) == "EXECUTED_UNVERIFIED"


def test_newer_task_is_left_alone():
    newer = _verifying_state()
    newer["pending_task"] = {"type": "connector_action", "status": "awaiting_confirmation",
                             "params": {"invoke_action": "gmail.messages.send"}}
    assert background_verification_patch(
        newer, invoke_action="hubspot.contacts.create", provider_record="101", terminal="completed", verification={}
    ) is None
    other_record = _verifying_state(record="202")
    assert background_verification_patch(
        other_record, invoke_action="hubspot.contacts.create", provider_record="101", terminal="completed",
        verification={},
    ) is None
    other_action = _verifying_state(invoke="asana.tasks.create")
    assert background_verification_patch(
        other_action, invoke_action="hubspot.contacts.create", provider_record="101", terminal="completed",
        verification={},
    ) is None


@pytest.mark.parametrize("ack, expected", [
    ({"run_persisted": True}, True),
    ({"run_persisted": False, "persistence_failed": True}, False),
    ({"run_persisted": True, "terminal_conflict": True}, False),
])
def test_finalize_carries_only_acknowledged_result_into_the_conversation(ack, expected):
    from app.services import write_success_verification as wsv

    run_row = {
        "status": "verifying",
        "triggered_by": "user-1",
        "parameters": {"conversation_id": "conv-1", "verification_owns_terminal": True,
                       "provider_record_id": "101", "integration": "hubspot", "label": "Create contact"},
    }
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [run_row]
    stored = _verifying_state()
    saved: list[dict] = []

    class _State:
        async def update_task_state_from(self, conversation_id, org_id, build, *, client=None, effect_record=False):
            assert conversation_id == "conv-1" and effect_record is True
            p = build(stored)
            if p:
                saved.append(p)

    def finalize(_client, **kwargs):
        if expected:
            run_row.update(status="completed")
            run_row["parameters"].update(terminal_outcome_version=2, outcome_actor_id="user-1",
                invoke_action="hubspot.contacts.create", verification=kwargs["metadata"]["verification"],
                verified_output={"summary": "The contact is verified."})
        return SimpleNamespace(run_id="run-1", status="completed", fanout=ack)

    with (
        patch("app.services.conversation_state_service.get_conversation_state_service", return_value=_State()),
        patch("app.workflows.repository.merge_run_parameters"),
        patch("app.services.execution_outcome.finalize_execution_outcome", side_effect=finalize),
    ):
        wsv._finalize_verified_write_run(
            client=client, org_id="org-1", run_id="run-1", invoke_action="hubspot.contacts.create",
            verification_kind="entity_get", verification={"verified": True, "entity_id": "101"},
        )
    assert bool(saved) is expected
    if expected:
        assert saved[0]["action_lifecycle"] == "COMPLETED"



def _durable_state():
    from app.services.execution_plan_service import ExecutionPlan, ExecutionStep
    state = _verifying_state()
    flags = {"durable_run_id": "run-current", "durable_confirmation_pending": True,
             "durable_run_status": "verifying"}
    state["pending_task"]["result"] = {"success": True, "outcome_verified": False, "structured": dict(flags)}
    state["pending_task"]["execution_plan_id"] = "plan-1"
    state["execution_observations"][0].update(plan_id="plan-1", step_id="write-1")
    state["execution_observations"][0]["structured"].update(flags)
    state["execution_plan"] = ExecutionPlan(plan_id="plan-1", summary="Create contact", source="connector_write", terminal_status="running",
        steps=[ExecutionStep(step_id="write-1", title="Create", kind="write",
            action_key="hubspot.contacts.create", status="running")]).as_dict()
    return state


def test_same_provider_record_in_other_run_cannot_settle_current_chat():
    state = _durable_state()
    assert background_verification_patch(state, invoke_action="hubspot.contacts.create",
        provider_record="101", run_id="run-old", terminal="completed",
        verification={"verified": True, "method": "entity_get"}) is None


@pytest.mark.parametrize("terminal, verified", [("completed", True), ("verification_inconclusive", False)])
def test_exact_acknowledged_durable_run_updates_observation_plan_and_projection(terminal, verified):
    from app.services.execution_plan_adapters import enrich_task_state_patch
    state = _durable_state()
    patch_ = background_verification_patch(state, invoke_action="hubspot.contacts.create",
        provider_record="101", run_id="run-current", terminal=terminal,
        verification={"verified": verified, "method": "entity_get"})
    assert patch_ is not None
    saved = _apply(state, enrich_task_state_patch(patch_, current_state=state))
    obs = saved["execution_observations"][-1]["structured"]
    assert obs["durable_confirmation_pending"] is False
    assert obs["durable_run_status"] == terminal
    assert saved["execution_plan"]["terminal_status"] == terminal
    assert saved["pending_task"]["result"]["outcome_verified"] is verified
    assert semantic_stage_from_state(saved) == ("COMPLETED" if verified else "EXECUTED_UNVERIFIED")


def test_unrelated_latest_observation_is_not_relabeled_by_old_callback():
    state = _durable_state()
    state["execution_observations"].append({"capability_id": "gmail.messages.send", "structured": {}})
    assert background_verification_patch(state, invoke_action="hubspot.contacts.create",
        provider_record="101", run_id="run-current", terminal="completed",
        verification={"verified": True, "method": "entity_get"}) is None


def test_settled_inconclusive_run_stays_honest_in_post_action_projection():
    from app.services.conversational_execution_service import ExecutionResult
    from app.services.post_action_experience_service import what_this_means, build_post_action_recommendation
    from app.services.chat_connector_models import ConnectorActionPlan
    state = _durable_state()
    patch_ = background_verification_patch(state, invoke_action="hubspot.contacts.create",
        provider_record="101", run_id="run-current", terminal="verification_inconclusive",
        verification={}, summary="Provider accepted the request, but no independent confirmation was available.")
    assert patch_ and patch_["pending_task"]["result"]["body"].endswith("was available.")
    result = ExecutionResult(success=True, entity_type="connector", entity_id="101", title="Create contact",
        body=patch_["pending_task"]["result"]["body"], structured=patch_["pending_task"]["result"]["structured"])
    plan = ConnectorActionPlan(tool_name="hubspot_contacts_create", invoke_action="hubspot.contacts.create",
        integration="hubspot", kind="write", label="Create contact", args={})
    assert "Review the run" in what_this_means(plan=plan, result=result)
    assert build_post_action_recommendation(plan=plan, result=result) is None



def test_committed_projection_uses_stored_proof_and_exact_scope():
    from app.services.write_success_verification import project_committed_chat_run
    client = MagicMock()
    row = {"status": "completed", "triggered_by": "actor-1", "parameters": {
        "verification_owns_terminal": True, "terminal_outcome_version": 2,
        "invoke_action": "hubspot.contacts.create", "conversation_id": "conv-1",
        "outcome_actor_id": "actor-1", "verification": {"verified": True, "method": "entity_get", "entity_id": "101"},
        "verified_output": {"summary": "Committed proof."}}}
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [row]
    with patch("app.services.write_success_verification._update_conversation_after_verification") as update:
        project_committed_chat_run(client=client, org_id="org-1", run_id="run-current",
            invoke_action="hubspot.contacts.create", conversation_id="conv-other")
        update.assert_not_called()
        project_committed_chat_run(client=client, org_id="org-1", run_id="run-current",
            invoke_action="hubspot.contacts.create", conversation_id="conv-1")
        update.assert_called_once()
        assert update.call_args.kwargs["verification"] == row["parameters"]["verification"]
        assert update.call_args.kwargs["run_id"] == "run-current"
        assert update.call_args.kwargs["summary"] == "Committed proof."
        update.reset_mock()
        row["parameters"]["outcome_actor_id"] = "actor-other"
        project_committed_chat_run(client=client, org_id="org-1", run_id="run-current",
            invoke_action="hubspot.contacts.create", conversation_id="conv-1")
        update.assert_not_called()
