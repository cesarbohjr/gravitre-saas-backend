"""Paired local runtime evidence for the three retrieval-memory components."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.config import Settings
from app.ml import learning_to_rank
from app.ml.source_reliability import RELIABILITY_WEIGHT
from app.services import knowledge_intelligence_service, rag_service
from app.services.chat_intelligence_facade import ChatIntelligenceFacade
from app.services.learning_strategy_keys import parse_base_segment_key, parse_segment_key
from app.services.memory_promotion_service import MemoryPromotionService
from app.services.model_selector import ModelSelector
from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_PREFERENCE, StrategyPerformanceLedger

ORG = "fixture-org"
SETTINGS = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                    supabase_url="http://127.0.0.1:1", supabase_anon_key="fixture",
                    supabase_service_role_key="fixture", supabase_jwt_secret="fixture",
                    domain_adaptive_learning_enabled=False)


class Cache:
    def __init__(self):
        self.values = {}

    def get_sync(self, kind, *parts):
        return self.values.get((kind, parts))

    def set_sync(self, kind, value, _ttl, *parts):
        self.values[(kind, parts)] = value

    async def record_hit(self, _kind):
        pass

    async def record_miss(self, _kind):
        pass


async def test_learned_rag_rank_changes_context_but_revocation_cannot_reuse_cached_order(monkeypatch):
    permission = AsyncMock(return_value=True)
    artifact = learning_to_rank.RetrievalRanker()
    artifact.learned_reliability_weight = 0.35
    registry = SimpleNamespace(list_models=AsyncMock(return_value=[
        SimpleNamespace(name=learning_to_rank.RETRIEVAL_RANKER_MODEL_NAME, id="ranker", deployed_version=7),
    ]), load_model_artifact=AsyncMock(return_value=artifact.save()))
    monkeypatch.setattr("app.ml.training_consent.training_is_approved", permission)
    monkeypatch.setattr(learning_to_rank, "get_model_registry", lambda: registry)
    monkeypatch.setattr("app.services.memory_source_liveness.epoch_parts", lambda *_: ())
    cache = Cache()
    monkeypatch.setattr(rag_service, "get_settings", lambda: SETTINGS)
    service = rag_service.RAGService()
    rows = [{"id": "a", "document_id": "a-doc", "content": "first", "score": 0.9},
            {"id": "b", "document_id": "b-doc", "content": "second", "score": 0.7}]
    monkeypatch.setattr(rag_service, "get_supabase_client", lambda _: object())
    monkeypatch.setattr(rag_service, "get_cache_service", lambda _: cache)
    monkeypatch.setattr(rag_service, "embed_with_failover", lambda *_a, **_kw: ([1.0], "fixture"))
    monkeypatch.setattr(rag_service, "search_chunks", lambda **kw: rows if kw["org_id"] == ORG else [])
    monkeypatch.setattr(rag_service, "fetch_bm25_corpus", lambda *_a, **_kw: ([], "fixture"))
    monkeypatch.setattr(rag_service, "rerank_rows", lambda *_a, **_kw: (rows, "fixture"))
    monkeypatch.setattr(rag_service, "fetch_source_reliability_scores",
                        AsyncMock(return_value={"a-doc": 0.0, "b-doc": 1.0, "c-doc": 0.5}))

    async def retrieve(env="sandbox"):
        found, metrics = await service.retrieve_hybrid_rows(ORG, "Review sales", top_k=2,
                                                            filters={"environment": env})
        return [r["id"] for r in found], metrics

    ids, metrics = await retrieve()
    assert ids == ["b", "a"] and metrics["reliability_weight"] == 0.35
    ids, metrics = await retrieve()
    assert ids == ["b", "a"] and metrics["cache_hit"] is True
    assert permission.await_count == 2
    registry.load_model_artifact.assert_awaited_with("ranker", 7)

    permission.return_value = False
    ids, metrics = await retrieve()
    assert ids == ["a", "b"] and metrics["reliability_weight"] == RELIABILITY_WEIGHT
    assert not metrics.get("cache_hit")
    assert registry.load_model_artifact.await_count == 2
    assert permission.await_count == 3
    for call in permission.await_args_list:
        assert call.args[:2] == (ORG, "retrieval_ranker")

    # Default-weight cache remains fast; no extra registry or permission call.
    ids, metrics = await retrieve()
    assert ids == ["a", "b"] and metrics["cache_hit"] is True
    assert permission.await_count == 3


async def test_unbound_cluster_is_excluded_from_live_routing_but_historical_influence_is_reproducible(monkeypatch):
    clustering_client = Mock()
    queried = clustering_client.table.return_value.select.return_value.eq.return_value
    result = queried.order.return_value.limit.return_value.execute.return_value
    result.data = [{"id": "pricing", "cluster_label": "Pricing",
                    "representative_queries": ["What is our pricing?"]}]
    base = {"intent": "question_answering", "department": "sales"}
    historical_match = await knowledge_intelligence_service.resolve_query_cluster_for_bandit(
        SETTINGS, ORG, "What is our pricing?", client=clustering_client,
    )
    assert historical_match is not None
    enriched = {**base, **historical_match}
    clustering_client.table.return_value.select.return_value.eq.assert_called_once_with("org_id", ORG)
    assert parse_segment_key(enriched) == "cluster:pricing:sales:question_answering"
    assert parse_base_segment_key(enriched) == parse_segment_key(base)
    assert base.keys() == {"intent", "department"}

    ledger = StrategyPerformanceLedger(SETTINGS)
    ledger_client = Mock()
    ledger_client.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
    monkeypatch.setattr(ledger, "_client", lambda: ledger_client)

    matched_default_supported = False

    async def ranked(org, keys, *, segment_key):
        assert org == ORG
        if segment_key.startswith("cluster:") and "llm:reasoning" in keys:
            rows = [{"strategy_key": "llm:reasoning", "decided_samples": MIN_SAMPLES_FOR_PREFERENCE + 30,
                     "win_rate": 0.99, "ucb_score": 1.0}]
            if matched_default_supported:
                rows.append({"strategy_key": "llm:standard", "decided_samples": MIN_SAMPLES_FOR_PREFERENCE + 30,
                             "win_rate": 0.42, "ucb_score": 0.55})
            return rows
        return []

    monkeypatch.setattr(ledger, "rank_strategies", ranked)
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service",
                        lambda *_: SimpleNamespace(load_profile=AsyncMock(return_value={"segments": {}})))
    monkeypatch.setattr("app.services.model_selector.get_strategy_performance_ledger", lambda *_: ledger)
    monkeypatch.setattr("app.services.meta_learning_service.get_meta_learning_service",
                        lambda _: SimpleNamespace(is_enabled=lambda: False))
    selector = ModelSelector(SETTINGS)
    monkeypatch.setattr(selector, "_list_deployed_ml_models", AsyncMock(return_value=[]))
    monkeypatch.setattr(selector, "_org_has_deployed_model", AsyncMock(return_value=False))
    assert (await selector.select(ORG, enriched))["llm_tier"] == "standard"
    matched_default_supported = True
    assert (await selector.select(ORG, enriched))["llm_tier"] == "reasoning"
    clustering_client.reset_mock()
    embeddings = Mock(side_effect=AssertionError("unverified cluster text must not be embedded"))
    monkeypatch.setattr(knowledge_intelligence_service, "get_embedding", embeddings)
    for candidate in (base, enriched, {**enriched, "cluster_match_distance": 0.0}):
        eligible = await knowledge_intelligence_service.enrich_classification_with_query_cluster(
            candidate, ORG, "What is our pricing?", SETTINGS, client=clustering_client,
        )
        assert eligible == base
        assert (await selector.select(ORG, eligible))["llm_tier"] != "reasoning"
    # This is the chat operator's actual facade, not a second selector.
    monkeypatch.setattr(
        knowledge_intelligence_service, "get_supabase_client",
        Mock(side_effect=AssertionError("live enrichment must not read legacy query clusters")),
    )
    facade = ChatIntelligenceFacade(SETTINGS)
    assert await facade.enrich_classification(enriched, ORG, "What is our pricing?") == base
    clustering_client.table.assert_not_called()
    embeddings.assert_not_called()
    assert enriched["query_cluster_id"] == "pricing"


async def test_memory_promotion_artifact_advises_review_without_writing_or_reordering(monkeypatch):
    rows = [{"id": "a", "status": "pending"}, {"id": "b", "status": "pending"}]
    service = MemoryPromotionService(SETTINGS)
    list_candidates = Mock(side_effect=lambda *_a, **_kw: {"items": [dict(row) for row in rows], "total": 2})
    monkeypatch.setattr(service, "list_candidates", list_candidates)
    model = SimpleNamespace(registry_ref={"model_id": "fixture-promotion", "version": 2},
                            predict=AsyncMock(return_value=(["reject", "approve"],
                                                           [{"approve": 0.1}, {"approve": 0.9}])))
    consent = AsyncMock(return_value=True)
    evidence = AsyncMock(return_value="fixture-evidence")
    loader = AsyncMock(return_value=model)
    monkeypatch.setattr("app.ml.training_consent.training_is_approved", consent)
    monkeypatch.setattr("app.ml.model_catalog.load_org_trained_catalog_model", loader)
    monkeypatch.setattr("app.ml.inference_evidence.record_execution", evidence)
    live = await service.list_candidates_with_ml_advice(ORG, status="pending")
    assert [r["id"] for r in live["items"]] == ["a", "b"]
    assert [r["status"] for r in live["items"]] == ["pending", "pending"]
    assert all(r["mlAdvice"]["advisory_only"] for r in live["items"])
    assert live["items"][1]["mlAdvice"]["approval_probability"] == 0.9
    assert model.predict.await_args.kwargs["org_id"] == ORG

    consent.return_value = False
    dark = await service.list_candidates_with_ml_advice(ORG, status="pending")
    assert dark["items"] == rows and dark["ml_inference_status"] == "dormant"
    assert loader.await_count == model.predict.await_count == evidence.await_count == 1
    assert list_candidates.call_count == 2


async def test_unscoped_cluster_cache_warmer_does_not_start_a_background_job(monkeypatch):
    from app.schedulers import cache_warming_scheduler as scheduler

    create_task = Mock(side_effect=AssertionError("legacy cache warm job must not start"))
    monkeypatch.setattr(scheduler.asyncio, "create_task", create_task)
    assert scheduler.start_cache_warming_scheduler() is None
    await scheduler.stop_cache_warming_scheduler(None)
    create_task.assert_not_called()


async def test_hybrid_memory_keeps_ranked_sources_without_fetching_unused_clusters(monkeypatch):
    from app.services.hybrid_memory_service import HybridMemoryService

    service = HybridMemoryService(SETTINGS)
    client = Mock()
    client.table.side_effect = AssertionError("raw historical cluster text must not be read")
    monkeypatch.setattr(service, "_client", lambda: client)
    episodic = AsyncMock(return_value=[{"id": "verified-memory", "content": "Known terms", "score": 0.8}])
    glossary = AsyncMock(return_value=[{"term": "Known terms"}])
    graph = AsyncMock(side_effect=RuntimeError("graph unavailable"))
    monkeypatch.setattr(service, "_query_agent_memories", episodic)
    monkeypatch.setattr(service, "_query_glossary_terms", glossary)
    monkeypatch.setattr(service, "_query_entity_relationships", graph)

    bundle = await service.query_all_memory(ORG, "fixture-agent", "known terms", top_k=2)
    assert bundle["query_clusters"] == bundle["graph_context"] == []
    ranked = service.flatten_to_ranked_candidates(bundle)
    assert [row["kind"] for row in ranked] == ["memory", "glossary"]
    episodic.assert_awaited_once_with(ORG, "fixture-agent", "known terms", 2, client)
    glossary.assert_awaited_once_with(ORG, "known terms", client)
    graph.assert_awaited_once_with(ORG, "known terms", client)
    client.table.assert_not_called()


@pytest.mark.parametrize("has_eligible_neighbors", [True, False], ids=["full-budget", "glossary-fallback"])
async def test_legacy_cluster_edges_cannot_enter_shared_entity_prompt(has_eligible_neighbors):
    from app.services.entity_relationship_service import (
        ENTITY_AGENT, ENTITY_GLOSSARY, ENTITY_QUERY_CLUSTER,
        build_entity_context_section, list_relationships_for_entity,
    )

    def edge(direction, kind, key, confidence):
        return {f"{direction}_entity_type": kind, f"{direction}_entity_id": key,
                "relationship_type": "co-occurs-with", "confidence": confidence, "evidence_count": 1}

    outgoing = [edge("target", ENTITY_QUERY_CLUSTER, f"out-history-{i}", 0.99) for i in range(6)]
    incoming = [edge("source", ENTITY_QUERY_CLUSTER, "in-history", 0.98)]
    if has_eligible_neighbors:
        outgoing += [edge("target", ENTITY_AGENT, f"agent-{i}", weight)
                     for i, weight in enumerate((0.1, 0.8, 0.7, 0.6, 0.5, 0.4))]

    def client_for(*, administrative):
        client = Mock()
        rel = Mock()
        rel.eq.return_value = rel
        rel.is_.return_value = rel
        rel.execute.side_effect = [SimpleNamespace(data=outgoing), SimpleNamespace(data=incoming)]
        glossary = Mock()
        glossary.select.return_value.eq.return_value.execute.return_value.data = [
            {"id": "term", "term": "Pipeline", "associated_department": "Sales", "frequency": 12},
        ]

        def table(name):
            if name == "org_entity_relationships":
                return SimpleNamespace(select=lambda *_: rel)
            if name == "org_glossary_terms":
                return glossary
            if name == "agents":
                agents = Mock()
                agents.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
                return agents
            if name == "org_query_clusters" and administrative:
                labels = Mock()
                labels.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                    {"cluster_label": "Archived cluster"},
                ]
                return labels
            raise AssertionError(f"unexpected table {name}")

        client.table.side_effect = table
        return client

    prompt_client = client_for(administrative=False)
    section = await build_entity_context_section(ORG, "Review the pipeline", settings=SETTINGS, client=prompt_client)
    assert "query_cluster" not in section and "history" not in section
    assert not any(call.args == ("org_query_clusters",) for call in prompt_client.table.call_args_list)
    if has_eligible_neighbors:
        assert "agent-0" not in section
        expected = [section.index(f"agent-{i}") for i in range(1, 6)]
        assert expected == sorted(expected)
    else:
        assert "associated with the Sales department" in section

    admin = await list_relationships_for_entity(
        ORG, ENTITY_GLOSSARY, "term", settings=SETTINGS, client=client_for(administrative=True),
    )
    assert any(row["entityLabel"] == "Archived cluster" for row in admin["relationships"])


@pytest.mark.parametrize("surface,cap", [("knowledge", 40), ("hybrid", 50)])
async def test_direct_graph_context_filters_legacy_edges_before_capacity_limit(monkeypatch, surface, cap):
    from app.services import cognitive_knowledge_layer as knowledge
    from app.services.hybrid_memory_service import HybridMemoryService

    def edge(key, org=ORG, source="deal", target="agent"):
        return {"id": key, "org_id": org, "source_entity_type": source, "source_entity_id": key,
                "target_entity_type": target, "target_entity_id": "account-team",
                "relationship_type": "tracked-by", "confidence": 0.7}

    legacy = [edge(f"unscoped-{i}", source="query_cluster") for i in range(cap)]
    legacy += [edge("unscoped-target", target="query_cluster")]
    other_tenant = edge("wrong-tenant", org="other-org")
    good = edge("first-eligible")
    calls = []

    class EdgeQuery:
        def __init__(self):
            self.rows = [*legacy, other_tenant, good]

        def select(self, _):
            return self

        def eq(self, key, value):
            self.rows = [row for row in self.rows if row[key] == value]
            return self

        def neq(self, key, value):
            calls.append(("neq", key, value))
            self.rows = [row for row in self.rows if row[key] != value]
            return self

        def limit(self, limit):
            calls.append(("limit", limit))
            self.rows = self.rows[:limit]
            return self

        def execute(self):
            # Defense in depth: even if a reader returns extra historical rows,
            # the pack/fusion must not admit those or a mismatched tenant.
            return SimpleNamespace(data=[*self.rows, legacy[-1], other_tenant])

    client = Mock()
    client.table.side_effect = lambda name: EdgeQuery() if name == "org_entity_relationships" else Mock(
        **{"select.return_value.eq.return_value.limit.return_value.execute.return_value.data": []}
    )

    if surface == "knowledge":
        monkeypatch.setattr("app.knowledge_fabric.retrieval.retrieve_knowledge_fabric", lambda *_a, **_kw: {})
        monkeypatch.setattr("app.services.entity_relationship_service.build_entity_context_section", AsyncMock(return_value=""))
        async def passthrough(pack, **_):
            return pack

        monkeypatch.setattr(knowledge, "_attach_signal_scoring", passthrough)
        monkeypatch.setattr(knowledge, "_attach_sufficiency", passthrough)
        pack = await knowledge.merge(client=client, org_id=ORG, query="deal", agent=None, settings=SETTINGS)
        assert pack["graph_edges"] == [good]
        assert "first-eligible" in pack["prompt_section"]
        assert "unscoped" not in pack["prompt_section"] and "wrong-tenant" not in pack["prompt_section"]
    else:
        service = HybridMemoryService(SETTINGS)
        monkeypatch.setattr(service, "_client", lambda: client)
        monkeypatch.setattr(service, "_query_agent_memories", AsyncMock(return_value=[]))
        monkeypatch.setattr(service, "_query_glossary_terms", AsyncMock(return_value=[]))
        bundle = await service.query_all_memory(ORG, None, "deal")
        assert bundle["graph_context"] == [good]
        ranked = service.flatten_to_ranked_candidates(bundle)
        assert [row["content"] for row in ranked] == ["deal agent tracked-by"]

    assert calls == [
        ("neq", "source_entity_type", "query_cluster"),
        ("neq", "target_entity_type", "query_cluster"),
        ("limit", cap),
    ]


def _decision_graph_fixture():
    rows = [
        {"source_entity_type": "deal", "source_entity_id": "fixture-deal",
         "target_entity_type": "query_cluster", "target_entity_id": "unscoped-bridge",
         "relationship_type": "co-occurs-with", "confidence": 0.99, "evidence_count": 2},
        {"source_entity_type": "deal", "source_entity_id": "fixture-deal",
         "target_entity_type": "agent", "target_entity_id": "account-team",
         "relationship_type": "tracked-by", "confidence": 0.8, "evidence_count": 1},
        {"source_entity_type": "query_cluster", "source_entity_id": "unscoped-bridge",
         "target_entity_type": "kpi", "target_entity_id": "hidden-tail",
         "relationship_type": "tracked-by", "confidence": 0.9, "evidence_count": 1},
    ]

    class Query:
        def __init__(self, records):
            self.records = records

        def select(self, _):
            return self

        def eq(self, key, value):
            if key != "org_id":
                self.records = [row for row in self.records if row.get(key) == value]
            return self

        def is_(self, *_):
            return self

        def limit(self, k):
            self.records = self.records[:k]
            return self

        def execute(self):
            return SimpleNamespace(data=self.records)

    client = Mock()
    client.table.side_effect = lambda name: Query(rows if name == "org_entity_relationships" else [])
    return client


@pytest.mark.parametrize("surface", ["router", "rads"])
async def test_shared_decision_explanations_use_scoped_graph_boundary(monkeypatch, surface):
    from app.services import intelligence_router, knowledge_graph_service, rads_service

    client = _decision_graph_fixture()
    graph = knowledge_graph_service.KnowledgeGraphService()
    monkeypatch.setattr(knowledge_graph_service, "get_supabase_client", lambda _: client)
    if surface == "router":
        monkeypatch.setattr(intelligence_router, "get_knowledge_graph_service", lambda: graph)
        monkeypatch.setattr("app.services.intelligence_overview_policy.select_enrichment_work",
                            lambda *_: {"relational": True, "predictive": False, "causal": False, "adaptive": False})
        router = intelligence_router.IntelligenceRouter(SETTINGS)
        output = await router._run_enrichments(
            ORG, "Review our deal", {"entity_type": "deal", "entity_id": "fixture-deal"}, {},
        )
        evidence = output["graph"]
    else:
        monkeypatch.setattr(rads_service, "get_knowledge_graph_service", lambda: graph)
        monkeypatch.setattr(rads_service, "get_rag_service",
                            lambda: SimpleNamespace(query=AsyncMock(return_value=SimpleNamespace(chunks=[]))))
        monkeypatch.setattr(rads_service, "get_decision_intelligence_service",
                            lambda _: SimpleNamespace(recommend_next_action=AsyncMock(return_value={})))
        captured = {}
        def capture(**kw):
            captured.update(kw)
            return {"answer": kw["answer"]}
        monkeypatch.setattr(rads_service, "get_ai_trust_layer", lambda: SimpleNamespace(wrap_response=capture))
        await rads_service.RetrievalAugmentedDecisionService(SETTINGS).decide(
            ORG, "Review our deal", {"entity_type": "deal", "entity_id": "fixture-deal"},
        )
        evidence = captured["sources"][0]["context"]

    assert [r["entityId"] for r in evidence["relatedEntities"]] == ["account-team"]
    assert evidence["advisory_only"] is True


async def test_serving_traversal_cannot_expand_historical_cluster_bridge(monkeypatch):
    from app.services.knowledge_graph_service import KnowledgeGraphService

    graph = KnowledgeGraphService()
    client = _decision_graph_fixture()
    serving = await graph.traverse_multi_hop(ORG, "deal", "fixture-deal", settings=SETTINGS, client=client)
    assert [p["entityId"] for p in serving["paths"]] == ["account-team"]
    history = await graph.traverse_multi_hop(
        ORG, "deal", "fixture-deal", include_historical_query_clusters=True, settings=SETTINGS, client=client,
    )
    assert {"unscoped-bridge", "hidden-tail"} <= {p["entityId"] for p in history["paths"]}
    client.reset_mock()
    root = await graph.explain_entity(ORG, "query_cluster", "unscoped-bridge", settings=SETTINGS, client=client)
    assert root["status"] == "insufficient_entity_match" and root["relatedEntities"] == []
    assert not (await graph.traverse_multi_hop(
        ORG, "query_cluster", "unscoped-bridge", settings=SETTINGS, client=client,
    ))["paths"]
    monkeypatch.setattr(graph, "_identify_primary_entity", AsyncMock(
        return_value={"entity_type": "query_cluster", "entity_id": "legacy-id", "display_name": "legacy label"},
    ))
    answer = await graph.answer_business_question(ORG, "Review that topic", settings=SETTINGS, client=client)
    assert answer["status"] == "insufficient_entity_match" and "legacy label" not in str(answer)
    client.table.assert_not_called()


@pytest.mark.parametrize("target_kind", ["connector", "agent"])
async def test_dependency_impact_keeps_actual_dependencies_and_excludes_unscoped_clusters(monkeypatch, target_kind):
    from app.services import dependency_impact_service
    from app.services.assistant_tools import tool_dependency_impact

    def edge(key, *, org=ORG, source="workflow", target="fixture-target"):
        return {"id": key, "org_id": org, "source_entity_type": source, "source_entity_id": key,
                "target_entity_type": target_kind, "target_entity_id": target, "relationship_type": "uses"}

    stale = [edge(f"unscoped-{i}", source="query_cluster") for i in range(101)]
    wrong_org = edge("other-tenant", org="other")
    wrong_target = edge("wrong-target", target="elsewhere")
    good = edge("workflow-from-graph")
    calls = []

    class Query:
        def __init__(self, name):
            self.name = name
            samples = {
                "org_entity_relationships": [*stale, good, wrong_org, wrong_target],
                "workflow_nodes": [{"org_id": ORG, "connector_id": "fixture-target",
                                    "id": "canonical-node", "workflow_id": "canonical-workflow"}],
                "workflows": [{"org_id": ORG, "id": "canonical-workflow",
                               "nodes": [{"id": "canonical-node", "operator_id": "fixture-target"}]}],
            }
            self.rows = samples.get(name, [])

        def select(self, _):
            return self

        def eq(self, key, value):
            self.rows = [row for row in self.rows if row.get(key) == value]
            return self

        def neq(self, key, value):
            calls.append(("neq", key, value))
            self.rows = [row for row in self.rows if row.get(key) != value]
            return self

        def limit(self, value):
            if self.name == "org_entity_relationships":
                calls.append(("limit", value))
            self.rows = self.rows[:value]
            return self

        def execute(self):
            extras = [stale[-1], wrong_org, wrong_target] if self.name == "org_entity_relationships" else []
            return SimpleNamespace(data=[*self.rows, *extras])

    client = SimpleNamespace(table=Query)
    service = dependency_impact_service.DependencyImpactService(SETTINGS)
    monkeypatch.setattr(dependency_impact_service, "get_dependency_impact_service", lambda _: service)
    monkeypatch.setattr(service, "_client", lambda: client)
    monkeypatch.setattr(service, "_find_dynamic_connector_usage", AsyncMock(return_value=[]))
    monkeypatch.setattr(service, "_get_active_schedule", AsyncMock(return_value=None))
    report = await tool_dependency_impact(ORG, SETTINGS, entity_type=target_kind, entity_id="fixture-target")
    direct = report["directImpact"]["declared"]
    assert {row["entityId"] for row in direct} == {
        "workflow-from-graph", "canonical-node" if target_kind == "connector" else "canonical-workflow",
    }
    assert any(row["relationship"].startswith("org_entity_relationships:") for row in direct)
    assert report["indirectImpactOneHop"] == []
    assert calls == [
        ("neq", "source_entity_type", "query_cluster"),
        ("neq", "target_entity_type", "query_cluster"),
        ("limit", 100),
    ]


async def test_cluster_gap_generation_skips_unverified_history_before_provider_or_write():
    from app.services.knowledge_intelligence_service import identify_knowledge_gaps

    client = Mock()
    router = Mock(complete=AsyncMock())
    clusters = [{"id": "fresh-but-unbound", "failed_search_count": 12,
                 "cluster_label": "Deployment", "representative_queries": ["Where is the checklist?"]}]
    assert await identify_knowledge_gaps(SETTINGS, ORG, clusters, client=client, router=router) == []
    client.table.assert_not_called()
    router.complete.assert_not_awaited()


async def test_saved_gap_recommendations_stay_out_of_active_review_and_other_inputs_continue(monkeypatch):
    from app.services.domain_optimization_engine import TABLE, DomainOptimizationEngine

    legacy = {"id": "legacy", "status": "pending_review", "recommendation_type": "add_missing_source"}
    eligible = {"id": "freshness", "status": "pending_review", "recommendation_type": "refresh_stale_knowledge_source"}
    engine = DomainOptimizationEngine(SETTINGS.model_copy(update={"domain_adaptive_learning_enabled": True}))
    client = Mock()
    query = Mock()
    for name in ("select", "eq", "neq", "order", "limit"):
        getattr(query, name).return_value = query
    query.execute.return_value = SimpleNamespace(data=[legacy, eligible])
    client.table.return_value = query
    monkeypatch.setattr(engine, "_client", lambda: client)
    outcome = AsyncMock()
    monkeypatch.setattr(engine, "_record_advisory_outcome", outcome)
    for name in ("learning_segments", "training_signals", "outcomes", "meta_learning"):
        monkeypatch.setattr(engine, f"_recommendations_from_{name}", AsyncMock(return_value=[]))
    freshness = AsyncMock(return_value=[eligible])
    monkeypatch.setattr(engine, "_recommendations_from_freshness", freshness)
    result = await engine.get_admin_summary(ORG, refresh=True)
    assert result["pending_recommendations"] == [eligible]
    assert result["pending_count"] == result["total_count"] == 1
    assert result["advisory_only"] is True and result["auto_execution_enabled"] is False
    freshness.assert_awaited_once_with(ORG)
    client.table.assert_called_once_with(TABLE)
    assert query.method_calls.index(("neq", ("recommendation_type", "add_missing_source"), {})) < (
        query.method_calls.index(("limit", (200,), {}))
    )
    assert await engine._insert_recommendation(
        ORG, segment_key="default:sales:general:general",
        recommendation_type="add_missing_source", title="Legacy gap",
    ) is None
    client.table.assert_called_once_with(TABLE)
    outcome.assert_not_awaited()
