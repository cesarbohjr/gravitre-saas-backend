"""N4 gap 7 (owner decision): measure, with idempotency off, the writes that would take a claim.

Info log only: identifiers, no payload, no behaviour change, default unchanged.
"""
from __future__ import annotations

import contextlib
import logging
from types import SimpleNamespace
from unittest.mock import patch

from app.services import tool_service
from app.services.tool_types import ToolContext
from app.services.write_authority import write_authority


class _Stop(Exception):
    pass


def _stop_executor(*_a, **_k):
    raise _Stop


def _invoke(action, params, *, enabled):
    settings = SimpleNamespace(write_authority_mode="shadow", write_invoke_idempotency_enabled=enabled,
                               disable_connectors=False)
    ctx = ToolContext(settings=settings, client=None, org_id="org-1", actor_id="user-1", run_id=None)
    with (
        patch.object(tool_service, "_resolve_tool_executor", return_value=_stop_executor),
        patch.object(tool_service, "enforce_rate_limit"),
        patch.object(tool_service, "write_audit_event"),
        patch("app.services.write_invoke_idempotency.claim_write_invoke", side_effect=_Stop),
        patch("app.services.capability_availability.is_capability_action", return_value=False),
        patch("app.capability_ontology.resolver.resolve_capability_invoke_action", return_value=None),
        write_authority("human", "test"),
        # The stub provider stops the call; only the log is under test.
        contextlib.suppress(Exception),
    ):
        tool_service.invoke_tool(ctx, action, params)


def test_a_write_with_idempotency_off_logs_would_claim_with_identifiers_only(caplog):
    with caplog.at_level(logging.INFO, logger="app.services.tool_service"):
        _invoke("hubspot.contacts.update", {"id": "C-1", "email": "secret@example.com"}, enabled=False)
    lines = [r.getMessage() for r in caplog.records if "write_idempotency_would_claim" in r.getMessage()]
    assert lines == ["write_idempotency_would_claim org_id=org-1 action=hubspot.contacts.update run_id=None"]
    assert "secret@example.com" not in caplog.text


def test_no_would_claim_for_a_read_or_when_claims_are_on(caplog):
    with caplog.at_level(logging.INFO, logger="app.services.tool_service"):
        _invoke("hubspot.contacts.get", {"id": "C-1"}, enabled=False)
        _invoke("hubspot.contacts.update", {"id": "C-1"}, enabled=True)
    assert "write_idempotency_would_claim" not in caplog.text


def test_the_default_stays_off():
    from app.config import Settings

    assert Settings.model_fields["write_invoke_idempotency_enabled"].default is False
