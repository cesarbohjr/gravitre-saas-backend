"""Searching documents through the API: each person finds what they may read, whatever agent or department the request names."""
from __future__ import annotations

import pytest

from tests.support import document_world as w
from tests.support.document_world import AGENT, DEPARTMENT, FINANCE, OF_AGENT, OUTSIDER, PEOPLE, QUERY, SHARED, WHO, found_in


@pytest.fixture(params=["with embeddings", "without embeddings"])
def world(request, monkeypatch):
    from app.operator_module import router as operator
    from app.routers import ai_system, rag, rag_enhanced

    world = w.connect(monkeypatch, fallback=request.param == "without embeddings", environment="production")
    return w.serve(world, monkeypatch, operator, ai_system, rag, rag_enhanced)


SEARCHES = {
    "retrieve": ("/api/rag/retrieve", {"query": QUERY}),
    "retrieve, naming the agent": ("/api/rag/retrieve", {"query": QUERY, "agent_id": AGENT}),
    "retrieve, naming the department": ("/api/rag/retrieve", {"query": QUERY, "department_id": DEPARTMENT}),
    "query": ("/api/rag/query", {"query": QUERY}),
    "query with an answer": ("/api/rag-enhanced/query", {"query": QUERY, "agent_id": AGENT}),
    "settings trial": ("/api/test-rag", {"query": QUERY}),
}


@pytest.mark.parametrize("who", PEOPLE)
@pytest.mark.parametrize("search", list(SEARCHES))
def test_searches(world, search, who):
    user, expected = WHO[who]
    path, body = SEARCHES[search]
    if search == "settings trial":
        w.in_the_default_environment(world)
    got = world.call(user, "POST", path, json=body)
    assert got.status_code == 200, got.text
    assert found_in(got.json()) == expected


def test_a_search_says_when_it_left_some_documents_out(world, monkeypatch):
    def partial(user, **more):
        got = world.call(user, "POST", "/api/rag/retrieve", json={"query": QUERY, **more}).json()
        assert "shared" in found_in(got) or more
        return got["partial"]

    w.give_many(world, monkeypatch, FINANCE)
    assert partial(FINANCE) is True and partial(FINANCE, source_id=SHARED) is False and partial(OUTSIDER) is False


def test_the_assistants_plan_for_a_source(world):
    def plan(user, source):
        return world.call(user, "POST", "/api/operator/action-plan", json={"primary_context": {"type": "source", "id": source}})

    assert plan(OUTSIDER, SHARED).status_code == 200 and plan(OUTSIDER, OF_AGENT).status_code == 404
    assert found_in(plan(FINANCE, OF_AGENT).text) == ["agent's"]
