"""A Stripe account connected with a saved key is signed in. Without one it isn't, and when that can't be read nobody knows."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.capabilities.registry import connected_vendors
from app.connectors import connection_health, stripe_api
from tests.services.fake_supabase_db import FakeSupabaseDB

ORG = "00000000-0000-4000-8000-00000000c0de"


@pytest.fixture(autouse=True)
def fresh():
    connection_health._auth_status_cache.clear()
    yield
    connection_health._auth_status_cache.clear()


def saved(monkeypatch, key):
    db = FakeSupabaseDB()
    db.tables["connectors"] = [{"id": "c", "org_id": ORG, "type": "stripe", "vendor": "stripe", "name": "Stripe", "status": "active", "environment": "production", "config": {}, "deleted_at": None}]

    def secret(_client, connector_id, name, _settings, *, org_id):
        assert (connector_id, org_id) == ("c", ORG)
        if isinstance(key, Exception):
            raise key
        return key if name == "secret_key" else None

    monkeypatch.setattr(stripe_api, "get_decrypted_secret", secret)
    return db


@pytest.mark.parametrize("key, status, usable", [("sk_made_up", "connected", {"stripe"}), (None, "pending_auth", set()), (RuntimeError("down"), "unreachable", set())], ids=["saved", "none", "unread"])
def test_a_saved_key_is_what_counts(monkeypatch, key, status, usable):
    from app.config import get_settings

    db = saved(monkeypatch, key)
    assert connection_health.resolve_connector_auth_status(db, ORG, "c", "stripe", SimpleNamespace(encryption_key="")) == status
    connection_health._auth_status_cache.clear()
    assert connected_vendors(db, ORG, settings=get_settings()) == usable


def test_not_being_able_to_tell_does_not_change_what_is_saved():
    assert connection_health.map_auth_status_to_connector_status("unreachable", "active") == "active"
