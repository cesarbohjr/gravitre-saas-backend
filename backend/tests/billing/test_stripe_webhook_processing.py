"""Tests for Stripe webhook event processing edge cases."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest

from app.routers.webhooks import stripe as stripe_webhook_router


class _FakeTable:
    def __init__(self, store: dict[str, list[dict[str, Any]]], name: str):
        self._store = store
        self._name = name
        self._filters: dict[str, Any] = {}
        self._pending_insert: dict[str, Any] | None = None
        self._pending_upsert: dict[str, Any] | None = None
        self._pending_update: dict[str, Any] | None = None
        self._on_conflict: str | None = None

    def select(self, *_cols):
        return self

    def eq(self, key: str, value: Any):
        self._filters[key] = value
        return self

    def limit(self, _n: int):
        return self

    def insert(self, row: dict[str, Any]):
        self._pending_insert = row
        return self

    def upsert(self, row: dict[str, Any], on_conflict: str | None = None):
        self._pending_upsert = row
        self._on_conflict = on_conflict
        return self

    def update(self, row: dict[str, Any]):
        self._pending_update = row
        return self

    def execute(self):
        rows = self._store.setdefault(self._name, [])

        if self._pending_insert is not None:
            row = dict(self._pending_insert)
            rows.append(row)
            self._pending_insert = None
            return MagicMock(data=[row], error=None)

        if self._pending_upsert is not None:
            row = dict(self._pending_upsert)
            conflict_key = self._on_conflict or "org_id"
            conflict_value = row.get(conflict_key)
            existing = next((item for item in rows if item.get(conflict_key) == conflict_value), None)
            if existing:
                existing.update(row)
                stored = existing
            else:
                rows.append(row)
                stored = row
            self._pending_upsert = None
            self._on_conflict = None
            return MagicMock(data=[stored], error=None)

        if self._pending_update is not None:
            row = dict(self._pending_update)
            matches = [
                item
                for item in rows
                if all(item.get(k) == v for k, v in self._filters.items())
            ]
            for item in matches:
                item.update(row)
            self._pending_update = None
            self._filters = {}
            return MagicMock(data=matches, error=None)

        matches = [
            item
            for item in rows
            if all(item.get(k) == v for k, v in self._filters.items())
        ]
        self._filters = {}
        return MagicMock(data=matches, error=None)


class _FakeClient:
    def __init__(self):
        self._store: dict[str, list[dict[str, Any]]] = {}

    def table(self, name: str):
        return _FakeTable(self._store, name)


def _settings() -> MagicMock:
    settings = MagicMock()
    settings.stripe_price_id_node_monthly = "price_node_m"
    settings.stripe_price_id_node_annual = "price_node_a"
    settings.stripe_price_id_control_monthly = "price_control_m"
    settings.stripe_price_id_control_annual = "price_control_a"
    settings.stripe_price_id_command_monthly = "price_command_m"
    settings.stripe_price_id_command_annual = "price_command_a"
    settings.stripe_price_id_starter = "price_starter"
    settings.stripe_price_id_growth = "price_growth"
    settings.stripe_price_id_scale = "price_scale"
    return settings


def test_normalize_subscription_status_maps_incomplete_to_inactive():
    assert stripe_webhook_router._normalize_subscription_status("incomplete") == "inactive"
    assert stripe_webhook_router._normalize_subscription_status("unpaid") == "past_due"
    assert stripe_webhook_router._normalize_subscription_status("active") == "active"


def test_normalize_billing_plan_code_rejects_free():
    assert stripe_webhook_router._normalize_billing_plan_code("free") is None
    assert stripe_webhook_router._normalize_billing_plan_code("control") == "control"


def test_plan_from_subscription_items_skips_metered_and_reads_command():
    settings = _settings()
    settings.stripe_metered_price_id_command = "price_command_metered"
    data = {
        "items": {
            "data": [
                {
                    "price": {
                        "id": "price_command_metered",
                        "recurring": {"usage_type": "metered"},
                    },
                    "quantity": 1,
                },
                {
                    "price": {
                        "id": "price_command_m",
                        "recurring": {"usage_type": "licensed"},
                    },
                    "quantity": 1,
                },
            ]
        }
    }
    assert stripe_webhook_router._plan_from_subscription_items(settings, data) == "command"


@pytest.mark.parametrize("remote_status,expected_status", [("active", "active"), ("trialing", "trialing"), ("incomplete_expired", "inactive")])
def test_checkout_completed_writes_plan_code_from_metadata(monkeypatch, remote_status, expected_status):
    import sys
    import types

    client = _FakeClient()
    settings = _settings()
    org_id = "22222222-2222-2222-2222-222222222222"
    metadata = {"org_id": org_id, "plan_code": "command", "user_id": ""}
    data = {
        "id": "cs_test",
        "customer": "cus_cmd",
        "subscription": "sub_cmd",
        "metadata": metadata,
    }
    monkeypatch.setattr(stripe_webhook_router.stripe.Subscription, "retrieve",
                        lambda _id: {"id": "sub_cmd", "customer": "cus_cmd", "status": remote_status})
    fake_entitlements = types.ModuleType("app.marketplace.entitlements")
    fake_entitlements.fulfill_entitlement_from_checkout = lambda *_a, **_k: None
    monkeypatch.setitem(sys.modules, "app.marketplace.entitlements", fake_entitlements)

    stripe_webhook_router._process_stripe_event(
        client,
        settings,
        "checkout.session.completed",
        data,
        metadata,
        org_id,
        {"id": "evt_checkout_cmd", "type": "checkout.session.completed"},
    )

    assert client._store["subscriptions"][0]["tier"] == "command"
    assert client._store["org_billing"][0]["plan_code"] == "command"
    assert client._store["subscriptions"][0]["status"] == expected_status
    assert client._store["org_billing"][0]["billing_status"] == remote_status


def test_subscription_deleted_writes_complete_terminal_state():
    """subscription.deleted must not leave paid plan_code/tier/price looking active."""
    client = _FakeClient()
    settings = _settings()
    org_id = "33333333-3333-3333-3333-333333333333"
    client._store["subscriptions"] = [
        {
            "org_id": org_id,
            "stripe_subscription_id": "sub_cmd_del",
            "stripe_customer_id": "cus_cmd_del",
            "tier": "command",
            "status": "active",
            "cancel_at_period_end": False,
        }
    ]
    client._store["org_billing"] = [
        {
            "org_id": org_id,
            "stripe_subscription_id": "sub_cmd_del",
            "stripe_customer_id": "cus_cmd_del",
            "plan_code": "command",
            "stripe_price_id": "price_command_m",
            "billing_status": "active",
            "cancel_at_period_end": False,
        }
    ]
    data = {
        "id": "sub_cmd_del",
        "customer": "cus_cmd_del",
        "status": "canceled",
        "metadata": {"org_id": org_id, "plan_code": "command"},
    }

    stripe_webhook_router._process_stripe_event(
        client,
        settings,
        "customer.subscription.deleted",
        data,
        data["metadata"],
        org_id,
        {"id": "evt_sub_del", "type": "customer.subscription.deleted"},
    )

    sub = client._store["subscriptions"][0]
    billing = client._store["org_billing"][0]
    assert sub["status"] == "canceled"
    assert sub["tier"] == "node"
    assert sub["stripe_subscription_id"] is None
    assert billing["billing_status"] == "cancelled"
    assert billing["plan_code"] == "node"
    assert billing["stripe_price_id"] is None
    assert billing["stripe_subscription_id"] is None
    assert billing["cancel_at_period_end"] is False


def test_process_subscription_updated_with_incomplete_status():
    client = _FakeClient()
    settings = _settings()
    org_id = "11111111-1111-1111-1111-111111111111"
    now = int(datetime.now(timezone.utc).timestamp())
    data = {
        "id": "sub_incomplete",
        "customer": "cus_123",
        "status": "incomplete",
        "current_period_start": now,
        "current_period_end": now + 86400,
        "metadata": {"org_id": org_id, "plan_code": "control"},
        "items": {"data": [{"price": {"id": "price_control_m"}, "quantity": 1}]},
    }

    stripe_webhook_router._process_stripe_event(
        client,
        settings,
        "customer.subscription.updated",
        data,
        data["metadata"],
        org_id,
        {"id": "evt_incomplete", "type": "customer.subscription.updated"},
    )

    subscriptions = client._store["subscriptions"]
    assert len(subscriptions) == 1
    assert subscriptions[0]["status"] == "inactive"
    assert subscriptions[0]["tier"] == "control"

    org_billing = client._store["org_billing"]
    assert len(org_billing) == 1
    assert org_billing[0]["billing_status"] == "pending"
    assert org_billing[0]["plan_code"] == "control"


def test_sanitize_org_id():
    assert stripe_webhook_router._sanitize_org_id(None) is None
    assert stripe_webhook_router._sanitize_org_id("") is None
    assert stripe_webhook_router._sanitize_org_id("  ") is None
    assert stripe_webhook_router._sanitize_org_id("org-1") == "org-1"


def test_check_webhook_idempotency_table_reachable():
    from app.billing.webhook_idempotency import check_webhook_idempotency_table

    client = _FakeClient()
    client._store["stripe_webhook_events"] = []
    result = check_webhook_idempotency_table(client)
    assert result["reachable"] is True
    assert result["error"] is None


def test_check_webhook_idempotency_table_missing():
    from app.billing.webhook_idempotency import check_webhook_idempotency_table

    class _MissingTableClient:
        def table(self, _name: str):
            raise Exception('Could not find the table "public.stripe_webhook_events" in the schema cache')

    result = check_webhook_idempotency_table(_MissingTableClient())
    assert result["reachable"] is False
    assert result["error"] == "table_missing"


@pytest.mark.asyncio
async def test_billing_webhook_health_endpoint(monkeypatch):
    from app.routers import billing as billing_router

    settings = MagicMock()
    settings.stripe_webhook_secret = "whsec_test"
    settings.supabase_url = "https://test.supabase.co"
    settings.supabase_service_role_key = "service-role"

    client = _FakeClient()
    client._store["stripe_webhook_events"] = []

    monkeypatch.setattr(billing_router, "create_client", lambda *_args, **_kwargs: client)

    result = await billing_router.billing_webhook_health(settings)
    assert result["status"] == "healthy"
    assert result["webhook_secret_set"] is True
    assert result["idempotency_table"]["reachable"] is True


@pytest.mark.parametrize("remote_status", ["trialing", "active", "past_due"])
def test_billing_page_reconciliation_preserves_stripe_status_and_trial_end(monkeypatch, remote_status):
    from app.routers import billing as billing_router

    client = _FakeClient()
    org_id = "44444444-4444-4444-4444-444444444444"
    trial_end, period_end = 2000000000, 2001000000
    subscription = {"org_id": org_id, "stripe_subscription_id": "sub_reconcile", "current_period_end": "stale"}
    client._store["subscriptions"] = [subscription.copy()]
    client._store["org_billing"] = [{"org_id": org_id, "billing_status": remote_status}]
    remote = {
        "id": "sub_reconcile", "status": remote_status, "customer": "cus_reconcile",
        "trial_end": trial_end, "current_period_end": period_end,
        "metadata": {"plan_code": "node"},
        "items": {"data": [{"price": {"id": "price_node_m", "recurring": {"usage_type": "licensed"}}}]},
    }
    monkeypatch.setattr(billing_router, "init_stripe", lambda *_args: None)
    monkeypatch.setattr(billing_router.stripe.Subscription, "retrieve", lambda _id: remote)
    monkeypatch.setattr(billing_router, "invalidate_org_state", lambda *_args: None)

    assert billing_router._reconcile_plan_from_stripe(client, _settings(), org_id, subscription) == "node"
    billing = client._store["org_billing"][0]
    assert billing["billing_status"] == remote_status
    assert client._store["subscriptions"][0]["status"] == remote_status
    expected_end = trial_end if remote_status == "trialing" else period_end
    assert billing["current_period_end"] == datetime.fromtimestamp(expected_end, tz=timezone.utc).isoformat()


def _standing_after(monkeypatch, start: dict[str, Any], *events: tuple[str, str, str]) -> dict[str, Any]:
    monkeypatch.setattr(stripe_webhook_router, "_write_event", lambda *_a, **_k: None)
    store = {"org_billing": [{"org_id": "o", "plan_code": "node", **start}]}
    client = MagicMock()
    client.table.side_effect = lambda name: _FakeTable(store, name)
    settings = MagicMock(commercial_offers_enabled=False)
    for kind, subscription, status in events:
        if kind == "checkout":
            monkeypatch.setattr("app.billing.stripe.init_stripe", lambda *_a: None)
            monkeypatch.setattr(stripe_webhook_router.stripe.Subscription, "retrieve",
                                lambda _id, status=status: {"customer": "cus", "status": status})
            for name in ("app.services.org_membership.promote_user_to_org_owner", "app.services.org_membership.resolve_user_id_by_email"):
                monkeypatch.setattr(name, lambda *_a: None)
            stripe_webhook_router._apply_stripe_event(
                client, settings, "checkout.session.completed",
                {"id": "cs", "subscription": subscription, "customer": "cus", "metadata": {"plan_code": "command"}},
                {"plan_code": "command"}, "o", {})
            continue
        stripe_webhook_router._apply_stripe_event(
            client, settings, f"customer.subscription.{kind}",
            {"id": subscription, "status": status, "customer": "cus"}, {}, "o", {})
    return store["org_billing"][0]


def test_an_abandoned_payment_form_never_ends_a_paid_plan(monkeypatch):
    row = _standing_after(monkeypatch, {"billing_status": "trialing"}, ("created", "first", "incomplete"),
                          ("created", "paid", "active"), ("updated", "first", "incomplete_expired"), ("deleted", "first", "canceled"))
    assert (row["billing_status"], row["stripe_subscription_id"]) == ("active", "paid")


def test_an_abandoned_payment_form_never_ends_or_renews_a_trial(monkeypatch):
    start = {"billing_status": "trialing", "current_period_end": "2026-12-01T00:00:00+00:00"}
    row = _standing_after(monkeypatch, start, ("created", "first", "incomplete"), ("updated", "first", "incomplete_expired"))
    assert row == {"org_id": "o", "plan_code": "node", **start}


@pytest.mark.parametrize("event", [("deleted", "paid", "canceled"), ("updated", "paid", "unpaid"), ("updated", "paid", "paused")])
def test_the_current_subscription_ending_still_counts(monkeypatch, event):
    row = _standing_after(monkeypatch, {"billing_status": "active", "stripe_subscription_id": "paid"}, event)
    assert row["billing_status"] in {"cancelled", "unpaid", "paused"}


def test_an_active_plan_saved_without_its_subscription_can_still_be_cancelled(monkeypatch):
    row = _standing_after(monkeypatch, {"billing_status": "active", "stripe_subscription_id": None}, ("deleted", "paid", "canceled"))
    assert row["billing_status"] == "cancelled"


@pytest.mark.parametrize("opened", [("created", "new", "incomplete"), ("checkout", "new", "incomplete"), ("updated", "new", "incomplete_expired")])
@pytest.mark.parametrize("standing", ["cancelled", "unpaid", "paused", "past_due", "trialing", "active"])
def test_opening_a_payment_form_neither_gives_nor_takes_access(monkeypatch, standing, opened):
    start = {"billing_status": standing, "stripe_subscription_id": "old" if standing not in {"cancelled", "trialing"} else None}
    assert _standing_after(monkeypatch, start, opened) == {"org_id": "o", "plan_code": "node", **start}


@pytest.mark.parametrize("late", [("updated", "old", "unpaid"), ("updated", "old", "past_due"), ("updated", "old", "paused"),
                                  ("updated", "old", "canceled"), ("deleted", "old", "canceled"), ("checkout", "old", "past_due"),
                                  ("created", "new", "incomplete")])
@pytest.mark.parametrize("paid_by", ["updated", "checkout"])
def test_an_old_subscription_cannot_block_someone_who_paid_on_a_new_one(monkeypatch, paid_by, late):
    row = _standing_after(monkeypatch, {"billing_status": "past_due", "stripe_subscription_id": "old"}, (paid_by, "new", "active"), late)
    assert (row["billing_status"], row["stripe_subscription_id"]) == ("active", "new")


@pytest.mark.parametrize("standing", ["pending", "incomplete"])
def test_a_row_saved_as_pending_before_this_rule_still_ends(monkeypatch, standing):
    row = _standing_after(monkeypatch, {"billing_status": standing, "stripe_subscription_id": "first"}, ("updated", "first", "incomplete_expired"))
    assert row["billing_status"] == "incomplete_expired"
