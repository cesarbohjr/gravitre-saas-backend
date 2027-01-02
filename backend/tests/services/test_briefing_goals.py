"""How a goal made from a list of customers is counted, and that numbers behind a changed order of choices are told."""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

from app.services import intelligence_overview_sweep_worker as worker
from app.services.briefing_goals import PARTS, _states, _tally
from app.services.late_deliveries import investigate_deliveries, sent_in_time
from app.services.recommendation_quality_engine import RecommendationQualityEngine
from app.services.renewals import results_told
from tests.services.test_business_assessment import NOW
from tests.services.test_late_deliveries import book, look, order, parcel, reads
from tests.services.test_renewals import at, bill, kept, plan, readings


RENEWALS, ORDERS = PARTS["renewals_at_risk"], PARTS["orders_at_risk"]


def counts(what, listed, seen, now, before=None):
    states = _states(what, listed, seen, now, before or {})
    return states and _tally(what, states)


def test_customers_are_counted_by_their_renewal(monkeypatch):
    listed = kept((3, [1]), (3, [2]), (3, [3]), (3, [4]))
    later = NOW + timedelta(days=12)
    seen = readings(monkeypatch, [plan(1, 368, began=3), plan(2, 3, "canceled", ended_at=int((NOW + timedelta(days=3)).timestamp())), plan(3, 3, "past_due", began=-300)])
    assert counts(RENEWALS, listed, seen, later) == {"renewed": 1, "ended": 1, "pending": 1, "unknown": 1}
    gone = {**listed, "due": [*listed["due"], {**listed["due"][0], "connector": "removed"}]}
    assert counts(RENEWALS, listed, [], later) is None and counts(RENEWALS, gone, seen, later) is None


def test_a_renewal_is_not_counted_without_its_invoices(monkeypatch):
    listed, later = kept((3, [1])), NOW + timedelta(days=12)
    seen = readings(monkeypatch, [plan(1, 368, began=3)])
    bills = next(r for r in seen if r.kind == "invoices")
    told = lambda **changed: counts(RENEWALS, listed, [*(r for r in seen if r is not bills), replace(bills, **changed)], later)  # noqa: E731
    row = lambda days: {"created": NOW + timedelta(days=days), "customer_id": "someone else"}  # noqa: E731
    assert told()["renewed"] == 1 and counts(RENEWALS, listed, [r for r in seen if r is not bills], later) is None
    assert told(rows=None) is None and told(rows=[row(5)], complete=False, newest_first=True) is None and told(rows=[row(5), row(1)], complete=False, newest_first=True)["renewed"] == 1


PAID = {**bill(1, "cus_1", 13, "paid"), "amount_remaining": 0, "subscription": "sub_1"}


def test_a_renewal_is_settled_only_once_its_payment_is(monkeypatch):
    listed, states = kept((3, [1])), {}
    first = int((NOW + timedelta(days=40)).timestamp())
    for days, plans, bills, said in ((3.1, [plan(1, 33, began=3)], (), "pending"), (4, [plan(1, 33, began=3)], [PAID], "renewed"), (12, [plan(1, 33, began=3)], [bill(1, "cus_1", 13)], "pending"), (41, [plan(1, 33, "canceled", began=3, ended_at=first)], [bill(1, "cus_1", 13)], "ended")):
        states = _states(RENEWALS, listed, readings(monkeypatch, plans, bills), NOW + timedelta(days=days), states)
        assert _tally(RENEWALS, states)[said] == 1, (days, states)


def test_a_customer_who_renewed_and_left_later_did_renew(monkeypatch):
    listed = kept((3, [1]))
    renewed = _states(RENEWALS, listed, readings(monkeypatch, [plan(1, 33, began=3)]), NOW + timedelta(days=12), {})
    left = readings(monkeypatch, [plan(1, 33, "canceled", began=3, ended_at=int((NOW + timedelta(days=33)).timestamp()))])
    assert counts(RENEWALS, listed, left, NOW + timedelta(days=38), renewed)["renewed"] == 1


def test_a_renewal_not_settled_yet_is_not_kept_once_billing_no_longer_has_it(monkeypatch):
    listed = kept((3, [1]))
    states = _states(RENEWALS, listed, readings(monkeypatch, [plan(1, 33, began=3)], [PAID]), NOW + timedelta(days=4), {})
    gone = readings(monkeypatch, [plan(9, 35)])
    assert _tally(RENEWALS, states)["renewed"] == 1 and counts(RENEWALS, listed, gone, NOW + timedelta(days=5), states)["unknown"] == 1


