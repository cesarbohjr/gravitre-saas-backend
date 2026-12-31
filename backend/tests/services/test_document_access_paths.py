"""Every way a document reaches an answer, for people who may read it and people who may not. Each case also finds the shared
document, so a search that finds nothing fails. With embeddings, and without them."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.support import document_world as w
from tests.support.document_world import AGENT, DEPARTMENT, FINANCE, OF_AGENT, OF_DEPARTMENT, ORG, OUTSIDER, QUERY, SHARED, STRANGER, WHO, found_in

AGENT_ROW = {"id": AGENT, "name": "Ledger", "department": "Finance", "config": {"include_department_rag": True}}


@pytest.fixture(params=["with embeddings", "without embeddings"])
def world(request, monkeypatch):
    return w.connect(monkeypatch, fallback=request.param == "without embeddings")


async def _hybrid(world, user, **kw):
    rows, metrics = await world.rag.retrieve_hybrid_rows(ORG, QUERY, user_id=user, **kw)
    assert (metrics.get("fallback") == "voyage_dimension_mismatch") is world.fallback
    return rows


async def _chat_live(world, user, agent=None):
    from app.services.unified_turn_knowledge_context import _retrieve_org_rag

    section, _meta, rows = await _retrieve_org_rag(org_id=ORG, query=QUERY, agent=agent, settings=world.settings, client=world, user_id=user)
    assert found_in(section) == found_in(rows)
    return section


async def _knowledge_tool(world, user, agent_id=None):
    from app.services.assistant_tools import run_assistant_tools

    return await run_assistant_tools(["knowledge_base"], ORG, QUERY, world.settings, agent_id=agent_id, user_id=user)


async def _unified(world, user, **kw):
    from app.services.unified_retrieval_service import RetrievalScopes

    bundle = await world.unified.retrieve(org_id=ORG, query=QUERY, client=world, agent=kw.pop("agent", {"id": ""}), parameters={"rag_top_k": 5},
                                          environment_name="default", scopes=RetrievalScopes(knowledge=True, org_context=False, agent_memory=False), user_id=user, **kw)
    return bundle.rag_sources


async def _voice_warm_up(world, user):
    """The warm-up fills the cache that the spoken turn reads, so what it keeps must be that person's."""
    import asyncio

    from app.services.pipecat_voice.speculative_prefetch import _warm_knowledge_blocking

    await asyncio.to_thread(_warm_knowledge_blocking, world.settings, ORG, QUERY, None, user, "production")
    kept = [value for (namespace, *_), value in world.cache.kept.items() if namespace == "retrieval"]
    if world.fallback:  # Not cached; the turn searches again.
        assert kept == []
        return await _hybrid(world, user)
    assert len(kept) == 1
    return kept


async def _action(world, user):
    """The reply to "shall I check?": what its searches found."""
    from unittest.mock import patch

    from app.services import assistant_tools
    from app.services.offered_action_continuation import OfferedAction, execute_offered_read

    found, search = [], assistant_tools.run_assistant_tools

    async def keep(*a, **k):
        found.extend(await search(*a, **k))
        return found[-1:]

    with patch.object(assistant_tools, "run_assistant_tools", keep):
        await execute_offered_read(OfferedAction(id="1", tools=["knowledge_base"]), org_id=ORG, settings=world.settings, user_id=user)
    return found


async def _research(world, user):
    from app.services.research_service import AutonomousResearchService

    return await AutonomousResearchService(world.settings).research(ORG, QUERY, user_id=user)


async def _knowledge_rows(world, user):
    rows, _ = await world.unified.retrieve_knowledge_rows(org_id=ORG, query=QUERY, top_k=5, environment_name="default", user_id=user)
    return rows


PATHS = {"document search": _hybrid, "live Chat and Voice context": _chat_live, "unified retrieval": _unified, "unified retrieval rows": _knowledge_rows,
         "Chat's knowledge tool": _knowledge_tool, "the read offered before": _action, "Voice warm-up": _voice_warm_up, "research": _research}


