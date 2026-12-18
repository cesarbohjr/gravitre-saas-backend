"""The last point before a provider WRITE refuses an unconfirmed (speculative) voice run."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.speculative_execution import SpeculativeScope, speculative_scope
from app.services.tool_types import ToolValidationError
from app.services.voice_barge_in_write import begin_write_effect

CTX = SimpleNamespace(org_id="org-1", conversation_id="conv-1", settings=None)


def test_direct_caller_cannot_start_a_write_effect_from_a_speculative_run():
    scope = SpeculativeScope()
    with speculative_scope(scope), patch(
        "app.services.voice_barge_in_write.action_is_mutating_write", return_value=True
    ):
        with pytest.raises(ToolValidationError):
            begin_write_effect(CTX, "hubspot.contact.update")
    assert scope.blocked_reason


def test_speculative_run_without_a_conversation_is_still_refused():
    scope = SpeculativeScope()
    with speculative_scope(scope), patch(
        "app.services.voice_barge_in_write.action_is_mutating_write", return_value=True
    ):
        with pytest.raises(ToolValidationError):
            begin_write_effect(SimpleNamespace(org_id="org-1", conversation_id=None, settings=None),
                               "hubspot.contact.update")


def test_read_from_a_speculative_run_is_not_refused():
    with speculative_scope(SpeculativeScope()), patch(
        "app.services.voice_barge_in_write.action_is_mutating_write", return_value=False
    ):
        assert begin_write_effect(CTX, "hubspot.contact.get") is None
