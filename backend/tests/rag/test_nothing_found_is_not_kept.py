"""Results are kept for a few minutes. That nothing was found isn't: the page may be indexed a moment later."""
from __future__ import annotations

import pytest

from tests.support import document_world as w
from tests.support.document_world import ORG, OUTSIDER, QUERY


@pytest.mark.asyncio
async def test_nothing_found_is_not_kept_and_what_was_found_is(monkeypatch):
    world = w.connect(monkeypatch)
    look = lambda: world.rag.retrieve_hybrid_rows(ORG, QUERY, user_id=OUTSIDER)  # noqa: E731
    chunks, world.tables["rag_chunks"] = world.tables["rag_chunks"], []
    assert (await look())[0] == []
    world.tables["rag_chunks"] = chunks
    found, metrics = await look()
    assert found and not metrics.get("cache_hit")
    again, metrics = await look()
    assert metrics["cache_hit"] and [r["id"] for r in again] == [r["id"] for r in found]
