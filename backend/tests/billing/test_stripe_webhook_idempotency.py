"""Tests for Stripe webhook event idempotency."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from app.billing.webhook_idempotency import claim_webhook_event, finish_webhook_event, release_webhook_event_claim


class FakeClient:
    def __init__(self):
        self._store: dict[str, dict] = {}

    def table(self, name: str):
        return _FakeTable(self._store)


class _FakeTable:
    def __init__(self, store: dict[str, dict]):
        self._store = store
        self._filters: dict[str, str] = {}
        self._pending_insert: dict | None = None
        self._pending_update: dict | None = None
        self._delete = False

    def update(self, row: dict):
        self._pending_update = row
        return self

    def select(self, *_cols):
        return self

    def eq(self, key: str, value: str):
        self._filters[key] = value
        return self

    def limit(self, _n: int):
        return self

    def insert(self, row: dict):
        self._pending_insert = row
        return self

    def delete(self):
        self._delete = True
        return self

    def execute(self):
        if self._pending_insert is not None:
            row = self._pending_insert
            key = row["stripe_event_id"]
            if key in self._store:
                raise Exception('duplicate key value violates unique constraint "23505"')
            self._store[key] = row
            self._pending_insert = None
            return MagicMock(data=[row])

        matches = [row for row in self._store.values() if all(row.get(k) == v for k, v in self._filters.items())]
        if self._pending_update is not None:
            for row in matches:
                row.update(self._pending_update)
        if self._delete:
            for row in matches:
                del self._store[row["stripe_event_id"]]
        return MagicMock(data=[dict(row) for row in matches])


def _left_unfinished(client: FakeClient, event: str, minutes: float) -> None:
    client._store[event]["processed_at"] = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def test_an_event_is_done_only_after_it_was_processed():
    client = FakeClient()
    standing, claim = claim_webhook_event(client, "evt_1", "customer.subscription.updated", "org-1")
    assert standing == "mine"
    assert claim_webhook_event(client, "evt_1", "customer.subscription.updated", "org-1") == ("busy", None)
    finish_webhook_event(client, "evt_1", claim)
    assert claim_webhook_event(client, "evt_1", "customer.subscription.updated", "org-1") == ("done", None)
    _left_unfinished(client, "evt_1", 60 * 24 * 30)
    assert claim_webhook_event(client, "evt_1", "customer.subscription.updated", "org-1") == ("done", None)


def test_a_failed_event_can_be_tried_again_at_once():
    client = FakeClient()
    _, claim = claim_webhook_event(client, "evt_fail", "checkout.session.completed", "org-3")
    release_webhook_event_claim(client, "evt_fail", claim)
    assert claim_webhook_event(client, "evt_fail", "checkout.session.completed", "org-3")[0] == "mine"


def test_an_event_left_by_a_stopped_server_is_taken_over_once():
    client = FakeClient()
    _, first = claim_webhook_event(client, "evt_stop", "customer.subscription.deleted", "org-1")
    _left_unfinished(client, "evt_stop", 9)
    assert claim_webhook_event(client, "evt_stop", "customer.subscription.deleted", "org-1") == ("busy", None)
    _left_unfinished(client, "evt_stop", 11)
    standing, second = claim_webhook_event(client, "evt_stop", "customer.subscription.deleted", "org-1")
    assert standing == "mine" and second != first
    assert claim_webhook_event(client, "evt_stop", "customer.subscription.deleted", "org-1") == ("busy", None)
    # The first server was only slow. It can neither finish nor give back what is no longer its own.
    finish_webhook_event(client, "evt_stop", first)
    release_webhook_event_claim(client, "evt_stop", first)
    assert client._store["evt_stop"]["claim_id"] == second


def test_a_row_from_before_the_column_counts_as_done():
    client = FakeClient()
    client._store["evt_old"] = {"stripe_event_id": "evt_old", "event_type": "x", "org_id": None, "processed_at": "2026-01-01T00:00:00+00:00"}
    assert claim_webhook_event(client, "evt_old", "x", None) == ("done", None)


def test_a_claim_whose_start_is_unknown_is_not_taken_over():
    client = FakeClient()
    claim_webhook_event(client, "evt_odd", "x", None)
    client._store["evt_odd"]["processed_at"] = None
    assert claim_webhook_event(client, "evt_odd", "x", None) == ("busy", None)


def _route(monkeypatch, client, process, event_id="evt_route"):
    from app.routers.webhooks import stripe as router

    event = {"id": event_id, "type": "invoice.payment_succeeded", "data": {"object": {"metadata": {"org_id": "org-1"}}}}
    settings, request = MagicMock(stripe_webhook_secret="whsec_test"), MagicMock(headers={"stripe-signature": "sig"})

    async def body():
        return b"{}"

    request.body = body
    monkeypatch.setattr(router, "verify_webhook", lambda *_a, **_k: event)
    monkeypatch.setattr(router, "shared_service_client", lambda *_a, **_k: client)
    monkeypatch.setattr(router, "_process_stripe_event", process)
    return lambda: router.stripe_webhook(request, settings)


@pytest.mark.asyncio
async def test_a_server_stopped_mid_event_loses_nothing(monkeypatch):
    from fastapi import HTTPException

    class Stopped(BaseException):
        """The process ends here: no code of ours runs after it."""

    client, tries = FakeClient(), []

    def process(*_a, **_k):
        tries.append(1)
        if len(tries) == 1:
            raise Stopped

    deliver = _route(monkeypatch, client, process)
    with pytest.raises(Stopped):
        await deliver()
    with pytest.raises(HTTPException) as early:  # Stripe is told to come back, not that it was received.
        await deliver()
    assert early.value.status_code == 409 and len(tries) == 1
    _left_unfinished(client, "evt_route", 11)
    assert await deliver() == {"received": True}
    assert await deliver() == {"status": "already_processed", "received": True}
    assert len(tries) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["finish_webhook_event", "release_webhook_event_claim"])
async def test_a_database_that_goes_away_mid_event_never_makes_it_look_done(monkeypatch, broken):
    from app.routers.webhooks import stripe as router

    client, tries, away = FakeClient(), [], [True]
    real = getattr(router, broken)

    def sometimes(*args):
        if away[0]:
            raise RuntimeError("database away")
        return real(*args)

    def process(*_a, **_k):
        tries.append(1)
        if broken.startswith("release") and away[0]:
            raise RuntimeError("database away")

    monkeypatch.setattr(router, broken, sometimes)
    deliver = _route(monkeypatch, client, process)
    with pytest.raises(RuntimeError, match="database away"):
        await deliver()
    away[0] = False
    if "evt_route" in client._store:
        _left_unfinished(client, "evt_route", 11)
    assert await deliver() == {"received": True} and len(tries) == 2


@pytest.mark.asyncio
async def test_stripe_webhook_handler_skips_duplicate(monkeypatch):
    from app.routers.webhooks import stripe as stripe_webhook_router

    client = FakeClient()
    finish_webhook_event(client, "evt_dup", claim_webhook_event(client, "evt_dup", "customer.subscription.updated", "org-5")[1])

    settings = MagicMock()
    settings.stripe_webhook_secret = "whsec_test"
    settings.supabase_url = "https://test.supabase.co"
    settings.supabase_service_role_key = "service-role"

    event = MagicMock()
    event.id = "evt_dup"
    event.type = "customer.subscription.updated"
    event.get = lambda key, default=None: {
        "id": "evt_dup",
        "type": "customer.subscription.updated",
        "data": {"object": {"metadata": {"org_id": "org-5"}}},
    }.get(key, default)

    request = MagicMock()
    async def _body():
        return b"{}"
    request.body = _body
    request.headers = {"stripe-signature": "sig"}

    monkeypatch.setattr(stripe_webhook_router, "verify_webhook", lambda *_args, **_kwargs: event)
    monkeypatch.setattr(stripe_webhook_router, "create_client", lambda *_args, **_kwargs: client)

    result = await stripe_webhook_router.stripe_webhook(request, settings)
    assert result["status"] == "already_processed"


@pytest.mark.asyncio
async def test_billing_webhook_route_delegates_to_canonical_handler(monkeypatch):
    from app.routers import billing as billing_router

    called = {"value": False}

    async def _fake_stripe_webhook(request, settings):
        called["value"] = True
        return {"received": True}

    monkeypatch.setattr(
        "app.routers.webhooks.stripe.stripe_webhook",
        _fake_stripe_webhook,
    )

    request = MagicMock()
    settings = MagicMock()
    result = await billing_router.handle_webhook(request, settings)
    assert called["value"] is True
    assert result == {"received": True}


class _MissingIdempotencyTableClient:
    def table(self, _name: str):
        raise Exception(
            'Could not find the table "public.stripe_webhook_events" in the schema cache'
        )


def test_missing_idempotency_table_fails_closed_before_claim():
    client = _MissingIdempotencyTableClient()
    with pytest.raises(RuntimeError, match="idempotency storage unavailable"):
        claim_webhook_event(client, "evt_missing", "invoice.payment_succeeded", "org-1")


@pytest.mark.asyncio
async def test_missing_idempotency_storage_returns_retryable_503(monkeypatch):
    from fastapi import HTTPException
    from app.routers.webhooks import stripe as stripe_webhook_router

    settings = MagicMock()
    settings.stripe_webhook_secret = "whsec_test"
    event = {
        "id": "evt_missing_route",
        "type": "invoice.payment_succeeded",
        "data": {"object": {"metadata": {"org_id": "org-1"}}},
    }
    request = MagicMock()
    async def _body():
        return b"{}"
    request.body = _body
    request.headers = {"stripe-signature": "sig"}
    monkeypatch.setattr(stripe_webhook_router, "verify_webhook", lambda *_args, **_kwargs: event)
    monkeypatch.setattr(stripe_webhook_router, "shared_service_client", lambda *_args, **_kwargs: _MissingIdempotencyTableClient())
    with pytest.raises(HTTPException) as caught:
        await stripe_webhook_router.stripe_webhook(request, settings)
    assert caught.value.status_code == 503


@pytest.mark.asyncio
async def test_duplicate_delivery_acknowledged_after_success(monkeypatch):
    from app.routers.webhooks import stripe as stripe_webhook_router

    client = FakeClient()
    event = {
        "id": "evt_duplicate_route",
        "type": "invoice.payment_succeeded",
        "data": {"object": {"metadata": {"org_id": "org-1"}}},
    }
    settings = MagicMock()
    settings.stripe_webhook_secret = "whsec_test"
    request = MagicMock()
    async def _body():
        return b"{}"
    request.body = _body
    request.headers = {"stripe-signature": "sig"}
    called = {"count": 0}
    def process(*_args, **_kwargs):
        called["count"] += 1
    monkeypatch.setattr(stripe_webhook_router, "verify_webhook", lambda *_args, **_kwargs: event)
    monkeypatch.setattr(stripe_webhook_router, "shared_service_client", lambda *_args, **_kwargs: client)
    monkeypatch.setattr(stripe_webhook_router, "_process_stripe_event", process)
    assert await stripe_webhook_router.stripe_webhook(request, settings) == {"received": True}
    assert await stripe_webhook_router.stripe_webhook(request, settings) == {"status": "already_processed", "received": True}
    assert called["count"] == 1


@pytest.mark.asyncio
async def test_webhook_retries_after_storage_recovers(monkeypatch):
    from fastapi import HTTPException
    from app.routers.webhooks import stripe as router

    healthy_client = FakeClient()
    clients = [_MissingIdempotencyTableClient(), healthy_client]
    event = {
        "id": "evt_recovered_route",
        "type": "invoice.payment_succeeded",
        "data": {"object": {"metadata": {"org_id": "org-1"}}},
    }
    settings = MagicMock()
    settings.stripe_webhook_secret = "whsec_test"
    request = MagicMock()
    async def _body():
        return b"{}"
    request.body = _body
    request.headers = {"stripe-signature": "sig"}
    calls = {"count": 0}
    def process(*_args, **_kwargs):
        calls["count"] += 1
    monkeypatch.setattr(router, "verify_webhook", lambda *_args, **_kwargs: event)
    monkeypatch.setattr(router, "shared_service_client", lambda *_args, **_kwargs: clients.pop(0) if clients else healthy_client)
    monkeypatch.setattr(router, "_process_stripe_event", process)
    with pytest.raises(HTTPException) as caught:
        await router.stripe_webhook(request, settings)
    assert caught.value.status_code == 503
    assert await router.stripe_webhook(request, settings) == {"received": True}
    assert await router.stripe_webhook(request, settings) == {"status": "already_processed", "received": True}
    assert calls["count"] == 1
