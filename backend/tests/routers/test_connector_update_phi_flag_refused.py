"""A connector update never sets the PHI flag; the admin compliance route is its one authority."""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.routers import connectors
from app.routers.connectors import ConnectorUpdateRequest, update_connector_route


class _Client:
    def __init__(self):
        self.writes: list = []

    def table(self, name):
        client = self

        class Query:
            def __getattr__(self, method):
                def call(*args, **_kwargs):
                    if method in {"update", "insert", "upsert", "delete"}:
                        client.writes.append((name, method, args))
                    return self
                return call

            def execute(self):
                return SimpleNamespace(data=[{"id": "c", "config": {}}])

        return Query()


def _update(monkeypatch, body):
    client = _Client()
    tagged: list = []
    monkeypatch.setattr(connectors, "shared_service_client", lambda *_a, **_k: client)
    monkeypatch.setattr("app.services.hipaa_service.set_connector_phi_capable",
                        lambda *a, **k: tagged.append((a, k)))
    monkeypatch.setattr(connectors, "write_audit_event", lambda *_a, **_k: None)
    call = update_connector_route(uuid4(), ConnectorUpdateRequest(**body), ({"user_id": "u-1"}, "org-1"),
                                  "production", SimpleNamespace())
    return call, client, tagged


@pytest.mark.parametrize("value", [True, False])
def test_a_phi_flag_in_a_connector_update_is_refused_and_nothing_is_written(monkeypatch, value):
    call, client, tagged = _update(monkeypatch, {"phiCapable": value, "name": "Renamed"})

    with pytest.raises(HTTPException) as refused:
        asyncio.run(call)
    assert refused.value.status_code == 409
    assert refused.value.detail["code"] == "phi_flag_not_set_here"
    assert tagged == [] and client.writes == []  # not the flag, and not the rename sent with it


def test_an_update_without_the_phi_flag_still_applies(monkeypatch):
    call, client, tagged = _update(monkeypatch, {"name": "Renamed"})
    monkeypatch.setattr(connectors, "get_connector_route_alias", _returns({"id": "c"}), raising=False)
    try:
        asyncio.run(call)
    except Exception as exc:  # the response assembly after the write is not under test here
        assert not isinstance(exc, HTTPException) or exc.status_code != 409
    assert tagged == []
    assert [(name, method, args[0]) for name, method, args in client.writes if method == "update"][:1] == [
        ("connectors", "update", {"name": "Renamed"})]


def _returns(value):
    async def call(*_a, **_k):
        return value
    return call
