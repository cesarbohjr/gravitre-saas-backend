"""Stripe's events come late, twice and out of order. What is saved must be what Stripe says now, not what an event said then."""
from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.routers.webhooks import stripe as webhook

pytestmark = pytest.mark.asks_stripe
ORG = "11111111-1111-4111-8111-111111111111"
SETTINGS = SimpleNamespace(stripe_secret_key="sk_test_none", commercial_offers_enabled=False)


def sub(status, one="sub_1", created=1, **more):
    return {"id": one, "customer": "cus_1", "status": status, "created": created, "current_period_end": 1800000000,
            "cancel_at_period_end": False, "metadata": {"org_id": ORG, "plan_code": "control"}, "items": {"data": []}, **more}


class Store(MemoryStore):
    def table(self, name):
        query = super().table(name)

        def upsert(row, on_conflict):
            rows = self.tables.setdefault(name, [])
            mine = next((r for r in rows if r.get(on_conflict) == row.get(on_conflict)), None)
            mine.update(row) if mine else rows.append(dict(row))
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=[row]))
        query.upsert = upsert
        return query


@pytest.fixture
def world(monkeypatch):
    db, live = Store(), {}
    db.tables.update({"org_billing": [{"org_id": ORG, "billing_status": "trialing", "stripe_subscription_id": None}], "subscriptions": [],
                      "billing_events": [], "msp_billing_accounts": [], "users": [], "organization_members": []})
    alerts = []
    monkeypatch.setattr("app.billing.safety.record_billing_alert", lambda _c, **kw: alerts.append((kw["kind"], kw["key"])))
    # A payment that proves no workspace is noted directly, so that failing to note it fails the event.
    db.rpc = lambda _name, args: SimpleNamespace(execute=lambda: alerts.append((args["p_kind"], args["p_key"])))
    monkeypatch.setattr("stripe.Subscription.retrieve", lambda one: dict(live[one]))
    monkeypatch.setattr("stripe.Subscription.list", lambda customer, **_kw: SimpleNamespace(
        auto_paging_iter=lambda: [dict(s) for s in live.values() if s["customer"] == customer]))
    monkeypatch.setattr("stripe.Customer.retrieve", lambda one: {"id": one, "metadata": {"org_id": ORG}})
    monkeypatch.setattr("app.marketplace.entitlements.fulfill_entitlement_from_checkout", lambda *_a, **_k: None)
    monkeypatch.setattr("app.billing.promotion_codes.record_redemptions_from_event", lambda *_a: [])

    def send(kind, data):
        webhook._process_stripe_event(db, SETTINGS, f"customer.subscription.{kind}", data, data["metadata"], ORG, {"id": "evt"})
        return standing()

    def checkout(one, plan="control", **more):
        meta = {"org_id": ORG, "plan_code": plan, **more}
        webhook._process_stripe_event(db, SETTINGS, "checkout.session.completed", {
            "id": "cs", "customer": live[one]["customer"], "subscription": one, "metadata": meta}, meta, ORG, {"id": "evt"})
        return standing()

    def standing():
        row = db.tables["org_billing"][0]
        return row["billing_status"], row["stripe_subscription_id"]
    return SimpleNamespace(db=db, live=live, send=send, checkout=checkout, standing=standing, alerts=alerts)


@pytest.mark.parametrize("order", list(itertools.permutations(["created", "updated", "deleted"])))
def test_a_cancelled_plan_stays_cancelled_whatever_order_its_events_come_in(world, order):
    world.live["sub_1"] = sub("canceled")
    said = {"created": sub("incomplete"), "updated": sub("active"), "deleted": sub("canceled")}
    for kind in order:
        world.send(kind, said[kind])
    # A workspace of ours still on its own trial keeps it; nothing says it has a paid plan.
    assert world.standing()[1] is None and world.standing()[0] in {"trialing", "cancelled"}


def test_a_late_active_after_the_end_does_not_bring_the_plan_back(world):
    world.live["sub_1"] = sub("active")
    assert world.send("updated", sub("active")) == ("active", "sub_1")
    world.live["sub_1"] = sub("canceled")
    assert world.send("deleted", sub("canceled")) == ("cancelled", None)
    assert world.send("updated", sub("active")) == ("cancelled", None)


def test_a_late_failure_does_not_block_someone_who_has_paid_since(world):
    world.live["sub_1"] = sub("active")
    world.send("updated", sub("active"))
    assert world.send("updated", sub("past_due")) == ("active", "sub_1")


