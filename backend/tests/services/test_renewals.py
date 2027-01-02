"""Renewals in Analyze my business: labelled made-up customers, and what may and may not be said of each."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.services import business_assessment_reads as reads
from app.services import intelligence_overview_sweep_worker as worker
from app.services.business_assessment import Reading, assess, without_removed_apps
from app.services.renewals import DEFINITION, investigate_renewals, last_list
from tests.services.test_business_assessment import NOW, ORG, Db, Provider, company, figure, found

EVERY = {"stripe", "hubspot", "zendesk"}
LINKED = [{"id": f"c-{app}", "vendor": app, "executable": True, "status": "connected"} for app in sorted(EVERY)]


def at(days): return int((NOW + timedelta(days=days)).timestamp())


def plan(n, due, status="active", *, customer=None, began=None, newer=True, price=10_000, **more):
    """A subscription as Stripe sends it. Newer answers keep the period on each item."""
    began, customer = due - 30 if began is None else began, customer or f"cus_{n}"
    period = {"current_period_start": at(began), "current_period_end": at(due)}
    return {"id": f"sub_{n}", "status": status, "currency": "usd", "created": at(-400), "start_date": at(-400), "cancel_at_period_end": False,
            "customer": {"id": customer, "name": f"Company {customer}", "email": f"Billing@{customer.replace('_', '')}.example"},
            "items": {"has_more": False, "data": [{"price": {"unit_amount": price}, "quantity": 2, **(period if newer else {})}]}, **({} if newer else period), **more}


def bill(n, customer, due, status="open"):
    return {"id": f"in_{n}", "number": f"INV-{n}", "status": status, "currency": "usd", "amount_remaining": 5000, "total": 5000, "customer": customer, "customer_name": customer, "created": at(due - 10), "due_date": at(due)}


def ticket(n, created, email, status="open"):
    return {"id": n, "subject": f"Help {n}", "created_at": (NOW + timedelta(days=created)).isoformat(), "status": status, "requester_id": n, "_email": email}


class Ranker:
    """The product's own ranker is tested with its own results; here it is one that has some, or none."""

    def __init__(self, best=None): self.best = best

    async def rank_recommendations(self, rows, *, org_id, proven_only):
        assert org_id == ORG and proven_only
        return sorted(({**r, "past_results_used": self.best is not None} for r in rows), key=lambda r: (r["kind"] != self.best, -r["confidence"]))


def readings(monkeypatch, plans, bills=(), tickets=None, more=False):
    def answer(asked):
        assert asked["status"] == "all" and asked["expand"] == ["data.customer"]
        return {"data": list(plans), "has_more": more}

    apps = {"stripe": {"data": list(bills), "has_more": False}}
    monkeypatch.setattr(Provider, "plans", staticmethod(answer))
    if tickets is not None:
        apps["zendesk"] = {"tickets": tickets, "users": [{"id": t["requester_id"], "email": t["_email"]} for t in tickets]}
    got = []
    real = reads.read_business
    monkeypatch.setattr(reads, "read_business", lambda *a, **k: got.append(real(*a, **k)) or got[-1])
    company(monkeypatch, apps)
    monkeypatch.setattr(reads, "read_business", real)
    return got[0][0]


def look(monkeypatch, plans, bills=(), tickets=None, *, more=False, earlier=None, ranker=None, connected=EVERY):
    rows = readings(monkeypatch, plans, bills, tickets, more)
    told = asyncio.run(investigate_renewals(rows, now=NOW, org_id=ORG, connected=connected, ranker=ranker or Ranker(), earlier=earlier))
    return told, assess(rows, now=NOW, renewals=told)


def reasons(told): return {d["id"]: d["reasons"] for d in told["due"]}


