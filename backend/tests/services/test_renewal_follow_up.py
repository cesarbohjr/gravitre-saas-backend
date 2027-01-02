"""A renewal followed up from the briefing: what is asked for, who gets it, and how billing says it turned out. All made up."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.outcome_packs.manifests.customer_success import PLAYS
from app.outcome_packs.registry import plays_for_metric
from app.services import intelligence_overview_sweep_worker as worker
from app.services import play_outcome_measurement as measured
from app.services import recommendation_heuristics_service as heuristics
from app.services import sealed_read_execution, tool_service
from app.services.briefing_run_inputs import ALREADY_STARTED, BriefingOptionUnavailable, briefing_run_inputs, needs_briefing, start_id, with_ways_to_start
from app.services.business_assessment import without_removed_apps
from app.services.execution_outcome import ExecutionOutcomeEvent, _record_play_actioned_result
from app.services.gate_write_seal import proposed_writes
from app.services.outcome_reconciliation import reconcile_uncertain_write
from app.services.outcome_verification import verify_sealed_write_readback
from app.services.renewals import FOLLOW_UP_PLAY, one_renewal
from app.services.tool_types import ToolValidationError
from app.workflows.builder_sync import definition_to_builder_nodes
from app.workflows.graph_model import build_execution_graph
from tests.services.fake_supabase_db import FakeSupabaseDB
from tests.services.test_business_assessment import NOW as THEN
from tests.services.test_renewals import LINKED, at, bill, look, plan

ORG, NOW = "00000000-0000-4000-8000-00000000c0de", datetime(2027, 1, 2, 12, tzinfo=UTC)
BILLING, CRM, CRM2 = ("00000000-0000-4000-8000-0000000000a1", "00000000-0000-4000-8000-0000000000c1", "00000000-0000-4000-8000-0000000000c2")
APPS = [{"id": BILLING, "type": "stripe", "vendor": "stripe", "status": "active"}, {"id": CRM, "type": "hubspot", "vendor": "hubspot", "status": "active"}]


def customer(name, days, *, reasons=("unpaid",), owner=True, plans=1, **more):
    due = (NOW + timedelta(days=days)).isoformat()
    return {"id": f"cus_{name}", "name": name, "connector": BILLING, "due": due, "amount": 500.0, "currency": "USD", "reasons": list(reasons),
            "plans": [{"id": f"sub_{name}{'' if not n else n}", "due": due} for n in range(plans)], "company": {"id": "9", "connector": CRM, "name": name, "owner": owner}, **more}


def saved(key, *due, days=0, first="follow_up", advice_only=False):
    made = (NOW - timedelta(days=days)).isoformat()
    return {"id": key, "org_id": ORG, "status": "completed", "created_at": made, "results": {"briefing": {
        "generated_at": made, "coverage": {"areas": [{"area": "customers", "state": "read", "apps": [{"connector": c["id"], "app": c["vendor"], "label": c["vendor"], "state": "read"} for c in APPS]}]},
        "metrics": [], "findings": [], "recommendations": [], "limits": [],
        "renewals": {"first": first, "due": list(due), "options": [{"id": FOLLOW_UP_PLAY, "play_key": FOLLOW_UP_PLAY, "kind": "follow_up", "advice_only": advice_only}], "apps": ["stripe"], "text": []}}}}


def company(*sweeps, runs=()):
    db = FakeSupabaseDB(range_filters=True)
    db.tables["intelligence_overview_sweeps"] = list(sweeps)
    db.tables["workflow_runs"] = [{"id": f"r{n}", "org_id": ORG, "status": status, "created_at": (NOW - timedelta(days=9)).isoformat(),
                                   "parameters": {"play": {"key": FOLLOW_UP_PLAY}, "SUBSCRIPTION_ID": sub, "RENEWAL_DUE": due}} for n, (status, sub, due) in enumerate(runs)]
    return db


@pytest.fixture(autouse=True)
def linked(monkeypatch):
    def now_linked(apps):
        monkeypatch.setattr(heuristics, "load_connected_connectors", lambda _c, _o, unread: apps)

    now_linked(APPS)
    return now_linked


def inputs(db, item="sub_Birch", key="b2", org=ORG):
    return briefing_run_inputs(db, org, key, FOLLOW_UP_PLAY, item=item, now=NOW)


def test_everything_sent_comes_from_the_saved_briefing():
    birch = customer("Birch", 9, reasons=("unpaid", "waiting"))
    assert inputs(company(saved("b2", customer("Ash <b>", 3), birch))) == {
        "SUBSCRIPTION_ID": "sub_Birch", "RENEWAL_DUE": birch["due"], "BILLING_CONNECTION": BILLING, "COMPANY_ID": "9", "CRM_CONNECTION": CRM,
        "TASK_SUBJECT": "Renewal follow-up: Birch, due January 11", "TASK_DUE": "2027-01-04T12:00:00Z",
        "TASK_BODY": "Birch's plan in billing is due to renew on January 11, 2027 ($500). It has an overdue invoice or a failed payment. They have had a support ticket open for over a week. "
                     "Look at the account and talk to them before that date. Company in HubSpot: Birch. Asked for from the Gravitre business briefing of January 2, which is as of that day."}
    early = inputs(company(saved("b2", customer("Ash <b>", 3))), "sub_Ash <b>")
    assert early["TASK_DUE"] == "2027-01-03T12:00:00Z" and "Ash &lt;b&gt;'s plan" in early["TASK_BODY"] and early["TASK_SUBJECT"].startswith("Renewal follow-up: Ash <b>,")
    assert "($" not in inputs(company(saved("b2", customer("Birch", 9, amount=None))))["TASK_BODY"]


@pytest.mark.parametrize("sweeps, item, key, org, apps", [
    ([saved("b2", customer("Birch", 9))], "sub_Other", "b2", ORG, APPS),
    ([saved("b2", customer("Birch", 9))], None, "b2", ORG, APPS),
    ([saved("b1", customer("Birch", 9), days=2), saved("b2", customer("Elm", 9))], "sub_Birch", "b1", ORG, APPS),
    ([saved("b2", customer("Birch", 9))], "sub_Birch", "b2", "00000000-0000-4000-8000-0000000000ff", APPS),
    ([saved("b2", customer("Birch", 19), days=8)], "sub_Birch", "b2", ORG, APPS),
    ([saved("b2", customer("Birch", 9), first="no_change")], "sub_Birch", "b2", ORG, APPS),
    ([saved("b2", customer("Birch", 9), advice_only=True)], "sub_Birch", "b2", ORG, APPS),
    ([saved("b2", customer("Birch", 9, reasons=()))], "sub_Birch", "b2", ORG, APPS),
    ([saved("b2", customer("Birch", 9, owner=False))], "sub_Birch", "b2", ORG, APPS),
    ([saved("b2", customer("Birch", 9, company=None))], "sub_Birch", "b2", ORG, APPS),
    ([saved("b2", customer("Birch", 9, plans=2))], "sub_Birch", "b2", ORG, APPS),
    ([saved("b2", customer("Birch", 9))], "sub_Birch", "b2", ORG, APPS[:1]),
    ([saved("b2", customer("Birch", 9))], "sub_Birch", "b2", ORG, APPS[1:]),
    ([saved("b2", customer("Birch", 0.5))], "sub_Birch", "b2", ORG, APPS),
], ids=["not-listed", "none-named", "an-older-one", "not-theirs", "a-week-old", "better-left-alone", "advice-only", "nothing-in-the-way", "no-owner", "no-company", "two-plans", "crm-removed", "billing-removed", "too-late"])
def test_what_the_latest_briefing_does_not_offer_is_not_started(linked, sweeps, item, key, org, apps):
    linked(apps)
    with pytest.raises(BriefingOptionUnavailable):
        inputs(company(*sweeps), item, key, org)


def test_it_can_still_be_asked_for_when_something_that_cannot_be_started_comes_first():
    assert inputs(company(saved("b2", customer("Birch", 9), first="outreach")))["SUBSCRIPTION_ID"] == "sub_Birch"


@pytest.mark.parametrize("status, sub, moved, said", [
    ("pending_approval", "sub_Birch", 0, "already waiting for approval"), ("pending_approval", "sub_Elm", 0, "after it"), ("running", "sub_Elm", 0, "after it"), ("completed", "sub_Birch", 0, "already asked for"), ("verification_inconclusive", "sub_Birch", 0, "already asked for"),
    ("failed", "sub_Birch", 0, None), ("cancelled", "sub_Birch", 0, None), ("completed", "sub_Elm", 0, None), ("completed", "sub_Birch", -365, None),
], ids=["waiting", "another-waiting", "another-under-way", "done", "perhaps-done", "refused", "cancelled", "another-customer", "last-year"])
def test_one_renewal_is_followed_up_once(status, sub, moved, said):
    birch = customer("Birch", 9)
    db = company(saved("b2", birch), runs=[(status, sub, (NOW + timedelta(days=9 + moved)).isoformat())])
    if said is None:
        assert inputs(db)["SUBSCRIPTION_ID"] == "sub_Birch"
    else:
        with pytest.raises(BriefingOptionUnavailable, match=said):
            inputs(db)


@pytest.mark.parametrize("sent, org, again", [("2027-01-02T10:00:00Z", ORG, False), (None, ORG, True), ("2027-01-02T10:00:00Z", "another", True)], ids=["sent", "not-sent", "not-theirs"])
def test_a_change_that_was_sent_counts_though_its_step_was_saved_as_failed(sent, org, again):
    birch = customer("Birch", 9)
    db = company(saved("b2", birch), runs=[("failed", "sub_Birch", birch["due"])])
    db.tables["workflow_steps"] = [{"org_id": ORG, "run_id": "r0", "step_index": n, "step_type": kind, "status": state, "error_code": code, "is_retryable": False} for n, (kind, state, code) in enumerate([("approval", "completed", None), ("invoke_tool", "failed", "step_failed")])]
    db.tables["write_invoke_idempotency"] = [{"org_id": org, "authority_run_id": "r0", "status": "completed", "dispatch_committed_at": sent}]
    if again:
        assert inputs(db)["SUBSCRIPTION_ID"] == "sub_Birch"
    else:
        with pytest.raises(BriefingOptionUnavailable, match="already asked for"):
            inputs(db)


@pytest.mark.parametrize("status, steps, again", [
    ("cancelled", [("invoke_tool", "completed"), ("approval", "pending"), ("invoke_tool", "pending")], True), ("failed", [("invoke_tool", "completed"), ("approval", "failed"), ("invoke_tool", "pending")], True),
    ("failed", [("invoke_tool", "failed"), ("approval", "pending"), ("invoke_tool", "pending")], True), ("failed", [("invoke_tool", "completed"), ("approval", "completed"), ("invoke_tool", "failed")], True),
    ("cancelled", [("invoke_tool", "completed"), ("approval", "completed"), ("invoke_tool", "running")], False), ("cancelled", [("invoke_tool", "completed"), ("approval", "completed"), ("invoke_tool", "completed")], False),
    ("failed", [("invoke_tool", "completed"), ("approval", "completed"), ("invoke_tool", "completed")], False), ("failed", [("invoke_tool", "completed"), ("approval", "completed"), ("invoke_tool", "failed", "OUTCOME_UNCERTAIN")], False),
    ("failed", [("invoke_tool", "completed"), ("approval", "completed"), ("invoke_tool", "failed", "interrupted")], False), ("failed", [("invoke_tool", "completed")], False),
], ids=["cancelled-while-waiting", "rejected", "stopped-before", "app-said-no", "cancelled-while-sending", "cancelled-after", "crashed-after", "not-known", "cut-off", "cannot-tell"])
def test_a_stopped_run_is_asked_for_again_only_if_it_had_sent_nothing(status, steps, again):
    birch = customer("Birch", 9)
    db = company(saved("b2", birch), runs=[(status, "sub_Birch", birch["due"])])
    db.tables["workflow_steps"] = [{"org_id": ORG, "run_id": "r0", "step_index": n, "step_type": s[0], "status": s[1], "error_code": s[2] if len(s) > 2 else None, "is_retryable": False} for n, s in enumerate(steps)]
    if again:
        assert inputs(db)["SUBSCRIPTION_ID"] == "sub_Birch"
    else:
        with pytest.raises(BriefingOptionUnavailable, match="already asked for"):
            inputs(db)


def test_the_briefing_offers_the_next_customer_who_was_not_followed_up_yet(monkeypatch):
    monkeypatch.setitem(globals(), "NOW", datetime.now(UTC))
    mine = {"org_id": ORG, "environment_name": "production", "play_key": FOLLOW_UP_PLAY, "status": "ready", "id": "i"}
    listing = {"slug": f"customer-success-play-{FOLLOW_UP_PLAY}", "status": "published", "visibility": "public"}
    birch, elm = customer("Birch", 9), customer("Elm", 12)

    def start(*due, runs=(), days=0, **rows):
        db = company(saved("b2", *due, days=days), runs=runs)
        db.tables.update(rows)
        shown = {"sweep_id": "b2", **db.tables["intelligence_overview_sweeps"][0]["results"]["briefing"], "recommendations": [{"id": "stripe:renewals_at_risk", "goal": None}, {"id": "stripe:overdue"}]}
        first, other = with_ways_to_start(db, ORG, shown)["recommendations"]
        assert "start" not in other
        return first.get("start")

    asked = ("completed", "sub_Birch", birch["due"])
    begun = {"id": start_id(ORG, "b2", FOLLOW_UP_PLAY, "sub_Birch"), "org_id": ORG, "status": "awaiting_approval", "workflow_run_ids": ["r"]}
    assert start(birch, elm, play_installations=[mine]) == {"play": FOLLOW_UP_PLAY, "item": "sub_Birch", "about": "Birch"}
    assert start(birch, elm, runs=[asked], play_installations=[mine]) == start(birch, elm, play_runs=[begun], play_installations=[mine]) == {"play": FOLLOW_UP_PLAY, "item": "sub_Elm", "about": "Elm"}
    for state, told in (("pending_approval", "Another follow-up is waiting for approval"), ("running", "Another follow-up has not finished yet")):  # Until then the workflow takes no other.
        assert start(birch, elm, runs=[(state, "sub_Birch", birch["due"])], play_installations=[mine]) == {"waiting": f"{told}. One with Elm can be asked for after it."}
    assert start(birch, elm, runs=[("awaiting_approval", "sub_Birch", birch["due"])], play_installations=[mine])["item"] == "sub_Elm"
    assert "already asked for" in start(birch, runs=[asked], play_installations=[mine])["waiting"]
    assert start(birch, play_runs=[begun], play_installations=[mine]) == {"waiting": ALREADY_STARTED}
    # Birch's ended without a task and Elm's was made: a newer briefing can offer Birch's again.
    left = start(birch, elm, runs=[("completed", "sub_Elm", elm["due"])], play_runs=[begun], play_installations=[mine])["waiting"]
    assert left.startswith("A follow-up was already asked for") and left.endswith("Refresh the briefing to ask again for one that wasn't made.")
    assert "Refresh" not in start(birch, elm, runs=[asked, ("completed", "sub_Elm", elm["due"])], play_installations=[mine])["waiting"]
    assert start(birch, marketplace_assets=[listing]) == {"listing": listing["slug"]}
    assert "over a week old" in start(birch, days=8, play_installations=[mine])["waiting"]
    assert start(birch) is None and start(customer("Birch", 9, owner=False), play_installations=[mine]) is None


def test_the_same_briefing_starts_it_once_for_each_customer():
    assert len({start_id(ORG, "b", FOLLOW_UP_PLAY, "a"), start_id(ORG, "b", FOLLOW_UP_PLAY, "b"), start_id(ORG, "b", FOLLOW_UP_PLAY), start_id(ORG, "c", FOLLOW_UP_PLAY, "a")}) == 4


def test_a_goal_does_not_plan_a_play_it_could_not_start():
    assert needs_briefing(FOLLOW_UP_PLAY) and plays_for_metric("renewals_followed_up") == []


def test_the_company_is_looked_up_by_one_address_of_the_customers_own(monkeypatch):
    asked = []

    def find(domain):
        asked.append(domain)
        return {"id": "9", "connector": "c-hubspot", "name": "Company", "owner": True} if domain == "cus1.example" else None

    plans = [plan(1, 5), plan(2, 6), plan(3, 7), plan(4, 8), plan(5, 9), plan(6, 10, customer="cus_5")]
    plans[2]["customer"]["email"], plans[5]["customer"]["email"] = "one@gmail.com", "x@elsewhere.example"
    bills = [bill(n, f"cus_{n}", -4) for n in (1, 2, 3, 5)]
    monkeypatch.setattr("tests.services.test_renewals.investigate_renewals", lambda *a, real=look.__globals__["investigate_renewals"], **k: real(*a, **k, find_company=find))
    told, brief = look(monkeypatch, plans, bills)
    assert asked == ["cus1.example", "cus2.example"]  # Not the one with nothing in the way, not public mail, not two addresses.
    assert {d["id"]: d.get("company", {}).get("id") for d in told["due"]} == {"cus_1": "9", "cus_2": None, "cus_3": None, "cus_4": None, "cus_5": None}
    assert any(x.startswith("3 customers who need a look couldn't be tied to one company") for x in brief["limits"]) and "@" not in str(brief) and "cus1.example" not in str(brief)
    assert "company" in without_removed_apps(brief, {"c-stripe", "c-hubspot", "app:stripe", "app:hubspot"})["renewals"]["due"][0]
    assert "company" not in without_removed_apps(brief, {"c-stripe", "app:stripe"})["renewals"]["due"][0] and "company" in brief["renewals"]["due"][0]


@pytest.mark.parametrize("shared, many, down, said", [(True, False, False, "1 customer who needs"), (False, True, False, "Only the first 10 of the 11"), (False, False, True, "HubSpot couldn't be read")], ids=["one-address-for-two", "too-many", "down"])
def test_who_could_not_be_looked_up_is_said(monkeypatch, shared, many, down, said):
    asked = []

    def find(domain):
        asked.append(domain)
        if down:
            raise LookupError
        return {"id": "9", "connector": "c-hubspot", "name": "Company", "owner": True}

    plans = [plan(n, n) for n in range(1, 12 if many else 3)]
    if shared:
        plans[1]["customer"]["email"] = "books@cus1.example"
    monkeypatch.setattr("tests.services.test_renewals.investigate_renewals", lambda *a, real=look.__globals__["investigate_renewals"], **k: real(*a, **k, find_company=find))
    told, brief = look(monkeypatch, plans, [bill(n, f"cus_{n}", -4) for n in range(1, 12 if many else 2)])
    assert any(said in x for x in brief["limits"]) and len(asked) == (0 if shared else 10 if many else 1)
    assert sum("company" in d for d in told["due"]) == (10 if many else 0) and not (down and "couldn't be tied" in str(brief["limits"]))


@pytest.mark.parametrize("results, told", [
    ([{"id": 9, "properties": {"name": "Birch", "hubspot_owner_id": "5"}}], {"id": "9", "connector": "c-hubspot", "name": "Birch", "owner": True}),
    ([{"id": 9, "properties": {"name": "Birch", "hubspot_owner_id": None}}], {"id": "9", "connector": "c-hubspot", "name": "Birch", "owner": False}),
    ([{"id": 9}, {"id": 10}], None), ([], None), (None, LookupError), (RuntimeError("down"), LookupError),
], ids=["one", "nobodys", "two", "none", "refused", "down"])
def test_only_one_company_in_the_one_crm_is_taken(monkeypatch, results, told):
    def read(ctx, action, params):
        assert (ctx.connector_id, ctx.org_id, action, params["filter_groups"][0]["filters"][0]["value"]) == ("c-hubspot", ORG, "hubspot.companies.search", "birch.example")
        if isinstance(results, Exception):
            raise results
        return SimpleNamespace(success=results is not None, data={"results": results})

    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", read)
    find = worker._company_finder(None, SimpleNamespace(), ORG, LINKED)
    if told is LookupError:
        with pytest.raises(LookupError):
            find("birch.example")
    else:
        assert find("birch.example") == told


def test_two_crms_or_none_are_not_asked():
    two = [*LINKED, {**LINKED[0], "id": "c2", "vendor": "hubspot"}]
    for apps in (two, [c for c in LINKED if c["vendor"] != "hubspot"], [{**c, "executable": False} for c in LINKED]):
        assert worker._company_finder(None, SimpleNamespace(), ORG, apps) is None


PAID = {**bill(1, "cus_1", 16, "paid"), "amount_remaining": 0, "subscription": "sub_1"}


@pytest.mark.parametrize("now_, bills, when, said", [
    (plan(1, 5), [], -1, ("pending", True)), (plan(1, 9), [], -1, ("pending", False)), (plan(1, 370, began=5), [], 11, ("pending", False)), (plan(1, 370, began=5), [], 13, ("renewed", False)),
    (plan(1, 370, began=5), [{**PAID, "billing_reason": "subscription_update"}], 6, ("pending", False)),
    (plan(1, 370, began=5), [{**PAID, "billing_reason": "subscription_cycle"}], 6, ("renewed", False)), (plan(1, 36, "canceled", began=5, ended_at=at(36)), [PAID], 40, ("renewed", False)), (plan(1, 36, "canceled", began=5, ended_at=at(11)), [PAID], 40, ("ended", False)),
    (plan(1, 370, began=5), [bill(1, "cus_1", 16)], 9, ("pending", False)), (plan(1, 5, "canceled", ended_at=at(5)), [], 9, ("ended", False)),
    (plan(1, 40, began=-25), [], 13, ("unknown", False)),
], ids=["still-to-come", "date-moved", "payment-not-known-yet", "renewed", "paid-for-a-change-of-plan", "paid", "left-later", "left-within-a-week", "not-paid", "ended", "moved-and-past"])
def test_one_renewal_is_told_as_the_briefing_tells_it(now_, bills, when, said):
    told = one_renewal(now_, [now_], bills, due=THEN + timedelta(days=5), now=THEN + timedelta(days=when), followed_up=THEN)
    assert (told["state"], told["open"]) == said


def test_a_follow_up_made_after_the_date_gets_no_credit():
    renewed = plan(1, 370, began=5)
    assert one_renewal(renewed, [renewed], [], due=THEN + timedelta(days=5), now=THEN + timedelta(days=9), followed_up=THEN + timedelta(days=6))["state"] == "after_due"


@pytest.fixture
def apps(monkeypatch):
    held = {"plan": plan(1, 5), "plans": [], "more": False, "company": {"id": "9", "properties": {"name": "Birch", "hubspot_owner_id": "5"}}, "sent": []}
    monkeypatch.setattr(tool_service, "_stripe_connector_and_key", lambda _c, _p: (BILLING, "k", None))
    monkeypatch.setattr(tool_service, "_hubspot_connector_and_token", lambda _c, _p: (CRM, "t"))
    monkeypatch.setattr(tool_service, "get_subscription", lambda _k, sub, **_: held["plan"])
    monkeypatch.setattr(tool_service, "list_subscriptions", lambda _k, customer_id, **_: {"data": [held["plan"]] if customer_id == "cus_1" else [], "has_more": held["more"]})
    monkeypatch.setattr(tool_service, "list_invoices", lambda _k, customer_id, **_: {"data": [], "has_more": False})
    monkeypatch.setattr(tool_service, "get_company", lambda _t, company_id, properties: held["company"])
    monkeypatch.setattr("app.connectors.hubspot._request", lambda method, path, _t, **k: held["sent"].append((method, path, k.get("json_body"))) or {"id": "77"})
    return held


def run(action, **params): return tool_service._TOOL_REGISTRY[action](SimpleNamespace(), params)


def test_billing_says_what_the_run_follows_and_how_it_is_measured(apps):
    due = datetime.now(UTC) + timedelta(days=5)
    apps["plan"] = {**plan(1, 5), "items": {"has_more": False, "data": [{"price": {"unit_amount": 1}, "quantity": 1, "current_period_start": int((due - timedelta(days=30)).timestamp()), "current_period_end": int(due.timestamp())}]}}
    told = run("stripe.subscriptions.renewal", subscription_id="sub_1", due_at=due.isoformat()).data
    assert told["records"] == [{"id": "sub_1"}] and told["renewal"]["state"] == "pending" and told["measured_by"] == {"renewal": f"sub_1:{due:%Y-%m-%d}", "subscription_id": "sub_1", "due_at": due.isoformat()}
    apps["more"] = True
    told = run("stripe.subscriptions.renewal", subscription_id="sub_1", due_at=due.isoformat()).data
    assert told["records"] == [] and told["renewal"]["state"] == "unknown"  # Another of their plans may have gone unread.
    for bad in ({"subscription_id": "sub_1"}, {"due_at": due.isoformat()}, {"subscription_id": "sub_1", "due_at": "soon"}):
        with pytest.raises(ToolValidationError):
            run("stripe.subscriptions.renewal", **bad)


TASK = {"company_id": "9", "subject": "Follow up", "body": "Talk to them", "due_at": "2027-01-04T12:00:00Z"}


def test_the_task_goes_to_who_looks_after_the_company_now(apps):
    ready = run("hubspot.tasks.prepare", **TASK).data
    assert {k: ready[k] for k in (*TASK, "owner_id", "connector_id")} == {**TASK, "owner_id": "5", "connector_id": CRM} and apps["sent"] == []
    made = run("hubspot.tasks.create", **{k: ready[k] for k in (*TASK, "owner_id")}).data
    (method, path, body), = apps["sent"]
    assert (method, path, made["task_id"]) == ("POST", "/crm/v3/objects/tasks", "77")
    assert body["associations"][0]["to"] == {"id": "9"} and body["properties"] == {"hs_task_subject": "Follow up", "hs_task_body": "Talk to them", "hs_timestamp": TASK["due_at"],
                                                                                 "hs_task_status": "NOT_STARTED", "hs_task_type": "TODO", "hubspot_owner_id": "5"}
    for other in ({"id": "9", "properties": {"name": "Birch"}}, {"id": "10", "properties": {"hubspot_owner_id": "5"}}):
        apps["company"] = other
        with pytest.raises(ToolValidationError, match="no owner"):
            run("hubspot.tasks.prepare", **TASK)
    with pytest.raises(ToolValidationError, match="body"):
        run("hubspot.tasks.prepare", **{**TASK, "body": " "})


def test_the_approver_is_shown_the_exact_task():
    play = next(p for p in PLAYS if p["key"] == FOLLOW_UP_PLAY)
    nodes, edges = definition_to_builder_nodes({"schema_version": "2025.1", "steps": play["workflow_steps"]})
    graph = build_execution_graph(nodes, edges)
    gate = next(s["id"] for s in play["workflow_steps"] if s["type"] == "approval")
    ready = {**TASK, "owner_id": "5", "company_name": "Birch", "connector_id": CRM}
    (write,) = proposed_writes(graph, edges, gate, {"prepare-task": ready}, {})
    assert write["invoke_action"] == "hubspot.tasks.create" and {k: write["arguments"][k] for k in (*TASK, "owner_id", "connector_id")} == {**TASK, "owner_id": "5", "connector_id": CRM}
    assert proposed_writes(graph, edges, gate, {"prepare-task": {}}, {}) == []


SEALED = {**TASK, "body": "Ash &lt;b&gt; is due", "owner_id": "5", "connector_id": CRM}
HELD = {"hs_task_subject": "Follow up", "hs_task_body": "<p>Ash &lt;b&gt; is due</p>", "hs_timestamp": "2027-01-04T12:00:00.000Z", "hubspot_owner_id": "5"}


@pytest.mark.parametrize("held, about, number, done", [
    (HELD, ["9"], "77", True), ({**HELD, "hubspot_owner_id": "6"}, ["9"], "77", False), ({**HELD, "hs_timestamp": "2027-01-05T12:00:00Z"}, ["9"], "77", False),
    ({k: v for k, v in HELD.items() if k != "hs_task_body"}, ["9"], "77", False), (HELD, ["8"], "77", False), (HELD, [], "77", False), (HELD, ["9"], "78", False),
], ids=["as-approved", "another-person", "another-date", "no-text", "another-company", "no-company", "another-task"])
def test_a_task_is_confirmed_only_as_it_was_approved(monkeypatch, held, about, number, done):
    asked = []

    def read(ctx, action, params):
        asked.append((ctx.connector_id, action, params))
        if len(asked) == 1:
            return SimpleNamespace(success=False, data=None)  # Too soon after the write.
        return SimpleNamespace(success=True, data={"task": {"id": number, "properties": held, "associations": {"companies": {"results": [{"id": c} for c in about]}}}})

    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", read)
    monkeypatch.setattr("app.services.field_assert_verify.time.sleep", lambda _s: None)
    told = verify_sealed_write_readback(ctx=SimpleNamespace(connector_id=CRM), invoke_action="hubspot.tasks.create", sealed_args=SEALED, result_data={"task": {"id": "77"}, "task_id": "77"})
    assert told.verified is done and asked[-1] == (CRM, "hubspot.tasks.get", {"task_id": "77", "connector_id": CRM}) and len(asked) == 2


def test_a_task_that_cannot_be_read_or_named_is_not_confirmed_and_not_made_again(monkeypatch):
    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", lambda *_a: SimpleNamespace(success=False, data=None))
    monkeypatch.setattr("app.services.field_assert_verify.time.sleep", lambda _s: None)
    ctx = SimpleNamespace(connector_id=CRM)
    for answer in ({"task_id": "77"}, {}, None):
        assert verify_sealed_write_readback(ctx=ctx, invoke_action="hubspot.tasks.create", sealed_args=SEALED, result_data=answer).verified is False
    assert verify_sealed_write_readback(ctx=ctx, invoke_action="hubspot.tasks.create", sealed_args={**SEALED, "connector_id": CRM2}, result_data={"task_id": "77"}).detail == "write_connector_mismatch"
    assert reconcile_uncertain_write(ctx=ctx, invoke_action="hubspot.tasks.create", args=SEALED, confirm_sealed_values=True).state == "unknown"  # Never "not done": nobody may send it again on this.


DUE = NOW - timedelta(days=5)
SAID = {"renewal": f"sub_1:{DUE:%Y-%m-%d}", "subscription_id": "sub_1", "due_at": DUE.isoformat()}


def followed(*reads, asked=12):
    """A task made by a run that read these renewals first, as it is recorded."""
    when, db = (NOW - timedelta(days=asked)).isoformat(), FakeSupabaseDB(range_filters=True)
    db.tables["workflow_runs"] = [{"id": "run", "org_id": ORG, "status": "completed", "environment": "production", "environment_id": "env", "parameters": {"play": {"key": FOLLOW_UP_PLAY, "version": "1"}}, "definition_snapshot": {}}]
    db.tables["environments"] = [{"id": "env", "org_id": ORG, "name": "production", "is_active": True}]
    db.tables["connectors"] = [{"id": i, "org_id": ORG, "environment": "production", "status": "active", "deleted_at": None} for i in (BILLING, CRM, CRM2)]
    refs = [{"success": True, "invoke_action": "stripe.subscriptions.renewal", "evidence_connector_id": link, "connector_used": link, "measured_by": said} for link, said in reads]
    write = {"success": True, "invoke_action": "hubspot.tasks.create", "entity_id": "77", "connector_used": CRM}
    event = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="workflow", run_id="run", workflow_id="wf", metadata={"connector_output_refs": [*refs, write]})
    assert _record_play_actioned_result(db, event, "completed", when)
    (row,) = [r for r in db.tables["intelligence_outcome_events"] if r["outcome_event"] == "play_business_result"]
    row["created_at"] = when
    return db, row


@pytest.mark.parametrize("state, verdict", [("renewed", ["VERIFIED SUCCESS"]), ("ended", ["VERIFIED FAILURE"]), ("pending", []), ("unknown", []), ("after_due", [])])
def test_the_result_is_the_renewal_itself_read_in_the_billing_the_run_read(monkeypatch, state, verdict):
    db, row = followed((BILLING, SAID))
    asked = []

    def read(ctx, action, params):
        asked.append((ctx.connector_id, action, params))
        return SimpleNamespace(success=True, connector_id=ctx.connector_id, data={"renewal": {"state": state}})

    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", read)
    for _ in range(2):  # Looked at again, it isn't counted again.
        measured.measure_actioned_row(db, ORG, row, reader=measured._default_reader(db, ORG, row, SimpleNamespace(outcome_learning_handler_enabled=False), {}), now=NOW)
    assert [r["metadata"]["verification_state"] for r in db.tables["intelligence_outcome_events"] if r["outcome_event"] == "play_business_result" and r is not row] == verdict
    link, action, params = asked[0]
    assert (link, action) == (BILLING, "stripe.subscriptions.renewal") and (params["subscription_id"], params["due_at"]) == ("sub_1", SAID["due_at"])
    assert params["followed_up_at"].startswith((NOW - timedelta(days=12)).date().isoformat())


@pytest.mark.parametrize("reads", [[], [(BILLING, SAID), (CRM2, SAID)], [(BILLING, SAID), (BILLING, {**SAID, "renewal": "sub_2:2027-01-01", "subscription_id": "sub_2"})]], ids=["none", "two-accounts", "two-renewals"])
def test_a_task_that_cannot_be_tied_to_one_renewal_is_never_a_result(monkeypatch, reads):
    db, row = followed(*reads)
    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", lambda *_a: pytest.fail("nothing to read"))
    measured.measure_actioned_row(db, ORG, row, reader=measured._default_reader(db, ORG, row, SimpleNamespace(outcome_learning_handler_enabled=False), {}), now=NOW)
    assert not [r for r in db.tables["intelligence_outcome_events"] if str(r["metadata"].get("verification_state")).startswith("VERIFIED")]
