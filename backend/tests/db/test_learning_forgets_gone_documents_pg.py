"""What was learned from a document goes when the document does, or when only some people may still read it. Through PostgREST and PostgreSQL."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.ml.learning_to_rank import collect_training_examples
from app.services import knowledge_intelligence_service as knowledge
from app.services.entity_relationship_builder import _load_glossary_terms
from app.services.hybrid_memory_service import HybridMemoryService
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_memory_candidate_decisions_pg import BEFORE, BINARY, ORG, connect  # noqa: F401 - a fixture

pytestmark = [requires_pg, pytest.mark.skipif(not BINARY, reason="needs PostgREST")]

OTHER = "90000000-0000-4000-8000-000000000009"
SHARED, GONE, LIMITED, DROPPED = (f"d{n}000000-0000-4000-8000-000000000001" for n in "1234")  # DROPPED's whole source is deleted.
TABLES = f"""
DROP TABLE public.org_glossary_terms;
CREATE TABLE public.org_glossary_terms (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, term text, term_type text, frequency int, example_context text,
  associated_department text, source text CHECK (source IN ('query', 'document')), status text CHECK (status IN ('candidate', 'confirmed', 'rejected')),
  last_extracted_at timestamptz, UNIQUE (org_id, term));
CREATE TABLE public.rag_sources (id uuid PRIMARY KEY, org_id uuid, access text, deleted_at timestamptz);
CREATE TABLE public.rag_documents (id uuid PRIMARY KEY, org_id uuid, source_id uuid REFERENCES public.rag_sources, is_active boolean, updated_at timestamptz);
CREATE TABLE public.rag_chunks (id uuid PRIMARY KEY, org_id uuid, source_id uuid REFERENCES public.rag_sources, document_id uuid REFERENCES public.rag_documents, content text);
CREATE TABLE public.rag_chunk_outcomes (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, message_id uuid, source_document_id uuid, rerank_score float,
  rank_position int, outcome_helpful boolean, recorded_at timestamptz);