@pytest.mark.asyncio
@pytest.mark.parametrize("who", list(WHO))
@pytest.mark.parametrize("path", list(PATHS))
async def test_each_person_finds_exactly_what_they_may_read(world, monkeypatch, path, who):
    from app.services import research_service

    monkeypatch.setattr(research_service, "get_rag_service", lambda *_a, **_k: world.rag)
    monkeypatch.setattr(research_service, "resolve_source_credibility", AsyncMock(return_value=0.5))
    user, expected = WHO[who]
    assert found_in(await PATHS[path](world, user)) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("ask", ["an agent", "a department", "the source itself", "the document itself"])
@pytest.mark.parametrize("who", list(WHO))
async def test_naming_an_agent_department_or_document_gives_nobody_more(world, who, ask):
    user, may = WHO[who]
    kw = {"an agent": {"agent_id": AGENT}, "a department": {"filters": {"department_id": DEPARTMENT}}, "the source itself": {"filters": {"source_id": OF_AGENT}},
          "the document itself": {"filters": {"document_id": w.document_of(OF_AGENT)}}}[ask]
    found = found_in(await _hybrid(world, user, **kw))
    if ask in ("the source itself", "the document itself"):
        assert found == (["agent's"] if "agent's" in may else [])
        assert found_in(await _hybrid(world, user, filters={"source_id": w.SHARED})) == ["shared"]
    else:
        assert found == may


@pytest.mark.asyncio
async def test_an_agent_chosen_in_chat_does_not_open_its_documents(world):
    for path in (_chat_live, _unified):
        assert found_in(await path(world, OUTSIDER, agent=AGENT_ROW)) == ["shared"]
        assert found_in(await path(world, FINANCE, agent=AGENT_ROW)) == w.ALL
    assert found_in(await _knowledge_tool(world, OUTSIDER, agent_id=AGENT)) == ["shared"]
    assert found_in(await _knowledge_tool(world, FINANCE, agent_id=AGENT)) == w.ALL


@pytest.mark.asyncio
async def test_nothing_kept_for_one_person_is_given_to_another(world):
    """Same words, same workspace, one cache, in the order that would leak."""
    for who in ("somebody of the department", "another member", "an admin", "nobody", "somebody of the department"):
        user, expected = WHO[who]
        assert found_in(await _hybrid(world, user)) == expected


@pytest.mark.asyncio
async def test_a_change_of_access_is_seen_by_the_next_search(world):
    assert found_in(await _hybrid(world, OUTSIDER)) == ["shared"]
    world.source(OF_AGENT)["access"] = "workspace"
    assert found_in(await _hybrid(world, OUTSIDER)) == ["agent's", "shared"]
    world.source(OF_AGENT)["access"] = "restricted"
    assert found_in(await _hybrid(world, OUTSIDER)) == ["shared"]


@pytest.mark.asyncio
async def test_if_access_cannot_be_checked_only_shared_documents_are_found_and_nothing_is_kept(world):
    world.reader_works = False
    assert found_in(await _hybrid(world, FINANCE)) == ["shared"]
    assert not [key for key in world.cache.kept if key[0] == "retrieval"]
    world.reader_works = True
    assert found_in(await _hybrid(world, FINANCE)) == w.ALL


@pytest.mark.asyncio
async def test_another_workspace_finds_none_of_these(world):
    rows, _ = await world.rag.retrieve_hybrid_rows(w.OTHER_ORG, QUERY, user_id=STRANGER)
    assert rows == []
    rows, _ = await world.rag.retrieve_hybrid_rows(ORG, QUERY, user_id=FINANCE)  # The same search does find them where they belong.
    assert found_in(rows) == w.ALL


@pytest.mark.asyncio
async def test_a_workspace_without_restricted_documents_asks_once_and_keeps_results_for_everyone(world):
    for source in world.tables["rag_sources"]:
        source["access"] = "workspace"
    assert found_in(await _hybrid(world, FINANCE)) == w.ALL
    if not world.fallback:
        world.reads.clear()
        assert found_in(await _hybrid(world, OUTSIDER)) == w.ALL
        assert "rag_chunks" not in world.reads


# What has no person, or a result the whole workspace can open.
@pytest.mark.asyncio
async def test_agent_tasks_find_shared_documents_whoever_started_them(world):
    assert found_in(await _unified(world, FINANCE, shared_documents_only=True)) == ["shared"]
    assert found_in(await _unified(world, FINANCE)) == w.ALL


