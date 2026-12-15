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
