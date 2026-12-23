"""NEXUS-LEARN-001 / Decision Genome: does ``query_clusterer`` influence a live decision? (#638, 7646902505)

Offline and provider-free, through the product entry points the text and voice
router uses: ``enrich_classification_with_query_cluster`` (called by
``IntelligenceRouter`` and ``chat_intelligence_facade``), then
``ModelSelector.select``. The same input is run twice with the same scripted
ledger state, once with the org's persisted ``org_query_clusters`` rows and
once with them withheld.

What the live consumer actually reads is the persisted rows, not the fitted
artifact. The test fails if the model registry or the embedding provider is
touched, so a "with artifact" run is a "with persisted cluster rows" run.
Fixture output is not learning or lift evidence.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.services import knowledge_intelligence_service as kis
from app.services import model_selector as ms
from app.services import strategy_performance_ledger as spl

ORG = "00000000-0000-4000-8000-0000000000c1"
QUERY = "How do I reset a customer's VPN token?"
CLUSTER_ID = "11111111-1111-4111-8111-111111111111"
CLUSTER_ROW = {"id": CLUSTER_ID, "cluster_label": "VPN access",
               "representative_queries": ["how do i reset a customer's vpn token?", "vpn token reset"]}


class _Rows:
    def __init__(self, rows, reads):
        self._rows, self._reads = rows, reads

    def __getattr__(self, _name):
        return lambda *_a, **_k: self

    def execute(self):
        self._reads.append("org_query_clusters")
        return SimpleNamespace(data=list(self._rows))


def _client(rows, reads):
    def table(name):
        assert name == "org_query_clusters", name
        return _Rows(rows, reads)
    return SimpleNamespace(table=table)


def _stats(key, decided, rate):
    return {"strategy_key": key, "decided_samples": decided, "win_rate": rate, "ucb_score": None}


def _install(monkeypatch, *, cluster_evidence: bool, consent: bool = True):
    """Scripted ledger: only the cluster segment may hold evidence; the base segment has none."""
    seen_segments: list[str] = []

    async def rank(self, org_id, keys, *, segment_key="default"):
        seen_segments.append(segment_key)
        if cluster_evidence and segment_key.startswith(f"cluster:{CLUSTER_ID}:"):
            return [_stats("llm:reasoning", 30, 0.9) if k == "llm:reasoning" else _stats(k, 30, 0.4) for k in keys]
        return [_stats(k, 0, None) for k in keys]

    async def no_profile(self, org_id):
        return {}

    def forbidden(*_a, **_k):
        raise AssertionError("the live cluster consumer must not load a model artifact or call an embedding provider")

    # Hold private outcome use fixed while independently varying cluster consent.
    monkeypatch.setattr(
        "app.services.org_learning_profile_service.OrgLearningProfileService.private_outcome_opt_in",
        lambda self, org: "2026-01-01T00:00:00+00:00" if org == ORG else None,
    )
    monkeypatch.setattr(spl.StrategyPerformanceLedger, "rank_strategies", rank)
    monkeypatch.setattr("app.services.org_learning_profile_service.OrgLearningProfileService.load_profile", no_profile)
    monkeypatch.setattr("app.services.meta_learning_service.MetaLearningService.is_enabled", lambda self: False)
    monkeypatch.setattr(ms.ModelSelector, "_list_deployed_ml_models", lambda self, org: asyncio.sleep(0, []))
    monkeypatch.setattr(ms.ModelSelector, "_org_has_deployed_model", lambda self, org, name: asyncio.sleep(0, False))
    monkeypatch.setattr("app.ml.registry.ModelRegistry.get_model", forbidden)
    monkeypatch.setattr("app.ml.registry.ModelRegistry.load_model_artifact", forbidden)
    monkeypatch.setattr(kis, "get_embedding", forbidden)
    monkeypatch.setattr("app.rag.embedding.embed_texts_batch_openai", forbidden)

    async def approved(org_id, model_name, settings):
        return consent
    monkeypatch.setattr("app.ml.training_consent.training_is_approved", approved)
    return seen_segments


def _decide(rows):
    settings = Settings(redis_url="", domain_adaptive_learning_enabled=False)
    reads: list[str] = []
    classification = {"intent": "question_answering", "department": "support"}
    enriched = asyncio.run(kis.enrich_classification_with_query_cluster(
        classification, ORG, QUERY, settings, client=_client(rows, reads)))
    selection = asyncio.run(ms.ModelSelector(settings).select(ORG, enriched))
    return enriched, selection, reads


def test_with_rows_and_cluster_evidence_the_decision_changes(monkeypatch):
    segments = _install(monkeypatch, cluster_evidence=True)
    with_rows, chosen, reads = _decide([CLUSTER_ROW])
    assert with_rows["query_cluster_id"] == CLUSTER_ID and with_rows["cluster_match_method"] == "exact"
    assert reads == ["org_query_clusters"]
    assert chosen["segment_key"] == f"cluster:{CLUSTER_ID}:support:question_answering"
    assert chosen["llm_tier"] == "reasoning"
    assert any(s.startswith("cluster:") for s in segments)

    _install(monkeypatch, cluster_evidence=True)
    withheld, control, _ = _decide([])
    assert "query_cluster_id" not in withheld
    assert control["segment_key"] == "support:question_answering"
    assert control["llm_tier"] != "reasoning"


def test_with_rows_but_no_cluster_evidence_falls_back_and_nothing_changes(monkeypatch):
    _install(monkeypatch, cluster_evidence=False)
    _, with_rows, _ = _decide([CLUSTER_ROW])
    _install(monkeypatch, cluster_evidence=False)
    _, withheld, _ = _decide([])
    assert with_rows["llm_tier"] == withheld["llm_tier"]
    assert with_rows.get("preferred_provider") == withheld.get("preferred_provider")


def test_an_unrelated_query_matches_no_cluster_without_calling_a_provider(monkeypatch):
    """A non-exact query would need the embedding provider; here it must abstain, not guess."""
    _install(monkeypatch, cluster_evidence=True)
    settings = Settings(redis_url="", domain_adaptive_learning_enabled=False)
    with pytest.raises(AssertionError, match="must not load a model artifact or call an embedding provider"):
        asyncio.run(kis.resolve_query_cluster_for_bandit(
            settings, ORG, "quarterly revenue forecast", client=_client([CLUSTER_ROW], [])))


def test_after_consent_is_revoked_persisted_clusters_no_longer_steer_selection(monkeypatch):
    _install(monkeypatch, cluster_evidence=True, consent=False)
    enriched, chosen, _ = _decide([CLUSTER_ROW])
    assert "query_cluster_id" not in enriched
    assert chosen["llm_tier"] != "reasoning"


def test_cached_cluster_classification_cannot_bypass_revocation(monkeypatch):
    segments = _install(monkeypatch, cluster_evidence=True, consent=False)
    classification = {"intent": "question_answering", "department": "support",
                      "query_cluster_id": CLUSTER_ID}
    selected = asyncio.run(ms.ModelSelector(Settings(redis_url="", domain_adaptive_learning_enabled=False))
                           .select(ORG, classification))
    assert selected["segment_key"] == "support:question_answering"
    assert selected["llm_tier"] != "reasoning"
    assert all(not s.startswith("cluster:") for s in segments)


def test_revoked_cluster_enrichment_does_not_return_cached_attribution(monkeypatch):
    _install(monkeypatch, cluster_evidence=True, consent=False)
    classification = {"intent": "question_answering", "department": "support",
                      "query_cluster_id": CLUSTER_ID, "query_cluster_label": "VPN"}
    reads = []
    enriched = asyncio.run(kis.enrich_classification_with_query_cluster(
        classification, ORG, QUERY, Settings(redis_url=""), client=_client([CLUSTER_ROW], reads)))
    assert enriched == {"intent": "question_answering", "department": "support"}
    assert reads == []
