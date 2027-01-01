"""F3. Real consumers, in-memory workspace settings and synthetic outcome rows."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config import Settings
from app.services import confidence_calibrator as calibration
from app.services import model_selector as models
from app.services import org_learning_profile_service as profiles
from app.services import source_reliability_resolver as sources
from app.services import strategy_performance_ledger as ledger

ORG = "workspace-one"
OTHER = "workspace-two"
PROFILE = profiles.PRIVATE_OUTCOME_KEY


def opt_in(store):
    store.settings[ORG][PROFILE] = {
        "enabled": True, "actor_id": "admin", "org_id": ORG,
        "changed_at": "2020-01-01T00:00:00+00:00",
    }


class Store:
    def __init__(self):
        self.settings = {ORG: {}, OTHER: {}}
        self.reads = []
        self.offline = False

    def table(self, name):
        return Query(self, name)


class Query:
    def __init__(self, store, name):
        self.store, self.name = store, name
        self.filters = {}
        self.changes = None

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def update(self, changes):
        self.changes = changes
        return self

    def select(self, *args, **kwargs):
        return self

    order = limit = gte = or_ = is_ = select
    not_ = property(lambda self: self)

    def execute(self):
        if self.name == "organizations":
            if self.store.offline:
                raise TimeoutError
            org = self.filters["id"]
            if self.changes:
                self.store.settings[org] = self.changes["settings"]
            return SimpleNamespace(data=[{"id": org, "settings": {}, **self.store.settings[org]}])
        org = self.filters["org_id"]
        self.store.reads.append((org, self.name))
        if self.name == "intelligence_learning_signals":
            rows = [{"polarity": "positive", "weight": 1}] * 10
        elif self.name == ledger.StrategyPerformanceLedger.TABLE:
            preferred = self.filters["strategy_key"] in {
                "llm:reasoning", "provider:anthropic", "model:workflow_success_predictor"
            }
            rows = [{"outcome_polarity": "win" if preferred else "loss"}] * 30
        elif self.name == "rag_chunk_outcomes":
            rows = [
                {"source_document_id": doc, "message_id": str(i), "outcome_helpful": doc == "b"}
                for doc in "abc" for i in range(10)
            ]
        else:
            raise AssertionError(self.name)
        return SimpleNamespace(data=rows)


@pytest.fixture
def workspace(monkeypatch):
    db = Store()
    for module in (profiles, sources, calibration, ledger):
        monkeypatch.setattr(module, "get_supabase_client", lambda *_: db)
    # An installation flag alone cannot opt in either workspace.
    cfg = Settings(app_env="test", redis_url="", domain_adaptive_learning_enabled=True,
                   preferred_ai_provider="openai")
    return db, cfg, profiles.OrgLearningProfileService(cfg)


@pytest.mark.asyncio
async def test_calibration_checks_current_workspace_before_cache(workspace):
    db, cfg, profile = workspace
    reader = calibration.ConfidenceCalibrator(cfg)
    assert reader.get_multiplier(ORG) == 1.0
    opt_in(db)
    assert reader.get_multiplier(ORG) == 1.15
    assert reader.get_multiplier(OTHER) == 1.0
    db.settings[ORG][PROFILE]["enabled"] = False
    assert reader.get_multiplier(ORG) == 1.0
    assert db.reads == [(ORG, "intelligence_learning_signals")]


@pytest.mark.asyncio
async def test_empirical_scores_revert_to_typed_defaults(workspace):
    db, cfg, profile = workspace
    refs = [{"document_id": "b"}, {"type": "graph"}, {"type": "prediction"}]

    async def check(org, score):
        assert await sources.resolve_average_source_reliability(org, refs, cfg) == round((score + .75 + .5) / 3, 4)
        assert await sources.resolve_source_credibility(org, "b", "rag", cfg) == score

    await check(ORG, .55)
    opt_in(db)
    await check(ORG, 1.0)
    await check(OTHER, .55)
    db.settings[ORG].clear()
    await check(ORG, .55)
    assert db.reads == [(ORG, "rag_chunk_outcomes")] * 2


@pytest.mark.asyncio
async def test_selector_retains_policy_and_drops_private_preferences(workspace, monkeypatch):
    db, cfg, profile = workspace
    from app.services.meta_learning_service import MetaLearningService

    guidance = AsyncMock(return_value={"status": "disabled"})
    monkeypatch.setattr(MetaLearningService, "get_selection_guidance", guidance)
    reader = models.ModelSelector(cfg)

    async def pick(org):
        result = await reader.select(org, {"intent": "summary", "risk_level": "low"})
        return result["llm_tier"], result.get("preferred_provider", "openai")

    assert await pick(ORG) == ("standard", "openai")
    opt_in(db)
    assert await pick(ORG) == ("reasoning", "anthropic")
    assert await pick(OTHER) == ("standard", "openai")
    db.settings[ORG][PROFILE]["enabled"] = False
    assert await pick(ORG) == ("standard", "openai")
    assert {org for org, _ in db.reads} == {ORG}
    guidance.assert_awaited_once()


@pytest.mark.asyncio
async def test_internal_model_preference_requires_opt_in(workspace):
    db, cfg, profile = workspace
    reader = models.ModelSelector(cfg)
    original, other = "intent_classifier", "workflow_success_predictor"

    async def select():
        return await reader._ledger_preferred_ml(ORG, original, [original, other], "default", "default")

    assert await select() == original
    opt_in(db)
    assert await select() == other
    db.settings[ORG].clear()
    assert await select() == original


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["legacy", "manual_profile", "global", "malformed", "unavailable", "missing_time",
                                   "wrong_workspace", "no_actor", "future", "revoked"])
async def test_no_implicit_opt_in(workspace, state):
    db, cfg, profile = workspace
    opt_in(db)
    record = db.settings[ORG][PROFILE]
    if state in {"legacy", "manual_profile"}:
        db.settings[ORG].clear()
        reason = "manual" if state == "manual_profile" else "auto_enabled_at_50_outcomes"
        assert await profile.enable_domain_adaptive_learning(ORG, reason=reason)
    elif state == "wrong_workspace":
        record["org_id"] = OTHER
    elif state == "no_actor":
        record["actor_id"] = ""
    elif state == "future":
        record["changed_at"] = "2099-01-01T00:00:00+00:00"
    elif state == "revoked":
        record["revoked_at"] = "2021-01-01T00:00:00+00:00"
    elif state == "global":
        record.clear()
    elif state == "malformed":
        record["enabled"] = "true"
    elif state == "unavailable":
        db.offline = True
    else:
        del record["changed_at"]
    assert calibration.ConfidenceCalibrator(cfg).get_multiplier(ORG) == 1.0
    assert await sources.resolve_source_credibility(ORG, "b", "rag", cfg) == .55
    assert not db.reads


@pytest.mark.asyncio
@pytest.mark.parametrize("withdraw_during_hit", [False, True])
async def test_rag_warm_order_does_not_outlive_opt_in(workspace, monkeypatch, withdraw_during_hit):
    from app.services import rag_service as rag

    db, cfg, profile = workspace
    monkeypatch.setattr(rag, "get_supabase_client", lambda *_: db)
    monkeypatch.setattr(rag, "get_settings", lambda: cfg)
    monkeypatch.setattr(rag, "get_weight_for_org", AsyncMock(return_value=.15))
    monkeypatch.setattr("app.services.memory_source_liveness.epoch_parts", lambda *_: ())
    from app.rag.access import DocumentReader

    monkeypatch.setattr(rag, "document_reader", lambda *_: DocumentReader(version="none"))
    cache = MagicMock()
    entries = {}
    cache.get_sync.side_effect = lambda *key: entries.get(key)
    cache.set_sync.side_effect = lambda bucket, data, ttl, *key: entries.update({(bucket, *key): data})
    cache.record_hit = AsyncMock()
    cache.record_miss = AsyncMock()
    monkeypatch.setattr(rag, "get_cache_service", lambda *_: cache)
    monkeypatch.setattr(rag, "embed_with_failover", lambda *a, **kw: ([1.0], "fixture"))
    monkeypatch.setattr(rag, "search_chunks", lambda **kw: [])
    monkeypatch.setattr(rag, "fetch_bm25_corpus", lambda *a, **kw: ([], {}))
    rows = [{"id": doc, "document_id": doc, "score": score} for doc, score in zip("abc", [.7, .65, .2])]
    monkeypatch.setattr(rag, "rrf_merge", lambda *a, **kw: rows)
    service = rag.RAGService()

    async def first():
        result, _ = await service.retrieve_hybrid_rows(ORG, "fixture", filters={"disable_rerank": True})
        return result[0]["id"]

    opt_in(db)
    assert await first() == "b"
    assert await first() == "b"
    def withdraw(bucket):
        if bucket == "retrieval":
            db.settings[ORG][PROFILE]["enabled"] = False

    if withdraw_during_hit:
        cache.record_hit.side_effect = withdraw
    else:
        withdraw("retrieval")
    assert await first() == "a"
    assert db.settings[ORG][PROFILE]["enabled"] is False
    assert await first() == "a"
    assert db.reads == [(ORG, "rag_chunk_outcomes")]


@pytest.mark.asyncio
@pytest.mark.parametrize("consumer", ["calibration", "scoring", "selection"])
async def test_withdrawal_during_read_discards_result(workspace, monkeypatch, consumer):
    db, cfg, profile = workspace
    opt_in(db)
    original = Query.execute

    def execute(query):
        data = original(query)
        if query.name != "organizations":
            db.settings[ORG].clear()
        return data

    monkeypatch.setattr(Query, "execute", execute)
    if consumer == "calibration":
        assert calibration.ConfidenceCalibrator(cfg).get_multiplier(ORG) == 1.0
    elif consumer == "scoring":
        assert await sources.resolve_source_credibility(ORG, "b", "rag", cfg) == .55
    else:
        monkeypatch.setattr("app.services.meta_learning_service.MetaLearningService.is_enabled", lambda _: False)
        result = await models.ModelSelector(cfg).select(ORG, {"intent": "summary", "risk_level": "low"})
        assert result["llm_tier"] == "standard" and result["preferred_provider"] == "openai"
    assert db.reads