@pytest.mark.parametrize("config", [{}, {"agent_id": AGENT}, {"department_id": DEPARTMENT}])
def test_a_workflow_step_finds_shared_documents(world, config):
    from app.workflows.registry import get_handler

    context = SimpleNamespace(settings=world.settings, org_id=ORG, user_id=FINANCE, parameters={"query": QUERY}, config={"top_k": 5, **config}, environment_name="default", client=world)
    assert found_in(get_handler("rag_retrieve").execute(context)) == ["shared"]


@pytest.mark.parametrize("who", list(WHO))
def test_an_agents_own_document_search(world, who):
    from app.services.agent_memory_service import build_task_retrieval_context

    user, expected = WHO[who]
    context = build_task_retrieval_context(world.settings, world, org_id=ORG, agent=AGENT_ROW, task=QUERY, parameters={"include_department_rag": True}, user_id=user)
    assert found_in(context["rag_chunks"]) == expected


@pytest.mark.asyncio
async def test_the_workspace_glossary_is_made_from_shared_documents(world, monkeypatch):
    from app.services import knowledge_intelligence_service as service

    given = {}

    async def extract(*, query_rows, document_texts):
        given["texts"] = document_texts
        return []

    monkeypatch.setattr(service, "extract_glossary_candidates", extract)
    await service.run_glossary_extraction(world.settings, ORG, [], client=world)
    assert found_in(given["texts"]) == ["shared"]


@pytest.mark.asyncio
@pytest.mark.parametrize("who", list(WHO))
async def test_the_agent_screens_trial_search(world, who):
    from app.services.agent_knowledge_assignment_service import get_agent_knowledge_assignment_service

    user, expected = WHO[who]
    service = get_agent_knowledge_assignment_service()
    service.list_assignments = lambda *_a, **_k: []
    try:
        assert found_in(await service.test_retrieval(world, ORG, AGENT, QUERY, user_id=user)) == expected
    finally:
        del service.list_assignments


# Answers kept to be given again.
@pytest.mark.asyncio
async def test_an_instant_answer_is_kept_and_given_only_among_people_with_shared_documents(world, monkeypatch):
    from app.services import memory_source_liveness, tier0_cache

    monkeypatch.setattr(memory_source_liveness, "epoch_parts", lambda *_a, **_k: ())
    epoch = {who: await tier0_cache.capture_tier0_epoch(world.settings, ORG, client=world, user_id=user) for who, (user, _) in WHO.items()}
    assert epoch["an admin"] is None and epoch["somebody of the department"] is None
    if epoch["another member"] is not None:
        assert epoch["another member"] == epoch["nobody"]
        world.source(OF_AGENT)["access"] = "workspace"
        assert await tier0_cache.capture_tier0_epoch(world.settings, ORG, client=world, user_id=OUTSIDER) != epoch["another member"]
    world.reader_works = False
    assert await tier0_cache.capture_tier0_epoch(world.settings, ORG, client=world, user_id=OUTSIDER) is None


def test_a_resent_question_gets_the_answer_kept_for_the_same_person():
    from app.services.intent_gateway import response_cache_clear, response_cache_get, response_cache_put

    response_cache_clear()
    question = "Tell me about the refund wording"
    response_cache_put(ORG, None, question, "from a restricted document", [], user_id=FINANCE)
    assert response_cache_get(ORG, None, question, user_id=FINANCE) == ("from a restricted document", [])
    assert response_cache_get(ORG, None, question, user_id=OUTSIDER) is None
    assert response_cache_get(ORG, None, question) is None
    response_cache_clear()


OPERATOR = {"id": "op-1", "org_id": ORG, "name": "Ledger", "status": "active", "role": "Analyst", "capabilities": [], "config": {}}


