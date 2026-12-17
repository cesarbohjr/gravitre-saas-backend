"""Refused or partial readbacks must remain unverified and explain why."""
from types import SimpleNamespace

from app.services import sealed_read_execution
from app.services import outcome_reconciliation as reconciliation
from app.services.outcome_verification import VerificationEvidence, _assert_requested_fields


def identity():
    return VerificationEvidence(True, "entity_get", action="hubspot.deals.create",
                                read_action="hubspot.deals.get", resource_id="123")


def test_read_refusal_cannot_inherit_entity_existence(monkeypatch):
    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read",
                        lambda *_: SimpleNamespace(success=False, error_code="PERMISSION_BLOCKED"))
    result = _assert_requested_fields(identity(), ctx=SimpleNamespace(connector_id="own"),
                                      request_params={"properties": {"dealname": "Test"}}, require_all=True)
    assert result.verified is False
    assert result.detail == "postcondition_read_refused:PERMISSION_BLOCKED"


def test_unrecognized_exception_text_is_not_exposed(monkeypatch):
    def fail(*_):
        raise RuntimeError("private fixture value")
    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", fail)
    result = _assert_requested_fields(identity(), ctx=SimpleNamespace(connector_id="own"),
                                      request_params={"properties": {"dealname": "Test"}}, require_all=True)
    assert result.verified is False
    assert result.detail == "postcondition_read_refused:unavailable"


def test_known_refusal_survives_reconciliation_without_enabling_retry(monkeypatch):
    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read",
                        lambda *_: SimpleNamespace(success=False, error_code="PREFLIGHT_STALE"))
    monkeypatch.setattr(reconciliation, "_registered", lambda a: a)
    result = reconciliation._reconcile_by_id(SimpleNamespace(connector_id="own"), "hubspot",
                                               "deals", "hubspot.deals.create", "123",
                                               {"properties": {"dealname": "Test"}}, require_all=True)
    assert result.state == "unknown"
    assert result.detail == "postcondition_read_refused:PREFLIGHT_STALE"
    assert result.evidence["verified"] is False


def test_concrete_write_does_not_compare_preferred_provider_as_record_property(monkeypatch):
    def get(_ctx, action, params):
        assert action == "hubspot.deals.get"
        assert "preferred_vendor" not in params["properties"]
        assert params["connector_id"] == "own"
        assert params["include_evidence"] is True
        return SimpleNamespace(success=True, connector_id="own", action=action, data={
            "deal": {"id": "123", "properties": {"dealname": "Test", "pipeline": "default"}},
            "evidence": {"system": "hubspot", "record_type": "deal", "record_id": "123",
                         "associated_contact_ids": ["456"]},
        })
    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", get)
    result = _assert_requested_fields(identity(), ctx=SimpleNamespace(connector_id="own"), request_params={
        "preferred_vendor": "hubspot", "contact_id": "456",
        "properties": {"dealname": "Test", "pipeline": "default"},
    }, require_all=True)
    assert result.verified is True
    assert {x["field"] for x in result.compared} == {"dealname", "pipeline", "contact_id"}


def test_same_name_inside_provider_properties_still_requires_match(monkeypatch):
    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", lambda *_: SimpleNamespace(
        success=True, connector_id="own", action="hubspot.deals.get", data={"deal": {"id": "123", "properties": {"dealname": "Test"}}},
    ))
    result = _assert_requested_fields(identity(), ctx=SimpleNamespace(connector_id="own"), request_params={
        "preferred_vendor": "hubspot", "properties": {"dealname": "Test", "preferred_vendor": "buyer-owned"},
    }, require_all=True)
    assert result.verified is False
    assert result.detail == "requested_field_unobserved"
    assert result.field == "preferred_vendor"


def test_wrong_account_readback_cannot_verify_matching_record(monkeypatch):
    monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", lambda *_: SimpleNamespace(
        success=True, connector_id="other", action="hubspot.deals.get",
        data={"deal": {"id": "123", "properties": {"dealname": "Test"}}},
    ))
    out = _assert_requested_fields(identity(), ctx=SimpleNamespace(connector_id="own"),
                                  request_params={"properties": {"dealname": "Test"}}, require_all=True)
    assert out.verified is False
    assert out.detail == "readback_source_mismatch"
