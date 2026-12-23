from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.rag_service import (
    Document,
    IngestionDisabledError,
    RAGService,
    SourceNotFoundError,
)

SRC = "5f0c1c4e-0000-4000-8000-000000000001"
OTHER_ORG_SRC = "5f0c1c4e-0000-4000-8000-000000000002"


@pytest.fixture
def service(mock_settings) -> RAGService:
    with patch("app.services.rag_service.get_settings", return_value=mock_settings):
        return RAGService()


def test_rrf_merge_and_rerank(service: RAGService):
    semantic = [{"id": "a", "content": "lead scoring workflow", "score": 0.9}, {"id": "b", "content": "email campaign", "score": 0.8}]
    keyword = [{"id": "b", "content": "email campaign", "score": 0.4}, {"id": "c", "content": "inactive leads", "score": 0.4}]
    merged = service._rrf_merge(semantic, keyword, top_k=3)  # noqa: SLF001
    assert len(merged) == 3
    with patch("app.rag.hybrid_rerank.cross_encoder_enabled", return_value=False):
        reranked = service._rerank("inactive leads campaign", merged, top_k=2)  # noqa: SLF001
    assert len(reranked) == 2
    assert reranked[0]["id"] in {"b", "c"}


@pytest.mark.asyncio
async def test_ingest_document(service: RAGService):
    mock_client = MagicMock()
    source = {"id": SRC, "org_id": "org-1"}
    with patch("app.services.rag_service.get_supabase_client", return_value=mock_client):
        with patch("app.services.rag_service.get_source", return_value=source) as get_source:
            with patch("app.services.rag_service.upsert_document", return_value={"id": "doc-1"}):
                with patch("app.services.rag_service.chunk_document_text", return_value=["chunk 1", "chunk 2"]):
                    with patch("app.services.rag_service.replace_chunks_and_embeddings", return_value=2):
                        chunks = await service.ingest_document(
                            org_id="org-1",
                            document=Document(source_id=SRC, title="Title", content="Body text"),
                        )
    assert len(chunks) == 2
    assert chunks[0].id == "doc-1:0"
    get_source.assert_called_once_with(mock_client, "org-1", SRC, environment_name="default")


@pytest.mark.asyncio
async def test_ingest_document_refuses_a_source_of_another_org(service: RAGService):
    upsert = MagicMock()
    with (
        patch("app.services.rag_service.get_supabase_client", return_value=MagicMock()),
        patch("app.services.rag_service.get_source", return_value=None),
        patch("app.services.rag_service.upsert_document", upsert),
        patch("app.services.rag_service.replace_chunks_and_embeddings") as replace,
        pytest.raises(SourceNotFoundError),
    ):
        await service.ingest_document(
            org_id="org-1",
            document=Document(source_id=OTHER_ORG_SRC, content="Body text"),
        )
    upsert.assert_not_called()
    replace.assert_not_called()


@pytest.mark.asyncio
async def test_ingest_document_honours_disable_ingestion(service: RAGService):
    service.settings = SimpleNamespace(disable_ingestion=True)
    with (
        patch("app.services.rag_service.get_supabase_client") as get_client,
        patch("app.services.rag_service.upsert_document") as upsert,
        pytest.raises(IngestionDisabledError),
    ):
        await service.ingest_document(org_id="org-1", document=Document(source_id=SRC, content="Body text"))
    get_client.assert_not_called()
    upsert.assert_not_called()


