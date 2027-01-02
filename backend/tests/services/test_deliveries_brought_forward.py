"""A delivery planned for its promised date from the briefing: what is asked for, what is refused, and how the order system says it went. All made up."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.connectors import odoo
from app.outcome_packs.manifests.customer_success import PLAYS
from app.outcome_packs.registry import plays_for_metric
from app.services import odoo_tools, sealed_read_execution
from app.services import play_outcome_measurement as measured
from app.services import recommendation_heuristics_service as heuristics
from app.services.briefing_run_inputs import ALREADY_STARTED, BriefingOptionUnavailable, briefing_run_inputs, needs_briefing, start_id, with_ways_to_start
from app.services.connector_output_refs import extract_step_output_ref
from app.services.execution_outcome import ExecutionOutcomeEvent, _record_play_actioned_result
from app.services.gate_write_seal import proposed_writes
from app.services.late_deliveries import PLAN_PLAY
from app.services.outcome_reconciliation import reconcile_uncertain_write
from app.services.outcome_verification import verify_sealed_write_readback
from app.services.tool_types import ToolValidationError
from app.workflows.builder_sync import definition_to_builder_nodes
from app.workflows.graph_model import build_execution_graph
from tests.services.fake_supabase_db import FakeSupabaseDB

ORG, LINK, OTHER = "00000000-0000-4000-8000-00000000c0de", "00000000-0000-4000-8000-0000000000d1", "00000000-0000-4000-8000-0000000000d2"
NOW = datetime(2027, 1, 2, 12, tzinfo=UTC)
APPS = [{"id": LINK, "type": "odoo", "vendor": "odoo", "status": "active"}]
GOODS = "2 of Desk, 1 of Lamp"


def order(n, days=9, *, bring=True, connector=LINK, **more):
    due = (NOW + timedelta(days=days)).isoformat()
    return {"id": str(n), "connector": connector, "name": f"S{n}", "due": due, "reasons": ["planned_late"],
            **({"bring": {"delivery": f"{n}0", "planned": (NOW + timedelta(days=days + 4)).isoformat(), "goods": GOODS, "ordered": "3"}} if bring else {}), **more}


def saved(key, *due, days=0, first="plan_earlier", advice_only=False):
    made = (NOW - timedelta(days=days)).isoformat()
    return {"id": key, "org_id": ORG, "status": "completed", "created_at": made, "results": {"briefing": {
        "generated_at": made, "coverage": {"areas": [{"area": "operations", "label": "Operations", "state": "read", "apps": [{"connector": LINK, "app": "odoo", "label": "Odoo", "state": "read"}]}]},
        "metrics": [], "findings": [], "recommendations": [], "limits": [],
        "deliveries": {"first": first, "due": list(due), "options": [{"play_key": PLAN_PLAY, "kind": "plan_earlier", "advice_only": advice_only}], "apps": ["odoo"], "text": []}}}}


def company(*sweeps, runs=()):
    db = FakeSupabaseDB(range_filters=True)
    db.tables["intelligence_overview_sweeps"] = list(sweeps)
    db.tables["workflow_runs"] = [{"id": f"r{n}", "org_id": ORG, "status": status, "created_at": (NOW - timedelta(days=9)).isoformat(),
                                   "parameters": {"play": {"key": PLAN_PLAY}, "ORDER_ID": one["id"], "PROMISED_AT": one["due"], "ORDER_CONNECTION": one["connector"]}} for n, (status, one) in enumerate(runs)]
    return db


@pytest.fixture(autouse=True)
def linked(monkeypatch):
    def now_linked(apps): monkeypatch.setattr(heuristics, "load_connected_connectors", lambda _c, _o, unread: apps)

    now_linked(APPS)
    return now_linked


def inputs(db, item=f"{LINK}:1", key="b2", org=ORG): return briefing_run_inputs(db, org, key, PLAN_PLAY, item=item, now=NOW)


def test_everything_sent_comes_from_the_saved_briefing():
    one = order(1)
    assert inputs(company(saved("b2", order(2), one))) == {"ORDER_ID": "1", "DELIVERY_ID": "10", "ORDER_CONNECTION": LINK, "PROMISED_AT": one["due"], "PLANNED_AT": one["bring"]["planned"], "PLAN_FOR": one["due"], "GOODS": GOODS, "ORDERED": "3"}
    assert inputs(company(saved("b2", one, first="send_first")))["ORDER_ID"] == "1"


@pytest.mark.parametrize("sweeps, item, key, org, apps", [
    ([saved("b2", order(1))], f"{LINK}:2", "b2", ORG, APPS), ([saved("b2", order(1))], "1", "b2", ORG, APPS), ([saved("b2", order(1))], None, "b2", ORG, APPS),
    ([saved("b1", order(1), days=2), saved("b2", order(2))], f"{LINK}:1", "b1", ORG, APPS), ([saved("b2", order(1))], f"{LINK}:1", "b2", "00000000-0000-4000-8000-0000000000ff", APPS),
    ([saved("b2", order(1, 19), days=8)], f"{LINK}:1", "b2", ORG, APPS), ([saved("b2", order(1), first="no_change")], f"{LINK}:1", "b2", ORG, APPS),
    ([saved("b2", order(1), advice_only=True)], f"{LINK}:1", "b2", ORG, APPS), ([saved("b2", order(1, bring=False))], f"{LINK}:1", "b2", ORG, APPS),
    ([saved("b2", order(1, 0.5))], f"{LINK}:1", "b2", ORG, APPS), ([saved("b2", order(1))], f"{LINK}:1", "b2", ORG, []),
], ids=["not-listed", "which-account", "none-named", "an-older-one", "not-theirs", "a-week-old", "better-left-alone", "advice-only", "not-ready", "too-late", "app-removed"])
def test_what_the_latest_briefing_does_not_offer_is_not_started(linked, sweeps, item, key, org, apps):
    linked(apps)
    with pytest.raises(BriefingOptionUnavailable):
        inputs(company(*sweeps), item, key, org)


@pytest.mark.parametrize("status, of, said", [
    ("pending_approval", order(1), "already waiting for approval"), ("pending_approval", order(2), "after it"), ("running", order(2), "after it"), ("completed", order(1), "already asked for"),
    ("failed", order(1), None), ("completed", order(2), None), ("completed", order(1, -300), None), ("completed", order(1, connector=OTHER), None)],
    ids=["waiting", "another-waiting", "another-under-way", "done", "refused", "another-order", "another-promise", "another-account"])
def test_one_promise_is_brought_forward_once(status, of, said):
    db = company(saved("b2", order(1)), runs=[(status, of)])
    if said is None:
        assert inputs(db)["ORDER_ID"] == "1"
    else:
        with pytest.raises(BriefingOptionUnavailable, match=said):
            inputs(db)


def test_the_briefing_offers_the_next_order_not_asked_for_yet(monkeypatch):
    monkeypatch.setattr("app.services.briefing_run_inputs.datetime", type("Then", (datetime,), {"now": classmethod(lambda cls, tz=None: NOW)}))
    made = saved("b2", order(1, 0.5), order(2), order(3))

    def offered(db):
        shown = {**made["results"]["briefing"], "sweep_id": "b2", "recommendations": [{"id": "odoo:orders_at_risk"}, {"id": "odoo:other"}]}
        ours, other = with_ways_to_start(db, ORG, shown)["recommendations"]
        assert "start" not in other
        return ours.get("start")

    db = company(made)
    assert offered(db) is None  # Neither set up nor listed.
    db.tables["marketplace_assets"] = [{"slug": f"customer-success-play-{PLAN_PLAY}", "status": "published", "visibility": "public"}]
    assert offered(db) == {"listing": f"customer-success-play-{PLAN_PLAY}"}
    db.tables["play_installations"] = [{"id": "i", "org_id": ORG, "environment_name": "production", "play_key": PLAN_PLAY, "status": "active"}]
    assert offered(db) == {"play": PLAN_PLAY, "item": f"{LINK}:2", "about": "S2"}
    db.tables["play_runs"] = [{"id": start_id(ORG, "b2", PLAN_PLAY, f"{LINK}:2"), "org_id": ORG, "status": "running", "workflow_run_ids": ["r"]}]
    assert offered(db)["about"] == "S3" and ALREADY_STARTED
    db.tables["workflow_runs"] = [{"id": "r", "org_id": ORG, "status": "pending_approval", "created_at": NOW.isoformat(), "parameters": {"play": {"key": PLAN_PLAY}, "ORDER_ID": "2", "PROMISED_AT": order(2)["due"], "ORDER_CONNECTION": LINK}}]
    assert offered(db) == {"waiting": "Another order's earlier date is waiting for approval. One for S3 can be asked for after it."}


def test_a_goal_does_not_plan_a_play_it_could_not_start():
    assert needs_briefing(PLAN_PLAY) and plays_for_metric("deliveries_brought_forward") == []


def at(days): return (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0)
def said(when): return when.strftime("%Y-%m-%d %H:%M:%S")


@pytest.fixture
def warehouse(monkeypatch):
    """A made-up Odoo with one order, its delivery and what is in it. What is asked of it is kept."""
    due, planned = at(9), at(13)
    held = {"due": due, "planned": planned, "asked": [], "answer": True,
            "sale.order": {"id": 1, "name": "S1", "partner_id": [5, "Birch"], "amount_total": 100, "currency_id": [1, "USD"], "state": "sale", "date_order": said(at(-5)), "commitment_date": said(due), "picking_ids": [10]},
            "sale.order.line": {"id": 3, "order_id": [1, "S1"], "product_id": [1, "Desk"], "product_uom_qty": 2, "qty_delivered": 0},
            "stock.picking": {"id": 10, "name": "OUT10", "state": "assigned", "scheduled_date": said(planned), "date_done": False, "location_id": [8, "Stock"], "picking_type_code": "outgoing", "priority": "0"},
            "stock.move": {"id": 20, "picking_id": [10, "OUT10"], "product_id": [1, "Desk"], "product_uom_qty": 2, "product_uom": [1, "Units"], "state": "assigned"}}

    def answer(_base, _database, _uid, _key, model, verb, args, kwargs=None):
        held["asked"].append((model, verb, args))
        if verb == "write":
            if held["answer"] is True:
                held[model].update(args[1])
            return held["answer"]
        if model == "sale.order" and any(c == ["id", "=", 1] for c in args[0]) is False:
            return []
        return [dict(held[model])]

    monkeypatch.setattr(odoo, "execute_kw", answer)
    monkeypatch.setattr(odoo_tools, "_odoo_session", lambda *_: (LINK, "https://x.odoo.test", "db", 7, "key"))
    return held


def run(action, **params): return odoo_tools.ODOO_TOOL_EXECUTORS[action](SimpleNamespace(), params)


def plan(held, **more): return {"order_id": "1", "delivery_id": "10", "promised_at": held["due"].isoformat(), "planned_at": held["planned"].isoformat(), "plan_for": held["due"].isoformat(), "goods": "2 Units of Desk", "ordered": "2", **more}


def writes(held): return [a for a in held["asked"] if a[1] == "write"]


def test_one_change_to_one_delivery_as_it_was_approved(warehouse):
    told = run("odoo.deliveries.check_plan", **plan(warehouse)).data
    assert told["records"] == [{"id": "10"}] and told["order_name"] == "S1" and {k: told[k] for k in plan(warehouse)} == plan(warehouse) and told["connector_id"] == LINK and not writes(warehouse)
    made = run("odoo.deliveries.plan_earlier", **plan(warehouse)).data
    assert writes(warehouse) == [("stock.picking", "write", [[10], {"scheduled_date": said(warehouse["due"]), "priority": "1"}])]
    assert made["delivery_id"] == "10" and made["measured_by"] == {"order": f"1:{warehouse['due']:%Y-%m-%d}", "order_id": "1", "due_at": warehouse["due"].isoformat(), "ordered": "2"}
    with pytest.raises(ToolValidationError):  # It's planned for that date now, so there is nothing left to change.
        run("odoo.deliveries.plan_earlier", **plan(warehouse))
    assert len(writes(warehouse)) == 1


@pytest.mark.parametrize("model, change", [
    ("sale.order", {"commitment_date": said(at(20))}), ("sale.order", {"state": "cancel"}), ("stock.picking", {"scheduled_date": said(at(15))}), ("stock.picking", {"state": "done", "date_done": said(at(0))}),
    ("stock.picking", {"state": "confirmed"}), ("stock.picking", {"id": 11}), ("stock.move", {"product_uom_qty": 1}), ("sale.order.line", {"product_uom_qty": 1}), ("sale.order.line", {"product_uom_qty": 5}), ("sale.order.line", {"product_id": [2, "Lamp"]}), ("stock.move", {"product_uom": [2, "Dozens"]}), ("stock.move", {"state": "confirmed"}), ("sale.order", {"id": 2}),
], ids=["promise-moved", "cancelled", "planned-anew", "already-gone", "not-ready", "another-delivery", "fewer", "fewer-ordered", "more-ordered", "another-product-ordered", "another-unit", "stock-taken", "another-order"])
def test_what_changed_since_is_refused_before_anything_is_sent(warehouse, model, change):
    warehouse[model].update(change)
    told = run("odoo.deliveries.check_plan", **plan(warehouse)).data
    assert told["records"] == [] and told["order_name"] is None
    with pytest.raises(ToolValidationError, match="Nothing was changed") as refused:
        odoo_tools.refuse_a_plan_that_changed(SimpleNamespace(), "odoo.deliveries.plan_earlier", plan(warehouse))
    assert refused.value.code == "changed_since_approval"
    with pytest.raises(ToolValidationError, match="Nothing was changed"):
        run("odoo.deliveries.plan_earlier", **plan(warehouse))
    assert not writes(warehouse) and odoo_tools.refuse_a_plan_that_changed(SimpleNamespace(), "odoo.partners.update", {}) is None


@pytest.mark.parametrize("bad", [{"order_id": "1 or 2"}, {"order_id": ""}, {"delivery_id": "²"}, {"goods": " "}, {"ordered": ""}, {"promised_at": "soon"}, {"planned_at": None}, {"plan_for": at(-1).isoformat()}, {"plan_for": at(10).isoformat()}])
def test_a_plan_that_says_too_little_or_goes_past_the_promise_is_refused(warehouse, bad):
    for action in ("odoo.deliveries.check_plan", "odoo.deliveries.plan_earlier"):
        with pytest.raises(ToolValidationError):
            run(action, **plan(warehouse, **bad))
    assert not writes(warehouse)


def test_an_answer_that_does_not_confirm_the_change_is_no_success(warehouse):
    warehouse["answer"] = False
    with pytest.raises(ToolValidationError, match="didn't say that delivery 10 was changed"):
        run("odoo.deliveries.plan_earlier", **plan(warehouse))


def test_the_approver_is_shown_the_exact_change(warehouse):
    play = next(p for p in PLAYS if p["key"] == PLAN_PLAY)
    nodes, edges = definition_to_builder_nodes({"schema_version": "2025.1", "steps": play["workflow_steps"]})
    graph, gate = build_execution_graph(nodes, edges), next(s["id"] for s in play["workflow_steps"] if s["type"] == "approval")
    told = run("odoo.deliveries.check_plan", **plan(warehouse)).data
    (write,) = proposed_writes(graph, edges, gate, {"check-plan": told}, {})
    assert write["invoke_action"] == "odoo.deliveries.plan_earlier" and {k: write["arguments"][k] for k in (*plan(warehouse), "connector_id")} == {**plan(warehouse), "connector_id": LINK}
    assert proposed_writes(graph, edges, gate, {"check-plan": {}}, {}) == []


@pytest.mark.parametrize("change, done", [({}, True), ({"scheduled_date": said(at(13))}, False), ({"priority": "0"}, False), ({"scheduled_date": False}, False), ({"id": 11}, False)], ids=["as-approved", "another-date", "not-urgent", "no-date", "another-delivery"])
def test_it_is_confirmed_by_reading_that_delivery_back(warehouse, monkeypatch, change, done):
    sealed = {**plan(warehouse), "connector_id": LINK}
    run("odoo.deliveries.plan_earlier", **sealed)
    warehouse["stock.picking"].update(change)
    asked = []

    def read(ctx, action, params):
        asked.append((ctx.connector_id, action))
        return SimpleNamespace(success=False, data=None) if len(asked) == 1 else run(action, **params)

    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", read)
    monkeypatch.setattr("app.services.field_assert_verify.time.sleep", lambda _s: None)
    ctx = SimpleNamespace(connector_id=LINK)
    told = verify_sealed_write_readback(ctx=ctx, invoke_action="odoo.deliveries.plan_earlier", sealed_args=sealed, result_data={"delivery_id": "10"})
    assert told.verified is done and (told.as_dict().get("effect") == "updated") is done and set(asked) == {(LINK, "odoo.deliveries.get")}
    # Interrupted before the answer came: settled by the same read, never by sending it again, and never told as not done.
    again = reconcile_uncertain_write(ctx=ctx, invoke_action="odoo.deliveries.plan_earlier", args=sealed, confirm_sealed_values=True)
    assert again.state == ("applied" if done else "unknown") and len(writes(warehouse)) == 1
    assert reconcile_uncertain_write(ctx=ctx, invoke_action="odoo.deliveries.plan_earlier", args={**sealed, "connector_id": OTHER}, confirm_sealed_values=True).state == "unknown"


@pytest.mark.parametrize("state, left, sent, promised, due, changed, went", [
    ("done", 2, -11, -10, -10, -12, "in_time"), ("done", 2, -5, -10, -10, -12, "late"), ("done", 2, -5, 20, -10, -12, "late"), ("done", 1, -11, -10, -10, -12, "part"), ("assigned", 0, None, 5, 5, -1, "pending"),
    ("assigned", 0, None, -3, -3, -5, "late"), ("cancel", 0, None, -3, -3, -5, "cancelled"), ("done", 2, -11, -10, -10, -9, "after_due"),
], ids=["in-time", "late", "promise-moved-since", "a-part", "not-yet", "never-sent", "cancelled", "changed-too-late"])
def test_how_it_went_is_read_by_the_date_promised_then(warehouse, state, left, sent, promised, due, changed, went):
    warehouse["sale.order"]["commitment_date"] = said(at(promised))
    warehouse["sale.order.line"]["qty_delivered"] = left
    warehouse["stock.picking"].update(state=state, date_done=said(at(sent)) if sent is not None else False)
    assert run("odoo.sales.orders.sent_in_time", order_id="1", due_at=at(due).isoformat(), changed_at=at(changed).isoformat()).data["order"]["state"] == went
    assert run("odoo.sales.orders.sent_in_time", order_id="7", due_at=at(due).isoformat()).data["order"]["state"] == "unknown" and not writes(warehouse)


def test_less_than_was_ordered_then_is_not_in_time(warehouse):
    run("odoo.deliveries.plan_earlier", **plan(warehouse))
    warehouse["sale.order"]["commitment_date"] = said(at(-10))
    warehouse["sale.order.line"].update(product_uom_qty=1, qty_delivered=1)
    warehouse["stock.picking"].update(state="done", date_done=said(at(-11)))
    went = lambda **more: run("odoo.sales.orders.sent_in_time", order_id="1", due_at=at(-10).isoformat(), changed_at=at(-12).isoformat(), **more).data["order"]["state"]  # noqa: E731
    assert (went(ordered="2"), went(ordered="1"), went()) == ("unknown", "in_time", "in_time")
    with pytest.raises(ToolValidationError):
        went(ordered="two")


@pytest.mark.parametrize("state, verdict", [("in_time", ["VERIFIED SUCCESS"]), ("late", ["VERIFIED FAILURE"]), ("part", ["VERIFIED FAILURE"]), ("pending", []), ("unknown", []), ("cancelled", []), ("after_due", [])])
def test_the_result_is_the_order_itself_read_where_it_was_changed(monkeypatch, state, verdict):
    due, when, db = NOW - timedelta(days=5), (NOW - timedelta(days=12)).isoformat(), FakeSupabaseDB(range_filters=True)
    db.tables["workflow_runs"] = [{"id": "run", "org_id": ORG, "status": "completed", "environment": "production", "environment_id": "env", "parameters": {"play": {"key": PLAN_PLAY, "version": "1"}}, "definition_snapshot": {}}]
    db.tables["environments"] = [{"id": "env", "org_id": ORG, "name": "production", "is_active": True}]
    db.tables["connectors"] = [{"id": LINK, "org_id": ORG, "environment": "production", "status": "active", "deleted_at": None}]
    write = extract_step_output_ref({"success": True, "invoke_action": "odoo.deliveries.plan_earlier", "connector_used": LINK, "connector_id": LINK, "delivery_id": "10",
                                     "measured_by": {"order": f"1:{due:%Y-%m-%d}", "order_id": "1", "due_at": due.isoformat(), "ordered": "2"}})
    event = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="workflow", run_id="run", workflow_id="wf", metadata={"connector_output_refs": [write]})
    assert _record_play_actioned_result(db, event, "completed", when)
    (row,) = [r for r in db.tables["intelligence_outcome_events"] if r["outcome_event"] == "play_business_result"]
    row["created_at"], asked = when, []
    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", lambda ctx, action, params: asked.append((ctx.connector_id, action, params)) or SimpleNamespace(success=True, connector_id=ctx.connector_id, data={"order": {"state": state}}))
    for _ in range(2):  # Looked at again, it isn't counted again.
        measured.measure_actioned_row(db, ORG, row, reader=measured._default_reader(db, ORG, row, SimpleNamespace(outcome_learning_handler_enabled=False), {}), now=NOW)
    assert [r["metadata"]["verification_state"] for r in db.tables["intelligence_outcome_events"] if r["outcome_event"] == "play_business_result" and r is not row] == verdict
    link, action, params = asked[0]
    assert (link, action, params["order_id"], params["due_at"], params["ordered"]) == (LINK, "odoo.sales.orders.sent_in_time", "1", due.isoformat(), "2") and params["changed_at"].startswith((NOW - timedelta(days=12)).date().isoformat())
