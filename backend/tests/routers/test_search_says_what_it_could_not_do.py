"""Finding nothing and not being able to look are different answers, and a passage found by its words says where it came from."""
from __future__ import annotations

import pytest

from tests.support import document_world as w
from tests.support.document_world import OF_AGENT, ORG, OUTSIDER, QUERY, SHARED


@pytest.fixture
def world(monkeypatch):
    from app.routers import search

    return w.serve(w.connect(monkeypatch, environment="production"), monkeypatch, search)


def _search(world, query=QUERY):
    got = world.call(OUTSIDER, "POST", "/api/search", json={"query": query})
    assert got.status_code == 200
    return got.json()


def test_a_search_that_finished_says_so_even_when_it_found_nothing(world, monkeypatch):
    assert _search(world)["incomplete"] is False
    monkeypatch.setattr(world, "tables", {name: [] for name in world.tables})
    nothing = _search(world, "zebra crossing")
    assert nothing["results"] == [] and nothing["incomplete"] is False


@pytest.mark.parametrize("broken", ["workflow_runs", "rag_documents", "connectors"])
def test_a_list_that_could_not_be_read_is_not_an_empty_one(world, monkeypatch, broken):
    real = world.table

    def table(name):
        if name == broken:
            raise RuntimeError("database down")
        return real(name)

    monkeypatch.setattr(world, "table", table)
    assert _search(world)["incomplete"] is True


def test_a_document_search_that_failed_is_not_an_empty_one(world, monkeypatch):
    async def fail(**_kw):
        raise RuntimeError("search down")

    monkeypatch.setattr(world.unified, "retrieve", fail)
    assert _search(world)["incomplete"] is True


def _no_embeddings(monkeypatch):
    from app.services import rag_service

    def fail(*_a, **_k):
        raise RuntimeError("the embedding service didn't answer")

    monkeypatch.setattr(rag_service, "embed_with_failover", fail)


@pytest.mark.asyncio
async def test_without_embeddings_the_words_are_searched_and_the_same_people_may_read(world, monkeypatch):
    """It used to return nothing at all, which read as having no such document."""
    _no_embeddings(monkeypatch)
    rows, metrics = await world.rag.retrieve_hybrid_rows(ORG, QUERY, user_id=OUTSIDER)
    assert w.found_in(rows) == ["shared"] and metrics["fallback"] == "embedding_unavailable"
    rows, _ = await world.rag.retrieve_hybrid_rows(ORG, QUERY, user_id=OUTSIDER, filters={"source_id": OF_AGENT})
    assert rows == []
    assert _search(world)["incomplete"] is True


@pytest.mark.asyncio
async def test_a_passage_found_only_by_its_words_says_which_document_it_is_from(world, monkeypatch):
    monkeypatch.setattr(world, "_rag_search", lambda _p: [])  # Nothing is close in meaning.
    rows, metrics = await world.rag.retrieve_hybrid_rows(ORG, QUERY, user_id=OUTSIDER)
    assert metrics["semantic_candidates"] == 0
    assert [(row["source_id"], row["document_id"]) for row in rows] == [(SHARED, w.document_of(SHARED))]


@pytest.mark.asyncio
async def test_by_words_alone_the_passage_asked_about_comes_first_and_common_words_find_nothing(world, monkeypatch):
    _no_embeddings(monkeypatch)
    from app.services import rag_service

    notes = [{"id": f"p{i}", "content": f"Parking note {i}: leave the car in the yard."} for i in range(20)]
    asked: list[str] = []

    def corpus(*_a, query_text, **_kw):
        asked.append(query_text)
        return [*notes, {"id": "refund", "content": "Refund policy: thirty days."}], "fts_filtered"

    monkeypatch.setattr(rag_service, "fetch_bm25_corpus", corpus)
    rows, _ = await world.rag.retrieve_hybrid_rows(ORG, "For refunds, what is the refund policy?", user_id=OUTSIDER)
    assert rows[0]["id"] == "refund"
    rows, _ = await world.rag.retrieve_hybrid_rows(ORG, "what is the", user_id=OUTSIDER)
    assert rows == [] and len(asked) == 2
