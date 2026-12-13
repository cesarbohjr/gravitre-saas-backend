"""Focused fail-closed integration contracts (no live sends)."""
from app.plays.prospecting_approval import payload_hash


def test_approval_hash_is_order_independent_and_exact():
    assert payload_hash({"properties":{"email":"a@example.test"},"connector_id":"c"})==payload_hash({"connector_id":"c","properties":{"email":"a@example.test"}})
    assert payload_hash({"properties":{"email":"b@example.test"}})!=payload_hash({"properties":{"email":"a@example.test"}})