@pytest.mark.parametrize("newer", [True, False], ids=["period-on-the-items", "period-on-the-plan"])
def test_who_is_due_is_a_dated_list_of_paying_customers(monkeypatch, newer):
    told, brief = look(monkeypatch, [
        plan(1, 5, newer=newer), plan(2, 30, newer=newer), plan(3, 31, newer=newer), plan(4, 9, "trialing", newer=newer, trial_end=at(9)), plan(5, 8, "canceled", newer=newer, ended_at=at(-60)),
        plan(6, 10, "incomplete", newer=newer), plan(7, 12, newer=newer, customer="cus_1"), plan(8, 3, "paused", newer=newer), plan(9, 20, "past_due", newer=newer)])
    assert [(d["id"], len(d["plans"]), d["amount"]) for d in told["due"]] == [("cus_1", 2, 400.0), ("cus_9", 1, 200.0), ("cus_2", 1, 200.0)]  # Two plans, one customer.
    assert figure(brief, "stripe:renewals_due")["value"] == 3 and told["definition"] == DEFINITION and told["to"] == (NOW + timedelta(days=30)).isoformat()
    json.dumps(brief)


def test_what_stands_in_the_way_is_matched_only_where_it_is_sure(monkeypatch):
    plans = [plan(n, 4 + n) for n in range(1, 8)]
    plans[1]["cancel_at_period_end"] = True
    plans[5]["customer"]["email"], plans[6]["customer"]["email"] = "one@gmail.com", "someone@cus1.example"  # Customers 1 and 7 share a company's domain.
    told, brief = look(monkeypatch, plans, [bill(1, "cus_3", -4), bill(2, "cus_4", 4), bill(3, "cus_5", -9, "paid"), bill(4, "cus_far", -9)], [
        ticket(1, -9, "anyone@cus4.example"), ticket(2, -2, "billing@cus5.example"), ticket(3, -20, "billing@cus5.example", "solved"),
        ticket(4, -20, "other@gmail.com"), ticket(5, -20, "new@cus1.example"), ticket(6, -20, "BILLING@cus3.example")])
    assert reasons(told) == {"cus_1": [], "cus_2": ["leaving"], "cus_3": ["unpaid", "waiting"], "cus_4": ["waiting"], "cus_5": [], "cus_6": [], "cus_7": []}
    f = found(brief)["stripe:renewals_at_risk"]
    assert f["title"] == "3 of 7 customers due to renew need a look" and f["detail"] == "1 already set to end, 1 with an overdue invoice or a failed payment, 2 with a ticket open for over 7 days. The first is due January 7."
    assert [r["name"] for r in f["records"]] == ["Company cus_2", "Company cus_3", "Company cus_4"] and f["sources"] == ["Stripe subscriptions", "Stripe", "Zendesk"] and f["areas"] == ["customers", "finance"]
    assert f["goal"] == {"text": "Renew 6 of the 7 customers due by January 12", "metric": "Customers renewed", "baseline": 0, "target": 6, "unit": "customers", "days": 19, "needs": ["Stripe subscriptions"]}
    assert any("2 older open tickets couldn't be tied" in x for x in brief["limits"]) and any("how much your customers use your product" in x for x in brief["limits"])
    assert "@" not in json.dumps(brief)  # Addresses are for matching, and aren't kept.


def test_the_choices_are_named_and_need_their_apps(monkeypatch):
    for plans, bills, tickets, first in (([plan(1, 5)], [bill(1, "cus_1", -4)], [], "outreach"), ([plan(1, 5)], [], [ticket(1, -9, "a@cus1.example")], "follow_up"), ([plan(1, 5)], [], [], "no_change"),
                                         ([plan(1, 5, cancel_at_period_end=True)], [], [], "follow_up")):
        told, _ = look(monkeypatch, plans, bills, tickets)
        assert told["first"] == first and {o["play_key"] for o in told["options"]} == {"renewals_no_change", "renewals_follow_up", "churn-risk-intervention", "renewals_escalate"}
    told, brief = look(monkeypatch, [plan(1, 5, cancel_at_period_end=True)], connected={"stripe"})
    assert [o["advice_only"] for o in told["options"]] == [False, True, True, True] and told["goal"] is None  # The only one due has already decided.
    assert found(brief)["stripe:renewals_at_risk"]["goal"] is None
    assert [(m["name"], m["state"]) for m in told["models"]] == [("churn_risk_scorer", "skipped"), ("recommendation_ranker", "skipped")]


