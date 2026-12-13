"""An agent step that recorded no write claims no external effect (M1 finding F2).

Run 958449fc (SLA Rescue, disposable stack) ended ``verification_inconclusive`` with its
only write verified: the analysis ``agent`` step made 0 tool calls and its own rollup
reported 0 consequential changes, yet the run rollup counted it as an unverified change.
Any agent step whose record does not prove it made no write still counts.
"""
from __future__ import annotations

import pytest
from app.workflows.constants import RUN_STATUS_COMPLETED, RUN_STATUS_FAILED
from app.workflows.step_outcome import (
    agent_step_made_no_writes,
    status_from_rollup,
    step_outcome_rollup,
)

VERIFIED_WRITE = {
    "step_id": "sla-approved-status-update", "step_type": "invoke_tool", "status": "completed",
    "output_snapshot": {"action": "freshservice.tickets.update_status", "verification": {
        "verified": True, "method": "field_assert", "field": "status", "expected": "4", "observed": "4",
        "action": "freshservice.tickets.update_status", "entity_id": "4242", "read_action": "freshservice.tickets.get"}},
}
NO_CHANGE = {"consequential": 0, "verified": 0, "unverified": 0, "failed": 0, "mismatched": 0, "succeeded": 0,
             "status": "completed"}


def _analysis(output):
    return {"step_id": "sla-rescue-analyze", "step_type": "agent", "status": "completed", "output_snapshot": output}


def _agent_run(tool_calls, outcome=NO_CHANGE):
    run = {"agent_id": "agent-1", "answer": "", "tool_calls": tool_calls}
    if outcome is not None:
        run["outcome"] = outcome
    return run


def _handoff(source, receiver=None, handoff=None):
    # The shape the run recorded: a handoff wrapper around the agent's run.
    return {"handoff": handoff, "summary": "", "source_output": source, "receiver_output": receiver,
            "source_agent_id": "agent-1"}


READ_CALL = {"action": "freshservice.tickets.get", "result": {"success": True, "action": "freshservice.tickets.get"}}
WRITE_CALL = {"action": "freshservice.tickets.update_status",
              "result": {"success": True, "action": "freshservice.tickets.update_status"}}


def _run_status(*rows):
    return status_from_rollup(RUN_STATUS_COMPLETED, step_outcome_rollup(list(rows)))


def test_recorded_run_shape_completes():
    """The exact case from run 958449fc: handoff wrapper, 0 tool calls, own rollup 0."""
    rows = [_analysis(_handoff(_agent_run([]))), VERIFIED_WRITE]
    assert step_outcome_rollup(rows).consequential == 1
    assert _run_status(*rows) == RUN_STATUS_COMPLETED


@pytest.mark.parametrize("output", [
    _agent_run([]),
    _agent_run([READ_CALL]),
    _agent_run([READ_CALL], outcome=None),
    _handoff(_agent_run([READ_CALL]), _agent_run([])),
], ids=["direct-no-calls", "direct-read-only", "no-own-rollup", "handoff-both-sides-read-only"])
def test_agent_with_recorded_reads_only_is_not_a_change(output):
    assert agent_step_made_no_writes(output) is True
    assert _run_status(_analysis(output), VERIFIED_WRITE) == RUN_STATUS_COMPLETED


@pytest.mark.parametrize("output", [
    {},
    {"answer": "done"},
    _agent_run(None),
    _agent_run("[]"),
    _agent_run(["freshservice.tickets.get"]),
    _agent_run([WRITE_CALL]),
    _agent_run([READ_CALL, WRITE_CALL]),
    _agent_run([{**READ_CALL, "result": {"success": False, "error_code": "outcome_uncertain"}}]),
    _agent_run([], outcome={**NO_CHANGE, "consequential": 1, "unverified": 1}),
    _agent_run([], outcome="completed"),
    _handoff(None),
    _handoff(_agent_run([]), receiver="done"),
    _handoff(_agent_run([]), receiver=_agent_run([WRITE_CALL])),
    _handoff(_agent_run([]), handoff={"id": "h-1"}),
], ids=["empty", "no-record", "calls-missing", "calls-not-a-list", "call-not-a-record", "write",
        "read-then-write", "ambiguous-call", "own-rollup-reports-change", "own-rollup-malformed",
        "handoff-without-source", "receiver-not-a-record", "receiver-wrote", "handoff-receiver-missing"])
def test_agent_without_proof_of_no_write_still_counts(output):
    assert agent_step_made_no_writes(output) is False
    assert _run_status(_analysis(output), VERIFIED_WRITE) == "verification_inconclusive"


def test_agent_write_with_unverified_write_step_stays_inconclusive():
    unverified = {**VERIFIED_WRITE, "output_snapshot": {"action": "freshservice.tickets.update_status"}}
    assert _run_status(_analysis(_agent_run([])), unverified) == "verification_inconclusive"


def test_council_steps_are_unchanged():
    council = {"step_id": "c", "step_type": "council", "status": "completed", "output_snapshot": _agent_run([])}
    assert _run_status(council, VERIFIED_WRITE) == "verification_inconclusive"


def test_failed_run_with_read_only_agent_keeps_failed_semantics():
    failed_write = {**VERIFIED_WRITE, "status": "failed", "output_snapshot": {"action": "freshservice.tickets.update_status"}}
    outcome = step_outcome_rollup([_analysis(_agent_run([])), failed_write])
    assert outcome.consequential == 1 and outcome.failed == 1
    assert status_from_rollup(RUN_STATUS_FAILED, outcome) == RUN_STATUS_FAILED
