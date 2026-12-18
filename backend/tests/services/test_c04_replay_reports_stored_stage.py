"""C04 b2: a replayed confirm of a finished chat write reports the stored stage, never "verified".

Before: ``_claim_write_before_invoke`` answered every ``already_done`` replay with
``verification_status: "verified"`` and "This action already completed", even when the stored
write was EXECUTED_UNVERIFIED (sent, but no readback proved it took effect).
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.services.action_lifecycle import replay_verification_status
from app.services.chat_connector_models import ConnectorActionPlan


def _plan() -> ConnectorActionPlan:
    return ConnectorActionPlan(tool_name="hubspot_contacts_update", invoke_action="hubspot.contacts.update",
                               integration="hubspot", kind="write", label="HubSpot contact updated",
                               args={"id": "1"}, requires_approval=True)


async def _replay(pending: dict):
    from app.services.chat_connector_execution_service import (
        ChatConnectorExecutionService,
    )

    svc = ChatConnectorExecutionService.__new__(ChatConnectorExecutionService)
    svc._state = MagicMock()
    pending = {"type": "connector_action", "actor_id": "u1", **pending}
    return await svc._claim_write_before_invoke("c1", "o1", {"pending_task": pending}, client=None,
                                                plan=_plan(), actor_id="u1")


@pytest.mark.asyncio
async def test_a_replay_of_an_unverified_write_does_not_claim_verified():
    result = await _replay({"status": "executed", "lifecycle": "EXECUTED_UNVERIFIED"})
    assert result.structured == {"replayed": True, "verification_status": "unverified"}
    assert "could not confirm" in result.body and "did not run it again" in result.body


@pytest.mark.asyncio
async def test_control_a_replay_of_a_verified_write_still_says_verified():
    # The stored result carries the readback evidence that made the write COMPLETED.
    proof = {"verification": {"verified": True, "method": "readback"}}
    result = await _replay({"status": "executed", "lifecycle": "COMPLETED", "result": proof})
    assert result.structured == {"replayed": True, "verification_status": "verified"}
    assert result.body == "This action already completed. I did not run it again."


@pytest.mark.asyncio
async def test_a_completed_label_without_stored_readback_evidence_is_not_verified():
    result = await _replay({"status": "executed", "lifecycle": "COMPLETED"})
    assert result.structured == {"replayed": True, "verification_status": "unverified"}


@pytest.mark.asyncio
async def test_stored_evidence_never_upgrades_an_unverified_stage():
    proof = {"verification": {"verified": True, "method": "readback"}}
    result = await _replay({"status": "executed", "lifecycle": "EXECUTED_UNVERIFIED", "result": proof})
    assert result.structured == {"replayed": True, "verification_status": "unverified"}


@pytest.mark.parametrize("pending,expected", [
    ({"status": "executed", "lifecycle": "COMPLETED"}, "verified"),
    ({"status": "verified"}, "verified"),
    ({"status": "executed", "lifecycle": "EXECUTED_UNVERIFIED"}, "unverified"),
    ({"status": "executed"}, "unverified"),
    ({"status": "completed"}, "unverified"),
    (None, "unverified"),
])
def test_only_a_stored_verified_stage_reads_as_verified(pending, expected):
    assert replay_verification_status(pending) == expected
