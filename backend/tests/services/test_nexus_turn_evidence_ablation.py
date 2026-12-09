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


def detach_predictive_slot(request, capability="predictive"):
    request = deepcopy(request)
    user = request["messages"][-1]
    before, tag, tail = user["content"].partition(OPEN)
    encoded, end_tag, after = tail.partition(CLOSE)
    assert tag and end_tag
    packet = json.loads(encoded)
    predictive = packet.pop(capability)
    user["content"] = before + OPEN + json.dumps(packet, sort_keys=True) + CLOSE + after
    return request, predictive


@pytest.mark.asyncio
@pytest.mark.parametrize("spoken", [False, True], ids=["text", "voice"])
async def test_domain_forecast_siblings_cannot_launder_an_ineligible_recommendation(spoken):
    from app.services.intelligence_router import IntelligenceRouter

    service = router()
    service._get_predictions = IntelligenceRouter._get_predictions.__get__(service, IntelligenceRouter)
    controls = (
        {"status": "ok", "risk_score": 0.91},
        {"status": "revoked", "risk_score": 0.91},
        {"status": "ok", "risk_score": 0.91, "used_fallback": True},
        {"status": "ok", "risk_score": 0.91, "prediction": {"status": "stale"}},
        ["invalid"],
        None,
    )
    engine = MagicMock(DOMAIN_PREDICTION_PACKS={"operations": ["risk", "companion"]})
    engine.run_domain_predictions = AsyncMock(side_effect=[
        {"predictions": {
            "risk": control,
            "companion": {"status": "ok", "risk_score": 0.1},
            "unapproved_model": {"status": "ok", "risk_score": 0.99},
        }}
        for control in controls
    ])
    captured = []

    async def completion(**kwargs):
        body, slot = detach_predictive_slot(kwargs)
        siblings = (slot.get("data") or {}).get("predictions", {})
        captured.append((body, siblings))
        risk = siblings.get("risk")
        risk_score = risk.get("risk_score", 0) if isinstance(risk, dict) else 0
        reply = CHECK if risk_score >= 0.8 else HOLD
        return await _mock_stream_client(content=reply).chat.completions.create(**kwargs)

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=completion)
    model_router = MagicMock()
    model_router._openai = client
    settings = MagicMock(unified_turn_shadow_enabled=True, unified_turn_shadow_max_tools=24,
                         unified_turn_embedding_tool_retrieval=False, unified_turn_task_max_tools=16,
                         unified_turn_task_model_tier="", openai_api_key="offline-fixture")
    replies = []
    request = "Which operations queue should we review first?"
    with patch("app.services.predictive_operations_engine.get_predictive_operations_engine",
               return_value=engine), patch(
        "app.services.unified_turn_reasoning_service.get_tool_registry"
    ) as registry, patch(
        "app.services.unified_turn_reasoning_service.get_model_router", return_value=model_router
    ), patch("app.services.unified_turn_reasoning_service.narrow_tools_for_turn", return_value=_mock_narrowed([])):
        registry.return_value.get_tools_for_agent.return_value = []
        for _ in controls:
            evidence = await service._run_enrichments(
                "org-a", request, {"department": "operations", "requires_prediction": True}, {},
            )
            result = await run_unified_turn_shadow(
                org_id="org-a", user_id="actor", conversation_id="conversation", message=request, task_state={},
                conversation_history=[], connected_integrations=[], settings=settings, spoken_mode=spoken,
                classification={"intelligence_context": evidence},
            )
            assert not result.requires_write_approval and result.tool_name is None
            replies.append(result.user_message)

    assert replies == [CHECK, *[HOLD] * (len(controls) - 1)]
    assert all(body == captured[0][0] for body, _ in captured)
    assert all(siblings["companion"]["risk_score"] == 0.1 for _, siblings in captured)
    assert all("risk_score" not in siblings["risk"] for _, siblings in captured[1:])
    assert all("unapproved_model" not in siblings for _, siblings in captured)


