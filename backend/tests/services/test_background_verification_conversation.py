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


def test_finalize_carries_the_result_into_the_conversation():
    from app.services import write_success_verification as wsv

    run_row = {
        "status": "verifying",
        "triggered_by": "user-1",
        "parameters": {"conversation_id": "conv-1", "verification_owns_terminal": True,
                       "provider_record_id": "101", "integration": "hubspot", "label": "Create contact"},
    }
    client = MagicMock()
    query = client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value
    query.execute.return_value.data = [run_row]
    stored = _verifying_state()
    saved: list[dict] = []
    events: list[str] = []

    def persist(*args, **kwargs):
        metadata = kwargs["metadata"]
        assert metadata["execution_lifecycle"] == "completed"
        assert metadata["verification_status"] == "verified"
        assert metadata["verification"]["kind"] == "entity_get"
        events.append("persisted")
        query.execute.return_value.data = [{
            "status": kwargs["status"],
            "parameters": {
                "conversation_id": "conv-1",
                "invoke_action": "hubspot.contacts.create",
                "verification": metadata["verification"],
            },
        }]
        return SimpleNamespace(
            status=kwargs["status"], run_id=kwargs["run_id"], fanout={"run_persisted": True},
        )

    class _State:
        async def update_task_state_from(self, conversation_id, org_id, build, *, client=None, effect_record=False):
            assert conversation_id == "conv-1" and effect_record is True
            p = build(stored)
            if p:
                events.append("conversation")
                saved.append(p)

    with (
        patch("app.services.conversation_state_service.get_conversation_state_service", return_value=_State()),
        patch("app.workflows.repository.merge_run_parameters") as preliminary_write,
        patch("app.services.execution_outcome.finalize_execution_outcome", side_effect=persist),
    ):
        wsv._finalize_verified_write_run(
            client=client, org_id="org-1", run_id="run-1", invoke_action="hubspot.contacts.create",
            verification_kind="entity_get", verification={"verified": True, "entity_id": "101"},
        )
    assert saved and saved[0]["action_lifecycle"] == "COMPLETED"
    assert events == ["persisted", "conversation"]
    preliminary_write.assert_not_called()


@pytest.mark.parametrize(
    ("status", "run_id", "receipt"),
    [
        ("verification_inconclusive", "run-1", {"persistence_failed": True}),
        ("cancelled", "run-1", {"terminal_conflict": True}),
        ("verification_inconclusive", "run-1", {"run_persisted": True}),
        ("completed", "different-run", {"run_persisted": True}),
    ],
)
def test_unacknowledged_or_different_outcome_does_not_update_conversation(status, run_id, receipt):
    from app.services import write_success_verification as wsv

    client = MagicMock()
    query = client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value
    query.execute.return_value.data = [{
        "status": "verifying",
        "parameters": {"conversation_id": "conv-1", "verification_owns_terminal": True},
    }]
    result = SimpleNamespace(status=status, run_id=run_id, fanout=receipt)
    with (
        patch("app.workflows.repository.merge_run_parameters"),
        patch("app.services.execution_outcome.finalize_execution_outcome", return_value=result),
        patch.object(wsv, "_update_conversation_after_verification") as update,
    ):
        wsv._finalize_verified_write_run(
            client=client, org_id="org-1", run_id="run-1", invoke_action="hubspot.contacts.create",
            verification_kind="entity_get", verification={"verified": True, "entity_id": "101"},
        )
    update.assert_not_called()


@pytest.mark.parametrize("status", ["pending_approval", "awaiting_approval", "queued", "paused", "approved"])
def test_owned_readback_cannot_finalize_inactive_run(status):
    from app.services import write_success_verification as wsv

    client = MagicMock()
    query = client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value
    query.execute.return_value.data = [{
        "status": status,
        "parameters": {"conversation_id": "conv-1", "verification_owns_terminal": True},
    }]
    with (
        patch("app.workflows.repository.merge_run_parameters") as merge,
        patch("app.services.execution_outcome.finalize_execution_outcome") as finalize,
        patch.object(wsv, "_update_conversation_after_verification") as update,
    ):
        wsv._finalize_verified_write_run(
            client=client, org_id="org-1", run_id="run-1", invoke_action="hubspot.contacts.create",
            verification_kind="entity_get", verification={"verified": True, "entity_id": "101"},
        )
    finalize.assert_not_called()
    merge.assert_not_called()
    update.assert_not_called()