def _operator_plan(world, monkeypatch, user, source):
    """POST /api/operators/{id}/action-plans, with the real plan builder; what it returned and what it stored."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.auth.dependencies import get_current_user, get_environment_context, get_org_context
    from app.operators import router as operators

    session = {"id": "s-1", "org_id": ORG, "operator_id": "a1000000-0000-4000-8000-000000000001", "environment": "default", "operator_version_id": "v-1", "created_by": user}
    stored = []

    def store(_client, **row):
        stored.append(row)
        return {"id": "plan-1", "org_id": ORG, "status": "draft", "created_at": "2026-12-01T00:00:00+00:00", "updated_at": "2026-12-01T00:00:00+00:00",
                "environment": "default", **{k: v for k, v in row.items() if k != "org_id"}}

    for name, value in (("shared_service_client", lambda *_a, **_k: world), ("get_operator", lambda *_a, **_k: OPERATOR), ("_env_allowed", lambda *_a: True),
                        ("get_operator_session", lambda *_a, **_k: session), ("get_user_role", lambda *_a, **_k: "member"),
                        ("create_operator_action_plan", store), ("update_operator_session_status", lambda *_a, **_k: None),
                        ("write_audit_event", lambda *_a, **_k: None), ("try_auto_execute_plan_step", AsyncMock(return_value=None)),
                        ("get_plan_for_org", lambda *_a: {}), ("apply_usage_with_overage", lambda **_k: None)):
        monkeypatch.setattr(operators, name, value)
    app = FastAPI()
    app.include_router(operators.router)
    app.dependency_overrides.update({get_current_user: lambda: {"user_id": user}, get_org_context: lambda: ORG, get_environment_context: lambda: "default"})
    got = TestClient(app).post(f"/api/operators/{session['operator_id']}/action-plans",
                               json={"session_id": "s-1", "primary_context": {"type": "source", "id": source}, "related_contexts": []})
    return got, stored


def test_an_operators_stored_plan_never_names_a_restricted_document(world, monkeypatch):
    got, stored = _operator_plan(world, monkeypatch, OUTSIDER, SHARED)
    assert got.status_code == 201, got.text
    assert found_in(stored) == found_in(got.json()) == ["shared"]
    got, stored = _operator_plan(world, monkeypatch, FINANCE, OF_AGENT)  # May read it, but others can open the plan.
    assert got.status_code == 201 and "Check ingestion status for this source." in str(stored) and found_in(stored) == []
    got, stored = _operator_plan(world, monkeypatch, OUTSIDER, OF_AGENT)
    assert got.status_code == 404 and stored == []


@pytest.mark.parametrize("who", list(WHO))
def test_the_page_a_person_is_on(world, who):
    from app.schemas.workspace_focus import WorkspaceFocus
    from app.services.workspace_focus_resolver import resolve_workspace_focus

    user, expected = WHO[who]

    def page(source):
        focus = WorkspaceFocus.model_validate({"surface": "sources", "route": f"/sources/{source}", "selection": {"object_type": "source", "object_id": source}})
        return resolve_workspace_focus(org_id=ORG, client=world, focus=focus, environment_name="default", user_id=user)

    assert page(SHARED)["canonical"]["name"] == "Title shared"
    assert found_in([page(s) for s in (SHARED, OF_AGENT, OF_DEPARTMENT)]) == expected


def test_the_page_of_a_persons_last_source_of_many(world, monkeypatch):
    from app.schemas.workspace_focus import WorkspaceFocus
    from app.services.workspace_focus_resolver import resolve_workspace_focus

    w.give_many(world, monkeypatch, FINANCE)
    focus = WorkspaceFocus.model_validate({"surface": "sources", "route": "/sources", "selection": {"object_type": "source", "object_id": OF_DEPARTMENT}})
    page = {user: resolve_workspace_focus(org_id=ORG, client=world, focus=focus, environment_name="default", user_id=user) for user in (FINANCE, OUTSIDER)}
    assert page[FINANCE]["canonical"]["name"] == "Title department's"
    assert page[OUTSIDER].get("canonical") is None and found_in(page[OUTSIDER]) == []


@pytest.mark.asyncio
async def test_with_many_sources_a_search_by_words_names_the_ones_it_needs_and_says_when_it_left_some_out(world, monkeypatch):
    from app.rag.access import document_reader
    from app.rag.retrieval import fetch_bm25_corpus

    async def search(user, agent_id=None, **filters):
        """What the search by words found, and what the whole search told its caller."""
        reader = document_reader(world, ORG, user)
        if world.fallback:
            rows, reach = world.rag._keyword_search(ORG, QUERY, 5, "default", agent_id=agent_id, reader=reader, **filters)
        else:
            rows, reach = fetch_bm25_corpus(world.settings, ORG, query_text=QUERY, agent_id=agent_id, reader=reader, **filters)
        _, metrics = await world.rag.retrieve_hybrid_rows(ORG, QUERY, user_id=user, agent_id=agent_id, filters=filters)
        assert metrics["keyword_reach"] == reach and metrics["partial"] is (reach == "partial")
        return found_in(rows), metrics["partial"]

    assert await search(FINANCE) == (w.ALL, False)
    w.give_many(world, monkeypatch, FINANCE)
    assert len(document_reader(world, ORG, FINANCE).readable) == 182
    assert await search(FINANCE, source_id=OF_AGENT) == (["agent's"], False)
    assert await search(FINANCE, source_id=OF_DEPARTMENT) == (["department's"], False)
    assert await search(FINANCE, document_id=w.document_of(OF_DEPARTMENT)) == (["department's"], False)
    assert await search(FINANCE, document_id=w.document_of(OF_DEPARTMENT), source_id=OF_AGENT) == ([], False)
    assert await search(FINANCE, source_id=SHARED) == (["shared"], False)
    assert await search(FINANCE, agent_id=AGENT) == (w.ALL, False)  # The many are another agent's.
    assert await search(FINANCE) == (["shared"], True)
    assert await search(w.ADMIN) == (w.ALL, False)
    for kw in ({}, {"source_id": SHARED}):
        assert await search(OUTSIDER, **kw) == (["shared"], False)
    assert await search(OUTSIDER, source_id=OF_AGENT) == await search(OUTSIDER, document_id=w.document_of(OF_AGENT)) == ([], False)


@pytest.mark.asyncio
async def test_chats_knowledge_tool_says_when_some_documents_were_left_out(world, monkeypatch):
    from app.services.assistant_tools import tool_knowledge_base

    assert "partial" not in await tool_knowledge_base(ORG, QUERY, world.settings, user_id=FINANCE)
    w.give_many(world, monkeypatch, FINANCE)
    world.cache.kept.clear()
    got = await tool_knowledge_base(ORG, QUERY, world.settings, user_id=FINANCE)
    assert got["partial"] is True and "shared" in found_in(got)


def test_a_document_source_is_put_in_a_knowledge_panel_by_its_id():
    from fastapi import HTTPException

    from app.services.agent_knowledge_assignment_service import get_agent_knowledge_assignment_service

    world = w.World()
    world.tables["rag_sources"] += [{**world.source(SHARED), "id": OUTSIDER, "org_id": w.OTHER_ORG}, {**world.source(SHARED), "id": STRANGER, "deleted_at": "2026-12-01"}]
    kept = world.tables["agent_knowledge_assignments"]

    def assign(source_id, source_type="rag_source"):
        return get_agent_knowledge_assignment_service().create_assignment(
            world, ORG, AGENT, {"source_type": source_type, "source_id": source_id, "label": "Refunds"})

    for wrong, status in (("", 422), ("refunds", 422), (f"{SHARED}x", 422), (AGENT, 404), (OUTSIDER, 404), (STRANGER, 404)):
        with pytest.raises(HTTPException) as refused:
            assign(wrong)
        assert refused.value.status_code == status and kept == []
    for given in (SHARED, f"  {SHARED.upper()}\n"):
        assign(given)
        assert kept[-1]["source_id"] == SHARED
    assign(" /Policies ", "folder")
    assert kept[-1]["source_id"] == " /Policies "


def test_a_list_too_long_for_an_address_leaves_some_out_and_does_not_fail_the_search():
    from uuid import UUID

    import httpx
    from postgrest import SyncPostgrestClient

    from app.rag.access import DocumentReader, only_readable

    reader = DocumentReader(tuple(str(UUID(int=n)) for n in range(3000)), False, "v")
    client = SyncPostgrestClient("http://database.test")
    for query in (only_readable(client.from_("rag_sources").select("id"), reader),
                  only_readable(client.from_("rag_chunks").select("id, rag_sources!inner(access)"), reader, embedded=True)):
        address = str(httpx.URL("http://database.test/rag_chunks", params=query.request.params if hasattr(query, "request") else query.params))
        assert "access.eq.workspace" in address and reader.readable[0] in address and reader.readable[-1] not in address
        assert len(address) < 8000


@pytest.mark.asyncio
async def test_an_instant_answer_asks_once_who_the_person_is_and_again_before_keeping_one(world, monkeypatch):
    from app.services import tier0_cache

    kept, asked = {}, []
    real = world._rag_reader
    monkeypatch.setattr(world, "_rag_reader", lambda p: asked.append(p["p_user_id"]) or real(p), raising=False)
    monkeypatch.setattr(world, "_read_memory_cache_generation", lambda _p: "initial-v1", raising=False)

    class Kept:
        async def get(self, *key):
            return kept.get(key)

        async def set(self, namespace, value, _ttl, *parts):
            kept[(namespace, *parts)] = value

        async def record_hit(self, *_a):
            return None

        def get_revocation_epoch_sync(self, *_a):
            return ""

    monkeypatch.setattr(tier0_cache, "get_cache_service", lambda *_a: Kept())
    monkeypatch.setattr(tier0_cache, "_source_fingerprint", AsyncMock(return_value="f"))
    monkeypatch.setattr(tier0_cache, "is_cache_entry_stale", AsyncMock(return_value=False))
    ask = {"org_id": ORG, "environment_name": "production", "query": "what is our refund policy", "client": world, "user_id": OUTSIDER}

    epoch = await tier0_cache.capture_tier0_epoch(world.settings, ORG, client=world, user_id=OUTSIDER)
    assert await tier0_cache.get_tier0_answer(world.settings, **ask, source_epoch=epoch) is None
    assert len(asked) == 1
    await tier0_cache.set_tier0_answer(world.settings, **ask, answer="Thirty days.", source_document_ids=["d"], source_epoch=epoch)
    assert len(asked) == 2
    hit = await tier0_cache.get_tier0_answer(world.settings, **ask, source_epoch=epoch)
    assert hit["answer"] == "Thirty days." and len(asked) == 2
    # An answer from one environment's documents isn't given in another. "default" is the old name for production.
    for environment, found in (("staging", False), ("default", True)):
        got = await tier0_cache.get_tier0_answer(world.settings, **{**ask, "environment_name": environment}, source_epoch=epoch)
        assert bool(got) is found

    # Let into a restricted document while the answer was being written: it may come from that document, so it isn't kept.
    kept.clear()
    monkeypatch.setitem(w.READS, (ORG, OUTSIDER), (OF_AGENT,))
    await tier0_cache.set_tier0_answer(world.settings, **ask, answer="From the restricted one.", source_document_ids=["d"], source_epoch=epoch)
    assert kept == {}
    # And the next turn asks again.
    assert await tier0_cache.capture_tier0_epoch(world.settings, ORG, client=world, user_id=OUTSIDER) is None


def test_whoever_is_told_who_asks_or_what_they_may_read_takes_it():
    """A call with an argument its function doesn't have fails only when it runs, and some callers carry on without the result."""
    import ast
    from pathlib import Path

    told = {"user_id", "reader", "shared_documents_only", "source_epoch", "access", "kept"}
    trees = {path: ast.parse(path.read_text(encoding="utf-8")) for path in (Path(__file__).resolve().parents[2] / "app").rglob("*.py")}
    takes = {}
    for tree in trees.values():
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = node.args
                takes.setdefault(node.name, []).append(None if a.kwarg else {x.arg for x in (*a.args, *a.kwonlyargs)})
    wrong, seen = [], 0
    for path, tree in trees.items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            called, given = node.func, {k.arg for k in node.keywords} & told
            if getattr(called, "attr", getattr(called, "id", None)) in ("run_io", "to_thread", "measure_context_stage") and node.args:
                called = node.args[0]
            known = takes.get(getattr(called, "attr", getattr(called, "id", None)), [])
            if given and known:
                seen += 1
                if not any(params is None or given <= params for params in known):
                    wrong.append(f"{path.name}:{node.lineno}")
    assert seen > 500 and wrong == []
