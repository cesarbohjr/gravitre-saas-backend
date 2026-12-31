"""Phase 1: the BM25/FTS arm only sees chunks of active document versions (like vector rag_search)."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.rag import retrieval as rag_retrieval


class _Builder:
    def __init__(self, calls: list[tuple], rows: list[dict]):
        self.calls = calls
        self.rows = rows

    def __getattr__(self, name: str):
        def _call(*a: Any, **k: Any):
            self.calls.append((name, a))
            return self

        return _call

    def execute(self):
        return SimpleNamespace(data=list(self.rows))


class _Client:
    def __init__(self, rows: list[dict]):
        self.chunk_calls: list[tuple] = []
        self.rows = rows

    def table(self, name: str):
        if name == "rag_documents":
            return _Builder([], [{"id": "d-active", "title": "Current"}])
        return _Builder(self.chunk_calls, self.rows)


@pytest.mark.parametrize("query_text", ["payroll policy", ""])
def test_keyword_arm_filters_to_active_documents(monkeypatch, query_text):
    rows = [
        {"id": "c1", "content": "payroll policy v2", "document_id": "d-active", "rag_documents": {"is_active": True}, "rag_sources": {"deleted_at": None, "access": "workspace"}},
        {"id": "c0", "content": "payroll policy v1", "document_id": "d-old", "rag_documents": {"is_active": False}, "rag_sources": {"deleted_at": None, "access": "workspace"}},
    ]
    client = _Client(rows)
    monkeypatch.setattr(rag_retrieval, "create_client", lambda *a, **k: client)
    monkeypatch.setattr(rag_retrieval, "_resolve_source_ids_for_scope", lambda *a, **k: None)

    out, _reach = rag_retrieval.fetch_bm25_corpus(
        SimpleNamespace(supabase_url="u", supabase_service_role_key="k"), "org-1", query_text=query_text
    )

    select = next(a for name, a in client.chunk_calls if name == "select")
    assert "rag_documents!inner(is_active)" in select[0]
    assert ("eq", ("rag_documents.is_active", True)) in client.chunk_calls
    assert [r["id"] for r in out] == ["c1"]


def test_legacy_keyword_fallback_filters_to_active_documents(monkeypatch):
    import app.services.rag_service as rag_service

    rows = [{"id": "c1", "content": "payroll policy v2", "document_id": "d-active", "chunk_index": 0}]
    client = _Client(rows)
    monkeypatch.setattr(rag_service, "get_supabase_client", lambda *_a, **_k: client)
    service = rag_service.RAGService.__new__(rag_service.RAGService)
    service.settings = SimpleNamespace()

    service._keyword_search("org-1", "payroll policy", 5, "production")

    select = next(a for name, a in client.chunk_calls if name == "select")
    assert "rag_documents!inner(is_active)" in select[0]
    assert ("eq", ("rag_documents.is_active", True)) in client.chunk_calls


@pytest.mark.asyncio
async def test_glossary_extraction_reads_only_active_documents(monkeypatch):
    import app.services.knowledge_intelligence_service as kis

    client = _Client([{"content": "Net revenue retention"}])

    async def _no_candidates(**_k):
        return []

    monkeypatch.setattr(kis, "extract_glossary_candidates", _no_candidates)
    await kis.run_glossary_extraction(SimpleNamespace(), "org-1", [], client=client)

    select = next(a for name, a in client.chunk_calls if name == "select")
    assert "rag_documents!inner(is_active)" in select[0]
    assert ("eq", ("rag_documents.is_active", True)) in client.chunk_calls


@pytest.mark.parametrize("query_text", ["payroll policy", ""])
def test_keyword_arm_excludes_deleted_sources(monkeypatch, query_text):
    """A soft-deleted source (rag_sources.deleted_at) must not return through BM25."""
    rows = [
        {
            "id": "c1",
            "content": "payroll policy live",
            "document_id": "d-active",
            "rag_documents": {"is_active": True},
            "rag_sources": {"deleted_at": None, "access": "workspace"},
        },
        {
            "id": "c2",
            "content": "payroll policy deleted source",
            "document_id": "d-active",
            "rag_documents": {"is_active": True},
            "rag_sources": {"deleted_at": "2026-10-13T00:00:00Z", "access": "workspace"},
        },
    ]
    client = _Client(rows)
    monkeypatch.setattr(rag_retrieval, "create_client", lambda *a, **k: client)
    monkeypatch.setattr(rag_retrieval, "_resolve_source_ids_for_scope", lambda *a, **k: None)

    out, _reach = rag_retrieval.fetch_bm25_corpus(
        SimpleNamespace(supabase_url="u", supabase_service_role_key="k"), "org-1", query_text=query_text
    )

    select = next(a for name, a in client.chunk_calls if name == "select")
    assert "rag_sources!inner(deleted_at,access)" in select[0]
    assert ("is_", ("rag_sources.deleted_at", "null")) in client.chunk_calls
    assert [r["id"] for r in out] == ["c1"]
