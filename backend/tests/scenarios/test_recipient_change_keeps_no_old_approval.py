"""CH-62: a changed recipient never keeps the approval given for the old one.

Evidence that development's bridge already closes the gap PR #611 closed by
clearing ``pending_action``: while the new recipient is still being chosen the
draft carries no approval identity and a "yes" sends nothing; once chosen, the
draft has a new approval identity, a confirmation bound to the old identity is
refused, the old approval's argument digest no longer matches, and the single
send goes to the new recipient only. All people and addresses are fixtures.
"""
from __future__ import annotations

import pytest

from app.services.approval_action_binding import ApprovalActionMismatchError, assert_plan_matches_binding
from app.services.approval_expectation import approval_mismatch_reason, bind_expected_approval
from app.services.chat_connector_execution_service import ChatConnectorExecutionService
from tests.scenarios.conversation_harness import ScenarioHarness
from tests.scenarios.test_recipient_change_scenarios import (
    CHEN, ROSS, SEND, STEPHANIE, _binding, _gmail, _model, _sends, _staged, _status,
)

NEW = "mike.chen@acme.example"


def _params(turn) -> dict:
    return dict((turn.pending_task or {}).get("params") or {})


@pytest.mark.asyncio
@pytest.mark.parametrize("surface", ("text", "voice"))
async def test_old_approval_cannot_confirm_or_send_after_a_recipient_change(surface: str) -> None:
    with ScenarioHarness() as h:
        _gmail(h, CHEN, ROSS)
        conv = h.conversation(surface)
        first = await _staged(conv)
        old_params = _params(first)
        old_id = _binding(first)
        assert old_id and old_params["args"]["to"] == STEPHANIE

        asked = await conv.say("Send it to Mike instead.", _model)
        assert _status(asked) == "awaiting_params"
        waiting = _params(asked)
        assert "to" not in waiting["args"] and STEPHANIE not in str(waiting)
        assert not _binding(asked), "the old approval identity survived the recipient change"
        assert not any(k.startswith("bound_") for k in waiting)
        stale = asked.task_state.get("pending_action")
        assert not (isinstance(stale, dict) and stale.get("status", "awaiting_user") == "awaiting_user")

        early = await conv.say("Yes.", _model)
        assert not _sends(early), "a yes before the new recipient was chosen sent the email"

        chosen = await conv.say("Mike Chen.", _model)
        assert _status(chosen) == "awaiting_confirm"
        new_params = _params(chosen)
        new_id = _binding(chosen)
        assert new_id and new_id != old_id
        assert new_params["args"]["to"] == NEW

        # A confirmation that answers the old version is refused for the new draft.
        with bind_expected_approval(old_id):
            assert approval_mismatch_reason(chosen.pending_task) == "approval_revised"
        with bind_expected_approval(new_id):
            assert approval_mismatch_reason(chosen.pending_task) is None
        # The old approval's binding does not cover the re-addressed arguments.
        live = ChatConnectorExecutionService.plan_from_dict(new_params)
        with pytest.raises(ApprovalActionMismatchError):
            assert_plan_matches_binding(live, {**new_params, **{
                k: v for k, v in old_params.items() if k == "approval_action_id" or k.startswith("bound_")
            }})

        sent = await conv.say("Yes.", _model)
        sends = _sends(sent)
        assert [c.params["to"] for c in sends] == [NEW]
        every = [c for c in h.connectors.calls if c.action == SEND] if hasattr(h.connectors, "calls") else sends
        assert all(c.params["to"] != STEPHANIE for c in every), "the old recipient was emailed"
