"""An agent step whose agent reports an error fails; it does not complete with an empty analysis.

S2 finding: with no model provider the analysis step was recorded ``completed``, its selection
was empty, and the run asked an approver to approve a gate with nothing to approve."""
from __future__ import annotations

import pytest

from app.workflows import handlers
from app.workflows.registry import StepContext


def _ctx():
    return StepContext(settings=None, org_id="org-1", user_id="user-1", run_id="run-1", environment_name="production",
                       step_id="analyze", step_type="agent", step_index=0,
                       config={"agent_id": "agent-1", "task": "pick deals"}, parameters={}, step_outputs={},
                       client=object(), is_dry_run=False)


@pytest.fixture
def agent_output(monkeypatch):
    holder: dict = {}

    async def _run(*_a, **_k):
        return holder["output"]

    monkeypatch.setattr(handlers, "execute_agent_step_with_handoff", _run)
    monkeypatch.setattr("app.services.agent_activity_notifications.notify_agent_started", lambda *a, **k: None)
    monkeypatch.setattr("app.services.agent_activity_notifications.notify_agent_completed", lambda *a, **k: None)
    return holder


def test_no_model_provider_fails_the_step(agent_output):
    agent_output["output"] = {"source_agent_id": "agent-1", "summary": "", "receiver_output": None,
                              "source_output": {"status": "error", "summary": "",
                                                "error": "All AI providers failed (openai: not-configured)",
                                                "error_code": "providers_unavailable"}}
    with pytest.raises(handlers.AgentStepFailedError) as exc:
        handlers.AgentStepHandler().execute(_ctx())
    assert exc.value.reason_code == "PROVIDERS_UNAVAILABLE"
    assert isinstance(exc.value, handlers.ToolStepFailedError)  # the runtime's safe reason-code path
    assert "All AI providers failed" in str(exc.value)


def test_a_failed_receiver_fails_the_step(agent_output):
    agent_output["output"] = {"source_output": {"status": "completed", "summary": "ok"},
                              "receiver_output": {"status": "error", "error": "boom"}}
    with pytest.raises(handlers.AgentStepFailedError) as exc:
        handlers.AgentStepHandler().execute(_ctx())
    assert exc.value.reason_code == "AGENT_STEP_ERROR"


@pytest.mark.parametrize("status", ["completed", "needs_human_input", "max_iterations_reached"])
def test_other_agent_outcomes_are_unchanged(agent_output, status):
    agent_output["output"] = {"source_output": {"status": status, "summary": "done"}, "summary": "done"}
    out = handlers.AgentStepHandler().execute(_ctx())
    assert out["source_output"]["status"] == status
