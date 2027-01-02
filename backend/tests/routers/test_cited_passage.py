"""An answer's source opens at the passage it came from, for someone who may read that document now."""
from __future__ import annotations

from uuid import uuid4

import pytest

from app.rag.hybrid_rerank import rrf_merge
from app.services.adaptive_research_cascade import enrich_research_cascade, normalize_internet_results
from app.services.assistant_tools import knowledge_base_output_from_retrieval
from app.services.pack_aware_source_selection import normalize_entity_row
from app.services.retrieval_provenance import summarize_retrieval_effectiveness
from app.services.context_sources_summary import build_user_context_sources
from tests.support import document_world as w
from tests.support.document_world import ADMIN, OF_AGENT, OUTSIDER, PEOPLE, SHARED, SOURCES, WHO, chunk_of, document_of, text_of


@pytest.fixture
def world(monkeypatch):
    from app.routers import rag

    return w.serve(w.connect(monkeypatch, environment="production"), monkeypatch, rag)


def opened(world, who, source=SHARED, passage=None):
    return world.call(who, "GET", f"/api/rag/passages/{passage or chunk_of(source)}")


@pytest.mark.parametrize("who", PEOPLE)
def test_each_person_opens_exactly_the_passages_they_may_read(world, who):
    user, may = WHO[who]
    for source, name in SOURCES.items():
        got = opened(world, user, source)
        if name in may:
            assert got.status_code == 200 and got.json() == {"text": text_of(source), "document_title": f"Title {name}", "source_title": f"Title {name}",
                                                            "source_id": source, "position": 1, "passages": 1}
        else:
            assert got.status_code == 404 and name not in got.text


@pytest.mark.parametrize("change", ["an older version", "a deleted source", "another workspace", "staging", "access taken away", "never there"])
def test_a_passage_that_is_gone_or_not_theirs_says_so_and_shows_nothing(world, change):
    user, source, passage = ADMIN, SHARED, None
    row = next(r for r in world.tables["rag_chunks"] if r["id"] == chunk_of(source))
    if change == "an older version":
        next(r for r in world.tables["rag_documents"] if r["id"] == document_of(source))["is_active"] = False
    elif change == "a deleted source":
        world.source(source)["deleted_at"] = "2026-12-30T00:00:00+00:00"
    elif change == "another workspace":
        row["org_id"] = str(uuid4())
    elif change == "staging":
        row["environment"] = "staging"
    elif change == "access taken away":
        user = OUTSIDER
        assert opened(world, user).status_code == 200
        world.source(source)["access"] = "restricted"
    else:
        passage = str(uuid4())
    got = opened(world, user, source, passage)
    assert got.status_code == 404 and "changed or been removed" in got.json()["detail"] and text_of(source) not in got.text


def test_when_access_cant_be_checked_only_shared_passages_open(world):
    world.reader_works = False
    assert opened(world, ADMIN, OF_AGENT).status_code == 404 and opened(world, ADMIN).status_code == 200


def test_a_read_that_fails_is_not_called_gone(world, monkeypatch):
    monkeypatch.setattr(world, "table", lambda _name: 1 / 0)
    got = opened(world, ADMIN)
    assert got.status_code == 503 and "Try again" in got.json()["detail"]


def test_the_answers_sources_name_every_passage_used_under_one_line_for_each_document():
    meta = {"contextRanking": {"selectedSources": [{"type": "rag", "label": "Refunds", "passageId": "p1"}, {"type": "internet", "label": "a.test"},
                                                   {"type": "rag", "label": "Refunds", "passageId": "p2"}, {"type": "rag", "label": "Returns", "passageId": "p3"}]}}
    told = build_user_context_sources(meta)
    assert told["used"] == [{"name": "Refunds", "kind": "Your knowledge", "passages": ["p1", "p2"]}, {"name": "a.test", "kind": "Web"}, {"name": "Returns", "kind": "Your knowledge", "passages": ["p3"]}]
    assert told["summary"] == "Used 2 documents from your knowledge and 1 web result."
    for source in meta["contextRanking"]["selectedSources"]:  # A turn recorded before.
        source.pop("passageId", None)
    assert all("passages" not in row for row in build_user_context_sources(meta)["used"])


