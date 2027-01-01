"""Tests for hybrid RAG reranking (STA-150)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.config import Settings
from app.rag import hybrid_rerank as hybrid


def _settings(**overrides) -> Settings:
    base = dict(
        app_env="dev",
        supabase_url="https://test.supabase.co",
        supabase_anon_key="anon-test",
        supabase_service_role_key="service-role-test",
        supabase_jwt_secret="jwt-secret-test",
        openai_api_key="sk-test-openai",
        rag_rerank_score_threshold=0.3,
        rag_cross_encoder_enabled=True,
        rag_disable_cross_encoder=False,
    )
    base.update(overrides)
    return Settings(**base)


def test_rrf_merge_deduplicates_and_boosts_overlap():
    semantic = [{"id": "a", "content": "alpha", "score": 0.9}]
    keyword = [{"id": "a", "content": "alpha", "score": 1.2}, {"id": "b", "content": "beta", "score": 0.8}]
    merged = hybrid.rrf_merge(semantic, keyword, top_k=3)
    assert len(merged) == 2
    assert merged[0]["id"] == "a"


def test_bm25_rank_rows_prefers_matching_terms():
    rows = [
        {"id": "1", "content": "pipeline hygiene for revenue operations"},
        {"id": "2", "content": "unrelated finance memo"},
    ]
    ranked = hybrid.bm25_rank_rows("pipeline revenue", rows, top_k=2)
    assert ranked[0]["id"] == "1"


def test_normalize_chunk_row_maps_rpc_fields():
    row = hybrid.normalize_chunk_row(
        {"chunk_id": "chunk-1", "content": "hello", "document_title": "Doc", "score": 0.5}
    )
    assert row["id"] == "chunk-1"
    assert row["title"] == "Doc"


def test_rerank_rows_uses_cross_encoder_when_enabled():
    hybrid.reset_cross_encoder_cache()
    rows = [
        {"id": "a", "content": "inactive leads in CRM", "score": 0.2},
        {"id": "b", "content": "weather report", "score": 0.2},
    ]
    encoder = MagicMock()
    encoder.predict.return_value = [0.9, 0.1]

    with patch.object(hybrid, "_get_cross_encoder", return_value=encoder):
        reranked, method = hybrid.rerank_rows(
            "inactive leads campaign",
            rows,
            top_k=1,
            settings=_settings(),
        )

    assert method == "cross_encoder"
    assert len(reranked) == 1
    assert reranked[0]["id"] == "a"
    assert reranked[0]["score"] == 0.9


def test_rerank_rows_filters_below_threshold():
    hybrid.reset_cross_encoder_cache()
    rows = [
        {"id": "a", "content": "low relevance", "score": 0.2},
        {"id": "b", "content": "also low", "score": 0.2},
    ]
    encoder = MagicMock()
    encoder.predict.return_value = [0.1, 0.2]

    with patch.object(hybrid, "_get_cross_encoder", return_value=encoder):
        reranked, method = hybrid.rerank_rows(
            "query",
            rows,
            top_k=2,
            settings=_settings(rag_rerank_score_threshold=0.3),
        )

    assert method == "cross_encoder"
    assert len(reranked) == 2
    assert reranked[0]["id"] == "b"


def test_rerank_rows_falls_back_when_cross_encoder_disabled():
    rows = [{"id": "a", "content": "inactive leads campaign", "score": 0.2}]
    reranked, method = hybrid.rerank_rows(
        "inactive leads",
        rows,
        top_k=1,
        settings=_settings(rag_disable_cross_encoder=True),
    )
    assert method == "lexical_overlap"
    assert reranked[0]["id"] == "a"


def _without_the_model(query, rows, top_k=1):
    ranked, method = hybrid.rerank_rows(query, rows, top_k=top_k, settings=_settings(rag_disable_cross_encoder=True))
    assert method == "lexical_overlap"
    return [row["id"] for row in ranked]


@pytest.mark.parametrize("with_ordinary_words", [19, 8, 2])
def test_the_passage_about_what_was_asked_comes_before_long_pages_with_its_ordinary_words(with_ordinary_words):
    """A question about copper was answered from a product guide, whose pages have "do", "our", "say" and "about" in them."""
    guide = "What to do first: our docs say all there is to say about your account, and what people do in it."
    rows = [{"id": f"guide {n}", "content": guide if n < with_ordinary_words else "Set up a connection.", "score": 0.016} for n in range(19)]
    rows.append({"id": "asked", "content": "Copper drums are stacked two high", "score": 0.0155})
    assert _without_the_model("What do our notes say about copper?", rows) == ["asked"]


@pytest.mark.parametrize("query, content", [("Which tax applies?", "Taxes of 20% on sales"), ("fee", "Fees: 5%"), ("lead", "New leads this week"),
                                           ("铜桶", "我们的铜桶堆放两层高"), ("ทองแดง", "ถังทองแดงซ้อนสอง"), ("銅", "銅のドラム缶")])
def test_a_plural_and_a_word_in_a_language_without_spaces_are_found(query, content):
    rows = [{"id": f"other {n}", "content": "A list of names", "score": 0.016} for n in range(19)] + [{"id": "asked", "content": content, "score": 0.01}]
    assert _without_the_model(query, rows) == ["asked"]


def test_a_word_is_not_found_inside_another():
    rows = [{"id": "inside", "content": "The category list", "score": 0.016}, {"id": "asked", "content": "The cat sleeps", "score": 0.015}]
    assert _without_the_model("cat", rows) == ["asked"]


@pytest.mark.parametrize("query", ["what do we do", "", "?"])
def test_a_question_with_no_word_of_its_own_still_gets_an_order(query):
    rows = [{"id": "a", "content": "one", "score": 0.1}, {"id": "b", "content": "two", "score": 0.2}]
    assert _without_the_model(query, rows, top_k=2) == ["b", "a"]


@pytest.mark.parametrize("query, content", [("What about invoice 4421?", "4421 was paid"), ("Что про медь?", "медь лежит на складе"), ("Who is in HR?", "HR is on floor two")])
def test_numbers_short_names_and_other_alphabets_count(query, content):
    rows = [{"id": "other", "content": "What about the rest of it", "score": 0.016}, {"id": "asked", "content": content, "score": 0.015}]
    assert _without_the_model(query, rows) == ["asked"]


@pytest.mark.parametrize("query, content", [("Who runs IT?", "IT: Sam Lee, extension 12"), ("Do we ship to the US?", "US orders leave on Mondays"), ("WHAT DO WE SAY ABOUT COPPER", "Copper drums")])
def test_a_name_in_capitals_is_not_an_ordinary_word(query, content):
    guide = "What to do first: our docs say all there is to say about your account."
    rows = [{"id": f"guide {n}", "content": guide, "score": 0.016} for n in range(19)] + [{"id": "asked", "content": content, "score": 0.01}]
    assert _without_the_model(query, rows) == ["asked"]
