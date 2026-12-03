from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.council_workflow_service import (
    build_uncertain_lead_council_workflow_definition,
    council_branch_workflow_id,
    execute_council_step,
    map_recommendation_to_branch,
    resolve_active_branch,
    should_escalate_to_council,
    should_skip_for_branch,
)


def test_map_recommendation_to_branch_uses_output_paths():
    branch = map_recommendation_to_branch(
        "enroll",
        {"enroll": "enroll", "nurture": "nurture"},
        ["enroll", "nurture"],
    )
    assert branch == "enroll"


def test_should_escalate_when_confidence_low():
    assert should_escalate_to_council({"confidence": 60}, threshold=0.75) is True
    assert should_escalate_to_council({"confidence": 90}, threshold=0.75) is False


def test_should_skip_for_branch():
    assert should_skip_for_branch({"when_branch": "enroll"}, "nurture") is True
    assert should_skip_for_branch({"when_branch": "enroll"}, "enroll") is False
    assert should_skip_for_branch({}, "enroll") is False


def test_resolve_active_branch_returns_latest():
    outputs = {
        "council": {"branch": "nurture"},
        "later": {"branch": "enroll"},
    }
    assert resolve_active_branch(outputs) == "enroll"


def test_build_definition_includes_council_and_branch_steps():
    org_id = str(uuid.uuid4())
    definition = build_uncertain_lead_council_workflow_definition(org_id=org_id)
    types = [step["type"] for step in definition["steps"]]
    assert types == ["agent", "council", "agent", "agent"]
    assert definition["steps"][1]["config"]["source_step_id"] == "sales_qualify"
    assert definition["steps"][2]["config"]["when_branch"] == "enroll"


def test_council_workflow_id_stable():
    org = str(uuid.uuid4())
    assert council_branch_workflow_id(org) == council_branch_workflow_id(org)


@pytest.mark.asyncio
async def test_execute_council_step_skips_when_confident():
    org_id = str(uuid.uuid4())
    result = await execute_council_step(
        MagicMock(),
        org_id=org_id,
        user_id="user-1",
        run_id="run-1",
        workflow_id="wf-1",
        step_id="council_escalation",
        config={
            "source_step_id": "sales_qualify",
            "confidence_threshold": 0.75,
            "options": ["enroll", "nurture"],
            "default_branch": "enroll",
        },
        parameters={},
        step_outputs={"sales_qualify": {"confidence": 92, "summary": "enroll"}},
        client=MagicMock(),
        council_service=MagicMock(),
    )
    assert result["escalated"] is False
    assert result["branch"] == "enroll"


@pytest.mark.asyncio
async def test_execute_council_step_escalates_and_branches():
    org_id = str(uuid.uuid4())
    mock_session = MagicMock()
    mock_session.id = "session-1"
    mock_session.final_recommendation = "nurture"
    mock_session.final_confidence = 0.81
    mock_session.decision_method.value = "majority_vote"
    mock_session.dissenting_opinions = []

    council = MagicMock()
    council.start_council = AsyncMock(return_value=mock_session)

    with patch(
        "app.services.council_workflow_service.load_council_agents",
        return_value=[{"name": "Sales Agent", "role": "advocate"}],
    ):
        result = await execute_council_step(
            MagicMock(),
            org_id=org_id,
            user_id="user-1",
            run_id="run-1",
            workflow_id="wf-1",
            step_id="council_escalation",
            config={
                "source_step_id": "sales_qualify",
                "confidence_threshold": 0.75,
                "options": ["enroll", "nurture"],
                "output_paths": {"enroll": "enroll", "nurture": "nurture"},
                "agent_ids": ["agent-1"],
            },
            parameters={},
            step_outputs={"sales_qualify": {"confidence": 55}},
            client=MagicMock(),
            council_service=council,
        )

    assert result["escalated"] is True
    assert result["branch"] == "nurture"
    council.start_council.assert_awaited_once()


@pytest.mark.parametrize("confidence", [
    float("nan"), float("inf"), float("-inf"), "NaN", "Infinity", True, False,
    101, -0.01, "unavailable", {"confidence": 95},
])
def test_uncertain_confidence_never_bypasses_council(confidence):
    assert should_escalate_to_council({"confidence": confidence}, threshold=0.75)


@pytest.mark.parametrize("threshold", ["NaN", "invalid", float("inf"), -0.001, 1.01, True])
def test_invalid_threshold_does_not_certify_qualification(threshold):
    assert should_escalate_to_council({"confidence": 90}, threshold=threshold)


@pytest.mark.parametrize(("raw", "expected"), [(90, False), ("90", False), (0.9, False), (74, True), (0, True)])
def test_finite_fraction_and_percent_keep_established_threshold(raw, expected):
    assert should_escalate_to_council({"source_output": {"confidence": raw}}, threshold=0.75) is expected


@pytest.mark.asyncio
async def test_current_council_path_changes_branch_when_confidence_is_unusable():
    # Same verified input record, options and default; vary only the model's
    # confidence. The execution entry point (not a legacy swarm) selects the branch.
    council = MagicMock()
    council.start_council = AsyncMock(return_value=MagicMock(
        id="fixture-council", final_recommendation="nurture", final_confidence=0.83,
        dissenting_opinions=[], decision_method=MagicMock(value="majority_vote"),
    ))
    common = dict(
        org_id=str(uuid.uuid4()), user_id="user-1", run_id="run-1", workflow_id="wf-1", step_id="council",
        config={"source_step_id": "sales_qualify", "default_branch": "enroll",
                "options": ["enroll", "nurture"], "confidence_threshold": .75},
        parameters={}, client=MagicMock(), council_service=council,
    )

    async def run(raw):
        return await execute_council_step(MagicMock(), **common, step_outputs={
            "sales_qualify": {"confidence": raw, "summary": "enroll", "crm_record_id": "lead-1"},
        })

    strong = await run(92)
    assert (strong["branch"], strong["escalated"], strong["final_confidence"]) == ("enroll", False, .92)
    council.start_council.assert_not_awaited()
    uncertain = await run(float("inf"))
    assert (uncertain["branch"], uncertain["escalated"]) == ("nurture", True)
    council.start_council.assert_awaited_once()
    assert council.start_council.call_args.kwargs["org_id"] == common["org_id"]