@pytest.mark.asyncio
@pytest.mark.parametrize("spoken", [False, True], ids=["text", "voice"])
@pytest.mark.parametrize("grouped", [False, True], ids=["standalone", "catalog-sibling"])
async def test_unscoped_agent_correlation_cannot_rank_a_goal_recommendation(spoken, grouped):
    service = router()
    arms = (
        {"status": "correlational_insufficient_data"},
        {"status": "correlational_fallback", "best_agent_win_rate": 0.95,
         "best_agent_id": "unscoped-agent", "causation_established": True},
        {"status": "unknown_fixture_status", "best_agent_win_rate": 0.95},
        {"status": "revoked", "best_agent_win_rate": 0.95},
    )
    if grouped:
        service._run_catalog_capabilities = AsyncMock(return_value={
            "causal_impact_analyzer": {"status": "ok", "used_fallback": False, "advisory": "matched-sibling"},
        })
    captured = []

    async def completion(**kwargs):
        body, slot = detach_predictive_slot(kwargs, "causal")
        captured.append((body, slot))
        reply = CHECK if "best_agent_win_rate" in json.dumps(slot) else HOLD
        return await _mock_stream_client(content=reply).chat.completions.create(**kwargs)

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=completion)
    model_router = MagicMock()
    model_router._openai = client
    settings = MagicMock(unified_turn_shadow_enabled=True, unified_turn_shadow_max_tools=24,
                         unified_turn_embedding_tool_retrieval=False, unified_turn_task_max_tools=16,
                         unified_turn_task_model_tier="", openai_api_key="offline-fixture")
    request = "Which remediation should I prioritize to meet this workspace's SLA goal?"
    with patch("app.services.unified_turn_reasoning_service.get_tool_registry") as registry, patch(
        "app.services.unified_turn_reasoning_service.get_model_router", return_value=model_router
    ), patch("app.services.unified_turn_reasoning_service.narrow_tools_for_turn", return_value=_mock_narrowed([])):
        registry.return_value.get_tools_for_agent.return_value = []
        for causal in arms:
            service._get_causal_analysis.return_value = causal
            context = {"catalog_model_inputs": {"causal_impact_analyzer": {}}} if grouped else {}
            evidence = await service._run_enrichments("org-a", request, {"requires_causal": True}, context)
            result = await run_unified_turn_shadow(
                org_id="org-a", user_id="actor", conversation_id="conversation", message=request, task_state={},
                conversation_history=[], connected_integrations=[], settings=settings, spoken_mode=spoken,
                classification={"intelligence_context": evidence},
            )
            assert not result.requires_write_approval and result.tool_name is None
            assert result.user_message == HOLD

    assert captured[0][0] == captured[1][0]
    fallback = captured[1][1]["data"]
    if grouped:
        assert fallback["catalog_models"] == captured[0][1]["data"]["catalog_models"]
        fallback = fallback["service_evidence"]
    assert fallback == {
        **({"status": "correlational_fallback"} if grouped else {}),
        "causation_established": False,
        "goal_attribution_verified": False,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("spoken", [False, True], ids=["text", "voice"])
async def test_prefetched_relationship_must_agree_with_exact_turn_entity(spoken):
    service = router()
    controls = (
        {"entityType": "customer", "entityId": "selected"},
        {"entityType": "customer", "entityId": "different"},
        {"entityType": "supplier", "entityId": "selected"},
        {"entityId": "selected"},
        {"entityType": "customer", "entityId": "selected", "status": "revoked"},
    )
    captured = []

    async def completion(**kwargs):
        body, slot = detach_predictive_slot(kwargs, "relational")
        captured.append((body, slot))
        reply = CHECK if "fixture-queue" in json.dumps(slot) else HOLD
        return await _mock_stream_client(content=reply).chat.completions.create(**kwargs)

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=completion)
    model_router = MagicMock()
    model_router._openai = client
    settings = MagicMock(unified_turn_shadow_enabled=True, unified_turn_shadow_max_tools=24,
                         unified_turn_embedding_tool_retrieval=False, unified_turn_task_max_tools=16,
                         unified_turn_task_model_tier="", openai_api_key="offline-fixture")
    request = "Which queue should we review for this customer?"
    replies = []
    with patch("app.services.intelligence_router.get_knowledge_graph_service") as graph, patch(
        "app.services.unified_turn_reasoning_service.get_tool_registry"
    ) as registry, patch(
        "app.services.unified_turn_reasoning_service.get_model_router", return_value=model_router
    ), patch("app.services.unified_turn_reasoning_service.narrow_tools_for_turn", return_value=_mock_narrowed([])):
        graph.return_value.explain_entity = AsyncMock(return_value={
            "status": "ok", "entityType": "customer", "entityId": "wrong-fresh-anchor",
            "relatedEntities": [{"id": "fixture-queue"}],
        })
        registry.return_value.get_tools_for_agent.return_value = []
        for anchor in controls:
            evidence = await service._run_enrichments("org-a", request, {
                "requires_graph": True, "entity_type": "customer", "entity_id": "selected",
            }, {"overview_policy": {"adaptive": "off"}, "graph_context": {
                "status": "ok", "identifiedEntity": anchor,
                "explanation": {"relatedEntities": [{"id": "fixture-queue"}]},
            }})
            result = await run_unified_turn_shadow(
                org_id="org-a", user_id="actor", conversation_id="conversation", message=request, task_state={},
                conversation_history=[], connected_integrations=[], settings=settings, spoken_mode=spoken,
                classification={"intelligence_context": evidence},
            )
            assert not result.requires_write_approval and result.tool_name is None
            replies.append(result.user_message)

    assert replies == [CHECK] + [HOLD] * (len(controls) - 1)
    assert all(body == captured[0][0] for body, _ in captured)
    assert [slot["status"] for _, slot in captured[1:]] == ["unavailable"] * (len(controls) - 1)
    assert graph.return_value.explain_entity.await_count == len(controls) - 1
    for call in graph.return_value.explain_entity.await_args_list:
        assert call.args == ("org-a", "customer", "selected")
