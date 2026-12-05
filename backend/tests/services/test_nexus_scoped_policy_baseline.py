"""Decision Genome must attribute only changes beyond the policy baseline."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.services.model_selector import ModelSelector
from app.services.nexus_scoped_llm_reader import LLMReadScope


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("choice", "advisory", "learned"),
    [("llm:reasoning", False, False), ("llm:fast", False, False),
     (None, False, False), ("llm:reasoning", True, True)],
)
async def test_scoped_choice_is_attributed_only_beyond_policy(monkeypatch, choice, advisory, learned):
    settings = Settings(domain_adaptive_learning_enabled=False)
    router = SimpleNamespace(
        route_for_sensitivity=lambda *_: "base-model",
        resolve_scoped_llm_tier={"fast": "fast-model", "standard": "standard-model",
                                 "reasoning": "reasoning-model"}.get,
    )
    monkeypatch.setattr("app.services.model_selector.ModelRouter", lambda _: router)
    selector = ModelSelector(settings)
    monkeypatch.setattr("app.services.domain_routing_policy.get_domain_profile",
                        lambda _: {"risk_tolerance": "low", "profile_id": "safe"})
    read = AsyncMock(return_value=choice)
    monkeypatch.setattr("app.services.model_selector.read_scoped_llm_choice", read)
    if choice is None:
        def unavailable(_):
            raise RuntimeError("fixture client unavailable")

        monkeypatch.setattr("app.services.model_selector.get_supabase_client", unavailable)
    else:
        monkeypatch.setattr("app.services.model_selector.get_supabase_client", lambda _: object())
    scope = LLMReadScope("env-id", "fixture", "policy-v1")
    classification = {
        "intent": "objective_review", "department": "sales", "risk_level": "low",
        "domain": {"routing_active": True, "execution_type": "advisory" if advisory else "action"},
    }
    if advisory:
        classification["latency_target"] = "tier_1"
    result, evidence = await selector.select_scoped_llm_with_decision("fixture-org", classification, scope)
    assert result["llm_model"] == "reasoning-model"
    assert result["llm_tier"] == "reasoning"
    if learned:
        assert evidence.scope.selected_key == "llm:reasoning"
        assert evidence.requested_model == "reasoning-model"
    else:
        assert evidence is None
    if choice is None:
        read.assert_not_called()
    else:
        assert read.await_args.kwargs["default_key"] == ("llm:standard" if advisory else "llm:reasoning")