def test_writing_to_them_is_not_about_a_payment_nobody_owes_and_says_who_can_send_it(monkeypatch):
    def why(**more): return found(look(monkeypatch, [plan(1, 5, cancel_at_period_end=True)], ranker=Ranker("outreach"), **more)[1])["stripe:renewals_at_risk"]["why"]

    assert why().startswith("You could write to them. ") and "payment" not in why() and "can't write to them" not in why()
    assert "No app that could send it is connected, so Gravitre can't write to them for you." in why(connected={"stripe"})


def test_an_old_problem_with_a_second_sign_is_for_someone_senior_and_only_advice(monkeypatch):
    plans = [plan(1, 5, cancel_at_period_end=True), plan(2, 6), plan(3, 7), plan(4, 8)]
    told, brief = look(monkeypatch, plans, [bill(1, "cus_2", -4)], [ticket(1, -9, "a@cus1.example"), ticket(2, -9, "a@cus2.example"), ticket(3, -9, "a@cus3.example")])
    why = found(brief)["stripe:renewals_at_risk"]["why"]
    assert told["first"] == "escalate" and {o["kind"]: o["advice_only"] for o in told["options"]} == {"no_change": False, "follow_up": False, "outreach": False, "escalate": True}
    assert why.startswith("Someone senior could step in for Company cus_1, Company cus_2: a ticket has been open for over a week, and they are also leaving or behind on a payment. ") and "cus_3" not in why and "Gravitre can't step in for you" in why
    # One sign alone isn't for them, and checked results can still put something else first.
    assert look(monkeypatch, plans[2:], [bill(1, "cus_4", -4)], [ticket(3, -9, "a@cus3.example")])[0]["first"] == "follow_up"
    assert look(monkeypatch, plans, [bill(1, "cus_2", -4)], [ticket(2, -9, "a@cus2.example")], ranker=Ranker("follow_up"))[0]["first"] == "follow_up"


def test_customers_who_may_be_one_company_are_said_and_still_counted_apart(monkeypatch):
    plans = [plan(n, 4 + n) for n in range(1, 7)]
    for p, mail in zip(plans, ("one@acme.example", "two@acme.example", "me@gmail.com", "me@gmail.com", "you@gmail.com", "them@other.example"), strict=True):
        p["customer"]["email"] = mail
    told, _ = look(monkeypatch, plans)
    said = [x for x in told["text"] if "may be one company" in x]
    assert said == [f"Company cus_{a}, Company cus_{b} share a billing email or its domain, so they may be one company. Each is counted here." for a, b in ((1, 2), (3, 4))]
    assert len(told["due"]) == 6 and "@" not in json.dumps(told)
    # Only one of them due: nobody is counted twice, so nothing is said.
    plans[1] = plan(2, 60) | {"customer": plans[1]["customer"]}
    assert [x for x in look(monkeypatch, plans)[0]["text"] if "may be one company" in x] == said[1:]


def test_checked_results_can_change_what_comes_first(monkeypatch):
    told, brief = look(monkeypatch, [plan(1, 5)], [bill(1, "cus_1", -4)], ranker=Ranker("no_change"))
    assert told["first"] == "no_change" and told["goal"] is None and told["models"][1] == {"name": "recommendation_ranker", "state": "used", "changed": True, "why": "Results of earlier choices here, checked at their source, had a say."}
    assert found(brief)["stripe:renewals_at_risk"]["why"].startswith("Earlier results here don't speak for stepping in")
    assert look(monkeypatch, [plan(1, 5)], [bill(1, "cus_1", -4)], ranker=Ranker("outreach"))[0]["models"][1]["changed"] is False


def kept(*due, connector="c-stripe", to=-5):
    return {"definition": DEFINITION, "from": (NOW + timedelta(days=to - 30)).isoformat(), "to": (NOW + timedelta(days=to)).isoformat(),
            "due": [{"id": f"cus_{plans[0]}", "connector": connector, "plans": [{"id": f"sub_{n}", "due": (NOW + timedelta(days=d)).isoformat()} for n in plans]} for d, plans in due]}


