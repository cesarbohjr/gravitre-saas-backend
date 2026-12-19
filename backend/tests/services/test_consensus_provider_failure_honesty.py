"""Provider outages must not turn unanimous defaults into independent 100% confidence."""
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.services.conversational_consensus_service import ConversationalConsensusService
from app.services.confidence_honesty import CONFIDENCE_SOURCE_MODEL

@pytest.mark.asyncio
@pytest.mark.parametrize('sources,available', [
    (['heuristic','heuristic'],False),
    ([CONFIDENCE_SOURCE_MODEL,'heuristic'],False),
    ([None,None],False),
    ([CONFIDENCE_SOURCE_MODEL,CONFIDENCE_SOURCE_MODEL],True),
])
async def test_only_completed_model_reviews_can_refine_the_primary_response(monkeypatch,sources,available):
    service=object.__new__(ConversationalConsensusService)
    service.settings=SimpleNamespace()
    opinions=[{'agent_name':['Validator', 'Fact Checker'][i], 'position':'Primary result', 'reasoning':'Evidence checked', 'confidence_source':source} for i,source in enumerate(sources)]
    service._council=SimpleNamespace(start_council=AsyncMock(return_value=SimpleNamespace(
        debate_rounds=[{'round':1,'opinions':opinions}],dissenting_opinions=[],
        final_recommendation='Primary result',final_confidence=1.0)))
    service._persist_deliberation=AsyncMock()
    monkeypatch.setattr('app.services.conversational_consensus_service.load_chat_dialogue_settings',AsyncMock(return_value={'consensus_enabled':True}))
    result=await service.refine_if_warranted('org-a','Analyze supplied evidence','Primary result',
        {'intent':'data_analysis'},.4,'guide')
    persisted=service._persist_deliberation.await_args.args[2]
    assert persisted['independent_review_available'] is available
    assert result['consensus_used'] is available
    assert '100%' not in result['response']
    if available:
        assert result['response'].startswith('Primary result')
        assert persisted['confidence_is_estimate'] is True
    else:
        assert result['response']=='Primary result'
        assert persisted['confidence'] is None
        assert persisted['consensus_explanation']==''


@pytest.mark.asyncio
@pytest.mark.parametrize("council,source,verified", [
    (True, CONFIDENCE_SOURCE_MODEL, True),
    (False, CONFIDENCE_SOURCE_MODEL, False),
    (None, CONFIDENCE_SOURCE_MODEL, False),
    (True, "heuristic", False),
])
async def test_high_stakes_debate_requires_both_reviews(council, source, verified):
    from app.operators.consensus_engine import ConsensusEngine

    engine = object.__new__(ConsensusEngine)
    engine._get_agent_stance = AsyncMock(return_value={
        "persona": "validator", "vote": "support", "confidence_source": source,
    })
    engine._chat_consensus = SimpleNamespace(deliberate=AsyncMock(return_value={
        "independent_review_available": council, "consensus_recommendation": "Revised",
    }))
    engine._persist_deliberation = AsyncMock()
    result = await engine.deliberate("org", "Original", {}, ["validator"])
    assert result["independent_review_available"] is verified
    assert result["consensus_recommendation"] == ("Revised" if verified else "Original")
    assert bool(result["vote_breakdown"]) is verified
    assert (result["confidence"] is not None) is verified
    engine._persist_deliberation.assert_awaited_once_with("org", result)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["verified", "fallback", "missing_name", "duplicate", "blank_reason",
                                  "invalid_name", "empty_final_round", "revise", "oppose", "stance_revise", "split", "tie", "majority", "unknown_option", "invalid_synthesis", "bad_confidence"])
