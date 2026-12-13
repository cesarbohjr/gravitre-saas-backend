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


def test_every_logger_call_in_tool_service_resolves_to_the_module_logger():
    """C01: both fail-closed paths log through ``logger`` (finalize and recovery cleanup).

    Without a module-level ``logger`` the recovery cleanup path raised NameError instead
    of refusing dispatch with ``write_idempotency_unavailable``.
    """
    import ast
    import inspect
    import logging

    tree = ast.parse(inspect.getsource(tool_service))
    module_names = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    used = {
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "logger"
    }
    assert used, "expected the finalize and recovery-cleanup paths to log"
    assert "logger" in module_names
    assert isinstance(tool_service.logger, logging.Logger)
    assert tool_service.logger.name == "app.services.tool_service"