def test_the_same_customers_are_counted_again_by_their_renewal_and_nothing_else(monkeypatch):
    plans = [plan(1, 20, began=-10), plan(2, 20, "canceled", ended_at=at(-9)), plan(3, 20, "past_due", began=-10), plan(5, 25, began=-40), plan(6, 20, began=-10), plan(7, 20, "canceled", ended_at=at(-9)),
             plan(9, 20, began=-5), plan(10, 2, began=-10)]
    earlier = kept((-10, [1]), (-10, [2]), (-10, [3]), (-10, [4]), (-10, [5]), (-10, [6, 7]), (-10, [10]))
    told, brief = look(monkeypatch, plans, earlier=earlier)
    # Renewed: 1 and 10. Ended: 2, and the customer with one plan kept and one ended. Late: 3. Not told: 4 is gone, and 5's date was moved without a new period. 9 wasn't on the list.
    assert told["last"] == {"renewed": 2, "ended": 2, "pending": 1, "unknown": 2, "total": 7, "from": earlier["from"], "to": earlier["to"], "how": "same_customers"}
    m = figure(brief, "stripe:renewed")
    assert m["value"] == 0.286 and m["meaning"] == "2 of 7 that were due. 2 ended since, 1 waiting for payment or its date, 2 couldn't be told. This doesn't say why." and m["period"] == "November 27 to December 27"
    told, _ = look(monkeypatch, plans, earlier=kept((-10, [1]), connector="c-another"))
    assert told["last"]["how"] == "billing"  # Of an account that's gone: connected again, it has another ID.
    told, brief = look(monkeypatch, [plan(1, 5)], earlier=kept((-10, [8]), (-10, [9])))
    assert told["last"] is None and "How 2 customers due before went couldn't be told." in brief["limits"] and not [m for m in brief["metrics"] if m["id"] == "stripe:renewed"]


def went(monkeypatch, plans, bills=(), earlier=True):
    last = look(monkeypatch, plans, bills, earlier=kept((-10, [1])) if earlier else None)[0]["last"]
    return last and next(k for k in ("renewed", "ended", "pending", "unknown") if last[k])


@pytest.mark.parametrize("earlier", [True, False], ids=["listed", "billing"])
def test_renewed_needs_the_payment_and_ended_needs_an_end(monkeypatch, earlier):
    by_invoice = plan(1, 20, began=-10, collection_method="send_invoice")
    new = lambda status, due=5, plan="sub_1": {**bill(1, "cus_1", due, status), "created": at(-10), "subscription": plan}  # noqa: E731
    say = lambda *a: went(monkeypatch, *a, earlier=earlier)  # noqa: E731
    assert say([plan(1, 20, began=-10)]) == "renewed" and say([plan(1, 20, began=-10, pause_collection={"behavior": "void"})]) == "pending"
    assert say([plan(1, 20, began=-10)], [new("open")]) == "pending" and say([plan(1, 20, began=-10)], [bill(1, "cus_1", -60)]) == "renewed"  # An old debt isn't this payment.
    assert say([plan(1, 20, began=-10)], [new("uncollectible")]) is None and say([plan(1, 20, began=-10)], [new("paid")]) == "renewed"  # Written off isn't paid.
    other = new("paid", plan="sub_9")
    assert say([plan(1, 20, began=-10)], [new("uncollectible"), other]) is None and say([plan(1, 20, began=-10)], [new("open", plan="sub_9")]) == "renewed"  # Another plan's.
    assert say([by_invoice], [other]) is None and say([by_invoice], [new("paid", plan=None)]) is None and say([plan(1, 20, began=-10)], [new("uncollectible", plan=None)]) is None
    assert say([by_invoice], [{**new("paid", plan=None), "parent": {"subscription_details": {"subscription": "sub_1"}}}]) == "renewed"  # As newer answers name it.
    assert say([by_invoice], [new("open", -2)]) == "pending" and say([by_invoice], [new("paid")]) == "renewed"
    assert say([by_invoice], [new("void")]) is None and say([by_invoice]) is None  # Nobody could be told.
    paid = new("paid")
    assert say([plan(1, 20, "canceled", began=-10, ended_at=at(-2))], [paid]) == "renewed" and say([plan(1, 20, "canceled", began=-10, ended_at=at(-4))], [paid]) == "ended"  # Left after a week of it, or sooner.
    assert say([plan(1, 20, "canceled", began=-10, ended_at=at(-2))]) == "ended"
    gone = plan(1, -10, "canceled", began=-40, ended_at=at(-10))
    assert say([gone]) == "ended" and say([gone, plan(2, 20, began=-10, customer="cus_1", start_date=at(-10))]) is None  # Moved to another plan.
    assert say([gone, plan(2, 20, began=-10, customer="cus_1", start_date=at(-90))]) == "ended"  # That one was there all along.


