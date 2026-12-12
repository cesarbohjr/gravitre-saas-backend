from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.services import tool_service, write_invoke_idempotency
from app.services.tool_types import NormalizedResult


@pytest.mark.parametrize("outcome", ["unavailable", "claim_lost"])
def test_unconfirmed_provider_success_never_returns_success(monkeypatch, outcome):
    finalize = Mock(return_value=SimpleNamespace(outcome=outcome))
    audit = Mock()
    monkeypatch.setattr(write_invoke_idempotency, "finalize_write_invoke", finalize)
    monkeypatch.setattr(tool_service, "_write_tool_audit", audit)
    ctx = SimpleNamespace(client=object(), org_id="org")
    result = NormalizedResult(success=True, action="fixture.write", connector_id="connector")
    actual = tool_service._finalize_dispatched_write(
        ctx, "fixture.write", result, key="key", token="token", connector_id="connector")
    assert not actual.success
    assert actual.error_code == "outcome_uncertain"
    finalize.assert_called_once()
    audit.assert_called_once()
