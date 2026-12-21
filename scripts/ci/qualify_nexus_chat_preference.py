"""NEXUS-LEARN-001 F5. Observe v2 at the live chat resolver, without inference."""
from copy import deepcopy
from datetime import datetime, timezone

import pytest

from app.ml.genome_coverage import live_registries, load_manifest
from app.outcome_packs.memory_store import MemoryStore
from app.services.chat_intelligence_facade import ChatIntelligenceFacade
from app.services.learning_strategy_keys import VERIFIED_PLAY_RESULT_SOURCE
from app.services.org_learning_profile_service import OrgLearningProfileService
from app.services.strategy_performance_ledger import StrategyPerformanceLedger


def test_ledger_capability_bindings():
    from app.services.objective_capability_composer import recommend_plan

    registry = live_registries()
    rows = load_manifest()["capabilities"]
    for namespace, name in (
        ("architecture_registry", "reinforcement_learning"),
        ("learning_layer", "strategy_performance_ledger"),
        ("architecture_registry", "tabular_bandit_v2"),
    ):
        row, = [r for r in rows if (r["registry"], r["id"]) == (namespace, name)]
        assert row["source"] == StrategyPerformanceLedger.__module__
        assert row["declared_status"] == registry[namespace][name]
        if name == "reinforcement_learning":
            assert row["decision_adapter"] == f"{recommend_plan.__module__}:{recommend_plan.__name__}"


@pytest.mark.asyncio
async def test_base_segment_chat_preference(monkeypatch, record_property):
    store = MemoryStore()
    table = StrategyPerformanceLedger.TABLE
    store.tables[table] = []
    store.tables["organizations"] = []
    # Only extend the in-memory query adapter for the real generic reader's
    # exclusion of receipt-linked Goal evidence. Never return a canned choice.

    def generic_only(query, expression):
        source = "metadata->>learning_source"
        assert expression == f"{source}.is.null,{source}.neq.{VERIFIED_PLAY_RESULT_SOURCE}"
        query.filters.append(
            lambda row: row["metadata"].get("learning_source") != VERIFIED_PLAY_RESULT_SOURCE
        )
        return query

    monkeypatch.setattr(type(store.table(table)), "or_", generic_only, raising=False)
    for service in (StrategyPerformanceLedger, OrgLearningProfileService):
        monkeypatch.setattr(service, "_client", lambda self: store)

    facade = ChatIntelligenceFacade()
    assert not facade.settings.domain_adaptive_learning_enabled
    org = "synthetic-chat"
    agent = {"id": "assistant", "model": "auto"}
    classification = {"department": "support", "intent": "summarization", "risk_level": "low"}
    segment = "support:summarization"
    now = datetime.now(timezone.utc).isoformat()
    defaults = ("standard", "openai")
    preferred = ("reasoning", "anthropic")

    def add(count, *, source=None):
        for strategy in ("llm:reasoning", "provider:anthropic"):
            for _ in range(count):
                store.tables[table].append({
                    "org_id": org, "segment_key": segment, "strategy_key": strategy,
                    "created_at": now, "outcome_polarity": "win",
                    "metadata": {"learning_source": source} if source else {},
                })

    async def resolve(count, expected, *, tenant=org):
        before = deepcopy(store.tables)
        model, meta = await facade.resolve_chat_model(
            tenant, agent, store, "Summarize this paragraph.", dict(classification)
        )
        assert store.tables == before
        assert meta["source"] == "model_selector" and meta["segment_key"] == segment
        assert (meta["llm_tier"], meta["preferred_provider"]) == expected
        assert model and model == meta["llm_model"]
        record_property(count, f"{meta['llm_tier']}/{meta['preferred_provider']} -> {model}")
        return model

    baseline = await resolve("empty", defaults)
    add(20, source=VERIFIED_PLAY_RESULT_SOURCE)
    assert await resolve("excluded_goal_source", defaults) == baseline
    add(4)
    assert await resolve("four", defaults) == baseline
    add(1)
    ucb = await resolve("five", preferred)
    add(15)
    win_rate = await resolve("twenty", preferred)
    assert await resolve("other_org", defaults, tenant="synthetic-peer") == baseline
    # Report influence separately. A passing observation must never silently
    # certify a metadata change as a change in the model used for inference.
    record_property("ucb_model_changed", str(ucb != baseline))
    record_property("win_rate_model_changed", str(win_rate != baseline))