def test_a_plan_stopped_long_before_its_date_was_not_due(monkeypatch):
    early = plan(1, 300, "canceled", began=-65, ended_at=at(-8))
    assert look(monkeypatch, [early])[0]["last"] is None
    unpaid = plan(1, 22, "canceled", began=-8, ended_at=at(-2))  # Stopped after its renewal wasn't paid.
    assert look(monkeypatch, [unpaid])[0]["last"]["ended"] == 1


def test_a_customer_without_a_name_is_not_named_by_address_and_only_what_is_due_is_added_up(monkeypatch):
    nameless = plan(1, 5)
    nameless["customer"]["name"] = None
    nameless["items"]["data"].append({"price": {"unit_amount": 100_000}, "quantity": 1, "current_period_start": at(-300), "current_period_end": at(50)})
    told, brief = look(monkeypatch, [nameless], [bill(1, "cus_1", -4)])
    assert told["due"][0]["name"] == "cus_1" and told["due"][0]["amount"] == 200 and "@" not in json.dumps(brief)


@pytest.mark.parametrize("domain", ["yahoo.co.uk", "hotmail.co.uk", "web.de", "mail.com", "gmail.com"])
def test_a_shared_mail_service_is_not_a_company(monkeypatch, domain):
    one = plan(1, 5)
    one["customer"]["email"] = f"buyer@{domain}"
    assert reasons(look(monkeypatch, [one], [], [ticket(1, -9, f"stranger@{domain}")])[0]) == {"cus_1": []}
    assert reasons(look(monkeypatch, [one], [], [ticket(1, -9, f"buyer@{domain}")])[0]) == {"cus_1": ["waiting"]}


def test_removing_one_of_two_billing_accounts_takes_the_figures_over_both(monkeypatch):
    rows = readings(monkeypatch, [plan(1, 5), plan(2, 20, began=-10)])
    more = [replace(r, app=f"{r.app}-2", connector="c-stripe-2") for r in rows if r.app == "stripe"]
    told = asyncio.run(investigate_renewals(rows + more, now=NOW, org_id=ORG, connected=EVERY, ranker=Ranker()))
    brief = assess(rows + more, now=NOW, renewals=told)
    assert figure(brief, "stripe:renewals_due")["value"] == 4
    left = without_removed_apps(brief, {"c-stripe", "app:stripe"})
    assert "renewals" not in left and not [m for m in left["metrics"] if "renew" in m["id"]]


def test_without_an_earlier_list_the_dates_in_billing_say_it_and_trials_do_not_count(monkeypatch):
    told, brief = look(monkeypatch, [plan(1, 20, began=-10), plan(2, 20, began=-10, trial_end=at(-10)), plan(3, 20, began=-10, created=at(-10), start_date=at(-10)), plan(4, 5, "canceled", began=-25, ended_at=at(-8)),
                                     plan(5, 20, "past_due", began=-10), plan(6, 60, began=-300)])
    assert {k: told["last"][k] for k in ("renewed", "ended", "pending", "unknown", "total", "how")} == {"renewed": 1, "ended": 1, "pending": 1, "unknown": 0, "total": 3, "how": "billing"}
    assert any("can't be seen" in x for x in brief["limits"])


