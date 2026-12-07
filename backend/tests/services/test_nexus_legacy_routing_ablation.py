"""Provider-free characterization of the Wave D3 decision boundary."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.services.intelligence_router import IntelligenceRouter
from app.services.learning_strategy_keys import build_route_strategy_key
from app.services.meta_learning_service import MetaLearningService
from app.services.model_selector import ModelSelector
from app.services.nexus_scoped_llm_reader import LLMReadScope


@pytest.mark.parametrize("app_env", ["dev", "development", "local"])
def test_explicit_adaptive_opt_out_survives_local_defaults(monkeypatch, app_env):
    monkeypatch.delenv("DOMAIN_ADAPTIVE_LEARNING_ENABLED", raising=False)
    monkeypatch.delenv("domain_adaptive_learning_enabled", raising=False)
    assert Settings(app_env=app_env, _env_file=None).domain_adaptive_learning_enabled is True
    assert Settings(app_env=app_env, _env_file=None,
                    domain_adaptive_learning_enabled=False).domain_adaptive_learning_enabled is False
    assert Settings(app_env=app_env, _env_file=None,
                    DOMAIN_ADAPTIVE_LEARNING_ENABLED=False).domain_adaptive_learning_enabled is False


@pytest.mark.parametrize("value", ["true", "false"])
def test_explicit_environment_preserves_local_learning_selection(monkeypatch, value):
    monkeypatch.setenv("DOMAIN_ADAPTIVE_LEARNING_ENABLED", value)
    assert Settings(app_env="local", _env_file=None).domain_adaptive_learning_enabled is (value == "true")


@pytest.mark.asyncio
async def test_selection_stage_ablation_does_not_confuse_legacy_tier_with_concrete_route(monkeypatch):
    task = {"department": "sales", "intent": "objective_review", "risk_level": "low"}
    org = "fixture-org"
    ledger = SimpleNamespace(
        choose_preferred_strategy=AsyncMock(side_effect=lambda _, default, *_args, **_kwargs: {
            "selected_key": default, "reason": "fixture_default",
        }),
        get_strategy_stats=AsyncMock(side_effect=lambda _org, key, **_kw: (
            {"sample_size": 100, "wins": 100} if key == "llm:reasoning" else {}
        )),
    )
    monkeypatch.setattr("app.services.model_selector.get_strategy_performance_ledger", lambda _: ledger)
    monkeypatch.setattr("app.services.meta_learning_service.get_strategy_performance_ledger", lambda _: ledger)
    monkeypatch.setattr("app.services.intelligence_overview_policy.load_overview_policy", lambda *_: {})
    exact_reader = AsyncMock(return_value="llm:reasoning")
    monkeypatch.setattr("app.services.model_selector.read_scoped_llm_choice", exact_reader)
    monkeypatch.setattr("app.services.model_selector.get_supabase_client", lambda _: object())
    state = AsyncMock(return_value={})
    stages = []
    for enabled in (False, True):
        settings = Settings(app_env="test", _env_file=None, domain_adaptive_learning_enabled=enabled)
        meta = MetaLearningService(settings)
        monkeypatch.setattr(meta, "_load_segment_state", state)
        monkeypatch.setattr("app.services.meta_learning_service.get_meta_learning_service", lambda _: meta)
        selector = ModelSelector(settings)
        selector._router = SimpleNamespace(route_for_sensitivity=lambda *_: "model-a",
                                           resolve_scoped_llm_tier=lambda _: "model-b")
        router = IntelligenceRouter.__new__(IntelligenceRouter)
        router.settings, router._model_selector = settings, selector
        selection, _ = await router._select_model_and_overview(org, task)
        stages.append(selection)

    off, on = stages
    assert off["llm_tier"] == "standard" and on["llm_tier"] == "reasoning"
    assert off["llm_model"] == on["llm_model"] == "model-a"
    assert build_route_strategy_key(off, task) != build_route_strategy_key(on, task)
    state.assert_not_awaited()
    assert ledger.get_strategy_stats.await_count == 3
    assert all(call.args[0] == org and call.kwargs == {
        "segment_key": "sales:objective_review", "strategy_family": "model",
    } for call in ledger.get_strategy_stats.await_args_list)
    assert ledger.choose_preferred_strategy.await_count == 4  # Two independent reads in either legacy arm.

    state.reset_mock()
    ledger.choose_preferred_strategy.reset_mock()
    ledger.get_strategy_stats.reset_mock()
    scope = LLMReadScope("fixture-env-id", "synthetic", "v2")
    scoped, _ = await router._select_model_and_overview(org, task, scoped_llm=scope)
    assert scoped["llm_tier"] == "reasoning" and scoped["llm_model"] == "model-b"
    state.assert_not_awaited()
    ledger.choose_preferred_strategy.assert_not_awaited()
    ledger.get_strategy_stats.assert_not_awaited()
    exact_reader.assert_awaited_once()
    assert exact_reader.await_args.args[1] == scope
