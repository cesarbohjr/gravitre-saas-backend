"""Governed Goal read for chat and Voice: the assistant tool over ``objective_progress``.

Synthetic only, over a disposable PostgreSQL with the real receipt and outcome
ledgers. The registered tool path runs unchanged: ``ToolRegistry.execute_tool``
-> ``assistant_objective_progress`` -> the same gate the Goals route uses ->
``objective_progress``. Only the provider re-read is a fixture reader.

Shows that the read
* returns pending, receipt-credited and uncredited results as separate states
  and agrees with the Goals route at every step;
* is bound to the authenticated org, environment, conversation and turn, is
  never cached, and is refused (with no numbers) outside that scope;
* writes nothing.
"""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.services import execution_outcome as eo
from app.services import play_outcome_measurement as measurement
from app.services.cost_attribution import attribution_fields
from app.services.execution_outcome import ExecutionOutcomeEvent
from app.services.objective_progress_read import progress_read_is_current
from app.services.tool_registry import ToolRegistry
from app.services.tool_types import ToolContext
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import ACTOR, DDL, ENV, GOAL, ORG, PLAN, WF
from tests.db.test_objective_receipt_outcome_pg import (
    ACTION, CONNECTOR, RECEIPT, RUN, TICKET, _ledger_sql, approved_source, observing)
from tests.db.test_objective_receipt_outcome_pg import Client as _LedgerClient, _Query

OUTSIDER, OTHER_ORG, CONV, OTHER_CONV = (str(UUID(int=i)) for i in (301, 302, 303, 304))
TURN, LATER_TURN = "turn-1", "turn-2"
TOOL = "assistant_objective_progress"
STATES = ("attributedToObjective", "actionsAwaitingVerification", "measurementsAwaitingVerification",
          "measurementsClosedWithoutCredit", "verifiedWithoutReceipt")
LEDGERS = ("intelligence_outcome_events", "write_invoke_idempotency", "goals", "goal_plans", "workflow_runs")


class _BoolQuery(_Query):
    def eq(self, col, val):
        # Compare booleans as PostgreSQL renders them (``is_active::text = 'true'``).
        return super().eq(col, str(val).lower() if isinstance(val, bool) else val)


class Client(_LedgerClient):
    def table(self, name):
        return _BoolQuery(self.db, name)