@pytest.mark.asyncio
async def test_query_pipeline(service: RAGService):
    semantic_rows = [
        {"chunk_id": "a", "content": "Sky is blue by Rayleigh scattering", "score": 0.9, "document_title": "Science"},
        {"chunk_id": "b", "content": "Clouds scatter light", "score": 0.7, "document_title": "Science"},
    ]
    bm25_rows = [
        {"id": "b", "content": "Clouds scatter light", "score": 1.1, "title": "Science"},
    ]
    with patch("app.services.rag_service.embed_with_failover", return_value=([0.1] * 1536, "openai")):
        with patch("app.services.rag_service.search_chunks", return_value=semantic_rows):
            with patch(
                "app.services.rag_service.fetch_bm25_corpus",
                return_value=(bm25_rows, "fts_filtered"),
            ):
                with patch("app.services.rag_service.bm25_rank_rows", return_value=bm25_rows):
                    with patch(
                        "app.services.rag_service.rerank_rows",
                        return_value=(
                            [
                                {"id": "a", "content": "Sky is blue by Rayleigh scattering", "score": 0.9, "title": "Science"},
                                {"id": "b", "content": "Clouds scatter light", "score": 0.8, "title": "Science"},
                            ],
                            "cross_encoder",
                        ),
                    ):
                        with patch(
                            "app.services.rag_service.fetch_source_reliability_scores",
                            AsyncMock(return_value={}),
                        ):
                            with patch(
                                "app.services.rag_service.get_weight_for_org",
                                AsyncMock(return_value=0.15),
                            ):
                                with patch.object(
                                    service.model_router,
                                    "complete",
                                    AsyncMock(return_value=SimpleNamespace(content="Because molecules scatter shorter wavelengths first.")),
                                ):
                                    response = await service.query(org_id="org-1", query="Why is the sky blue?", top_k=2)
    assert response.answer
    assert len(response.chunks) == 2
    assert response.metrics["top_k"] == 2
    assert response.metrics["rerank_method"] == "cross_encoder"


@pytest.mark.asyncio
async def test_hybrid_retrieval_reads_run_off_the_event_loop_and_together(service: RAGService):
    # Voice turns bound retrieval with a time budget; that only works when the
    # embedding call and the two blocking reads do not hold the event loop.
    import asyncio
    import threading
    import time

    loop_thread = threading.get_ident()
    threads: dict[str, int] = {}
    both_started = threading.Barrier(2, timeout=2)

    # Time the actual offloaded reads without a PostgREST retry against a dummy host.
    def opted_out(_self, workspace):
        threads["workspace"] = threading.get_ident()
        workspaces.append(workspace)
        return None

    workspaces: list[str] = []

    def embed(*_a, **_k):
        threads["embed"] = threading.get_ident()
        return [0.1] * 1536, "openai"

    def search(**_k):
        threads["search"] = threading.get_ident()
        both_started.wait()
        return [{"chunk_id": "a", "content": "Sky is blue", "score": 0.9, "document_title": "Science"}]

    def corpus(*_a, **_k):
        threads["corpus"] = threading.get_ident()
        both_started.wait()
        return [], "fts_filtered"

    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0)

    tick_task = asyncio.create_task(ticker())
    try:
        with patch(
            "app.services.org_learning_profile_service.OrgLearningProfileService.private_outcome_opt_in",
            new=opted_out,
        ), patch("app.services.rag_service.embed_with_failover", side_effect=embed), patch(
            "app.services.rag_service.search_chunks", side_effect=search
        ), patch("app.services.rag_service.fetch_bm25_corpus", side_effect=corpus), patch(
            "app.services.rag_service.rerank_rows", side_effect=lambda q, rows, **_k: (rows, "disabled")
        ), patch(
            "app.services.rag_service.fetch_source_reliability_scores", AsyncMock(return_value={})
        ), patch("app.services.rag_service.get_weight_for_org", AsyncMock(return_value=0.0)):
            started = time.perf_counter()
            rows, metrics = await service.retrieve_hybrid_rows(
                org_id="org-1", query="why is the sky blue", top_k=2
            )
    finally:
        tick_task.cancel()
    assert time.perf_counter() - started < 2
    assert rows and metrics["semantic_candidates"] == 1
    assert workspaces == ["org-1"]
    assert set(threads) == {"workspace", "embed", "search", "corpus"}
    assert all(ident != loop_thread for ident in threads.values()), threads
    assert ticks > 0