INSERT INTO public.organizations VALUES ('{OTHER}');
ALTER TABLE public.user_query_patterns ADD COLUMN created_at timestamptz;
"""


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BEFORE, TABLES, (MIGRATIONS / "20260708160300_memory_promotion_v4.sql").read_text().split("-- Exclude inactive / expired memories")[0],
                    "GRANT USAGE ON SCHEMA public TO service_role; GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;") as server:
        yield server


@pytest.fixture
def db(pg, connect):  # noqa: F811
    client = connect()
    for table in ("rag_chunk_outcomes", "rag_chunks", "rag_documents", "rag_sources", "org_glossary_terms", "memory_promotion_candidates"):
        client.table(table).delete().not_.is_("id", "null").execute()
    for n, (document, word) in enumerate(((SHARED, "KEPT"), (GONE, "GONE"), (LIMITED, "LIMIT"), (DROPPED, "DROPS"))):
        source, chunk = f"a{n}000000-0000-4000-8000-000000000001", f"c{n}000000-0000-4000-8000-000000000001"
        client.table("rag_sources").insert({"id": source, "org_id": ORG, "access": "workspace"}).execute()
        client.table("rag_documents").insert({"id": document, "org_id": ORG, "source_id": source, "is_active": True, "updated_at": "2026-12-01T00:00:00Z"}).execute()
        client.table("rag_chunks").insert({"id": chunk, "org_id": ORG, "source_id": source, "document_id": document, "content": f"The {word} terms are private text {n}"}).execute()
    return client


def _take_back(db) -> None:
    db.table("rag_documents").update({"is_active": False}).eq("id", GONE).execute()
    db.table("rag_sources").update({"access": "restricted"}).eq("id", "a2000000-0000-4000-8000-000000000001").execute()
    db.table("rag_sources").update({"deleted_at": "2026-12-30T00:00:00Z"}).eq("id", "a3000000-0000-4000-8000-000000000001").execute()


def _words(db, org: str = ORG) -> dict[str, dict]:
    return {row["term"]: row for row in db.table("org_glossary_terms").select("*").eq("org_id", org).execute().data}


async def _shown(db, word: str) -> list[str]:
    service = HybridMemoryService(SimpleNamespace())
    return [row["term"] for row in await service._query_glossary_terms(ORG, word, db)]


@pytest.mark.asyncio
async def test_the_glossary_forgets_words_of_documents_people_can_no_longer_all_read(db):
    asked = [{"query_text": "what is ASKED", "normalized_query_text": "what is asked"}]
    await knowledge.run_glossary_extraction(SimpleNamespace(), ORG, asked, client=db)
    assert set(_words(db)) == {"KEPT", "GONE", "LIMIT", "DROPS", "ASKED"}
    db.table("org_glossary_terms").insert({"org_id": OTHER, "term": "THEIRS", "term_type": "acronym", "frequency": 1, "source": "document",
                                           "status": "candidate", "last_extracted_at": "2026-01-01T00:00:00Z"}).execute()
    turned_down = _words(db)["LIMIT"]["id"]
    db.table("memory_promotion_candidates").insert({"org_id": ORG, "source_table": "org_glossary_terms", "source_id": turned_down, "candidate_type": "glossary",
                                                    "content": "Company term", "status": "rejected", "content_fingerprint": "f"}).execute()

    _take_back(db)
    await knowledge.run_glossary_extraction(SimpleNamespace(), ORG, [], client=db)  # Nobody asks about ASKED this time.
    words = _words(db)
    assert set(words) == {"KEPT", "ASKED", "LIMIT"} and set(_words(db, OTHER)) == {"THEIRS"}
    left = words["LIMIT"]
    assert (left["id"], left["status"], left["example_context"], left["frequency"]) == (turned_down, "rejected", None, 0)  # A decision hangs on it.
    assert await _shown(db, "KEPT") == ["KEPT"] and await _shown(db, "LIMIT") == []
    assert {row["term"] for row in _load_glossary_terms(db, ORG)} == {"KEPT", "ASKED"}

    db.table("rag_sources").update({"access": "workspace"}).eq("id", "a2000000-0000-4000-8000-000000000001").execute()
    await knowledge.run_glossary_extraction(SimpleNamespace(), ORG, [], client=db)
    back = _words(db)["LIMIT"]
    assert back["id"] == turned_down and back["status"] == "candidate" and "private text 2" in back["example_context"]


@pytest.mark.asyncio
async def test_nothing_is_forgotten_when_the_documents_could_not_be_read(db):
    await knowledge.run_glossary_extraction(SimpleNamespace(), ORG, [], client=db)

    class Failing:
        def table(self, name):
            if name == "rag_chunks":
                raise RuntimeError("the database didn't answer")
            return db.table(name)

    await knowledge.run_glossary_extraction(SimpleNamespace(), ORG, [], client=Failing())
    assert set(_words(db)) == {"KEPT", "GONE", "LIMIT", "DROPS"}


@pytest.mark.asyncio
async def test_the_ranker_learns_nothing_from_a_deleted_document(db):
    for n, document in enumerate((SHARED, GONE, LIMITED, DROPPED)):
        db.table("rag_chunk_outcomes").insert({"org_id": ORG, "message_id": f"e{n}000000-0000-4000-8000-000000000001", "source_document_id": document, "rerank_score": n / 10,
                                               "rank_position": 1, "outcome_helpful": True, "recorded_at": "2026-12-20T00:00:00Z"}).execute()
    assert sorted(row["rerank_score"] for row in await collect_training_examples(ORG, db)) == [0.0, 0.1, 0.2, 0.3]
    _take_back(db)
    left = await collect_training_examples(ORG, db)
    assert sorted(row["rerank_score"] for row in left) == [0.0, 0.2]  # A limited document still teaches: only numbers, for whoever may read it.
    assert all(row["source_document_age_days"] > 15 for row in left)


@pytest.mark.asyncio
async def test_a_workspace_nobody_works_in_forgets_too(db, monkeypatch):
    """The usual pass visits only workspaces with something new."""
    from app.schedulers import memory_promotion_scheduler as scheduler

    asked = [{"query_text": "what is KEPT", "normalized_query_text": "what is kept", "department": "Sales"}]
    await knowledge.run_glossary_extraction(SimpleNamespace(), ORG, asked, client=db)
    _take_back(db)
    monkeypatch.setattr(scheduler, "get_active_org_ids", lambda *_a, **_k: [])
    monkeypatch.setattr(scheduler, "get_memory_promotion_service", lambda _s: None)
    monkeypatch.setattr(knowledge, "get_supabase_client", lambda _s: db)
    await scheduler._run_expiration_check(SimpleNamespace())
    assert len(_words(db)) == 4  # Looked at today.
    db.table("org_glossary_terms").insert([{"org_id": OTHER, "term": f"W{n}", "term_type": "acronym", "frequency": 1, "source": "document",  # One with many more words, and older.
                                            "status": "candidate", "last_extracted_at": "2026-01-01T00:00:00Z"} for n in range(1200)]).execute()
    db.table("org_glossary_terms").update({"last_extracted_at": "2026-12-01T00:00:00Z"}).eq("org_id", ORG).execute()
    await scheduler._run_expiration_check(SimpleNamespace())
    assert {term: row["associated_department"] for term, row in _words(db).items()} == {"KEPT": "Sales"}


@pytest.mark.asyncio
async def test_a_slow_pass_keeps_a_word_that_another_found_meanwhile(db, monkeypatch):
    extract, again = knowledge.extract_glossary_candidates, []

    async def slow(**given):
        if not again:
            again.append(1)
            db.table("rag_chunks").insert({"id": "c9000000-0000-4000-8000-000000000001", "org_id": ORG, "source_id": "a0000000-0000-4000-8000-000000000001",
                                           "document_id": SHARED, "content": "Also ADDED since"}).execute()
            await knowledge.run_glossary_extraction(SimpleNamespace(), ORG, [], client=db)
        return await extract(**given)

    monkeypatch.setattr(knowledge, "extract_glossary_candidates", slow)
    await knowledge.run_glossary_extraction(SimpleNamespace(), ORG, [], client=db)
    assert "ADDED" in _words(db)


def test_every_workspace_gets_its_turn_however_busy_another_is(db):
    """The passes that learn and that measure results take 20 workspaces each time. It was the same 20, and one with 500 new rows hid the rest."""
    from datetime import datetime, timezone

    from app.services.company_intelligence_collectors import get_active_org_ids

    now = datetime.now(timezone.utc).isoformat()
    orgs = [f"b00000{n:02d}-0000-4000-8000-000000000001" for n in range(30)]
    db.table("user_query_patterns").insert([{"org_id": orgs[0], "query_text": "busy", "created_at": now}] * 900 + [{"org_id": o, "query_text": "q", "created_at": now} for o in orgs[1:]]
                                           + [{"org_id": OTHER, "query_text": "old", "created_at": "2026-01-01T00:00:00Z"}]).execute()
    seen = set()
    for _ in range(40):
        picked = get_active_org_ids(SimpleNamespace(), client=db)
        assert len(picked) == len(set(picked)) == 20
        seen |= set(picked)
    assert seen >= set(orgs) and OTHER not in seen
    assert len(get_active_org_ids(SimpleNamespace(), client=db, limit=100)) >= 30
