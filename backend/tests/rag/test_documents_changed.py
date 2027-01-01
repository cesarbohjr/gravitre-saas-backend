"""Once a document is findable, changed or gone, nothing kept from before is used again, in Chat either."""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services import cache_service, tier0_cache
from app.services import memory_source_liveness as liveness
from tests.support import document_world as w
from tests.support.document_world import ORG, OUTSIDER, QUERY


@pytest.fixture
def world(monkeypatch):
    world = w.connect(monkeypatch)
    world.cache.get_revocation_epoch_sync = lambda name, org: str(world.cache.get_sync(name, org) or "")
    monkeypatch.setattr(cache_service, "get_cache_service", lambda *_a: world.cache)
    return world


async def _look(world):
    return await world.rag.retrieve_hybrid_rows(ORG, QUERY, user_id=OUTSIDER)


@pytest.mark.asyncio
async def test_a_kept_result_isnt_used_after_a_document_changed(world):
    first, _ = await _look(world)
    assert first and (await _look(world))[1]["cache_hit"]
    liveness.documents_changed("another-workspace")
    assert (await _look(world))[1]["cache_hit"]
    world.tables["rag_chunks"] = [{**c, "content": c["content"] + " (new wording)"} for c in world.tables["rag_chunks"]]
    liveness.documents_changed(ORG)
    rows, metrics = await _look(world)
    assert not metrics.get("cache_hit") and all("(new wording)" in r["content"] for r in rows)


def test_it_doesnt_withhold_a_read_of_a_connected_app_that_is_under_way(world):
    before = liveness.connector_read_revocation_epoch(ORG)
    liveness.documents_changed(ORG)
    assert liveness.connector_read_revocation_epoch(ORG) == before
    liveness.invalidate_org_retrieval_cache(ORG)
    assert liveness.connector_read_revocation_epoch(ORG) != before


def test_no_answer_from_the_cache_changes_nothing_else(monkeypatch):
    monkeypatch.setattr(cache_service, "get_cache_service", MagicMock(side_effect=RuntimeError("no answer")))
    liveness.documents_changed(ORG)
    assert liveness.epoch_parts(ORG) == ()


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.asyncio
async def test_an_instant_answer_is_keyed_by_it_too(world, monkeypatch, shared):
    client = MagicMock()
    client.rpc.return_value.execute.return_value.data = "initial-v1"
    settings = MagicMock(redis_url="redis://x" if shared else "", memory_source_lineage_enabled=False)
    monkeypatch.setattr(tier0_cache, "get_cache_service", lambda *_a: world.cache)
    
    async def ask():
        return await tier0_cache.capture_tier0_epoch(settings, ORG, client=client, access="access:none")

    before = await ask()
    liveness.documents_changed(ORG)
    assert before and await ask() != before


def test_every_change_to_a_document_says_so():
    """Each function that changes, removes or shows rows of rag_documents, or writes their passages, also calls documents_changed."""
    silent = []
    for path in Path("app").rglob("*.py"):
        for function in re.split(r"\n(?=(?:async )?def )", path.read_text()):
            changes = re.search(r'table\("rag_documents"\)\s*\.(update|delete|upsert)\(|"activate_rag_document_version"', function)
            changes = changes or ("replace_chunks_and_embeddings(" in function and "def replace_chunks" not in function)
            if changes and not re.search(r"(documents_changed|activate_document|activate_document_version)\(", function.split(":", 1)[-1]):
                silent.append(f"{path}: {function.split('(')[0]}")
    assert silent == []


@pytest.mark.parametrize("own_id", [None, "page-7"])
@pytest.mark.asyncio
async def test_a_page_an_admin_adds_directly_is_shown_and_found(world, monkeypatch, own_id):
    from app.services import rag_service as service

    done = []
    monkeypatch.setattr(service, "get_source", lambda *_a, **_k: {"id": "s"})
    monkeypatch.setattr(service, "upsert_document", lambda **_k: {"id": "new"})
    monkeypatch.setattr(service, "chunk_document_text", lambda *_a, **_k: ["text"])
    monkeypatch.setattr(service, "build_document_synopsis", AsyncMock(return_value=("", "")))
    monkeypatch.setattr(service, "replace_chunks_and_embeddings", lambda **_k: done.append("passages") or 1)
    monkeypatch.setattr(service, "documents_changed", lambda org: done.append(("changed", org)))
    monkeypatch.setattr(service, "activate_document_version", lambda _c, org, source, page, document: done.append(("shown", org, page, document)))
    monkeypatch.setattr(service, "get_supabase_client", lambda *_a: MagicMock())
    source = "00000000-0000-0000-0000-0000000000aa"
    await world.rag.ingest_document(ORG, service.Document(source_id=source, external_id=own_id, title="T", content="text", metadata={}, environment="production"))
    assert done == ["passages", ("shown", ORG, own_id, "new") if own_id else ("changed", ORG)]


def test_a_page_left_out_counts_even_when_the_next_one_fails(monkeypatch):
    from app.services import source_lifecycle as lifecycle

    told, client = [], MagicMock()
    client.table.return_value.update.return_value.eq.return_value.eq.return_value.eq.return_value.execute.side_effect = [None, RuntimeError("no answer")]
    monkeypatch.setattr(lifecycle, "documents_changed", told.append)
    monkeypatch.setattr(lifecycle, "deletion_dry_run", lambda _s: False)
    monkeypatch.setattr(lifecycle, "deletion_propagation_enabled", lambda _s: True)
    monkeypatch.setattr(lifecycle, "_documents_in", lambda *_a, **_k: [{"id": "1", "external_id": "a"}, {"id": "2", "external_id": "b"}])
    monkeypatch.setattr(lifecycle, "_cancel_ingest_jobs", lambda *_a, **_k: [])
    with pytest.raises(RuntimeError):
        lifecycle.exclude_source_documents(client, MagicMock(), org_id=ORG, source_id="s", external_ids=["a", "b"], reason="r", signal="t")
    assert told == [ORG]