def test_one_who_paid_for_the_new_period_and_left_after_it_did_renew_whenever_it_is_asked(monkeypatch):
    listed = kept((3, [1]))
    paid = {**bill(1, "cus_1", 13, "paid"), "amount_remaining": 0, "parent": {"subscription_details": {"subscription": "sub_1"}}}
    for ended, bills, said in ((33, [paid], "renewed"), (10.1, [paid], "renewed"), (9.9, [paid], "ended"), (33, [], "ended"), (5, [paid], "ended"), (33, [{**paid, "parent": None}], "ended")):
        left = readings(monkeypatch, [plan(1, 33, "canceled", began=3, ended_at=int((NOW + timedelta(days=ended)).timestamp()))], bills)
        assert counts(RENEWALS, listed, left, NOW + timedelta(days=38))[said] == 1, (ended, bills)


def test_a_customer_who_moved_to_another_plan_did_not_end(monkeypatch):
    listed, ended = kept((3, [1])), plan(1, 3, "canceled", ended_at=int((NOW + timedelta(days=3)).timestamp()))
    states = _states(RENEWALS, listed, readings(monkeypatch, [ended]), NOW + timedelta(days=4), {})
    assert _tally(RENEWALS, states)["ended"] == 1
    moved = readings(monkeypatch, [ended, plan(2, 35, customer="cus_1", began=5, created=at(5), start_date=at(5))])
    assert counts(RENEWALS, listed, moved, NOW + timedelta(days=12), states)["unknown"] == 1
    gone = readings(monkeypatch, [plan(9, 35)])  # No longer given at all: what was known still is.
    assert counts(RENEWALS, listed, gone, NOW + timedelta(days=12), states)["ended"] == 1


def test_a_count_that_fails_costs_only_itself(monkeypatch):
    def broken(*_): raise RuntimeError("down")

    monkeypatch.setattr("app.services.briefing_goals.count_goals", broken)
    assert worker._count_goals(None, "org", [], NOW) is None


def test_an_order_promised_again_after_its_date_is_not_in_the_target():
    first = {("crm", "1"): {"due": (NOW - timedelta(days=4)).isoformat(), "ordered": 2, "reasons": []}}
    told = look(order(1, 6, parcel(1, planned=9)), order(2, 6, parcel(2, planned=9)))[0]
    first = {(told["due"][0]["connector"], "1"): first[("crm", "1")]}
    again = investigate_deliveries([book(order(1, 6, parcel(1, planned=9)), order(2, 6, parcel(2, planned=9)))], now=NOW, first=first)
    assert (told["goal"]["target"], again["goal"]["target"]) == (2, 1)
    told = counts(ORDERS, again, [book(order(1, 6, parcel(1), state="cancel"), order(2, 6, parcel(2), state="cancel"))], NOW + timedelta(days=1))
    assert (told["cancelled"], told["late"]) == (1, 1)


def test_amounts_that_are_added_up_are_compared_as_amounts():
    went = order(1, -10, parcel(1, "done", sent=-11), left=[(0.7, 0.7), (0.1, 0.1)])
    assert sent_in_time(reads._odoo(went), NOW - timedelta(days=10), NOW, ordered=0.8) == "in_time"
    assert sent_in_time(reads._odoo(went), NOW - timedelta(days=10), NOW, ordered=0.9) == "unknown"


async def test_the_numbers_behind_a_changed_order_are_told():
    class Outcomes:
        async def calculate_outcome_score(self, _org, _kind, key, **_):
            return {"status": "ok", "score": 0.1667, "events_count": 6} if key.endswith("a") else {"status": "insufficient_data"}

    engine = RecommendationQualityEngine(SimpleNamespace(outcome_learning_handler_enabled=True))
    engine._outcomes = Outcomes()
    ranked = await engine._rank_recommendations([{"play_key": "a", "kind": "follow_up", "confidence": 0.9}, {"play_key": "b", "kind": "outreach", "confidence": 0.9}], "org", None, True, True)
    told = {r["kind"]: r.get("past_results") for r in ranked}
    assert told == {"follow_up": {"checked": 6, "worked": 1}, "outreach": None}
    assert results_told(ranked, {"follow_up": "renewed after a follow-up"}) == " 1 of 6 renewed after a follow-up."
    assert all("past_results" not in r for r in await engine._rank_recommendations([{"play_key": "a", "kind": "follow_up", "confidence": 0.9}], "org", None, False, True))