async def test_high_stakes_intelligence_route(monkeypatch, case):
    from unittest.mock import MagicMock
    from app.services.intelligence_router import IntelligenceRouter
    from app.operators.consensus_engine import ConsensusEngine

    router = IntelligenceRouter()
    engine = ConsensusEngine(router.settings)
    classification = {"intent": "question_answering", "complexity": "critical",
                      "classification_confidence": 0.4, "requires_action": False}

    primary = "Primary evidence. " * 160

    async def council_session(**kwargs):
        position = kwargs["options"][1 if case == "revise" else 0]
        if case == "unknown_option":
            position = "outside the ballot"
        opinions = [{"agent_name": agent["name"], "position": position, "reasoning": "Checked evidence",
                     "confidence_source": CONFIDENCE_SOURCE_MODEL} for agent in kwargs["agents"]]
        if case == "fallback":
            opinions[-1]["confidence_source"] = "heuristic"
        elif case == "missing_name":
            del opinions[-1]["agent_name"]
        elif case == "duplicate":
            opinions[-1]["agent_name"] = opinions[0]["agent_name"]
        elif case == "invalid_name":
            opinions[-1]["agent_name"] = []
        elif case == "blank_reason":
            opinions[-1]["reasoning"] = " "
        rounds = [{"round": 1, "opinions": opinions}]
        if case == "empty_final_round":
            rounds.append({"round": 2, "opinions": []})
        rounds.append({"type": "synthesis"})
        return SimpleNamespace(debate_rounds=rounds, final_confidence=0.8,
                               final_recommendation="invalid" if case == "invalid_synthesis" else position, dissenting_opinions=[None, {"agent_name": "Validator", "position": position,
                                                                            "concerns": ["unverified text"]}])

    monkeypatch.setattr(engine._chat_consensus._council, "start_council", council_session)
    monkeypatch.setattr(engine._chat_consensus, "_persist_deliberation", AsyncMock())
    monkeypatch.setattr(engine, "_persist_deliberation", AsyncMock())
    from app.services.model_router import get_model_router
    import json
    if case == "tie":
        monkeypatch.setattr("app.services.consensus_personas.HIGH_STAKES_DEBATE_PERSONAS",
                            ("validator", "planner"))

    async def stance_response(*args, prompt, **kwargs):
        persona = prompt.split()[1].rstrip(".")
        vote = {"oppose": "oppose", "stance_revise": "revise"}.get(case, "support")
        if case in {"split", "majority"}:
            vote = {"compliance_reviewer": "revise", "devils_advocate": "oppose"}.get(persona, "support")
            if case == "split" and persona == "planner":
                vote = "oppose"
        elif case == "tie" and persona == "planner":
            vote = "oppose"
        confidence = "high" if case == "bad_confidence" else (0.9 if vote == "support" else 0.6)
        return SimpleNamespace(content=json.dumps({"vote": vote, "confidence": confidence}))

    monkeypatch.setattr(type(get_model_router()), "complete", AsyncMock(side_effect=stance_response))
    monkeypatch.setattr("app.operators.consensus_engine.get_consensus_engine", lambda settings: engine)
    monkeypatch.setattr("app.services.intelligence_overview_policy.load_overview_policy",
                        lambda *args: {"adaptive": "balanced"})
    monkeypatch.setattr("app.services.intelligence_router.load_chat_dialogue_settings",
                        AsyncMock(return_value={"sentiment_detection_enabled": False}))
    monkeypatch.setattr("app.services.knowledge_intelligence_service.enrich_classification_with_query_cluster",
                        AsyncMock(return_value=classification))
    policy = MagicMock()
    policy.select_mode.return_value = {"mode": "answer"}
    monkeypatch.setattr("app.services.intelligence_router.get_dialogue_policy_engine", lambda **kwargs: policy)
    visibility = SimpleNamespace(is_enabled=lambda: False)
    monkeypatch.setattr("app.services.intelligence_visibility_service.get_intelligence_visibility_service",
                        lambda settings: visibility)
    for obj, name, value in [
        (router._understanding, "understand", {}), (router._task_classifier, "classify", classification),
        (router._clarification, "should_clarify", {"should_clarify": False}),
        (router._context_assembler, "assemble", {}), (router._model_selector, "select", {}),
        (router, "_run_enrichments", {}), (router._guidance, "get_suggestions", []),
        (router, "_route_to_knowledge_response", {"answer": primary, "confidence": 0.4}),
    ]:
        monkeypatch.setattr(obj, name, AsyncMock(return_value=value))

    result = await router.route("org", "user", "Review the supplied evidence")
    verified = case in {"verified", "majority"}
    assert result["consensus_used"] is verified
    assert result["answer"] == primary
    assert ("vote_breakdown" in result) is verified
    assert ("consensus_mode" in result) is verified
    stored = engine._persist_deliberation.await_args.args[1]
    assert stored["independent_review_available"] is verified
    assert ("reviewed by multiple advisory personas" in stored["risk_analysis"]) is verified
    assert bool(stored["consensus_explanation"]) is verified
    if case in {"verified", "revise"}:
        council_result = engine._chat_consensus._persist_deliberation.await_args.args[2]
        assert bool(council_result["consensus_explanation"]) is verified
    assert "unverified text" not in str(result)