def meanwhile(monkeypatch, happens):
    """Something else is saved between this event's look at Stripe and its save."""
    real, first = webhook._save_subscription, []

    def slow(*args):
        if not first:
            first.append(1)
            happens()
        real(*args)
    monkeypatch.setattr(webhook, "_save_subscription", slow)


@pytest.mark.parametrize("how", ["updated", "checkout"])
def test_a_plan_that_ends_while_it_is_saved_stays_ended(world, monkeypatch, how):
    world.live["sub_1"] = sub("active")

    def ends():
        world.live["sub_1"] = sub("canceled")
        world.send("deleted", sub("canceled"))
    meanwhile(monkeypatch, ends)
    assert (world.checkout("sub_1") if how == "checkout" else world.send("updated", sub("active"))) == ("cancelled", None)


def test_someone_who_buys_again_while_the_old_plan_is_saved_keeps_the_new_one(world, monkeypatch):
    world.live["sub_1"] = sub("active")

    def ends_and_buys():
        world.live.update({"sub_1": sub("canceled"), "sub_2": sub("active", "sub_2", 2)})
        world.send("deleted", world.live["sub_1"])
        world.send("created", world.live["sub_2"])
    meanwhile(monkeypatch, ends_and_buys)
    assert world.send("updated", sub("active")) == ("active", "sub_2")


def test_two_paid_plans_saved_at_once_still_leave_the_newer(world, monkeypatch):
    world.live["sub_old"] = sub("active", "sub_old", 1)

    def buys():
        world.live["sub_new"] = sub("active", "sub_new", 2)
        world.send("created", world.live["sub_new"])
    meanwhile(monkeypatch, buys)
    assert world.send("updated", world.live["sub_old"]) == ("active", "sub_new")
    assert world.alerts


def test_a_late_checkout_neither_replaces_a_newer_plan_nor_undoes_an_upgrade(world):
    world.live.update({"sub_old": sub("active", "sub_old", 1), "sub_new": sub("active", "sub_new", 2)})
    assert world.checkout("sub_old") == ("active", "sub_new")
    world.live["sub_new"]["metadata"] = {"org_id": ORG, "plan_code": "command"}  # Upgraded since the checkout said "node".
    world.checkout("sub_new", plan="node")
    assert world.db.tables["org_billing"][0]["plan_code"] == "command"


def test_when_the_newer_plan_ends_the_older_paid_one_counts_again(world):
    world.live.update({"sub_old": sub("active", "sub_old", 1), "sub_new": sub("active", "sub_new", 2)})
    world.send("updated", world.live["sub_new"])
    world.live["sub_new"] = sub("canceled", "sub_new", 2)
    assert world.send("deleted", world.live["sub_new"]) == ("active", "sub_old")


def test_a_saved_customer_stripe_does_not_know_does_not_block_a_new_plan(world, monkeypatch):
    import stripe

    world.db.tables["org_billing"][0].update(stripe_customer_id="cus_gone", stripe_subscription_id="sub_gone", billing_status="past_due")
    world.live["sub_1"] = sub("active")
    real = stripe.Subscription.list

    def one_is_unknown(customer, **kw):
        if customer == "cus_gone":
            raise stripe.InvalidRequestError("No such customer", "customer", code="resource_missing")
        return real(customer, **kw)
    monkeypatch.setattr("stripe.Subscription.list", one_is_unknown)
    assert world.send("updated", world.live["sub_1"]) == ("active", "sub_1")


def test_a_plan_ended_in_one_place_and_still_paid_in_the_other_is_ended_in_both(world, monkeypatch):
    """The end is saved in two steps. A late "active" lands between them, and by then both events see a cancelled plan."""
    world.live["sub_1"] = sub("active")
    world.send("updated", sub("active"))
    late = dict(world.db.tables["subscriptions"][0])
    world.live["sub_1"] = sub("canceled")
    real, first = webhook._apply_subscription_deleted, []

    def ends(*args, **kw):
        real(*args, **kw)
        if not first:
            first.append(1)
            world.db.tables["subscriptions"][0].update(late)
    monkeypatch.setattr(webhook, "_apply_subscription_deleted", ends)
    assert world.send("deleted", sub("canceled")) == ("cancelled", None)
    saved = world.db.tables["subscriptions"][0]
    assert (saved["status"], saved["stripe_subscription_id"], saved["tier"]) == ("canceled", None, "node")