def test_part_of_the_list_is_never_taken_for_all_of_it(monkeypatch):
    told, brief = look(monkeypatch, [plan(1, 5)], [bill(1, "cus_1", -4)], more=True, earlier=kept((-10, [2])))
    assert told["last"] is None and "Only part of Stripe subscriptions" in " ".join(brief["limits"])
    told, brief = look(monkeypatch, [plan(1, 5), {"id": "sub_x", "status": "active"}], [bill(1, "cus_1", -4)], earlier=kept((-10, [2])))
    assert told["last"] is None and figure(brief, "stripe:renewals_due")["confidence"] == "partial" and "Only part of Stripe subscriptions" in " ".join(brief["limits"])


def test_nothing_is_said_when_billing_cannot_be_read_or_has_no_plans(monkeypatch):
    rows = [Reading("stripe", "Stripe subscriptions", "customers", "subscriptions", None, reason="It didn't answer.")]
    told = asyncio.run(investigate_renewals(rows, now=NOW, org_id=ORG, connected=EVERY, ranker=Ranker()))
    brief = assess(rows, now=NOW, renewals=told)
    assert told["state"] == "couldnt_check" and not brief["metrics"] and "Stripe subscriptions couldn't be read: It didn't answer." in brief["limits"] and brief["complete"] is False
    told, brief = look(monkeypatch, [])
    assert told["state"] == "none_due" and not [m for m in brief["metrics"] if "renew" in m["id"]] and not any("use your product" in x for x in brief["limits"])
    assert asyncio.run(investigate_renewals([], now=NOW, org_id=ORG, connected=EVERY, ranker=Ranker())) is None


def test_a_removed_app_takes_its_customers_with_it(monkeypatch):
    _, brief = look(monkeypatch, [plan(1, 5)], [bill(1, "cus_1", -4)], [ticket(1, -9, "a@cus1.example")])
    left = without_removed_apps(brief, {"c-zendesk", "app:zendesk"})
    assert "renewals" not in left and "cus_1" not in json.dumps(left) and not [f for f in left["findings"] if "stripe" in f["id"]]
    assert left["removed"] == ["Stripe has been removed since, so its records aren't shown."] and not any("use your product" in x for x in left["limits"])
    left = without_removed_apps(brief, {"c-stripe", "app:stripe"})
    assert "renewals" not in left and not [f for f in left["findings"] if "Zendesk" in f["sources"]]


def test_the_newest_list_whose_dates_have_passed_is_used():
    early, later, open_still = kept((-50, [1]), to=-40), kept((-10, [1]), to=-8), kept((5, [1]), to=10)
    other = {**kept((-10, [1]), to=-4), "definition": {**DEFINITION, "version": 0}}
    rows = [{"renewals": x} for x in (open_still, None, other, {"due": []}, kept((-6, [1]), to=-6), later, early)]
    assert last_list(rows, NOW) is later and last_list([], NOW) is None


def test_the_worker_reads_its_own_workspaces_lists_and_a_failure_costs_only_this(monkeypatch):
    rows = readings(monkeypatch, [plan(1, 20, began=-10)])
    asked = []

    class Sweeps(Db):
        def table(self, name):
            query = super().table(name)
            query.lte = lambda key, value: asked.append((name, key, value)) or query
            return query

    row = {"status": "completed", "created_at": (NOW - timedelta(days=35)).isoformat(), "renewals": kept((-10, [1]), to=-8)}
    monkeypatch.setattr("app.services.recommendation_quality_engine.RecommendationQualityEngine", lambda _s: Ranker())
    mine, theirs = Sweeps(intelligence_overview_sweeps=[{**row, "org_id": ORG}]), Sweeps(intelligence_overview_sweeps=[{**row, "org_id": "another"}])
    assert worker._renewals(mine, SimpleNamespace(), ORG, rows, LINKED, NOW)["last"]["how"] == "same_customers"
    assert worker._renewals(theirs, SimpleNamespace(), ORG, rows, LINKED, NOW)["last"]["how"] == "billing"
    mine.down.add("intelligence_overview_sweeps")
    assert worker._renewals(mine, SimpleNamespace(), ORG, rows, LINKED, NOW)["text"] == ["Your customers' renewals couldn't be worked out this time."]
    assert worker._renewals(mine, SimpleNamespace(), ORG, [r for r in rows if r.kind != "subscriptions"], LINKED, NOW) is None
