"""Shared Nexus evidence adapter: platform context is not proof about a customer."""
from types import SimpleNamespace

import pytest

from app.knowledge_fabric import retrieval
from app.services import unified_turn_knowledge_context as context
from app.services.context_prioritization_engine import (
    evidence_rows_to_context_sources,
    render_context_sources,
)
from app.services.evidence_sufficiency_service import _evidence_digest


@pytest.mark.asyncio
async def test_fabric_identity_rank_and_scope_survive_all_prompt_paths(monkeypatch):
    hits = [
        {"id": "chunk-a", "source_id": "platform-manual", "citation": "Public Manual",
         "score": .91, "content": "Sample retention policy."},
        {"id": "chunk-b", "source_id": "platform-manual", "citation": "Public Manual",
         "score": 0.0, "content": "Sample retention policy."},
    ]
    monkeypatch.setattr(retrieval, "retrieve_knowledge_fabric", lambda *args, **kwargs: {"results": hits})
    section, meta, rows = await context._retrieve_knowledge_packs(
        client=None, query="Was our policy met?", pack_ids=["pack.legal"], dept="legal",
        settings=SimpleNamespace(),
    )
    assert meta["fabric_hit_count"] == 2
    assert [(row["source_id"], row["chunk_id"], row["score"], row["reference_only"]) for row in rows] == [
        ("platform-manual", "chunk-a", .91, True),
        ("platform-manual", "chunk-b", 0.0, True),
    ]
    ranked = evidence_rows_to_context_sources(rows, query="Was our policy met?")
    assert ranked[0].metadata["source_identity"] == "platform-manual"
    assert ranked[0].source_id != ranked[1].source_id
    for prompt in (section, context._render_refined_evidence(rows),
                   render_context_sources(ranked), _evidence_digest(rows)):
        assert "reference only" in prompt.lower()
        assert "verified outcome" in prompt.lower()
        assert "chunk-a" not in prompt
    org_rows = [{"kind": "org_rag", "content": "Our retained record.", "source": "Tenant record"}]
    assert "reference only" not in render_context_sources(
        evidence_rows_to_context_sources(org_rows, query="What is our record?")
    ).lower()
