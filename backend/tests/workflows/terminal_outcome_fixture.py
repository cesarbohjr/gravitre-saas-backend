"""Successful persistence acknowledgement for isolated workflow unit tests only."""
from app.services.execution_outcome import FinalizeExecutionOutcomeResult

def acknowledge_test_terminal(_client, *, status, run_id, **_):
    return FinalizeExecutionOutcomeResult(
        status=status, run_id=run_id, audit_action=None, notification_event=None,
        learning_event=None, timestamp="2026-12-16T00:00:00+00:00",
        fanout={"run_persisted": True},
    )