@pytest.mark.asyncio
async def test_retrieval_ranker_consent_changes_same_candidate_order(mock_settings):
    from app.ml.learning_to_rank import RETRIEVAL_RANKER_MODEL_NAME, RetrievalRanker

    from fastapi import BackgroundTasks
    from app.routers.ml_admin import TrainingPermissionUpdate, update_training_permission
    from app.ml.training_consent import training_disclosure
    from tests.ml.test_automatic_model_lifecycle import ConsentClient

    org = "org-a"
    name = "retrieval_ranker"
    consent_db = ConsentClient()
    digest = training_disclosure(name)["scope_digest"]

    async def set_consent(state):
        result = await update_training_permission(
            name, TrainingPermissionUpdate(state=state, scope_digest=digest), BackgroundTasks(),
            org, ({"user_id": "fixture-admin"},), mock_settings,
        )
        assert result["state"] == state

    with patch("app.services.rag_service.get_settings", return_value=mock_settings), patch(
        "app.services.rag_service.get_model_router"
    ):
        service = RAGService()
    candidates = [
        {"id": "A", "document_id": "one", "score": 0.8},
        {"id": "B", "document_id": "two", "score": 0.6},
        {"id": "C", "document_id": "three", "score": 0.3},
    ]
    ranker = RetrievalRanker()
    await ranker.train([
        {"source_reliability_score": float(i % 2), "outcome_helpful": bool(i % 2)}
        for i in range(120)
    ])
    registry = AsyncMock()
    registry.list_models.return_value = [
        SimpleNamespace(name=RETRIEVAL_RANKER_MODEL_NAME, deployed_version=1, id="local")
    ]
    registry.version_artifact_url.return_value = "legacy-url"
    registry._validate_artifact_url = MagicMock(return_value=None)
    registry._download_artifact = AsyncMock(return_value=ranker.save())
    cache = MagicMock()
    cache.record_hit = AsyncMock()
    cache.record_miss = AsyncMock()
    saved = {}

    def read_cache(kind, *parts):
        if kind == "rerank":
            return candidates
        if kind == "embedding":
            return {"vector": [0.1], "method": "fixture"}
        return saved.get((kind, parts))

    def save_cache(kind, value, ttl, *parts):
        saved[(kind, parts)] = value

    cache.get_sync.side_effect = read_cache
    cache.set_sync.side_effect = save_cache
    with (
        patch("app.services.rag_service.get_cache_service", return_value=cache),
        patch("app.services.rag_service.get_supabase_client"),
        patch("app.services.memory_source_liveness.epoch_parts", return_value=()),
        patch("app.services.rag_service.search_chunks", return_value=candidates),
        patch("app.services.rag_service.fetch_bm25_corpus", return_value=([], "fixture")),
        patch("app.services.rag_service.fetch_source_reliability_scores", AsyncMock(
            return_value={"one": 0.0, "two": 1.0, "three": 0.5}
        )),
        # Aggregate reuse is a separate prerequisite. Vary only ranker training consent.
        patch("app.services.org_learning_profile_service.OrgLearningProfileService.private_outcome_opt_in",
              new=lambda self, key: "2026-01-01T00:00:00+00:00" if key == org else None),
        patch("app.ml.training_consent.get_supabase_client", return_value=consent_db),
        patch("app.ml.learning_to_rank.get_model_registry", return_value=registry),
    ):
        async def retrieve():
            rows, metrics = await service.retrieve_hybrid_rows(org, "same query", top_k=3)
            return [row["id"] for row in rows], metrics["reliability_weight"]

        await set_consent("approved")
        order, weight = await retrieve()
        assert order == ["B", "A", "C"] and weight == pytest.approx(0.35)
        registry._download_artifact.assert_awaited_once_with("legacy-url", model_id="local", version=1)
        assert saved
        registry.reset_mock()
        await set_consent("revoked")
        order, weight = await retrieve()
        assert order == ["A", "B", "C"] and weight == pytest.approx(0.15)
        assert await retrieve() == (order, weight)
        cache.record_hit.assert_any_await("retrieval")
        registry.list_models.assert_not_awaited()
        registry._download_artifact.assert_not_awaited()
