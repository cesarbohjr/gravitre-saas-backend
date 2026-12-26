"""Compliance service tests (STA-81 / STA-82)."""
from app.services.compliance_service import build_soc2_evidence_bundle, redact_text


def test_redact_text_strict_hashes_email():
    result = redact_text("Contact user@example.com today", mode="strict")
    assert "user@example.com" not in result
    assert result.startswith("Contact ")


def test_soc2_bundle_redacts_metadata():
    bundle = build_soc2_evidence_bundle(
        org_id="org-1",
        audit_logs=[{"action": "tool.invoke.completed", "details": {"email": "a@b.com"}}],
        tool_events=[],
        connector_events=[],
        admin_events=[],
    )
    assert bundle["summary"]["auditLogCount"] == 1
    assert "a@b.com" not in str(bundle)


def test_record_ids_survive_redaction_but_real_numbers_do_not():
    from app.services.compliance_service import redact_metadata

    record = "88897765-0821-4123-9876-365a49a92bea"
    digits = "12345678-1234-4123-8123-123456789012"
    for mode in ("standard", "strict"):
        assert redact_metadata({"workflow_id": record, "ids": [digits]}, mode=mode) == {
            "workflow_id": record, "ids": [digits]}
        text = redact_text(f"Run {record} used 4111-1111-1111-1111 and 123-45-6789 for {digits}@example.com", mode=mode)
        assert record in text and "4111" not in text and "6789" not in text and "example.com" not in text
        for near in ("4111 1111 1111 1111", "4111111111111111", "88897765-0821-4123-9876", f"9{digits}", f"{digits}-4111"):
            assert "[REDACTED_CARD]" in redact_text(near, mode=mode), near
    assert "[REDACTED_PHONE]" in redact_text(f"Call 555-123-4567 about {record}", mode="strict")