def test_deleting_the_customer_at_stripe_ends_their_plan(world, monkeypatch):
    import stripe

    world.live["sub_1"] = sub("active")
    world.send("updated", sub("active"))
    world.live["sub_1"] = sub("canceled")

    def gone(**_kw):
        raise stripe.InvalidRequestError("No such customer", "customer", code="resource_missing")
    monkeypatch.setattr("stripe.Subscription.list", gone)
    assert world.send("deleted", sub("canceled")) == ("cancelled", None)


@pytest.mark.parametrize("flow", ["checkout", "created"])
def test_paying_never_makes_anyone_a_member_or_an_owner(world, flow):
    world.live["sub_1"] = sub("active", metadata={"org_id": ORG, "plan_code": "control", "user_id": "payer", "checkout_email": "p@x.io"})
    people = [{"id": "m", "org_id": ORG, "user_id": "payer", "role": "viewer"}, {"id": "o", "org_id": ORG, "user_id": "own", "role": "owner"}]
    world.db.tables["organization_members"] = [dict(p) for p in people]
    world.checkout("sub_1") if flow == "checkout" else world.send("created", world.live["sub_1"])
    assert world.standing() == ("active", "sub_1") and world.db.tables["organization_members"] == people


def test_a_payment_started_without_signing_in_is_matched_to_no_workspace(world):
    said = {"signup_flow": "public_checkout", "org_id": ORG, "user_id": "own", "checkout_email": "own@x.io"}
    world.live["sub_1"] = sub("active")
    webhook._process_stripe_event(world.db, SETTINGS, "checkout.session.completed", {
        "id": "cs", "customer": "cus_1", "subscription": "sub_1", "metadata": said}, said, ORG, {"id": "evt"})
    assert world.standing() == ("trialing", None) and world.alerts == [("payment_without_workspace", "payment_without_workspace:sub_1")]


@pytest.mark.parametrize("customer", [{"metadata": {"signup_flow": "public_checkout", "org_id": ORG}}, {"deleted": True},
                                      {"metadata": {"org_id": "another"}}], ids=["not signed in", "deleted", "another workspace's"])
@pytest.mark.parametrize("kind", ["created", "updated", "deleted"])
def test_a_strangers_plan_that_names_this_workspace_changes_nothing(world, monkeypatch, kind, customer):
    """Only the checkout says it was started without signing in. The plan's own events name the workspace and nothing else."""
    world.live["sub_1"] = sub("active")
    world.send("updated", sub("active"))
    before = dict(world.db.tables["org_billing"][0])
    world.live["sub_x"] = sub("canceled" if kind == "deleted" else "active", "sub_x", 9, customer="cus_x")
    monkeypatch.setattr("stripe.Customer.retrieve", lambda one: {"id": one, **customer})
    world.send(kind, world.live["sub_x"])
    assert world.db.tables["org_billing"][0] == before
    assert world.alerts == [("payment_without_workspace", "payment_without_workspace:sub_x")]


@pytest.mark.parametrize("customer", ["deleted", "missing"])
@pytest.mark.parametrize("row", [{"billing_status": "trialing"}, {"billing_status": "active", "plan_code": "command", "billing_source": "msp"},
                                 {"billing_status": "active", "plan_code": "control"}, None], ids=["trial", "partner-billed", "no customer saved", "no row"])
@pytest.mark.parametrize("kind", ["created", "updated", "deleted"])
def test_a_customer_that_is_gone_is_never_taken_for_the_workspaces_own(world, monkeypatch, kind, row, customer):
    world.db.tables["org_billing"] = [{"org_id": ORG, **row}] if row else []
    before = [dict(one) for one in world.db.tables["org_billing"]]
    world.live["sub_x"] = sub("canceled" if kind == "deleted" else "active", "sub_x", 9, customer="cus_x")

    import stripe

    def gone(one):
        if customer == "missing":
            raise stripe.InvalidRequestError("No such customer", "customer", code="resource_missing")
        return {"id": one, "deleted": True}
    monkeypatch.setattr("stripe.Customer.retrieve", gone)
    data = world.live["sub_x"]
    webhook._process_stripe_event(world.db, SETTINGS, f"customer.subscription.{kind}", data, data.get("metadata") or {}, ORG, {"id": "evt"})
    assert world.db.tables["org_billing"] == before and len(world.alerts) == 1


def test_a_checkout_whose_customer_was_not_signed_in_changes_nothing(world, monkeypatch):
    world.live["sub_1"] = sub("active")
    monkeypatch.setattr("stripe.Customer.retrieve", lambda one: {"id": one, "metadata": {"signup_flow": "public_checkout"}})
    assert world.checkout("sub_1") == ("trialing", None) and len(world.alerts) == 1


