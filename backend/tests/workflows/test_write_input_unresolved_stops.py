"""Owner decision 2 (#638): a write never runs with an input the run could not establish.

A write's bound input (``$NAME`` or ``from_step``) that resolves to nothing stops the step
before any provider call, with reason ``WRITE_INPUT_UNRESOLVED``. Reads, literals and
resolved writes are unchanged.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.workflows import handlers
from app.workflows.handlers import WRITE_INPUT_UNRESOLVED, ToolStepFailedError
from app.workflows.registry import StepContext


@pytest.fixture
def calls(monkeypatch):
    made: list[tuple[str, dict]] = []
    monkeypatch.setattr(handlers, "_enforce_canvas_write_authority", lambda _ctx: None)
    monkeypatch.setattr("app.services.action_selection_gate.gate_workflow_invoke", lambda *, action, args: action)

    def provider(_ctx, action, params, **_k):
        made.append((action, dict(params)))
        return SimpleNamespace(success=True, action=action, to_step_output=lambda: {"ok": True})

    monkeypatch.setattr(handlers, "_invoke_canvas_registered_tool", provider)
    monkeypatch.setattr(handlers, "_attach_step_verification", lambda _c, _a, _p, _r, snapshot: snapshot)
    return made


def _run(action: str, sources: dict, parameters: dict | None = None, step_outputs: dict | None = None):
    context = StepContext(settings=SimpleNamespace(), org_id="org", user_id=None, run_id="run",
                          environment_name="synthetic", step_id="write", step_type="invoke_tool", step_index=3,
                          config={"action": action, "param_sources": sources}, parameters=parameters or {},
                          step_outputs=step_outputs or {}, client=None, is_dry_run=False)
    return handlers.InvokeToolHandler().execute(context)


@pytest.mark.parametrize("sources,step_outputs", [
    ({"deal_id": "$DEAL_ID", "properties": "$DEAL_PROPERTIES"}, {}),
    ({"deal_id": {"from_step": "analyze", "path": ["selection", "deal_id"]}}, {"analyze": {"selection": {}}}),
    ({"deal_id": {"from_step": "analyze", "path": ["selection", "deal_id"]}}, {}),
])
def test_an_unresolved_write_input_stops_before_the_provider(calls, sources, step_outputs):
    with pytest.raises(ToolStepFailedError) as caught:
        _run("capability.crm.deal.update", sources, step_outputs=step_outputs)
    assert caught.value.reason_code == WRITE_INPUT_UNRESOLVED
    assert "deal_id" in str(caught.value)
    assert calls == []


def test_a_write_whose_inputs_resolved_in_the_run_proceeds(calls):
    _run("capability.crm.deal.update",
         {"deal_id": {"from_step": "analyze", "path": ["selection", "deal_id"]},
          "properties": {"from_step": "analyze", "path": ["selection", "properties"]}},
         step_outputs={"analyze": {"selection": {"deal_id": "D-1", "properties": {"dealstage": "x"}}}})
    assert [(a, p["deal_id"]) for a, p in calls] == [("capability.crm.deal.update", "D-1")]


def test_a_read_with_an_unresolved_input_is_not_refused_here(calls):
    _run("capability.crm.meeting.read", {"deal_id": "$DEAL_ID"})
    assert len(calls) == 1


def test_a_static_dollar_alias_that_resolves_to_nothing_stops_the_write():
    """Nexus 7676533747 item 2: a static ``"$NAME"`` binds like a source."""
    import pytest as _pytest

    from app.workflows import handlers as _h

    with _pytest.raises(_h.ToolStepFailedError) as exc:
        _h._refuse_write_with_unresolved_inputs("hubspot.deals.update", {"params": {"deal_id": "$DEAL_ID"}}, {})
    assert exc.value.reason_code == _h.WRITE_INPUT_UNRESOLVED
