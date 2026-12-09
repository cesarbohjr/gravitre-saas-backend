"""Synthetic model-bound recommendation checks. No learning or provider calls."""
from unittest.mock import MagicMock, patch

import pytest

from app.services.cognitive_outcome_loop import bias_from_outcomes
from app.services.cognitive_turn_kernel import CognitiveTurnContext
from app.services.unified_turn_reasoning_service import run_unified_turn_shadow
from tests.services.test_phase3_measured_feedback import Ledger
from tests.services.test_unified_turn_reasoning import _mock_narrowed, _mock_stream_client


@pytest.mark.asyncio
@pytest.mark.parametrize("spoken", [False, True])
async def test_model_bound_plan_uses_decisions_without_promoting_business_claims(spoken):
    message = "Review fixture-queue"
    store = Ledger()
    store.rows = [
        {"org_id": "fixture-org", "entity_id": "fixture-queue", **row}
        for row in [
            {"outcome_event": "business_metric_improved"},
            {"outcome_event": "business_metric_declined", "created_at": "2000-01-01"},
            {"outcome_event": "crm_won", "receipt_id": "fixture-receipt"},
            {"outcome_event": "workflow_executed"},
            {"outcome_event": "approval_granted", "org_id": "other-org"},
            {"outcome_event": "approval_denied", "entity_id": "other-queue"},
            {"outcome_event": "recommendation_approved"},
        ]
    ]
    settings = MagicMock(unified_turn_shadow_enabled=True, unified_turn_shadow_max_tools=24,
                         unified_turn_embedding_tool_retrieval=False, unified_turn_task_max_tools=16,
                         unified_turn_task_model_tier="", openai_api_key="offline-fixture",
                         domain_adaptive_learning_enabled=False)
    bias = bias_from_outcomes(store, "fixture-org", message, settings)
    assert bias["bias_notes"] == ["Prior decisions recommendation_approved on fixture-queue"]
    model = _mock_stream_client(content="Review the queue.")
    with patch("app.services.unified_turn_reasoning_service.get_tool_registry") as registry, patch(
        "app.services.unified_turn_reasoning_service.get_model_router"
    ) as router, patch("app.services.unified_turn_reasoning_service.narrow_tools_for_turn",
                       return_value=_mock_narrowed([])):
        router.return_value._openai = model
        registry.return_value.get_tools_for_agent.return_value = []
        await run_unified_turn_shadow(org_id="fixture-org", user_id="actor", conversation_id="thread",
            message=message, task_state={}, conversation_history=[], connected_integrations=[],
            settings=settings, spoken_mode=spoken,
            cognitive_context=CognitiveTurnContext(turn_id="turn", plan={"outcome_bias": bias}))
    prompt = str(model.chat.completions.create.call_args.kwargs["messages"])
    assert bias["bias_notes"][0] in prompt
    for event in ("business_metric_improved", "business_metric_declined", "fixture-receipt", "crm_won", "Prior observations"):
        assert event not in prompt
