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
        # Pending is per measurement (Core 3974b89f): the recipe owes 5 per ticket.
        assert pending == (
            "5 measurements are still being confirmed, so I'm not counting them yet. "
            "I don't have an independent measurement of tickets resolved within SLA yet."
        )

        now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        actioned = db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
                                 WHERE metadata->>'verification_state'='ACTIONED'""").fetchone()[0]
        actioned["created_at"] = (now - timedelta(hours=12)).isoformat()
        assert core.measurement.measure_actioned_row(
            client, core.ORG, actioned, reader=core.observing(core.approved_source("synthetic")), now=now).verified >= 1

        credited = render_goal_progress(core._read(client), conversation_id=core.CONV)
        assert credited is not None
        assert credited.startswith("Verified and credited to this goal: 1 tickets resolved within SLA.")
        assert "aren't credited" not in credited and "isn't credited" not in credited
        # Core 3974b89f settled the earlier finding: what is still due is the
        # action's undecided measurements, said as measurements, never actions.
        assert "action" not in credited

        db.execute("""UPDATE intelligence_outcome_events SET workflow_run_id=%s
                      WHERE metadata->>'verification_state'='VERIFIED SUCCESS'""", (str(UUID(int=398)),))
        hidden = render_goal_progress(core._read(client), conversation_id=core.CONV)
        assert hidden == pending, "unbound run evidence must not reach Voice"
        db.execute("""UPDATE intelligence_outcome_events SET workflow_run_id=%s,
                      metadata=jsonb_set(metadata,'{governed_receipt,runId}',to_jsonb(%s::text))
                      WHERE metadata->>'verification_state'='VERIFIED SUCCESS'""",
                   (core.RUN, str(UUID(int=398))))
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


@requires_pg
def test_voice_speaks_partial_and_terminal_measurements_from_cores_fixture(monkeypatch):
    """Core's per-measurement fixture (3974b89f), read through the registered tool.

    Action A and an unrelated action B of the same Goal. A is credited on one
    measurement while others stay due, then its window closes and the rest end
    without credit. Voice says measurements, never a count of actions, and
    says closed-without-credit as final.
    """
    import asyncio

    from app.config import get_settings
    from app.services.tool_registry import ToolRegistry
    from app.services.tool_types import ToolContext
    from tests.db import test_objective_pending_per_measurement_pg as pm

    with pm.pg_cluster(pm.DDL, "CREATE TABLE organizations(id uuid PRIMARY KEY);",
                       "CREATE TABLE organization_members(org_id uuid, user_id uuid, role text);",
                       *pm._ledger_sql()) as pg, pm.psycopg.connect(
            host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("INSERT INTO organizations VALUES (%s)", (pm.ORG,))
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'member')", (pm.ORG, core.ACTOR))
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (pm.ENV, pm.ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'active')", (pm.GOAL, pm.ORG, pm.Jsonb(
            {"contract": {"environmentId": pm.ENV, "metricKey": "tickets_resolved_within_sla"}})))
        db.execute("ALTER TABLE goals ADD COLUMN created_at timestamptz DEFAULT '2026-12-01'")
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,'[]')",
                   (pm.PLAN, pm.ORG, pm.GOAL, pm.Jsonb({"revision": 1, "environmentId": pm.ENV})))
        pm._run(db, pm.RUN_A, pm.RECEIPT_A, pm.TICKET_A)
        pm._run(db, pm.RUN_B, pm.RECEIPT_B, pm.TICKET_B)
        client = core.Client(db)
        monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
        monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                            lambda *_a, **_k: {"metrics": []})
        ctx = ToolContext(settings=get_settings(), client=client, org_id=pm.ORG, actor_id=core.ACTOR,
                          environment_name="synthetic", conversation_id=core.CONV, turn_id="turn-1")

        def said():
            out = asyncio.run(ToolRegistry().execute_tool(ctx=ctx, tool_name="assistant_objective_progress",
                                                          args={"objectiveId": pm.GOAL}))
            assert out["success"] is True, out
            line = render_goal_progress(out, conversation_id=core.CONV)
            assert line is not None
            assert "action" not in line, "a count of actions beside a credit sounds like more actions"
            return out["result"], line

        a = pm._actioned(client, db, pm.RUN_A, pm.TICKET_A)
        pm._actioned(client, db, pm.RUN_B, pm.TICKET_B)
        owed = len(pm.REQUIRED)

        read, line = said()  # 1. dispatched only
        assert line.startswith(f"{2 * owed} measurements are still being confirmed")
        assert "Verified and credited" not in line and "closed without credit" not in line

        pm._decide_one(client, a, "tickets_resolved_within_sla")  # 2. partial
        read, line = said()
        assert read["actionsAwaitingVerification"] == 2
        assert line.startswith("Verified and credited to this goal: 1 tickets resolved within SLA. "
                               f"{2 * owed - 1} measurements are still being confirmed")

        now = pm.datetime(2026, 12, 9, tzinfo=pm.timezone.utc)
        row = {**a, "created_at": (now - pm.timedelta(hours=12)).isoformat()}
        pm.measurement.measure_actioned_row(client, pm.ORG, row, reader=pm.observing(pm.approved_source("synthetic", record=pm.TICKET_A)), now=now)  # 4.
        read, line = said()
        pending = read["measurementsAwaitingVerification"]
        assert f"{pending} measurement" in line and "1 tickets resolved within SLA." in line
        assert "mttr" not in line and "240" not in line, "only the goal's own metric is said as its result"

        late = now + pm.timedelta(days=pm.RECIPE.measure_window_days + 1)  # 5. window closes
        pm.measurement.measure_actioned_row(client, pm.ORG, row, reader=pm.observing(pm.approved_source("synthetic", record=pm.TICKET_A)), now=late)
        read, line = said()
        closed = read["measurementsClosedWithoutCredit"]
        assert read["measurementsAwaitingVerification"] == owed and closed >= 1
        assert f"{owed} measurements are still being confirmed" in line  # B's, still due
        noun = "measurement" if closed == 1 else "measurements"
        assert f"{closed} {noun} closed without credit, and that's final." in line
        assert line.index("Verified and credited") < line.index("still being confirmed") < line.index("closed without")
