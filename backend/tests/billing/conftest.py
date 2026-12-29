"""What a workspace pays for is read from Stripe. Unless a test says otherwise, Stripe has just what its events said so far."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def stripe_has_what_its_events_said(monkeypatch, request):
    if request.node.get_closest_marker("asks_stripe"):
        return
    from app.billing import current_plan

    said: dict = {}

    def plans(_settings, _customers, seen):
        said[seen["id"]] = current_plan.with_period(seen)
        return list(said.values())

    monkeypatch.setattr(current_plan, "_plans_at_stripe", plans)
    monkeypatch.setattr("app.routers.webhooks.stripe._customer_is_theirs", lambda *_a: True)
