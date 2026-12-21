"""An ordinary Play step on a Goal run may only add the next step, through the real dispatch path.

Drives worker → canvas handler → ``invoke_tool`` with the shared harness of
``test_dispatch_connector_resolution`` (ledger RPCs and the provider simulated), on a run whose
stored parameters name an Objective. A stage change is refused after the claim and before the
dispatch commit: the reservation is finalized failed and nothing reaches the provider.
Removing the ``invoke_tool`` call to ``refuse_unprepared_objective_write`` makes these fail.
"""
from __future__ import annotations

import pytest

from app.workflows import handlers
from tests.services.test_dispatch_connector_resolution import _run

CONNECTOR = {"id": "conn-hubspot", "status": "active"}
GOAL_PLAY = {"key": "stalled-deal-recovery", "objective_id": "cccccccc-cccc-4ccc-8ccc-cccccccccccc"}


@pytest.fixture
def play(monkeypatch):
    """Stores ``play`` in the step's run parameters, as ``routers/plays._run_play`` does."""
    chosen: dict = {}
    original = handlers._invoke_canvas_registered_tool

    def with_play(step, action, args):
        if chosen:
            step.parameters = {**(step.parameters or {}), "play": dict(chosen)}
        return original(step, action, args)

    monkeypatch.setattr(handlers, "_invoke_canvas_registered_tool", with_play)
    return chosen


@pytest.mark.parametrize("properties", [
    {"dealstage": "closedwon"},
    {"hs_next_step": "Send the renewal quote", "dealstage": "closedwon"},
    {"amount": "16000"},
], ids=["won", "mixed", "amount"])
def test_a_goal_run_stage_change_is_refused_before_anything_is_sent(play, properties):
    play.update(GOAL_PLAY)
    out = _run({"deal_id": "9001000", "properties": properties}, by_type=CONNECTOR)
    assert out.result.success is False and out.result.error_code == "objective_write_contract"
    out.commit.assert_not_called()
    assert out.finalize.call_args.kwargs["status"] == "failed"  # never dispatch-committed; earns nothing
    assert out.sent == []


def test_a_goal_run_next_step_write_is_sent(play):
    play.update(GOAL_PLAY)
    out = _run({"deal_id": "9001000", "properties": {"hs_next_step": "Send the renewal quote"}}, by_type=CONNECTOR)
    assert out.result.success is True
    out.commit.assert_called_once()
    (sent,) = out.sent
    assert sent["properties"] == {"hs_next_step": "Send the renewal quote"}


def test_control_a_non_goal_run_keeps_its_stage_change(play):
    play.update({"key": "pipeline-hygiene"})
    out = _run({"deal_id": "9001000", "properties": {"dealstage": "closedwon"}}, by_type=CONNECTOR)
    assert out.result.success is True
    assert out.sent[0]["properties"] == {"dealstage": "closedwon"}
