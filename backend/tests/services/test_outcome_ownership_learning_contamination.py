from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services.learning_signal_aggregator import LearningSignalAggregator
from app.services.cognitive_outcome_loop import bias_notes_from_event_rows


def test_execution_success_does_not_create_positive_plan_bias() -> None:
    rows = [
        {"outcome_event": "workflow_executed", "entity_id": "wf-1"},
        {"outcome_event": "connector_action_executed", "entity_id": "hubspot"},
        {"outcome_event": "recommendation_created", "entity_id": "rec-1"},
    ]
    result = bias_notes_from_event_rows(rows)
    assert result == {"bias_notes": [], "weight_delta": 0.0}


def test_unattested_business_outcome_cannot_create_plan_bias() -> None:
    rows = [{"outcome_event": "business_metric_improved", "entity_id": "pipeline"}]
    result = bias_notes_from_event_rows(rows)
    assert result == {"bias_notes": [], "weight_delta": 0.0}


def test_approval_is_not_execution_success() -> None:
    rows = [{"outcome_event": "approval_granted", "entity_id": "write-1"}]
    result = bias_notes_from_event_rows(rows)
    # Approval is a decision signal, not proof the action happened. It may be
    # recalled as a decision but must not be promoted as a successful outcome.
    assert result["weight_delta"] > 0
    assert result["bias_notes"] == ["Prior decisions approval_granted on write-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("success, expected_event", [(True, "workflow_executed"), (False, "workflow_failed")])
async def test_execution_feedback_is_neutral_observation(success, expected_event):
    service = LearningSignalAggregator(SimpleNamespace())
    service.ingest = AsyncMock()
    await service.ingest_feedback("org-a", "action_outcome", {"success": success, "strategy_key": "route-a"})
    service.ingest.assert_awaited_once_with(
        "org-a", expected_event, "neutral",
        metadata={"success": success, "strategy_key": "route-a", "evidence_kind": "execution_observation"},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("feedback", [
    {}, {"success": None}, {"success": "true"}, {"success": 1}, {"success": "false"},
    {"success": 0}, {"success": []}, {"success": {}}, {"success": object()},
])
async def test_unknown_execution_result_is_not_failure_feedback(feedback):
    service = LearningSignalAggregator(SimpleNamespace())
    service.ingest = AsyncMock()
    await service.ingest_feedback("org-a", "action_outcome", feedback)
    service.ingest.assert_not_awaited()
