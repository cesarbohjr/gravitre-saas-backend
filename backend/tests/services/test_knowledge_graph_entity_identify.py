"""One turn asks for the same question's primary entity several times at once."""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services.knowledge_graph_service import KnowledgeGraphService
from tests.support.fake_supabase import FakeSupabase


def _router(calls: list[str], content: str):
    async def _complete(*_args, **kwargs):
        calls.append(kwargs.get("org_id"))
        await asyncio.sleep(0.02)
        return SimpleNamespace(content=content)

    return SimpleNamespace(complete=_complete)


@pytest.mark.asyncio
async def test_concurrent_and_repeated_asks_share_one_lookup(mock_settings):
    calls: list[str] = []
    client = MagicMock()
    with patch("app.services.graph_query_intent.resolve_entity_from_knowledge_nodes", return_value=None), patch(
        "app.services.knowledge_graph_service.get_model_router",
        return_value=_router(calls, '{"entity_type": "company", "entity_id": "acme"}'),
    ):
        svc = KnowledgeGraphService()
        results = await asyncio.gather(
            *(svc._identify_primary_entity("org-1", "how is acme doing", settings=mock_settings, client=client) for _ in range(4))
        )
        again = await svc._identify_primary_entity("org-1", "how is acme doing", settings=mock_settings, client=client)
        await svc._identify_primary_entity("org-2", "how is acme doing", settings=mock_settings, client=client)
    assert calls == ["org-1", "org-2"]  # one per org, never shared across orgs
    assert all(r["entity_id"] == "acme" for r in results) and again["entity_id"] == "acme"
    results[0]["entity_id"] = "mutated"
    assert again["entity_id"] == "acme"  # callers get their own copy


@pytest.mark.asyncio
async def test_an_answer_that_cannot_be_read_is_not_kept(mock_settings):
    calls: list[str] = []
    with patch("app.services.graph_query_intent.resolve_entity_from_knowledge_nodes", return_value=None), patch(
        "app.services.knowledge_graph_service.get_model_router", return_value=_router(calls, "not json")
    ):
        svc = KnowledgeGraphService()
        for _ in range(2):
            out = await svc._identify_primary_entity("org-1", "hmm", settings=mock_settings, client=MagicMock())
            assert out["entity_type"] == "unknown"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_knowledge_node_read_runs_off_the_event_loop(mock_settings):
    loop_thread = threading.current_thread()
    seen: list[threading.Thread] = []

    def _resolve(org_id, question, *, client):
        seen.append(threading.current_thread())
        return {"entity_type": "company", "entity_id": "n1", "display_name": "Acme"}

    with patch("app.services.graph_query_intent.resolve_entity_from_knowledge_nodes", side_effect=_resolve):
        out = await KnowledgeGraphService()._identify_primary_entity(
            "org-1", "acme", settings=mock_settings, client=MagicMock()
        )
    assert out["resolution"] == "org_knowledge_nodes"
    assert seen and seen[0] is not loop_thread


@pytest.mark.asyncio
@pytest.mark.parametrize("rows,asked", [
    ({}, 0),  # A new workspace: nothing the model could name would be found.
    ({"org_entity_relationships": [{"org_id": "org-1", "source_entity_id": "acme"}]}, 1),
    ({"optimization_suggestions": [{"org_id": "org-1", "id": "s1", "status": "pending_review"}]}, 1),
    ({"optimization_suggestions": [{"org_id": "org-1", "id": "s1", "status": "dismissed"}]}, 0),
    ({"org_entity_relationships": [{"org_id": "org-2", "source_entity_id": "acme"}]}, 0),  # Someone else's.
    (None, 1),  # It couldn't be read, so nothing is assumed.
])
async def test_the_model_is_asked_only_when_there_is_something_to_look_up(mock_settings, rows, asked):
    calls: list[str] = []
    client = FakeSupabase()
    for table, saved in (rows or {}).items():
        client.tables.setdefault(table, []).extend(saved)
    if rows is None:
        client = MagicMock()
        client.table.side_effect = RuntimeError("down")
    with patch("app.services.graph_query_intent.resolve_entity_from_knowledge_nodes", return_value=None), patch(
        "app.services.knowledge_graph_service.get_model_router",
        return_value=_router(calls, '{"entity_type": "company", "entity_id": "acme"}'),
    ):
        out = await KnowledgeGraphService()._identify_primary_entity("org-1", "how is acme doing", settings=mock_settings, client=client)
    assert len(calls) == asked and out["entity_id"] == ("acme" if asked else "unknown")


@pytest.mark.asyncio
async def test_the_same_turn_does_not_ask_again_after_being_told_there_is_none(mock_settings):
    calls: list[str] = []
    client = MagicMock()
    with patch("app.services.graph_query_intent.resolve_entity_from_knowledge_nodes", return_value=None), patch(
        "app.services.knowledge_graph_service.get_model_router",
        return_value=_router(calls, '{"entity_type": "unknown", "entity_id": "unknown"}'),
    ):
        for _ in range(2):
            out = await KnowledgeGraphService()._identify_primary_entity("org-1", "what is new", settings=mock_settings, client=client)
            assert out["entity_type"] == "unknown"
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("added", [
    {"org_entity_relationships": {"org_id": "org-1", "source_entity_id": "acme"}},
    {"optimization_suggestions": {"org_id": "org-1", "id": "s1", "status": "pending_review"}},
])
async def test_the_first_thing_saved_is_found_at_once_and_only_by_its_workspace(mock_settings, added):
    """The same question, a moment later, on the same connection: no waiting for an earlier "nothing here" to run out."""
    calls: list[str] = []
    client = FakeSupabase()
    ask = KnowledgeGraphService()._identify_primary_entity
    with patch("app.services.graph_query_intent.resolve_entity_from_knowledge_nodes", return_value=None), patch(
        "app.services.knowledge_graph_service.get_model_router",
        return_value=_router(calls, '{"entity_type": "company", "entity_id": "acme"}'),
    ):
        for org in ("org-1", "org-2"):
            assert (await ask(org, "how is acme doing", settings=mock_settings, client=client))["entity_id"] == "unknown"
        for table, row in added.items():
            client.tables.setdefault(table, []).append(row)
        for _ in range(2):  # Found, and named by the model once.
            assert (await ask("org-1", "how is acme doing", settings=mock_settings, client=client))["entity_id"] == "acme"
        assert (await ask("org-2", "how is acme doing", settings=mock_settings, client=client))["entity_id"] == "unknown"
    assert calls == ["org-1"]


@pytest.mark.asyncio
async def test_a_company_saved_after_the_model_was_asked_is_used_the_next_time(mock_settings):
    calls: list[str] = []
    ask = KnowledgeGraphService()._identify_primary_entity
    client = MagicMock()
    with patch("app.services.graph_query_intent.resolve_entity_from_knowledge_nodes",
               side_effect=[None, {"entity_type": "company", "entity_id": "n1", "display_name": "Acme"}]), patch(
        "app.services.knowledge_graph_service.get_model_router",
        return_value=_router(calls, '{"entity_type": "unknown", "entity_id": "unknown"}'),
    ):
        assert (await ask("org-1", "acme?", settings=mock_settings, client=client))["entity_type"] == "unknown"
        assert (await ask("org-1", "acme?", settings=mock_settings, client=client))["entity_id"] == "n1"
    assert len(calls) == 1
