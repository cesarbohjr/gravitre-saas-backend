from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from app.services.execution_outcome import require_workflow_terminal_outcome
from tests.workflows.terminal_outcome_fixture import acknowledge_test_terminal

def test_workflow_terminal_requires_matching_persisted_acknowledgement():
    client = MagicMock()
    ack = acknowledge_test_terminal(client, status="completed", run_id="run-1")
    assert require_workflow_terminal_outcome(client, ack, run_id="run-1") == "completed"
    for bad in (None, replace(ack, run_id="other"), replace(ack, fanout={"run_persisted": False}),
                replace(ack, fanout={"run_persisted": True, "persistence_failed": True})):
        with pytest.raises(RuntimeError, match="Canonical workflow terminal"):
            require_workflow_terminal_outcome(client, bad, run_id="run-1")
