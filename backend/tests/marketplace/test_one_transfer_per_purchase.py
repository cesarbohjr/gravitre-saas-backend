"""A partner is paid at most once for a purchase, however often Stripe reports it and wherever we stop."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Lock
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.marketplace import payouts
from app.routers.webhooks import stripe as router

BUYER, PARTNER = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
KEYS = {"stripe_webhook_events": "stripe_event_id"}


class Stopped(BaseException):
    """The server ends here."""


class Table:
    def __init__(self, world, name):
        self.world, self.name, self.where, self.act = world, name, {}, ("select", None)

    def select(self, *_):
        return self

    def limit(self, *_):
        return self

    def eq(self, key, value):
        self.where[key] = value
        return self

    def is_(self, key, _null):
        return self.eq(key, None)

    def insert(self, row):
        self.act = ("insert", row)
        return self

    def update(self, row):
        self.act = ("update", row)
        return self

    def delete(self):
        self.act = ("delete", None)
        return self

    def execute(self):
        with self.world.lock:
            what, change = self.act
            fails = self.world.fails.pop((self.name, what, (change or {}).get("status")), None)
            if fails:
                raise fails
            rows, key = self.world.rows.setdefault(self.name, []), KEYS.get(self.name, "id")
            if what == "insert":
                if key in change and any(r.get(key) == change[key] for r in rows):
                    raise RuntimeError('duplicate key value violates unique constraint "23505"')
                rows.append(dict(change))
                return SimpleNamespace(data=[dict(change)])
            found = [r for r in rows if all(r.get(k) == v for k, v in self.where.items())]
            if what == "update":
                [r.update(change) for r in found]
            if what == "delete":
                self.world.rows[self.name] = [r for r in rows if r not in found]
            return SimpleNamespace(data=[dict(r) for r in found])


@pytest.fixture
def world(monkeypatch):
    world = SimpleNamespace(lock=Lock(), fails={}, sent=[], transfer=None, rows={
        "marketplace_assets": [{"id": "asset", "publisher_id": "pub", "marketplace_publishers": {"org_id": PARTNER}}],
        "marketplace_asset_entitlements": [{"id": "ent", "org_id": BUYER, "asset_id": "asset", "status": "pending", "price_cents": 10000, "currency": "usd"}],
        "marketplace_partner_accounts": [{"org_id": PARTNER, "connect_status": "active", "stripe_connect_account_id": "acct_partner"}],
        "marketplace_payouts": [], "billing_safety_alerts": []})
    world.table = lambda name: Table(world, name)

    def rpc(name, given):
        assert name == "record_billing_safety_alert"

        def execute():
            """As the database does it: a repeat replaces what the alert says and opens it again."""
            rows = world.rows["billing_safety_alerts"]
            rows[:] = [row for row in rows if row["dedupe_key"] != given["p_key"]]
            rows.append({"id": given["p_key"], "dedupe_key": given["p_key"], "kind": given["p_kind"], "details": given["p_details"], "resolved_at": None})

        return SimpleNamespace(execute=execute)

    world.rpc = rpc

    def create(**asked):
        world.sent.append(asked)
        if world.transfer:
            raise world.transfer
        return SimpleNamespace(id=f"tr_{len(world.sent)}")

    monkeypatch.setattr("app.billing.stripe_connect.stripe.Transfer.create", create)
    monkeypatch.setattr("app.billing.stripe_connect.init_stripe", lambda *_: None)
    monkeypatch.setattr(payouts, "write_audit_event", lambda *_a, **_k: True)
    monkeypatch.setattr("app.billing.msp_billing.is_wholesale_event", lambda *_a: False)
    monkeypatch.setattr("app.billing.voice_topup.fulfill_voice_minutes_topup", lambda *_a, **_k: None)
    monkeypatch.setattr("app.billing.promotion_codes.record_redemptions_from_event", lambda *_a: [])
    world.settings = SimpleNamespace(stripe_webhook_secret="whsec", stripe_secret_key="sk_test_never_used", marketplace_platform_fee_bps=2000, commercial_offers_enabled=False)
    monkeypatch.setattr(router, "shared_service_client", lambda *_: world)
    monkeypatch.setattr(router, "verify_webhook", lambda _s, _b, _sig: dict(world.event))

    async def deliver(event="evt_1", kind="checkout.session.completed", paid="paid"):
        world.event = {"id": event, "type": kind, "data": {"object": {
            "id": "cs_1", "payment_status": paid, "payment_intent": "pi_1", "client_reference_id": "ent",
            "metadata": {"checkout_kind": "marketplace_asset", "entitlement_id": "ent", "marketplace_asset_id": "asset", "org_id": BUYER}}}}

        async def body():
            return b"{}"

        return await router.stripe_webhook(MagicMock(body=body, headers={"stripe-signature": "s"}), world.settings)

    world.deliver = deliver
    return world


def time_passes(world):
    for row in world.rows["stripe_webhook_events"]:
        row["processed_at"] = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()


def alerts(world):
    return [row for row in world.rows["billing_safety_alerts"] if row["resolved_at"] is None]


def payout(world):
    one, = world.rows["marketplace_payouts"]
    return one


@pytest.mark.asyncio
async def test_a_purchase_pays_the_partner_once(world):
    assert await world.deliver() == {"received": True}
    assert payout(world)["status"] == "transferred" and payout(world)["stripe_transfer_id"] == "tr_1"
    sent, = world.sent
    assert sent["amount"] == 8000 and sent["destination"] == "acct_partner"
    assert sent["idempotency_key"] == f"marketplace-payout:{payout(world)['id']}"
    assert not alerts(world)


@pytest.mark.asyncio
async def test_the_server_stops_after_the_transfer(world, monkeypatch):
    real = router._write_event

    def stop(*_a):
        raise Stopped

    monkeypatch.setattr(router, "_write_event", stop)
    with pytest.raises(Stopped):
        await world.deliver()
    monkeypatch.setattr(router, "_write_event", real)
    time_passes(world)
    assert await world.deliver() == {"received": True}
    assert len(world.sent) == 1 and payout(world)["status"] == "transferred"


@pytest.mark.asyncio
async def test_the_last_save_fails_and_stripe_sends_it_again(world):
    world.fails[("stripe_webhook_events", "update", None)] = RuntimeError("database away")
    with pytest.raises(RuntimeError, match="database away"):
        await world.deliver()
    assert await world.deliver() == {"received": True}
    assert len(world.sent) == 1 and payout(world)["status"] == "transferred"


@pytest.mark.asyncio
async def test_a_second_event_about_the_same_purchase(world):
    await world.deliver("evt_1")
    await world.deliver("evt_2", "checkout.session.async_payment_succeeded")
    assert len(world.sent) == 1 and payout(world)["status"] == "transferred"


@pytest.mark.asyncio
async def test_nothing_is_paid_out_before_the_buyer_has_paid(world):
    await world.deliver("evt_1", paid="unpaid")
    assert not world.sent and not world.rows["marketplace_payouts"]
    assert world.rows["marketplace_asset_entitlements"][0]["status"] == "pending"
    await world.deliver("evt_2", "checkout.session.async_payment_succeeded")
    assert len(world.sent) == 1 and world.rows["marketplace_asset_entitlements"][0]["status"] == "active"


@pytest.mark.asyncio
@pytest.mark.parametrize("ends", [TimeoutError("no answer"), Stopped()])
async def test_a_transfer_nobody_can_vouch_for_waits_for_a_person(world, ends):
    world.transfer = ends
    if isinstance(ends, Stopped):
        with pytest.raises(Stopped):
            await world.deliver()
        time_passes(world)
    await world.deliver()
    world.transfer = None
    await world.deliver("evt_2", "checkout.session.async_payment_succeeded")
    payouts.sync_pending_payouts(world, world.settings, partner_org_id=PARTNER)
    assert len(world.sent) == 1 and payout(world)["status"] == "failed"
    alert, = alerts(world)
    assert alert["kind"] == "marketplace_transfer_unconfirmed" and alert["details"]["payout_id"] == payout(world)["id"]


@pytest.mark.asyncio
async def test_a_transfer_that_was_made_but_not_saved_is_named_to_the_person(world):
    world.fails[("marketplace_payouts", "update", "transferred")] = RuntimeError("database away")
    await world.deliver()
    await world.deliver("evt_2", "checkout.session.async_payment_succeeded")
    payouts.sync_pending_payouts(world, world.settings, partner_org_id=PARTNER)
    alert, = alerts(world)
    assert alert["details"]["stripe_transfer_id"] == "tr_1" and payout(world)["status"] == "failed"
    assert len(world.sent) == 1


@pytest.mark.asyncio
async def test_a_partner_who_connects_later_is_paid_once_by_many_requests(world):
    account, = world.rows["marketplace_partner_accounts"]
    account["connect_status"] = "onboarding"
    await world.deliver()
    assert payout(world)["status"] == "pending" and not world.sent
    account["connect_status"] = "active"
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: payouts.sync_pending_payouts(world, world.settings, partner_org_id=PARTNER), range(8)))
    assert len(world.sent) == 1 and payout(world)["status"] == "transferred"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["transferred", "pending", "failed"])
async def test_a_payout_from_the_older_version_is_never_sent_again(world, status):
    world.rows["marketplace_payouts"].append({
        "id": "33333333-3333-4333-8333-333333333333", "status": status, "notes": "entitlement:ent", "partner_org_id": PARTNER,
        "partner_earnings_cents": 8000, "currency": "usd", "asset_id": "asset", "stripe_transfer_id": "tr_old" if status == "transferred" else None})
    await world.deliver("evt_2", "checkout.session.async_payment_succeeded")
    payouts.sync_pending_payouts(world, world.settings, partner_org_id=PARTNER)
    assert not world.sent and payout(world)["status"] == status
    assert len(alerts(world)) == (0 if status == "transferred" else 1)


@pytest.mark.asyncio
async def test_a_stop_while_the_partner_asks_for_their_money_is_reported(world):
    account, = world.rows["marketplace_partner_accounts"]
    account["connect_status"] = "onboarding"
    await world.deliver()
    account["connect_status"], world.transfer = "active", Stopped()
    with pytest.raises(Stopped):
        payouts.sync_pending_payouts(world, world.settings, partner_org_id=PARTNER)
    world.transfer = None
    payouts.sync_pending_payouts(world, world.settings, partner_org_id=PARTNER)
    assert len(world.sent) == 1 and len(alerts(world)) == 1


@pytest.mark.asyncio
async def test_a_second_event_during_the_transfer_leaves_no_false_alert(world, monkeypatch):
    def create(**asked):
        world.sent.append(asked)
        payouts._settle_known_payout(world, world.settings, dict(payout(world)))  # The other event finds it marked.
        assert len(alerts(world)) == 1
        return SimpleNamespace(id="tr_1")

    monkeypatch.setattr("app.billing.stripe_connect.stripe.Transfer.create", create)
    await world.deliver()
    assert len(world.sent) == 1 and payout(world)["status"] == "transferred" and not alerts(world)


@pytest.mark.asyncio
async def test_a_bank_payment_under_way_blocks_a_second_purchase_until_it_fails(world):
    from app.marketplace.entitlements import _payment_under_way

    assert not _payment_under_way(world, BUYER, "asset")  # A checkout nobody finished.
    await world.deliver("evt_1", paid="unpaid")
    assert _payment_under_way(world, BUYER, "asset")
    await world.deliver("evt_2", "checkout.session.async_payment_failed", paid="unpaid")
    assert not _payment_under_way(world, BUYER, "asset") and not world.sent
    assert world.rows["marketplace_asset_entitlements"][0]["status"] == "cancelled"
