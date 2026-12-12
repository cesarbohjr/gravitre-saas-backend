"""M1 readback negative control: an approved read is not execution or credit.

Named after Integration's M1 checkpoint (#638, 7656315180), on Core's fixture:
the run was approved by a distinct reviewer and its step-0 approved ticket
read completed, then step 1 failed. No governed write, no dispatch receipt and
no independent outcome exist. Voice must not narrate that approval or that
read as an action taken, a pending result or credit to the Goal.

Provider-free and disposable: real PostgreSQL, Core's seeded Objective, Core's
real outcome recorder and the registered ``assistant_objective_progress``
tool. The positive same-run case is added only when Integration supplies it;
the joined fixture and the per-measurement wording live in
test_voice_goal_readback_pg.py and stay separate from this control.
"""
from __future__ import annotations

import re

import pytest
from psycopg.types.json import Jsonb

from app.services import execution_outcome as eo
from app.services.execution_outcome import ExecutionOutcomeEvent
from app.services.pipecat_voice.voice_goal_readback import render_goal_progress
from tests.db import test_objective_progress_assistant_read_pg as core
from tests.db.pg_harness import requires_pg

READ_ACTION = "freshservice.tickets.get"

# Words that would turn an approval or a read into execution, a pending result
# or credit when spoken about this Goal.
_FORBIDDEN = re.compile(
    r"\b(approv\w*|execut\w*|ran|run|completed?|done|wrote|updated?|resolved it|"
    r"credited to this goal:|being confirmed|closed without credit|action(s)?)\b",
    re.IGNORECASE,
)


def _approved_read_only_checkpoint(db):
    """Turn Core's seeded run into Integration's checkpoint state."""
    definition = {
        "steps": [
            {"id": "sla-ticket-context", "type": "invoke_tool", "config": {"action": READ_ACTION}},
            {"id": "sla-ticket-activities", "type": "invoke_tool",
             "config": {"action": "freshservice.tickets.activities"}},
            {"id": "write-1", "type": "invoke_tool", "config": {"action": core.ACTION}},
        ],
        "_core_objective_binding": {"version": 1, "action": core.ACTION,
                                    "arguments": {"ticket_id": core.TICKET, "status": 4}},
    }
    db.execute("""UPDATE workflow_runs SET status='failed', approval_status='approved', definition_snapshot=%s
                  WHERE id=%s""", (Jsonb(definition), core.RUN))
    # No governed write was dispatched, so there is no receipt.
    db.execute("DELETE FROM write_invoke_idempotency")


def _read_event(status):
    return ExecutionOutcomeEvent(
        org_id=core.ORG, status=status, source="api", run_id=core.RUN, workflow_id=core.WF,
        metadata={"connector_output_refs": [
            {"success": True, "invoke_action": READ_ACTION, "ticket_id": core.TICKET}]})


@requires_pg
@pytest.mark.parametrize("terminal", ["failed", "completed"])
def test_an_approved_read_without_a_write_is_not_said_as_execution_or_credit(terminal, monkeypatch):
    with core._seeded(monkeypatch) as (db, client):
        _approved_read_only_checkpoint(db)

        # Core's own recorder: the approved read is not an external action, as
        # the run failed (Integration's state) and even if reads alone completed.
        assert eo._record_play_actioned_result(client, _read_event(terminal), terminal,
                                               "2026-12-12T10:00:01Z") is False
        assert db.execute("SELECT count(*) FROM intelligence_outcome_events").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone()[0] == 0

        before = core._counts(db)
        read = core._read(client)
        assert core._counts(db) == before  # the read writes nothing
        assert read["success"] is True
        result = read["result"]
        assert result["measurementsAwaitingVerification"] == 0
        assert result["measurementsClosedWithoutCredit"] == 0
        assert not result["actionsAwaitingVerification"]
        assert result["current"] is None

        spoken = render_goal_progress(read, conversation_id=core.CONV)
        assert spoken == (
            "Nothing has been verified for this goal yet. "
            "I don't have an independent measurement of tickets resolved within SLA yet."
        )
        assert not _FORBIDDEN.search(spoken), spoken
        assert not re.search(r"\d", spoken), spoken

        # The same control read in another conversation stays silent here.
        assert render_goal_progress(core._read(client, conversation_id=core.OTHER_CONV),
                                    conversation_id=core.CONV) is None