def test_the_end_of_the_saved_plan_counts_even_if_its_customer_was_replaced(world, monkeypatch):
    world.live["sub_1"] = sub("active")
    world.send("updated", sub("active"))
    world.db.tables["org_billing"][0]["stripe_customer_id"] = "cus_new"
    world.live["sub_1"] = sub("canceled")
    monkeypatch.setattr("stripe.Customer.retrieve", lambda one: {"id": one, "deleted": True})
    assert world.send("deleted", sub("canceled")) == ("cancelled", None)


def test_a_marketplace_add_on_never_becomes_the_workspaces_plan(world):
    world.live["sub_1"] = sub("active")
    world.send("updated", sub("active"))
    before = dict(world.db.tables["org_billing"][0])
    world.live["sub_m"] = sub("active", "sub_m", 9, customer="cus_m", metadata={})
    world.checkout("sub_m", checkout_kind="marketplace_asset")
    for kind, status in (("created", "active"), ("updated", "active"), ("deleted", "canceled")):
        said = world.live["sub_m"] = sub(status, "sub_m", 9, customer="cus_m", metadata={})
        webhook._process_stripe_event(world.db, SETTINGS, f"customer.subscription.{kind}", said, {}, None, {"id": "evt"})
    assert world.db.tables["org_billing"][0] == before and world.standing() == ("active", "sub_1")


def test_a_workspace_its_partner_pays_for_is_left_alone(world):
    world.db.tables["org_billing"][0].update(billing_source="msp", billing_status="active")
    world.live["sub_1"] = sub("canceled")
    assert world.send("deleted", world.live["sub_1"]) == ("active", None)


def test_another_workspace_of_the_same_customer_never_counts(world):
    world.live["sub_1"] = sub("canceled")
    world.live["sub_2"] = {**sub("active", "sub_2", 2), "metadata": {"org_id": "another", "plan_code": "command"}}
    world.db.tables["org_billing"][0].update(billing_status="active", stripe_subscription_id="sub_1")
    assert world.send("deleted", world.live["sub_1"]) == ("cancelled", None)


@pytest.mark.parametrize("order", [("sub_old", "sub_new"), ("sub_new", "sub_old")])
def test_of_two_paid_plans_the_newer_counts_and_it_is_said(world, order):
    world.live.update({"sub_old": sub("active", "sub_old", 1), "sub_new": sub("active", "sub_new", 2)})
    for one in order:
        world.send("updated", world.live[one])
    assert world.standing() == ("active", "sub_new")
    assert set(world.alerts) == {("two_paid_subscriptions", "two_paid:sub_new:sub_old")}


@pytest.mark.parametrize("fault", ["unreadable", "another customer"])
def test_an_answer_that_cannot_be_trusted_saves_nothing_so_stripe_sends_it_again(world, monkeypatch, fault):
    if fault == "unreadable":
        monkeypatch.setattr("stripe.Subscription.list", lambda **_kw: (_ for _ in ()).throw(ConnectionError()))
    else:
        world.live["sub_1"] = {**sub("active"), "customer": "cus_other"}
    with pytest.raises((ConnectionError, ValueError)):
        world.send("updated", sub("active"))
    assert world.standing() == ("trialing", None) and not world.db.tables["billing_events"]


def test_the_period_is_found_where_newer_versions_keep_it(world):
    item = {"current_period_end": 1900000000}
    world.live["sub_1"] = {k: v for k, v in sub("active", items={"data": [item]}).items() if k != "current_period_end"}
    world.send("updated", sub("active"))
    assert world.db.tables["org_billing"][0]["current_period_end"].startswith("2030-03-17")


def test_a_partners_cancelled_plan_stays_cancelled_too(world, monkeypatch):
    from app.billing import msp_billing

    world.db.tables["msp_billing_accounts"] = [{"msp_org_id": "msp", "stripe_customer_id": "cus_1", "stripe_subscription_id": "sub_1", "status": "canceled"}]
    monkeypatch.setattr(msp_billing, "propagate_to_clients", lambda *_a: None)
    world.live["sub_1"] = sub("canceled")
    msp_billing.apply_wholesale_event(world.db, SETTINGS, "customer.subscription.updated", {**sub("active"), "metadata": {}}, {})
    assert world.db.tables["msp_billing_accounts"][0]["status"] == "canceled"
