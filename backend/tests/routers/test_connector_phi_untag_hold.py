"""Compliance PHI stop: a connector can be tagged PHI-capable, but the tag is not removed on hold."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.config import Settings
from app.routers import enterprise
from app.routers.enterprise import ConnectorPhiUpdate, update_connector_phi_route
from app.services import hipaa_service
from app.services.hipaa_service import PhiUntagRefused, set_connector_phi_capable


class _Client:
    def __init__(self, found=True):
        self.updates: list[dict] = []
        self.found = found

    def table(self, name):
        assert name == "connectors"
        return self

    def update(self, payload):
        self.updates.append(payload)
        return self

    def eq(self, *_a):
        return self

    def execute(self):
        return SimpleNamespace(data=[{"id": "c", **self.updates[-1]}] if self.found else [])


@pytest.fixture
def route(monkeypatch):
    audits: list[dict] = []
    monkeypatch.setattr(hipaa_service, "write_audit_event", lambda _c, **event: audits.append(event))

    def call(value, *, settings=SimpleNamespace(), found=True):
        client = _Client(found)
        monkeypatch.setattr(enterprise, "shared_service_client", lambda *_a, **_k: client)
        connector = uuid4()
        try:
            result = update_connector_phi_route(connector, ConnectorPhiUpdate(phiCapable=value),
                                                ({"user_id": "admin-1"}, "org-1"), settings)
        except HTTPException as exc:
            result = exc
        return result, client, str(connector)

    return call, audits


def test_removing_the_tag_is_off_by_default():
    assert Settings.model_fields["phi_connector_untag_allowed"].default is False


def test_tagging_a_connector_is_allowed_and_audited(route):
    call, audits = route
    result, client, connector = call(True)

    assert result == {"connectorId": connector, "phiCapable": True}
    assert client.updates == [{"phi_capable": True}]
    assert [(a["action"], a["resource_id"], a["actor_id"], a["metadata"]) for a in audits] == [
        ("connector.phi_capable.updated", connector, "admin-1", {"phiCapable": True})]


@pytest.mark.parametrize("settings", [SimpleNamespace(), SimpleNamespace(phi_connector_untag_allowed=False),
                                      SimpleNamespace(phi_connector_untag_allowed="true")])
def test_removing_the_tag_is_refused_and_nothing_is_written(route, settings):
    call, audits = route
    result, client, _connector = call(False, settings=settings)

    assert isinstance(result, HTTPException) and result.status_code == 409
    assert result.detail["code"] == "phi_untag_on_hold"
    assert client.updates == [] and audits == []


def test_with_the_owner_setting_the_tag_is_removed_and_audited(route):
    call, audits = route
    result, client, connector = call(False, settings=SimpleNamespace(phi_connector_untag_allowed=True))

    assert result == {"connectorId": connector, "phiCapable": False}
    assert client.updates == [{"phi_capable": False}]
    assert [a["metadata"] for a in audits] == [{"phiCapable": False}]


def test_an_unknown_connector_is_still_not_found(route):
    call, _audits = route
    result, _client, _connector = call(True, found=False)

    assert isinstance(result, HTTPException) and result.status_code == 404


def test_any_other_caller_of_the_service_is_refused_by_default():
    client = _Client()
    with pytest.raises(PhiUntagRefused):
        set_connector_phi_capable(client, org_id="org-1", connector_id="c", phi_capable=False, actor_id="a")
    assert client.updates == []