def test_a_document_search_gives_the_passage_and_never_calls_it_a_source():
    row, = knowledge_base_output_from_retrieval([{"id": "chunk", "document_id": "doc", "source": "Refunds", "content": "x"}])["results"]
    assert row["passageId"] == "chunk" and "sourceId" not in row
    row, = knowledge_base_output_from_retrieval([{"id": "src", "source": "Refunds", "content": "x"}])["results"]
    assert row["sourceId"] == "src" and "passageId" not in row
    row, = knowledge_base_output_from_retrieval([{"id": "memory:m1", "kind": "memory", "source": "agent_memory", "content": "x"}])["results"]
    assert row["kind"] == "memory" and not {"sourceId", "passageId"} & set(row)
    merged = rrf_merge([{"id": "chunk", "document_id": "doc", "source": "Refunds", "content": "x"}], [{"id": "memory:m1", "kind": "memory", "source": "agent_memory", "content": "y"}], top_k=5)
    document, memory = knowledge_base_output_from_retrieval(merged)["results"]
    assert document["passageId"] == "chunk" and memory["kind"] == "memory" and not {"sourceId", "passageId"} & set(memory)


def test_a_web_result_or_a_packs_record_found_with_the_documents_keeps_its_words_and_its_own_address():
    long = "Prices rose 4% in May. " + "More words here. " * 30
    found = normalize_internet_results({"results": [{"title": "Market report", "url": "https://a.test/1", "content": long}]})
    pack = normalize_entity_row({"id": "e1", "title": "Invoice 12", "vendor": "x", "payload": {"amount_due": 40, "lines": [{"sku": "A1"}], "tags": ["late", 2], "rate": {"now": 4}, "note": None}}, pack_id="p", index=0)
    page, record = knowledge_base_output_from_retrieval([*found, pack])["results"]
    assert (page["url"], page["snippet"]) == ("https://a.test/1", long.strip()) and "sourceId" not in page
    assert record["snippet"] == "Invoice 12\namount due: 40\nlines sku: A1\ntags: late, 2\nrate now: 4" and not {"sourceId", "url"} & set(record)


def test_what_a_web_page_an_app_or_an_article_said_goes_with_the_answer_and_pages_stay_apart():
    meta = {"contextRanking": {"selectedSources": [{"id": "w1", "type": "internet", "label": "Rates"}, {"id": "w2", "type": "internet", "label": "Rates"}, {"id": "k", "type": "knowledge_fabric", "label": "FTC"},
                                                   {"id": "g", "type": "graph", "label": "x"}, {"id": "m", "type": "conversation_memory", "label": "m"}, {"id": "k2", "type": "knowledge_fabric", "label": "FTC"}]}}
    said = {"w1": {"text": "4.5% in May", "url": "https://a.test/1"}, "w2": {"text": "5% in June", "url": "https://a.test/2"}, "k": {"text": "Rule one"}, "k2": {"text": "Rule two"}, "g": {"text": "Acme has 3 deals", "url": "javascript:x"}}
    used = build_user_context_sources(meta, used_text=said)["used"]
    assert [(u["name"], u.get("texts"), u.get("url")) for u in used] == [
        ("Rates", ["4.5% in May"], "https://a.test/1"), ("Rates", ["5% in June"], "https://a.test/2"), ("FTC", ["Rule one", "Rule two"], None),
        ("Records from your connected tools", ["Acme has 3 deals"], None), ("Conversation and agent memory", None, None)]
    assert all("texts" not in u for u in build_user_context_sources(meta)["used"])


def test_the_research_panels_sources_say_where_they_open():
    web, = normalize_internet_results({"results": [{"title": "Market report", "url": "https://a.test/1", "content": "Prices rose 4%."}]})
    rows = [{"kind": "knowledge", "id": "p1", "document_id": "d", "title": "Handbook", "content": "x", "score": 0.8}, web, {"kind": "memory", "id": "memory:1", "source": "agent_memory", "content": "private"}]
    told = enrich_research_cascade({}, retrieval_effectiveness=summarize_retrieval_effectiveness(rows), sources=rows)["top_sources"]
    assert [(t["source_name"], t.get("passage_id"), t.get("text"), t["url"]) for t in told] == [
        ("Handbook", "p1", None, None), ("Market report", None, "Prices rose 4%.", "https://a.test/1"), ("agent_memory", None, None, None)]
