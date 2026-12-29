"""Shared Supabase clients must not multiplex one HTTP/2 connection across threads."""
from __future__ import annotations

import httpx

from app.core import db
from app.core.db_transport import LeanTransport


def test_shared_http_options_use_http1_pool() -> None:
    http = db.shared_http_options().httpx_client
    assert isinstance(http, httpx.Client)
    # Speaks HTTP/1.1 only: one connection, one request at a time. See test_db_transport.py.
    assert isinstance(http._transport, LeanTransport)  # noqa: SLF001
    assert http._transport._expiry == 30.0  # noqa: SLF001
    assert http._transport._room._initial_value == 100  # noqa: SLF001


def test_shared_service_client_is_built_with_http1(monkeypatch) -> None:
    db.clear_shared_service_clients()
    seen: dict = {}

    def _create(url, key, options=None):
        seen["options"] = options
        return object()

    monkeypatch.setattr(db, "create_client", _create)
    monkeypatch.setattr(db.supabase, "create_client", _create)
    settings = type("S", (), {"supabase_url": "https://x.supabase.co", "supabase_service_role_key": "k"})()
    try:
        db.shared_service_client(settings, _create)
    finally:
        db.clear_shared_service_clients()
    assert isinstance(seen["options"].httpx_client._transport, LeanTransport)  # noqa: SLF001
