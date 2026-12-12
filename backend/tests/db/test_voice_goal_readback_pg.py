"""Voice's spoken Goal readback on reads from Core's disposable fixture.

Reuses Core's seeded Objective path from test_objective_progress_assistant_read_pg
(real PostgreSQL, the registered ``assistant_objective_progress`` tool, the real
outcome measurement) and renders each stage as Voice would speak it: pending,
then credited, then uncredited, each from the same run, and a read from another
conversation stays silent. Fixture evidence only: no browser, no provider.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.services import execution_outcome as eo
from app.services.execution_outcome import ExecutionOutcomeEvent
from app.services.pipecat_voice.voice_goal_readback import render_goal_progress
from tests.db import test_objective_progress_assistant_read_pg as core
from tests.db.pg_harness import requires_pg


@requires_pg
def test_voice_speaks_each_stage_of_the_same_run_apart(monkeypatch):
    with core._seeded(monkeypatch) as (db, client):
        event = ExecutionOutcomeEvent(org_id=core.ORG, status="completed", source="api", run_id=core.RUN,
                                      workflow_id=core.WF, metadata={"connector_output_refs": [
                                          {"success": True, "invoke_action": core.ACTION, "ticket_id": core.TICKET}]})
        assert eo._record_play_actioned_result(client, event, "completed", "2026-12-08T10:00:01Z") is True

        pending = render_goal_progress(core._read(client), conversation_id=core.CONV)
        assert pending == (
            "1 action is still being confirmed, so I'm not counting it yet. "
            "I don't have an independent measurement of tickets resolved within SLA yet."
        )

        now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        actioned = db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
                                 WHERE metadata->>'verification_state'='ACTIONED'""").fetchone()[0]
        actioned["created_at"] = (now - timedelta(hours=12)).isoformat()
        assert core.measurement.measure_actioned_row(
            client, core.ORG, actioned, reader=core._resolved_ticket, now=now).verified >= 1

        credited = render_goal_progress(core._read(client), conversation_id=core.CONV)
        assert credited is not None
        assert credited.startswith("Verified and credited to this goal: 1 tickets resolved within SLA.")
        assert "aren't credited" not in credited and "isn't credited" not in credited
        # Routed to Core (#638): after the credit, Core's read still reports
        # actionsAwaitingVerification=1 for the same run. Voice speaks what the
        # read says and adds nothing up; this pins today's read until Core rules.
        assert "1 action is still being confirmed" in credited

        db.execute("""UPDATE intelligence_outcome_events SET workflow_run_id=%s
                      WHERE metadata->>'verification_state'='VERIFIED SUCCESS'""", (str(UUID(int=398)),))
        uncredited = render_goal_progress(core._read(client), conversation_id=core.CONV)
        assert uncredited is not None and "Verified and credited" not in uncredited
        assert "verified change isn't credited to this goal" in uncredited or \
            "verified changes aren't credited to this goal" in uncredited

        # Read in another conversation: Voice in this one says nothing from it.
        assert render_goal_progress(core._read(client, conversation_id=core.OTHER_CONV),
                                    conversation_id=core.CONV) is None
        # A refusal (not a member) is spoken from Core's copy, with no numbers.
        refused = render_goal_progress(core._read(client, actor_id=core.OUTSIDER), conversation_id=core.CONV)
        assert refused == "Objective progress needs a signed-in member of this organization."
