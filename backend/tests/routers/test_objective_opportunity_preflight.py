"""An Objective starts only a workflow whose stored graph reads evidence before the CRM write."""
from copy import deepcopy

import pytest
from fastapi import HTTPException

from app.marketplace.pack_prewiring import definition_with_sequential_graph
from app.outcome_packs.manifests.growth_pipeline import PLAYS
from app.routers.plays import _require_opportunity_evidence_read


def _installed_definition():
    play, = [play for play in PLAYS if play["key"] == "meeting-to-opportunity"]
    return definition_with_sequential_graph(deepcopy(play["workflow_steps"]))


def test_meeting_objective_accepts_a_guarded_installed_definition():
    assert _require_opportunity_evidence_read("meeting-to-opportunity", "workflow-test",
                                             _installed_definition()) is None


@pytest.mark.parametrize("change", ["missing_read_requirement", "nonlinear_graph"])
def test_meeting_objective_holds_an_unqualified_workflow(change):
    definition = _installed_definition()
    if change == "missing_read_requirement":
        for step in definition["steps"]:
            step.get("config", {}).pop("require_records", None)
    else:
        definition["graph"]["edges"].pop(0)
    with pytest.raises(HTTPException) as err:
        _require_opportunity_evidence_read("meeting-to-opportunity", "workflow-test", definition)
    assert err.value.status_code == 409
    assert err.value.detail == {"code": "objective_evidence_read_required", "workflowId": "workflow-test"}


def test_other_objective_play_contracts_keep_their_existing_rules():
    assert _require_opportunity_evidence_read("msp3-play-sla-rescue", "workflow-test", {}) is None


@pytest.mark.parametrize(("mode", "approved", "expected"), [
    ("OBSERVE", 1, "operating mode"), ("ACT WITHIN POLICY", 1, "effective runtime action authorization"),
    ("ACT WITH APPROVAL", 0, "must require approval"), ("ACT WITH APPROVAL", 1, None),
])
def test_shared_preflight_preserves_execution_mode_readiness_and_policy(monkeypatch, mode, approved, expected):
    from types import SimpleNamespace

    from app.routers import plays

    monkeypatch.setattr(plays, "connected_vendors", lambda *_: ["hubspot"])
    monkeypatch.setattr(plays, "_observed_signals", lambda *_: {})
    monkeypatch.setattr(plays, "resolve_play_readiness", lambda *_a, **_kw:
                        SimpleNamespace(act_with_approval_ready=True))
    monkeypatch.setattr(plays, "list_play_workflow_bindings", lambda *_: [{"workflowId": "workflow-test"}])
    monkeypatch.setattr(plays, "get_workflow_def", lambda *_: {"id": "workflow-test"})
    monkeypatch.setattr(plays, "resolve_policy", lambda *_: (approved, ["owner"]))

    def preflight():
        return plays.play_start_preflight(
            object(), object(), org_id="organization-test", environment_name="test",
            play=SimpleNamespace(key="meeting-to-opportunity"), installation={"operating_mode": mode},
        )

    if expected:
        with pytest.raises(HTTPException) as err:
            preflight()
        assert err.value.status_code == 409 and expected in err.value.detail
    else:
        assert preflight() == [{"workflowId": "workflow-test"}]
