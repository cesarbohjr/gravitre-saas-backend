"""Exercise the real router model-selection stage using bounded synthetic evidence."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.services.intelligence_router import IntelligenceRouter
from app.services.learning_signal_aggregator import LearningSignalAggregator
from app.services.learning_strategy_keys import parse_segment_key
from app.services.model_selector import ModelSelector
from app.services.strategy_performance_ledger import StrategyPerformanceLedger
from tests.db.pg_harness import requires_pg
from tests.db.test_nexus_verified_learning_decision_pg import LocalLearningGateway
from tests.db.test_nexus_versioned_strategy_learning_pg import ORG, OTHER, pg, rollback
from tests.services.test_nexus_outcome_provenance import derived, source

pytestmark = requires_pg
CLASSIFICATION = {"intent": "objective_review", "department": "sales", "risk_level": "low"}
LATER_REWARDS = ({"standard": 0, "fast": 1}, {"standard": 1, "fast": 1}, {"standard": 0, "fast": 1})


@pytest.mark.asyncio
@pytest.mark.parametrize("scoped", [False, True], ids=["department-only-does-not-transfer", "exact-scope-changes-routing"])
async def test_nexus_planner_stage_consumes_only_matching_verified_learning(pg, monkeypatch, scoped):
    same_scope = parse_segment_key(CLASSIFICATION)
    assert same_scope == "sales:objective_review"
    src = source(org=ORG, source_id="bounded-verified-model-result")
    gateway = LocalLearningGateway(pg, [src])
    settings = Settings(
        openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
        domain_adaptive_learning_enabled=False,
    )
    monkeypatch.setattr("app.services.meta_learning_service.get_meta_learning_service",
                        lambda _: SimpleNamespace(is_enabled=lambda: False))
    aggregator = LearningSignalAggregator(settings)
    monkeypatch.setattr(aggregator, "_client", lambda: gateway)
    monkeypatch.setattr(
        "app.services.org_learning_profile_service.get_org_learning_profile_service",
        lambda _: SimpleNamespace(load_profile=AsyncMock(return_value={})),
    )

    def ledger_factory(_):
        ledger = StrategyPerformanceLedger(settings)
        monkeypatch.setattr(ledger, "_client", lambda: LocalLearningGateway(pg, [src]))
        return ledger

    monkeypatch.setattr("app.services.model_selector.get_strategy_performance_ledger", ledger_factory)
    monkeypatch.setattr("app.services.intelligence_overview_policy.load_overview_policy",
                        lambda org_id, _: {"org_id": org_id, "adaptive": "conservative"})
    with gateway.connect() as conn:
        for tier in ("llm:standard", "llm:fast"):
            conn.execute(
                "INSERT INTO public.strategy_performance_records "
                "(org_id,strategy_key,segment_key,outcome_polarity) "
                "SELECT %s,%s,%s,'win' FROM generate_series(1,5)",
                (ORG, tier, same_scope),
            )

    async def plan(org=ORG, classification=CLASSIFICATION):
        # Invoke the production planning stage, keeping unrelated classifier
        # and provider work out of this isolated acceptance slice.
        router = IntelligenceRouter.__new__(IntelligenceRouter)
        router.settings, router._model_selector = settings, ModelSelector(settings)
        selected, policy = await router._select_model_and_overview(org, classification)
        assert policy["org_id"] == org
        return selected

    before = await plan()
    assert before["llm_tier"] == "standard"
    assert before["segment_key"] == same_scope

    # The scope and strategy in this synthetic fixture are supplied by the test,
    # not derived from a real governed action. This intentionally exposes the
    # producer/consumer mismatch without broadening selector fallback.
    verified = derived(src)
    verified["department"] = same_scope if scoped else "sales"
    verified["metadata"]["strategy_key"] = "llm:fast"
    await aggregator.ingest_outcome_event(verified)
    assert gateway.receipts[0]["status"] == "applied"

    after = await plan()
    assert after["llm_tier"] == ("fast" if scoped else "standard")
    assert after["segment_key"] == same_scope
    if scoped:
        score = lambda selection: sum(r[selection["llm_tier"]] for r in LATER_REWARDS)
        assert (score(before), score(after)) == (1, 3)
    assert (await plan(org=OTHER))["llm_tier"] == "standard"
    assert (await plan(classification={**CLASSIFICATION, "intent": "other_review"}))["llm_tier"] == "standard"
    assert rollback(pg, gateway.receipts[0]["history_id"], 1)["status"] == "rolled_back"
    assert (await plan())["llm_tier"] == "standard"
