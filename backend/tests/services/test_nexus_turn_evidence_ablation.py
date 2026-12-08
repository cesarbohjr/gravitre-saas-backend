"""Matched provider-free decision trace; a scripted recommendation is not business lift."""
import json
from copy import deepcopy
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.unified_turn_reasoning_service import run_unified_turn_shadow
from tests.services.test_phase2_intelligence_coordination import router
from tests.services.test_unified_turn_reasoning import _mock_narrowed, _mock_stream_client

OPEN = "<intelligence_evidence>"
CLOSE = "</intelligence_evidence>"
HOLD = "Review the queue before taking action."
CHECK = "Prioritize reviewing the high-risk queue first."


def detach_predictive_slot(request):
    request = deepcopy(request)
    user = request["messages"][-1]
    before, tag, tail = user["content"].partition(OPEN)
    encoded, end_tag, after = tail.partition(CLOSE)
    assert tag and end_tag
    packet = json.loads(encoded)
    predictive = packet.pop("predictive")
    user["content"] = before + OPEN + json.dumps(packet, sort_keys=True) + CLOSE + after
    return request, predictive


@pytest.mark.asyncio
@pytest.mark.parametrize("spoken", [False, True], ids=["text", "voice"])
async def test_only_eligible_predictive_evidence_changes_matched_fixture_decision(spoken):
    service = router()
    request = "Which operations queue should we review first?"
    # The same valid synthetic forecast, individually withheld for different reasons.
    arms = ("not_requested", "available", "revoked", "pending_consent", "stale", "unavailable",
            "not_available", "unrecognized_fixture_status")
    captured = []
    outcomes = []

    async def scripted_completion(**kwargs):
        body, predictive = detach_predictive_slot(kwargs)
        captured.append((body, predictive))
        # A deterministic read of the actual content sent to the model, with no live SDK.
        score = (predictive.get("data") or {}).get("queue_risk")
        reply = CHECK if score is not None and score >= 0.8 else HOLD
        return await _mock_stream_client(content=reply).chat.completions.create(**kwargs)

    model_router = MagicMock()
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=scripted_completion)
    model_router._openai = client
    settings = MagicMock(unified_turn_shadow_enabled=True, unified_turn_shadow_max_tools=24,
                         unified_turn_embedding_tool_retrieval=False, unified_turn_task_max_tools=16,
                         unified_turn_task_model_tier="", openai_api_key="offline-fixture")
    with patch("app.services.unified_turn_reasoning_service.get_tool_registry") as registry, patch(
        "app.services.unified_turn_reasoning_service.get_model_router", return_value=model_router
    ), patch("app.services.unified_turn_reasoning_service.narrow_tools_for_turn", return_value=_mock_narrowed([])):
        registry.return_value.get_tools_for_agent.return_value = []
        for status in arms:
            service._get_predictions.return_value = {"status": status, "queue_risk": 0.93}
            evidence = await service._run_enrichments(
                "org-a", request, {"requires_prediction": status != "not_requested", "department": "operations"},
                {"understanding": {"goal": "queue prioritization"}, "sentiment_detection_enabled": False},
            )
            outcomes.append(await run_unified_turn_shadow(
                org_id="org-a", user_id="actor", conversation_id="conversation", message=request, task_state={},
                conversation_history=[], connected_integrations=[], settings=settings, spoken_mode=spoken,
                classification={"intelligence_context": evidence},
            ))

    assert len(captured) == len(arms)
    assert all(body == captured[0][0] for body, _ in captured)
    for (body, forecast), result, expected_status in zip(captured, outcomes, arms):
        assert body["model"] == outcomes[0].model == result.model
        assert forecast["status"] == ("unavailable" if expected_status.startswith("unrecognized")
                                      else expected_status)
        assert not result.requires_write_approval and result.tool_name is None
        if expected_status == "available":
            assert forecast["data"]["queue_risk"] == 0.93
            assert result.user_message == CHECK
        else:
            assert "queue_risk" not in json.dumps(forecast)
            assert result.user_message == HOLD


def test_insufficient_causal_evidence_keeps_only_typed_uncertainty():
    from app.services.intelligence_router import intelligence_context_block

    block = intelligence_context_block({"capabilities": {"causal": {
        "status": "insufficient_data", "source": "causal_enrichment",
        "data": {"causation_established": False, "irrelevant_fixture_payload": "discard"},
    }}})
    projected = json.loads(block.split(OPEN, 1)[1].split(CLOSE, 1)[0])["causal"]
    assert projected["data"] == {"causation_established": False}
    assert "irrelevant_fixture_payload" not in block
