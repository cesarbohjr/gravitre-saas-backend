"""A budget move read back in the ads app, and counted four weeks later in the CRM the run itself read."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.connectors.google_ads import budget_move_id
from app.marketplace.marketplace3.outcome_pack_plays import outcome_pack_play_assets
from app.outcome_packs.manifests.growth_pipeline import PLAYS
from app.services.briefing_run_inputs import needs_briefing
from app.services import play_outcome_measurement as measured
from app.services import sealed_read_execution
from app.services.connector_output_refs import collect_connector_output_refs
from app.services.execution_outcome import ExecutionOutcomeEvent, _record_play_actioned_result
from app.services.field_assert_verify import BUDGET_MOVE, verify_field_assert
from app.services.gate_write_seal import proposed_writes
from app.services.outcome_reconciliation import reconcile_uncertain_write
from app.services.outcome_verification import verify_sealed_write_readback
from app.services.tool_types import NormalizedResult
from app.workflows import handlers
from app.workflows.builder_sync import definition_to_builder_nodes
from app.workflows.graph_model import build_execution_graph
from tests.services.fake_supabase_db import FakeSupabaseDB

ORG, NOW = "00000000-0000-4000-8000-00000000c0de", datetime(2027, 1, 2, 12, tzinfo=UTC)
ADS, CRM, CRM2 = ("00000000-0000-4000-8000-0000000000a1", "00000000-0000-4000-8000-0000000000c1", "00000000-0000-4000-8000-0000000000c2")
ARGS = {"from_campaign_id": "11", "to_campaign_id": "22", "daily_amount": 14.5, "from_budget_micros": 50_000_000, "to_budget_micros": 60_000_000, "connector_id": ADS}
MOVED = budget_move_id("11", "22", 50_000_000, 60_000_000, 14_500_000)
NAMES = {"from_campaign": "Brand", "to_campaign": "Search", "from_campaign_id": "11", "to_campaign_id": "22"}


def holding(monkeypatch, **budgets):
    def read(ctx, action, params):
        assert (action, ctx.connector_id, params["connector_id"]) == ("googleads.campaigns.get", ADS, ADS)
        held = budgets.get(f"c{params['campaign_id']}")
        return SimpleNamespace(success=held is not None, data={"id": params["campaign_id"], "budget_amount_micros": held})

    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", read)


@pytest.mark.parametrize("budgets, done", [
    ({"c11": "35500000", "c22": "74500000"}, True),
    ({"c11": "35500000", "c22": "60000000"}, False),
    ({"c11": "50000000", "c22": "60000000"}, False),
    ({"c11": "35500000"}, False),
], ids=["both", "only-one", "neither", "one-unread"])
@pytest.mark.parametrize("action", BUDGET_MOVE)
def test_a_move_is_confirmed_only_when_both_campaigns_hold_what_it_leaves_them(monkeypatch, budgets, done, action):
    holding(monkeypatch, **budgets)
    ctx = SimpleNamespace(connector_id=ADS)
    assert verify_field_assert(invoke_action=action, result_data={}, request_params=ARGS, ctx=ctx).verified is done
    found = reconcile_uncertain_write(ctx=ctx, invoke_action=action, args=ARGS, confirm_sealed_values=True)
    assert (found.state, found.resource_id) == ("applied" if done else "unknown", MOVED)  # Never "not done": nobody may send it again on this.
    told = verify_sealed_write_readback(ctx=ctx, invoke_action=action, sealed_args=ARGS, result_data={"entity_id": MOVED})
    assert told.verified is done


def test_what_cannot_be_read_is_not_confirmed():
    ctx = SimpleNamespace(connector_id=ADS)
    assert verify_field_assert(invoke_action=BUDGET_MOVE[0], result_data={}, request_params={}, ctx=ctx).verified is False
    assert reconcile_uncertain_write(ctx=ctx, invoke_action=BUDGET_MOVE[0], args={}).state == "unknown"


def ended(*crm):
    """A finished move by a run that read the CRM with these connections, as it is recorded."""
    db = FakeSupabaseDB(range_filters=True)
    db.tables["workflow_runs"] = [{"id": "run", "org_id": ORG, "status": "completed", "environment": "production", "environment_id": "env",
                                   "parameters": {"play": {"key": "marketing_to_sales_move_budget", "version": "1"}}, "definition_snapshot": {}}]
    db.tables["environments"] = [{"id": "env", "org_id": ORG, "name": "production", "is_active": True}]
    db.tables["connectors"] = [{"id": i, "org_id": ORG, "environment": "production", "status": "active", "deleted_at": None} for i in (ADS, CRM, CRM2)]
    reads = [{"success": True, "invoke_action": "hubspot.deals.search", "evidence_connector_id": c, "connector_used": c} for c in crm]
    write = {"success": True, "invoke_action": BUDGET_MOVE[0], "entity_id": MOVED, "measured_by": dict(NAMES), "connector_used": ADS}
    event = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="workflow", run_id="run", workflow_id="wf", metadata={"connector_output_refs": [*reads, write]})
    assert _record_play_actioned_result(db, event, "completed", (NOW - timedelta(days=28, hours=1)).isoformat())
    (row,) = [r for r in db.tables["intelligence_outcome_events"] if r["outcome_event"] == "play_business_result"]
    row["created_at"] = (NOW - timedelta(days=28, hours=1)).isoformat()
    return db, row


def count(monkeypatch, db, row, now_, before, *, at=NOW, answers_as=None):
    asked = []

    def read(ctx, action, params):
        asked.append((ctx.connector_id, action, params))
        return SimpleNamespace(success=True, connector_id=answers_as or ctx.connector_id, data={"total": before if len(asked) == 2 else now_, "results": []})

    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", read)
    settings = SimpleNamespace(outcome_learning_handler_enabled=False)
    told = measured.measure_actioned_row(db, ORG, row, reader=measured._default_reader(db, ORG, row, settings, {}), now=at)
    states = [r["metadata"]["verification_state"] for r in db.tables["intelligence_outcome_events"] if r["outcome_event"] == "play_business_result" and r is not row]
    return told, states, asked


@pytest.mark.parametrize("after, before, state", [(30, 20, ["VERIFIED SUCCESS"]), (20, 30, ["VERIFIED FAILURE"]), (20, 20, [])], ids=["more", "fewer", "as-many"])
def test_opportunities_are_counted_in_the_crm_the_run_read(monkeypatch, after, before, state):
    db, row = ended(CRM)
    assert row["connector_id"] == ADS  # What it was done with, and not what it is counted with.
    _, states, asked = count(monkeypatch, db, row, after, before)
    assert states == state
    assert [(c, a, p["connector_id"]) for c, a, p in asked] == [(CRM, "hubspot.deals.search", CRM)] * 2
    spans = [[f["filters"][2]["value"] for f in p["filter_groups"]] + [f["filters"][3]["value"] for f in p["filter_groups"]] for _, _, p in asked]
    assert [f["filters"][1]["value"] for f in asked[0][2]["filter_groups"]] == ["Brand", "Search", "11", "22"]
    four_weeks = 28 * 24 * 3600 * 1000
    assert {s[-1] - s[0] for s in spans} == {four_weeks} and spans[1][-1] == spans[0][0]  # As long as each other, one right after the other.


def test_it_waits_until_four_weeks_have_passed(monkeypatch):
    db, row = ended(CRM)
    told, states, asked = count(monkeypatch, db, row, 30, 20, at=NOW - timedelta(days=1))
    assert (told.pending, states, asked) == (1, [], [])


@pytest.mark.parametrize("how", ["no-crm-read", "two-crms-read", "crm-removed", "crm-off", "no-name", "answered-by-another"])
def test_without_that_crm_or_the_campaigns_names_nothing_is_concluded(monkeypatch, how):
    db, row = ended(*{"no-crm-read": (), "two-crms-read": (CRM, CRM2)}.get(how, (CRM,)))
    link = next(c for c in db.tables["connectors"] if c["id"] == CRM)
    if how == "crm-removed":
        link["deleted_at"] = NOW.isoformat()
    if how == "crm-off":
        link["status"] = "inactive"
    if how == "no-name":
        row["metadata"]["source_record_candidates"][0]["tokens"]["to_campaign"] = ""
    _, states, asked = count(monkeypatch, db, row, 30, 20, answers_as=CRM2 if how == "answered-by-another" else None)
    assert states == [] and bool(asked) is (how == "answered-by-another")


@pytest.mark.parametrize("ran_with", [ADS, None], ids=["known", "unknown"])
def test_a_result_is_tied_to_the_connection_the_run_used_and_not_one_the_app_names(monkeypatch, ran_with):
    """A Play started on its own used to record none, so none of its results could ever be measured."""
    monkeypatch.setattr(handlers, "_enforce_canvas_write_authority", lambda _ctx: None)
    monkeypatch.setattr(handlers, "_attach_step_verification", lambda _c, _a, _p, _r, snapshot: snapshot)
    monkeypatch.setattr(handlers, "_gate_sealed_arguments", lambda _c, _a, params: params)
    monkeypatch.setattr(handlers, "_invoke_canvas_registered_tool", lambda *_a, **_k: NormalizedResult(
        success=True, action=BUDGET_MOVE[0], connector_id=ran_with, data={"entity_id": MOVED, "measured_by": dict(NAMES), "connector_used": "what-the-app-says"}))
    step = handlers.StepContext(org_id=ORG, user_id="u", run_id="run", step_id="move", step_index=1, step_type="invoke_tool", step_outputs={}, is_dry_run=False, config={"action": BUDGET_MOVE[0], "params": ARGS},
                                parameters={}, settings=None, client=object(), environment_name="production")
    snapshot = handlers.InvokeToolHandler().execute(step)
    (ref,) = collect_connector_output_refs([{"step_type": "invoke_tool", "status": "completed", "output_snapshot": snapshot}])
    assert ref.get("connector_used") == ran_with and ref["measured_by"] == NAMES
    db = FakeSupabaseDB(range_filters=True)
    db.tables["workflow_runs"] = [{"id": "run", "org_id": ORG, "parameters": {"play": {"key": "marketing_to_sales_move_budget"}}, "definition_snapshot": {}}]
    done = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="workflow", run_id="run", workflow_id="wf", metadata={"connector_output_refs": [ref]})
    assert _record_play_actioned_result(db, done, "completed", NOW.isoformat())
    assert [r.get("connector_id") for r in db.tables["intelligence_outcome_events"]] == [ran_with]


def test_the_approver_is_shown_the_exact_change_and_what_was_read_decides_it():
    play = next(p for p in PLAYS if p["key"] == "marketing_to_sales_move_budget")
    nodes, edges = definition_to_builder_nodes({"schema_version": "2025.1", "steps": play["workflow_steps"]})
    graph = build_execution_graph(nodes, edges)
    gate = next(s["id"] for s in play["workflow_steps"] if s["type"] == "approval")
    started = {"FROM_CAMPAIGN_ID": "11", "TO_CAMPAIGN_ID": "22", "DAILY_AMOUNT": 14.5}
    (write,) = proposed_writes(graph, edges, gate, {"read-budgets": {**ARGS, "summary": "..."}}, started)
    assert (write["invoke_action"], write["arguments"]) == (BUDGET_MOVE[0], ARGS) and write["fingerprint"]
    assert proposed_writes(graph, edges, gate, {"read-budgets": {}}, {**started, **ARGS}) == []  # Nothing read, nothing to approve.


def test_a_play_is_not_installed_without_an_app_its_own_steps_need():
    needs = {a.config["key"]: {c["connectorType"]: c["required"] for c in a.required_connectors} for a in outcome_pack_play_assets()}
    assert needs["marketing_to_sales_move_budget"] == {"hubspot": True, "google_ads": True}
    assert needs["renewals_follow_up"] == {"stripe": True, "hubspot": True}
    assert needs["deliveries_plan_earlier"] == {"odoo": True}
    assert all(apps == {"hubspot": True} for key, apps in needs.items() if not needs_briefing(key))
