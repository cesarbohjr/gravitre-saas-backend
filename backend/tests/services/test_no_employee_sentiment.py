"""Phase B decision: the friction check never analyzes the org's own team."""
from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest

from app.services import sentiment_friction_service as sfs
from app.services.intelligence_router import intelligence_context_block

ANGRY = "THIS IS BROKEN AGAIN, I AM SO FRUSTRATED"


@pytest.mark.parametrize("surface", ["ai_chat", "voice", "agent_chat", "assistant", "api", "api_ask", None, "x"])
def test_every_chat_surface_is_a_workspace_audience(surface):
    assert sfs.audience_for_surface(surface) == sfs.WORKSPACE_AUDIENCE


def test_workspace_turns_are_never_analyzed_even_when_the_setting_is_on(monkeypatch):
    detector = Mock()
    monkeypatch.setattr(sfs, "get_sentiment_friction_service", lambda: detector)
    out = sfs.analyze_for_audience(ANGRY, [], audience=sfs.WORKSPACE_AUDIENCE, enabled=True)
    assert detector.analyze.call_count == 0
    assert out == {"status": "not_supported", "reason": "employee_conversation",
                   "recommended_adaptation": "none", "frustration_score": 0.0, "signals": []}


def test_a_customer_audience_is_still_analyzed_when_enabled_and_not_when_disabled():
    out = sfs.analyze_for_audience(ANGRY, [], audience=sfs.CUSTOMER_AUDIENCE, enabled=True)
    assert out["frustration_score"] > 0 and out["recommended_adaptation"] != "none"
    off = sfs.analyze_for_audience(ANGRY, [], audience=sfs.CUSTOMER_AUDIENCE, enabled=False)
    assert off["status"] == "disabled" and off["recommended_adaptation"] == "none"


def test_the_prompt_evidence_carries_status_only_for_a_skipped_check():
    block = intelligence_context_block({"capabilities": {"sentiment": {**sfs.not_analyzed(), "source": "sentiment_friction"}}})
    assert '"status": "not_supported"' in block and "frustration" not in block


@pytest.mark.asyncio
async def test_router_route_does_not_analyze_a_workspace_request(monkeypatch):
    from app.services import intelligence_router as ir

    detector = Mock()
    monkeypatch.setattr(sfs, "get_sentiment_friction_service", lambda: detector)
    router = ir.IntelligenceRouter.__new__(ir.IntelligenceRouter)
    router.settings = Mock()
    router._sentiment = detector
    monkeypatch.setattr("app.services.intelligence_overview_policy.load_overview_policy", lambda *a, **k: {})
    monkeypatch.setattr(ir, "load_chat_dialogue_settings", AsyncMock(return_value={"sentiment_detection_enabled": True}))
    stop = RuntimeError("stop after perception")
    router._understanding = Mock(understand=AsyncMock(side_effect=stop))
    with pytest.raises(RuntimeError):
        await router.route("org-1", "user-1", ANGRY, surface="ai_chat")
    assert detector.analyze.call_count == 0


def test_overview_label_no_longer_claims_customer_tone_from_team_chat():
    from app.routers.intelligence_overview import DESCRIPTIONS
    assert "Never analyzes your own team" in DESCRIPTIONS["sentiment"]


def test_the_seven_intelligences_are_defined_once():
    import ast
    from pathlib import Path

    from app.services import intelligence_overview_policy, intelligence_router
    assert intelligence_router.CAPABILITY_NAMES is intelligence_overview_policy.CAPABILITIES
    script = Path(__file__).resolve().parents[2] / "scripts" / "phase3_intelligence_coverage.py"
    tree = ast.parse(script.read_text())
    copied = next(ast.literal_eval(n.value) for n in tree.body
                  if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "CAPABILITIES")
    assert copied == intelligence_overview_policy.CAPABILITIES  # standalone script keeps a checked copy


@pytest.mark.asyncio
@pytest.mark.parametrize("spoken", [False, True])
async def test_shared_perception_never_analyzes_workspace_dialogue(monkeypatch, spoken):
    from app.services import contextual_understanding_service as cus
    detector = Mock()
    monkeypatch.setattr(sfs, "get_sentiment_friction_service", lambda: detector)
    monkeypatch.setattr("app.services.chat_dialogue_settings.load_chat_dialogue_settings",
                        AsyncMock(return_value={"sentiment_detection_enabled": True}))
    monkeypatch.setattr(cus, "get_contextual_understanding_service",
                        lambda *_: Mock(understand=AsyncMock(return_value={})))
    _, sentiment, _ = await cus.perceive_turn(
        "org", ANGRY, [], settings=Mock(), client=Mock(), spoken_mode=spoken)
    assert sentiment["status"] == "not_supported"
    detector.analyze.assert_not_called()


@pytest.mark.asyncio
async def test_background_execution_never_analyzes_workspace_objective(monkeypatch):
    from app.services import execution_intelligence_context as eic
    detector = Mock()
    monkeypatch.setattr(sfs, "get_sentiment_friction_service", lambda: detector)
    monkeypatch.setattr(eic, "load_chat_dialogue_settings",
                        AsyncMock(return_value={"sentiment_detection_enabled": True}))
    router = Mock(_understanding=Mock(understand=AsyncMock(return_value={})),
                  _task_classifier=Mock(classify=AsyncMock(return_value={})),
                  _sentiment=detector)
    facade = Mock(_router=router, run_router_enrichments=AsyncMock(return_value={}))
    monkeypatch.setattr("app.services.chat_intelligence_facade.get_chat_intelligence_facade",
                        lambda *_: facade)
    await eic.collect_execution_intelligence(
        settings=Mock(), org_id="org", task=ANGRY, agent={}, briefing={})
    assert facade.run_router_enrichments.call_args.kwargs["context"]["sentiment"]["status"] == "not_supported"
    detector.analyze.assert_not_called()
