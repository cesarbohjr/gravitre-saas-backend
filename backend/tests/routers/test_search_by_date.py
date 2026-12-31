"""A date given to search is applied to everything it looks through, or the search says it couldn't finish. It used to be ignored."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.support import document_world as w
from tests.support.document_world import ORG, OUTSIDER, SHARED


def _ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


@pytest.fixture
def world(monkeypatch):
    from app.routers import search

    world = w.serve(w.connect(monkeypatch, environment="production"), monkeypatch, search)
    for name, more in {"workflow_defs": {}, "operators": {"role": "refund clerk", "status": "active"}, "connectors": {"vendor": "hubspot", "type": "hubspot", "status": "error"}}.items():
        world.tables[name] = [{"id": f"{name}-{age}", "org_id": ORG, "name": f"refund policy {age}", "description": "finance", "updated_at": _ago(age), **{"status": "x", **more}} for age in (2, 200)]
    world.tables["workflow_runs"] = [{"id": f"run-{age}", "org_id": ORG, "workflow_id": "wf", "status": "failed", "environment": "production", "error_message": "refund policy", "created_at": _ago(age), "completed_at": None} for age in (2, 200)]
    for table, column in (("rag_documents", "document_changed_at"), ("rag_sources", "updated_at")):
        for row in world.tables[table]:
            row["title"] = f"refund policy {row['title']}"
            row[column] = _ago(2 if SHARED in (row["id"], row.get("source_id")) else 200)
    return world


def _found(world, query, date_range=None):
    filters = {"dateRange": date_range} if date_range else None
    got = world.call(OUTSIDER, "POST", "/api/search", json={"query": query, "filters": filters})
    assert got.status_code == 200, got.text
    assert got.json()["incomplete"] is False
    return {(r["entity_type"], r["id"]) for r in got.json()["results"]}


@pytest.mark.parametrize("query", ["refund policy", "failed runs", "hubspot refund", "connectors with sync errors", "finance refund", "active refund"])
def test_every_kind_of_result_is_from_that_time(world, query):
    everything, recent = _found(world, query), _found(world, query, "7d")
    assert recent and recent < everything
    assert not [r for r in recent if r[1].endswith("-200")]
    assert _found(world, query, "365d") == everything


def test_a_document_is_found_by_when_it_changed_and_a_result_without_the_date_isnt_reused(world):
    everything, recent = _found(world, "refund policy"), _found(world, "refund policy", "7d")
    assert {k for k, _ in recent} >= {"knowledge", "document", "source", "workflow", "agent", "connector", "run"}
    assert ("knowledge", w.chunk_of(SHARED)) in recent
    assert len([r for r in recent if r[0] == "knowledge"]) == 1
    assert _found(world, "refund policy") == everything


def test_asking_for_todays_runs_doesnt_change_the_dates_of_the_rest(world):
    assert ("workflow", "workflow_defs-200") in _found(world, "failed runs refund policy today", "365d")


def test_an_unknown_time_is_refused(world):
    got = world.call(OUTSIDER, "POST", "/api/search", json={"query": "refund", "filters": {"dateRange": "last tuesday"}})
    assert got.status_code == 422


def test_when_the_database_cant_search_by_date_yet_the_search_says_so(world, monkeypatch):
    def missing(_p):
        raise RuntimeError("function rag_search_since does not exist")

    monkeypatch.setattr(world, "_rag_search_since", missing, raising=False)
    got = world.call(OUTSIDER, "POST", "/api/search", json={"query": "refund policy", "filters": {"dateRange": "7d"}}).json()
    assert got["incomplete"] is True and not [r for r in got["results"] if r["entity_type"] == "knowledge"]


def test_memories_have_no_date_to_go_by_so_a_dated_search_leaves_them_out(world, monkeypatch):
    from app.services import hybrid_memory_service as memory

    async def remembered(*_a, **_k):
        return {}

    monkeypatch.setattr(memory.HybridMemoryService, "query_all_memory", remembered)
    monkeypatch.setattr(memory.HybridMemoryService, "flatten_to_ranked_candidates", lambda *_a: [{"id": "m1", "content": "refund policy remembered", "score": 0.9, "kind": "memory", "source": "memory"}])
    assert ("knowledge", "m1") in _found(world, "refund policy")
    assert ("knowledge", "m1") not in _found(world, "refund policy", "365d")


def test_a_dated_search_that_could_only_look_at_part_says_so(world, monkeypatch):
    monkeypatch.setattr(world, "dated_search_whole", False)
    got = world.call(OUTSIDER, "POST", "/api/search", json={"query": "refund policy", "filters": {"dateRange": "365d"}}).json()
    assert got["incomplete"] is True and got["results"]
