"""A connector write the catalog labels ``advanced`` is still a write (CH-61 follow-up).

The catalog gives some mutating actions kind ``advanced`` (for example
``airtable.records.delete``); ``is_write_action`` classes them as writes. The
connector executor keyed its write handling on ``plan.kind == "write"``, so a
queue-approved advanced write took no idempotency claim and kept the read retry
budget, and a cancelled turn did not shield it.
"""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from app.services.chat_connector_models import ConnectorActionPlan
from app.services.outcome_verification import is_write_action
from app.services.tool_service import _invoke_attempt_budget

ACTION = "airtable.records.delete"


class _Stop(Exception):
    pass


def _plan(kind: str, action: str = ACTION) -> ConnectorActionPlan:
    return ConnectorActionPlan(
        tool_name=action.replace(".", "_"), invoke_action=action, integration=action.split(".", 1)[0],
        kind=kind, label="Delete record", args={"record_id": "rec1"},
    )


def _queue_context(plan: ConnectorActionPlan):
    from app.services import chat_connector_execution_service as module

    seen: dict = {}

    def _capture(**kwargs):
        seen.update(kwargs)
        raise _Stop

    service = module.ChatConnectorExecutionService(MagicMock())
    with patch.object(module, "ToolContext", side_effect=_capture), pytest.raises(_Stop):
        asyncio.run(service.execute_plan(
            org_id="org-1", user_id="user-1", conversation_id="conv-1", plan=plan, client=MagicMock(),
            classification={}, approved_params={"_approval_queue_id": "approval-1"},
        ))
    return seen


def test_catalog_labels_this_mutating_action_advanced():
    from app.services.chat_connector_execution_service import (
        ChatConnectorExecutionService,
    )

    assert ChatConnectorExecutionService._catalog_metadata(ACTION, "airtable")[0] == "advanced"
    assert is_write_action(ACTION)


def test_queue_approved_advanced_write_requires_the_idempotency_claim():
    seen = _queue_context(_plan("advanced"))
    assert seen["write_idempotency_required"] is True
    assert seen["turn_id"] == "approval-1"
    assert _invoke_attempt_budget(MagicMock(**{k: v for k, v in seen.items() if k != "settings"},
                                            autonomous_write_guarded=False), ACTION) == 1


def test_queue_approved_read_still_takes_no_write_claim():
    seen = _queue_context(_plan("read", "airtable.records.list"))
    assert seen["write_idempotency_required"] is False


def test_advanced_write_is_shielded_from_turn_cancellation():
    from app.services import chat_connector_execution_service as module

    service = module.ChatConnectorExecutionService(MagicMock())
    shielded: list = []
    real_shield = asyncio.shield

    def _shield(task):
        shielded.append(task)
        return real_shield(task)

    async def _execute(**kwargs):
        return kwargs["plan"].kind

    with patch.object(service, "_execute_plan", side_effect=_execute), patch.object(module.asyncio, "shield", _shield):
        kind = asyncio.run(service.execute_plan(plan=_plan("advanced"), conversation_id="conv-1", approved_params={}))
    assert shielded and kind == "write"