@pytest.mark.parametrize("committed_kind", ["winning_proof", "missing_proof", "read_error"])
def test_same_status_duplicate_uses_only_the_winning_terminal_proof(committed_kind):
    from app.services import write_success_verification as wsv

    client = MagicMock()
    query = client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value
    active = {
        "status": "verifying",
        "parameters": {"conversation_id": "candidate-conversation", "verification_owns_terminal": True},
    }
    winning = {"verified": True, "kind": "entity_get", "entity_id": "winner"}
    snapshot = {
        "status": "completed",
        "parameters": {
            "conversation_id": "stored-conversation",
            "invoke_action": "hubspot.contacts.create",
            "verification": winning if committed_kind == "winning_proof" else {"verified": True},
        },
    }
    query.execute.side_effect = [
        SimpleNamespace(data=[active]),
        TimeoutError("terminal snapshot unavailable")
        if committed_kind == "read_error"
        else SimpleNamespace(data=[snapshot]),
    ]
    result = SimpleNamespace(
        status="completed", run_id="run-1", fanout={"run_persisted": True, "idempotent_skip": True},
    )
    with (
        patch("app.services.execution_outcome.finalize_execution_outcome", return_value=result),
        patch.object(wsv, "_update_conversation_after_verification") as update,
    ):
        wsv._finalize_verified_write_run(
            client=client, org_id="org-1", run_id="run-1", invoke_action="hubspot.contacts.create",
            verification_kind="entity_get", verification={"verified": True, "entity_id": "loser"},
        )

    if committed_kind == "winning_proof":
        update.assert_called_once_with(
            client=client, org_id="org-1", conversation_id="stored-conversation",
            invoke_action="hubspot.contacts.create", provider_record="winner",
            terminal="completed", verification=winning,
        )
    else:
        update.assert_not_called()


@pytest.mark.parametrize("published", [True, False])
def test_terminal_callback_redelivery_recovers_projection_only_from_committed_readback(published):
    from app.services import write_success_verification as wsv

    proof = {
        "verified": True, "kind": "entity_get", "entity_id": "original",
        "async": published, "status": "verified",
    }
    client = MagicMock()
    query = client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value
    query.execute.return_value.data = [{
        "status": "completed",
        "parameters": {
            "terminal_outcome_version": 2, "verification_owns_terminal": True,
            "conversation_id": "original-conversation", "invoke_action": "hubspot.contacts.create",
            "verification": proof,
        },
    }]
    with (
        patch("app.services.execution_outcome.finalize_execution_outcome") as finalize,
        patch.object(wsv, "_update_conversation_after_verification") as update,
    ):
        wsv._finalize_verified_write_run(
            client=client, org_id="org-1", run_id="run-1", invoke_action="hubspot.contacts.create",
            verification_kind="entity_get", verification={"verified": True, "entity_id": "retry"},
        )
    finalize.assert_not_called()
    if published:
        update.assert_called_once_with(
            client=client, org_id="org-1", conversation_id="original-conversation",
            invoke_action="hubspot.contacts.create", provider_record="original",
            terminal="completed", verification=proof,
        )
    else:
        update.assert_not_called()


@pytest.mark.parametrize("malformed", ["false", "true", 1, {"verified": True}])
def test_truthy_non_boolean_readback_cannot_mark_owned_result_verified(malformed):
    from app.services import write_success_verification as wsv

    client = MagicMock()
    query = client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value
    query.execute.return_value.data = [{
        "status": "verifying",
        "parameters": {"verification_owns_terminal": True},
    }]
    with patch("app.services.execution_outcome.finalize_execution_outcome") as finalize:
        wsv._finalize_verified_write_run(
            client=client, org_id="org-1", run_id="run-1", invoke_action="hubspot.contacts.create",
            verification_kind="entity_get",
            verification={"verified": malformed, "effect": "created", "entity_id": "101"},
        )
    finalize.assert_called_once()
    outcome = finalize.call_args.kwargs
    assert outcome["status"] == "verification_inconclusive"
    proof = outcome["metadata"]["verification"]
    assert proof["verified"] is False and proof["status"] == "inconclusive"


def test_owned_outcome_persistence_uses_fenced_rpc_without_weak_fallback():
    from app.workflows import repository

    client = MagicMock()
    client.rpc.return_value.execute.return_value.data = {"accepted": False, "status": "paused"}
    result = repository.persist_run_outcome(
        client, "r1", org_id="o1", status="completed", parameters={},
        completed_at="2026-12-04T00:00:00Z", error_message=None, approval_status=None,
        completion_proven=True, actor_id=None, require_verification_owner=True,
    )
    assert result == {"accepted": False, "status": "paused"}
    client.rpc.assert_called_once()
    assert client.rpc.call_args.args[0] == "persist_owned_write_verification"


def test_background_verification_stamps_matching_observation_not_unrelated_latest_read():
    state = _verifying_state()
    recent = {"success": True, "capability_id": "hubspot.contacts.get", "structured": {"id": "101"}}
    state["execution_observations"].append(recent)

    update = background_verification_patch(
        state, invoke_action="hubspot.contacts.create", provider_record="101", terminal="completed",
        verification={"verified": True, "kind": "entity_get"},
    )

    assert update is not None and update["action_lifecycle"] == "COMPLETED"
    assert update["execution_observations"][0]["verification_status"] == "verified"
    assert update["execution_observations"][1] == recent
    assert "verification_status" not in state["execution_observations"][0]


def test_background_verification_does_not_stamp_same_action_with_different_record():
    state = _verifying_state()
    state["execution_observations"][0]["structured"]["id"] = "unrelated"
    update = background_verification_patch(
        state, invoke_action="hubspot.contacts.create", provider_record="101", terminal="completed",
        verification={"verified": True, "kind": "entity_get"},
    )
    assert update is not None and update["action_lifecycle"] == "COMPLETED"
    assert "execution_observations" not in update
