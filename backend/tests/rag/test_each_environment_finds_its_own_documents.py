"""A document saved in staging is found from staging and not from production, by every search that is told where the person is.
Each case goes in at the outside, Chat at the step that gathers its context, so a later step that forgets the environment fails here."""
from __future__ import annotations

from typing import Any

import pytest

from tests.support import document_world as w
from tests.support.document_world import AGENT, ORG, OUTSIDER, QUERY

AGENT_ROW = {"id": AGENT, "name": "Ledger", "department": "Finance", "config": {"include_department_rag": True}}


@pytest.fixture
def world(request, monkeypatch):
    return w.connect(monkeypatch, fallback=request.param == "without embeddings", environment="staging")


async def _knowledge_tool(world: Any, _mp: Any, environment: str) -> Any:
    from app.services.assistant_tools import run_assistant_tools

    return await run_assistant_tools(["knowledge_base"], ORG, QUERY, world.settings, user_id=OUTSIDER, environment_name=environment)


async def _chat(world: Any, _mp: Any, environment: str) -> Any:
    from app.services.context_compiler import compile_unified_reasoning_context

    compiled = await compile_unified_reasoning_context(
        org_id=ORG, user_id=OUTSIDER, conversation_id=None, message="What does our refund policy say?", task_state={}, conversation_history=[], connected_integrations=[], client=world,
        settings=world.settings, classification={"intent": "knowledge_lookup", "requires_action": False}, environment_name=environment)
    return dict(compiled.context_parts()).get("knowledge_fabric", "")


async def _agents_department(world: Any, _mp: Any, environment: str) -> Any:
    from app.services.unified_retrieval_service import RetrievalScopes

    bundle = await world.unified.retrieve(org_id=ORG, query=QUERY, client=world, agent=AGENT_ROW, parameters={"include_department_rag": True},
                                          scopes=RetrievalScopes(knowledge=False, org_context=False, agent_memory=True), user_id=OUTSIDER, environment_name=environment)
    return bundle.model_dump_json()


def _route(path: str, *modules: str) -> Any:
    async def ask(world: Any, monkeypatch: Any, environment: str) -> Any:
        import importlib

        from app.services import agent_knowledge_assignment_service as assignments

        monkeypatch.setattr(assignments.AgentKnowledgeAssignmentService, "list_assignments", lambda *_a, **_k: [])
        served = w.serve(world, monkeypatch, *(importlib.import_module(f"app.routers.{m}") for m in modules))
        got = served.call(OUTSIDER, "POST", path, json={"query": QUERY}, headers={"x-environment": environment})
        assert got.status_code == 200, got.text
        # /api/search also lists documents by their titles; only what was found by reading them counts here.
        body = got.json()
        return [r for r in body["results"] if (r.get("metadata") or {}).get("retrieval") == "unified"] if path == "/api/search" else body

    return ask


ASKED = {
    "Chat": _chat,
    "the knowledge tool": _knowledge_tool,
    "an agent's department search": _agents_department,
    "workspace search": _route("/api/search", "search"),
    "the settings trial": _route("/api/test-rag", "ai_system"),
    "an agent's trial search": _route(f"/api/agents/{AGENT}/knowledge-assignments/test-retrieval", "agent_knowledge_assignments"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("world, asked", [
    (how, asked) for how in ("with embeddings", "without embeddings") for asked in ASKED
    if (how, asked) != ("without embeddings", "an agent's department search")  # That search is by meaning only.
], indirect=["world"])
async def test_from_staging_and_from_production(world, monkeypatch, asked):
    assert "shared" in w.found_in(await ASKED[asked](world, monkeypatch, "staging"))
    assert w.found_in(await ASKED[asked](world, monkeypatch, "production")) == []
