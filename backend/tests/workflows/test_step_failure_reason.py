"""M1 (d) diagnostics: a failed connector step says why without exposing the call.

Integration's approved run stored only ``step_failed`` "Step execution failed";
the real cause (``PARAMETER_UNRESOLVED``) was visible only through a diagnostic
wrapper. The stored message now carries the connector's reason code when it is a
plain identifier; the provider message and the arguments stay out.
"""
from __future__ import annotations

import pytest

from app.workflows.handlers import ToolStepFailedError


@pytest.mark.parametrize("code,expected", [
    ("PARAMETER_UNRESOLVED", "PARAMETER_UNRESOLVED"),
    ("outcome_uncertain", "outcome_uncertain"),
    (None, None), ("", None),
    ("ticket 4242 not found", None),          # free text is not a reason code
    ("x" * 65, None), ("1BAD", None), ("CODE\nINJECT", None),
])
def test_only_plain_identifiers_become_reason_codes(code, expected):
    exc = ToolStepFailedError("freshservice.tickets.get failed: detail", action="freshservice.tickets.get", reason_code=code)
    assert exc.reason_code == expected
    assert isinstance(exc, RuntimeError)  # existing callers that catch RuntimeError are unchanged


def test_refused_read_through_the_real_handler_carries_its_reason(monkeypatch):
    """InvokeToolHandler.execute with a refused connector result: typed error, message unchanged."""
    from types import SimpleNamespace

    from app.workflows import handlers
    from app.workflows.registry import StepContext

    monkeypatch.setattr(handlers, "_enforce_canvas_write_authority", lambda _ctx: None)
    monkeypatch.setattr("app.services.action_selection_gate.gate_workflow_invoke", lambda *, action, args: action)
    monkeypatch.setattr(handlers, "_invoke_canvas_registered_tool", lambda *_a, **_k: SimpleNamespace(
        success=False, error_code="PARAMETER_UNRESOLVED",
        error_message="I need one more detail before I can look that up."))
    context = StepContext(settings=SimpleNamespace(), org_id="org", user_id=None, run_id="run", environment_name="synthetic",
                          step_id="sla-ticket-context", step_type="invoke_tool", step_index=0,
                          config={"action": "freshservice.tickets.get", "params": {"ticket_id": 42}},
                          parameters={}, step_outputs={}, client=None, is_dry_run=False)
    with pytest.raises(ToolStepFailedError) as caught:
        handlers.InvokeToolHandler().execute(context)
    assert caught.value.reason_code == "PARAMETER_UNRESOLVED"
    assert caught.value.action == "freshservice.tickets.get"
    assert str(caught.value) == "freshservice.tickets.get failed: I need one more detail before I can look that up."