@contextmanager
def _seeded(monkeypatch, *, promoted=False):
    with pg_cluster(DDL, "CREATE TABLE organizations(id uuid PRIMARY KEY); CREATE TABLE briefing_goals(goal_id uuid, org_id uuid, created_at timestamptz);",
                    "CREATE TABLE organization_members(org_id uuid, user_id uuid, role text);",
                    *_ledger_sql()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("INSERT INTO organizations VALUES (%s),(%s)", (ORG, OTHER_ORG))
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'member'),(%s,%s,'member')",
                   (ORG, ACTOR, OTHER_ORG, OUTSIDER))
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        metrics = {"contract": {"environmentId": ENV, "metricKey": "tickets_resolved_within_sla"}}
        if promoted:
            metrics["promotion"] = {"revisionId": str(UUID(int=399))}
        db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'active')", (GOAL, ORG, Jsonb(metrics)))
        db.execute("ALTER TABLE goals ADD COLUMN created_at timestamptz DEFAULT '2026-12-01'")
        impact = {"revision": 1, "environmentId": ENV}
        if promoted:
            impact["promotionRootId"] = metrics["promotion"]["revisionId"]
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,'[]')",
                   (PLAN, ORG, GOAL, Jsonb(impact)))
        definition = {"steps": [{"id": "write-1", "type": "invoke_tool", "config": {"action": ACTION}}],
                      "_core_objective_binding": {"version": 1, "action": ACTION,
                                                  "scope": {"org_id": ORG, "environment_name": "synthetic"},
                                                  "arguments": {"ticket_id": TICKET, "status": 4,
                                                                "connector_id": CONNECTOR}}}
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,run_type,status,approval_status,definition_snapshot,parameters,environment)
                      VALUES (%s,%s,%s,'execute','completed','approved',%s,%s,'synthetic')""",
                   (RUN, ORG, WF, Jsonb(definition), Jsonb({
                       "_core_objective_environment": ENV,
                       "play": {"key": "sla-rescue", "version": "1", "objective_id": GOAL}})))
        # The receipt as the governed dispatch leaves it: the approved source bound before the send.
        args = {"ticket_id": TICKET, "status": 4, "connector_id": CONNECTOR,
                "_approved_measurement_source": approved_source("synthetic")}
        db.execute("""INSERT INTO write_invoke_idempotency(id,org_id,idempotency_key,invoke_action,status,claim_generation,
                          authority_run_id,dispatch_claim_generation,dispatch_committed_at,connector_id,original_args)
                      VALUES (%s,%s,'invoke:fixture',%s,'completed',1,%s,1,'2026-12-08T10:00:00Z',%s,%s)""",
                   (RECEIPT, ORG, ACTION, RUN, CONNECTOR, Jsonb(args)))
        monkeypatch.setattr("app.services.cognitive_metrics.get_org_metric_semantics", lambda *_: {})
        monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                            lambda *_a, **_k: {"metrics": []})
        yield db, Client(db)


def _ctx(client, **overrides):
    fields = dict(settings=get_settings(), client=client, org_id=ORG, actor_id=ACTOR,
                  environment_name="synthetic", conversation_id=CONV, turn_id=TURN)
    return ToolContext(**{**fields, **overrides})


def _read(client, args=None, **overrides):
    assert not attribution_fields().get("turn_id")
    return asyncio.run(ToolRegistry().execute_tool(ctx=_ctx(client, **overrides), tool_name=TOOL,
                                                   args={"objectiveId": GOAL} if args is None else args))


def _route(client, monkeypatch, environment="synthetic"):
    from app.routers import goals

    monkeypatch.setattr(goals, "shared_service_client", lambda *_a: client)
    return goals.get_objective_progress(GOAL, {"id": ACTOR}, ORG, environment, get_settings())


def _counts(db):
    return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in LEDGERS}


@requires_pg
def test_governed_goal_read_keeps_states_apart_and_matches_the_route(monkeypatch):
    with _seeded(monkeypatch) as (db, client):
        event = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="api", run_id=RUN, workflow_id=WF,
                                      metadata={"connector_output_refs": [
                                          {"success": True, "invoke_action": ACTION, "ticket_id": TICKET}]})
        assert eo._record_play_actioned_result(client, event, "completed", "2026-12-08T10:00:01Z") is True

        def read_and_compare():
            before = _counts(db)
            envelope = _read(client)
            assert _counts(db) == before, "the Goal read must not write"
            assert envelope["success"] is True and envelope["error_code"] is None, envelope
            data = envelope["result"]
            route = _route(client, monkeypatch)
            assert {k: data[k] for k in (*STATES, "current", "target", "remaining")} == \
                {k: route[k] for k in (*STATES, "current", "target", "remaining")}
            assert data["scope"] == {**data["scope"], "environment": "synthetic", "conversationId": CONV,
                                     "turnId": TURN, "cached": False}
            assert set(data["resultStates"]) == {*STATES, "current"}
            assert "plan" not in data and "planHistory" not in data
            return data

        # Approved and dispatched, not yet measured: pending only, nothing credited.
        pending = read_and_compare()
        assert pending["attributedToObjective"] == {} and pending["actionsAwaitingVerification"] == 1
        assert pending["verifiedWithoutReceipt"] == 0

        # Independent source re-read on the same run: the receipt earns credit.
        now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        actioned = db.execute("""SELECT to_jsonb(e.*) FROM intelligence_outcome_events e
                                 WHERE metadata->>'verification_state'='ACTIONED'""").fetchone()[0]
        actioned["created_at"] = (now - timedelta(hours=12)).isoformat()
        # A re-read from another account is not the approved source: nothing decided, still pending.
        other = observing(approved_source("synthetic", "other-msp"))
        assert measurement.measure_actioned_row(client, ORG, actioned, reader=other, now=now).verified == 0
        assert {k: v for k, v in read_and_compare().items() if k != "scope"} == \
            {k: v for k, v in pending.items() if k != "scope"}
        reader = observing(approved_source("synthetic"))
        assert measurement.measure_actioned_row(client, ORG, actioned, reader=reader, now=now).verified >= 1

        # Same turn, no cache: the next read sees the verified result.
        credited = read_and_compare()
        assert credited["attributedToObjective"].get("tickets_resolved_within_sla") == 1.0
        assert credited["verifiedWithoutReceipt"] == 0

        # A result moved to an unbound run cannot even appear in scoped readback.
        db.execute("""UPDATE intelligence_outcome_events SET workflow_run_id=%s
                      WHERE metadata->>'verification_state'='VERIFIED SUCCESS'""", (str(UUID(int=398)),))
        hidden = read_and_compare()
        assert hidden["attributedToObjective"] == {} and hidden["verifiedWithoutReceipt"] == 0
        assert hidden["actionsAwaitingVerification"] == 1

        # Return the row to its authorized run, but make its receipt name a
        # different run. It is visible as uncredited, never as achieved progress.
        db.execute("""UPDATE intelligence_outcome_events SET workflow_run_id=%s,
                      metadata=jsonb_set(metadata,'{governed_receipt,runId}',to_jsonb(%s::text))
                      WHERE metadata->>'verification_state'='VERIFIED SUCCESS'""",
                   (RUN, str(UUID(int=398))))
        uncredited = read_and_compare()
        assert uncredited["attributedToObjective"] == {} and uncredited["verifiedWithoutReceipt"] >= 1

        # The result is valid only in the turn and conversation that read it.
        assert progress_read_is_current(uncredited, conversation_id=CONV, turn_id=TURN)
        assert not progress_read_is_current(uncredited, conversation_id=CONV, turn_id=LATER_TURN)
        assert not progress_read_is_current(uncredited, conversation_id=OTHER_CONV, turn_id=TURN)
        assert not progress_read_is_current(uncredited, conversation_id=CONV, turn_id=None)

        # Without an id the tool lists only Objectives this workspace may read.
        listing = _read(client, args={})["result"]
        assert listing["objectives"] == [{"objectiveId": GOAL, "statement": None, "status": "active"}]
        assert _read(client, args={}, environment_name="production")["result"]["objectives"] == []


@requires_pg
@pytest.mark.parametrize("case", [
    "outsider", "other_org", "system_actor", "no_turn", "other_environment",
    "environment_deactivated", "unknown_objective", "not_a_uuid", "promoted",
])
def test_goal_read_is_refused_outside_its_scope(case, monkeypatch):
    with _seeded(monkeypatch, promoted=case == "promoted") as (db, client):
        overrides, args, expected = {}, None, "objective_not_found"
        if case == "outsider":
            overrides, expected = {"actor_id": OUTSIDER}, "actor_not_authorized"
        elif case == "other_org":
            # A member of another org can't read this org's Objective from their own workspace.
            overrides = {"actor_id": OUTSIDER, "org_id": OTHER_ORG}
        elif case == "system_actor":
            overrides, expected = {"actor_id": "system"}, "actor_not_authorized"
        elif case == "no_turn":
            overrides, expected = {"turn_id": None}, "no_current_turn"
        elif case == "other_environment":
            overrides = {"environment_name": "production"}
        elif case == "environment_deactivated":
            db.execute("UPDATE environments SET is_active=false")
        elif case == "unknown_objective":
            args = {"objectiveId": str(UUID(int=397))}
        elif case == "not_a_uuid":
            args = {"objectiveId": "goal-1' or '1'='1"}
        elif case == "promoted":
            expected = "measurement_unavailable"

        before = _counts(db)
        envelope = _read(client, args=args, **overrides)
        assert _counts(db) == before
        assert envelope["success"] is False and envelope["error_code"] == expected
        data = envelope["result"]
        assert data["refusal"] == expected and not set(data) & {*STATES, "current", "target", "metrics"}
        assert not progress_read_is_current(data, conversation_id=CONV, turn_id=TURN)

        if case in {"other_environment", "environment_deactivated", "promoted"}:
            # The Goals route refuses the same reads.
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as refused:
                _route(client, monkeypatch, environment=overrides.get("environment_name", "synthetic"))
            assert refused.value.status_code == (409 if case == "promoted" else 404)


def test_goal_read_is_read_only_and_offered_to_chat_and_voice_modes():
    from app.operators.assistant_mode_config import MODE_CONFIG, resolve_registry_permitted_tools
    from app.services.outcome_verification import is_write_action

    registry = ToolRegistry()
    assert not is_write_action("assistant.objective_progress")
    offered = [t["function"]["name"] for t in registry.get_tools_for_agent([TOOL], ["platform"])]
    assert TOOL in offered
    for mode in ("standard", "reasoning"):
        assert TOOL in resolve_registry_permitted_tools(MODE_CONFIG[mode]["tool_names"])
    assert TOOL not in resolve_registry_permitted_tools(MODE_CONFIG["fast"]["tool_names"])
