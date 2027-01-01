"""The search that answers use, against real PostgreSQL: the backend's own code finds the passages, and the database's own rule
says who may have them. By meaning, and by words when the question can't be embedded.

The rule, for every kind of assignment, is in test_document_access_pg.py; this uses its workspace."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from tests.db.pg_harness import MIGRATIONS, requires_pg
from tests.db.test_document_access_pg import A_LABEL, ADMIN, BY_AGENT, D_FINANCE, FINANCE, NOBODYS, ORG, OTHER_ORG, OUTSIDER, SHARED, _world
from tests.db.test_document_access_pg import World as Rule
from tests.support import document_world

pytestmark = requires_pg
NEWER = "20261230190000_document_search_environment.sql"
DATES = "20261230210000_document_search_dates.sql"


def _text(value: Any) -> str:
    return "NULL" if value is None else "'" + str(value).replace("'", "''") + "'"


class _Read:
    """A PostgREST read as SQL: the parts the document search uses. Anything else fails."""

    KEYS = {"rag_sources": "source_id", "rag_documents": "document_id"}

    def __init__(self, pg: Any, table: str) -> None:
        self.pg, self.table, self.where, self.joins, self.most = pg, table, ["true"], [], ""

    def select(self, columns: str = "*", **_kw: Any) -> "_Read":
        self.joins = [t for t in self.KEYS if f"{t}!inner" in columns]
        return self

    def _column(self, name: str) -> str:
        table, _, column = name.rpartition(".")
        assert not table or table in self.joins, name
        return f"{table or 't'}.{column}"

    def _and(self, rule: str) -> "_Read":
        self.where.append(rule)
        return self

    def eq(self, column: str, value: Any) -> "_Read":
        return self._and(f"{self._column(column)}::text = {_text(str(value).lower() if isinstance(value, bool) else value)}")

    def in_(self, column: str, values: Any) -> "_Read":
        return self._and(f"{self._column(column)}::text = ANY (ARRAY[{','.join(map(_text, values))}]::text[])")

    def gte(self, column: str, value: Any) -> "_Read":
        return self._and(f"{self._column(column)} >= {_text(value)}::timestamptz")

    def filter(self, column: str, operator: str, value: str) -> "_Read":
        assert operator == "imatch"
        return self._and(f"{self._column(column)} ~* {_text(value)}")

    def is_(self, column: str, _null: str) -> "_Read":
        return self._and(f"{self._column(column)} IS NULL")

    def or_(self, rule: str, reference_table: str | None = None) -> "_Read":
        import re

        parts = []
        for column, op, value in re.findall(r"(\w+)\.(eq|in|ilike)\.(\([^)]*\)|[^,]+)", rule):
            name = self._column(f"{reference_table}.{column}" if reference_table else column)
            parts.append({"eq": lambda: f"{name}::text = {_text(value)}", "ilike": lambda: f"{name} ILIKE {_text(value.strip(chr(34)))}",
                          "in": lambda: f"{name}::text IN ({','.join(map(_text, value.strip('()').split(',')))})"}[op]())
        assert parts, rule
        return self._and("(" + " OR ".join(parts) + ")")

    def text_search(self, _column: str, query: str, _options: Any = None) -> "_Read":
        return self._and(f"to_tsvector('english', t.content) @@ websearch_to_tsquery('english', {_text(query)})")

    def limit(self, most: int) -> "_Read":
        self.most = f"LIMIT {int(most)}"
        return self

    def order(self, *_a: Any, **_k: Any) -> "_Read":
        return self

    def execute(self) -> SimpleNamespace:
        embedded = "".join(f" || jsonb_build_object('{t}', to_jsonb({t}))" for t in self.joins)
        joins = " ".join(f"JOIN public.{t} ON {t}.id = t.{self.KEYS[t]}" for t in self.joins)
        rows = self.pg.value(f"SELECT coalesce(jsonb_agg(r), '[]') FROM (SELECT to_jsonb(t){embedded} AS r FROM public.{self.table} t {joins} "
                             f"WHERE {' AND '.join(self.where)} {self.most}) found;")
        return SimpleNamespace(data=json.loads(rows), error=None)


class Database:
    """The Supabase client, over the real tables and functions."""

    def __init__(self, rule: Rule) -> None:
        self.rule = rule

    def table(self, name: str) -> Any:
        return _Read(self.rule.pg, name)

    def rpc(self, name: str, params: dict[str, Any]) -> SimpleNamespace:
        def value(key: str, v: Any) -> str:
            if key == "p_query_embedding":
                return _text(self.rule.query if v == "[0.1]" else v.replace("[", "{").replace("]", "}"))  # The other tests ask with the same vector each time.
            return f"ARRAY[{','.join(map(_text, v))}]::uuid[]" if isinstance(v, list) else str(v) if isinstance(v, int) else _text(v)

        call = f"public.{name}({', '.join(f'{k} => {value(k, v)}' for k, v in params.items())})"
        sql = f"SELECT {call};" if name in ("rag_reader", "rag_search_since") else f"SELECT coalesce(jsonb_agg(to_jsonb(r)), '[]') FROM {call} r;"
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=json.loads(self.rule.pg.value(sql)), error=None))


@pytest.fixture(scope="module")
def database():
    with _world(False) as pg:
        rule = Rule(pg, False)
        rule.migrate()
        rule.migrate((MIGRATIONS / NEWER).read_text())
        pg.psql("ALTER TABLE public.rag_documents ADD COLUMN created_at timestamptz NOT NULL DEFAULT '2020-01-01', ADD COLUMN metadata jsonb;")
        rule.migrate((MIGRATIONS / DATES).read_text())
        pg.psql("ALTER TABLE public.rag_chunks ADD COLUMN created_at timestamptz DEFAULT now();"
                "UPDATE public.rag_chunks SET content = 'Our refund policy, from ' || content;")
        yield Database(rule)


@pytest.fixture(params=["by meaning", "by words, without embeddings"])
def search(request, database, monkeypatch):
    fallback = request.param != "by meaning"
    world = document_world.connect(monkeypatch, fallback=fallback)
    from app.rag import retrieval
    from app.services import rag_service

    monkeypatch.setattr(retrieval, "create_client", lambda *_a, **_k: database)
    monkeypatch.setattr(rag_service, "get_supabase_client", lambda *_a, **_k: database)

    async def find(user, org=ORG, **kw):
        rows, metrics = await world.rag.retrieve_hybrid_rows(org, "refund policy", top_k=20, user_id=user, **kw)
        assert (metrics.get("fallback") == "voyage_dimension_mismatch") is fallback
        return {str(row["content"]).split(" from ")[1].removesuffix(" text") for row in rows}

    return find


@pytest.mark.asyncio
@pytest.mark.parametrize("user, found", [(ADMIN, {"shared", "dept", "agent", "assigned", "both"}), (FINANCE, {"shared", "dept", "agent", "both"}),
                                         (NOBODYS, {"shared"}), (OUTSIDER, {"shared"}), (None, {"shared"})], ids=["admin", "authorized", "unauthorized", "another workspace", "no person"])
async def test_each_person_finds_the_shared_document_and_only_the_restricted_ones_they_may_read(search, user, found):
    assert await search(user) == found


@pytest.mark.asyncio
@pytest.mark.parametrize("ask", [{"agent_id": A_LABEL}, {"filters": {"agent_id": A_LABEL}}, {"filters": {"department_id": D_FINANCE}}, {"agent_id": "synthetic-default"}],
                         ids=["choosing the agent", "sending its id", "sending the department", "no agent chosen"])
async def test_naming_the_agent_or_department_opens_nothing(search, ask):
    assert await search(NOBODYS, **ask) == {"shared"}
    assert {"shared", "agent", "dept"} <= await search(FINANCE, **ask)


@pytest.mark.asyncio
async def test_asking_for_the_restricted_source_itself(search):
    assert await search(NOBODYS, filters={"source_id": BY_AGENT}) == set()
    assert await search(NOBODYS, filters={"source_id": SHARED}) == {"shared"}
    assert await search(FINANCE, filters={"source_id": BY_AGENT}) == {"agent"}


@pytest.mark.asyncio
async def test_one_persons_results_are_not_given_to_the_next(search):
    assert await search(FINANCE) > {"shared"}
    assert await search(NOBODYS) == {"shared"}
    assert await search(OUTSIDER, org=OTHER_ORG) == {"foreign"}


@pytest.fixture(scope="module")
def saved_in_the_app(database):
    """One shared document each, saved as the app saves them, and as a test workspace does."""
    pg = database.rule.pg
    for environment in ("production", "staging"):
        pg.psql(f"""
            WITH s AS (INSERT INTO public.rag_sources (id, org_id, title, environment, access) VALUES (gen_random_uuid(), '{ORG}', '{environment}', '{environment}', 'workspace') RETURNING id),
                 d AS (INSERT INTO public.rag_documents (id, org_id, source_id, title, environment, is_active) SELECT gen_random_uuid(), '{ORG}', id, '{environment}', '{environment}', true FROM s RETURNING id, source_id),
                 c AS (INSERT INTO public.rag_chunks (id, org_id, document_id, source_id, content, chunk_index, environment)
                       SELECT gen_random_uuid(), '{ORG}', id, source_id, 'Our refund policy, from {environment} text', 0, '{environment}' FROM d RETURNING id)
            INSERT INTO public.rag_embeddings (chunk_id, org_id, embedding, environment) SELECT id, '{ORG}', '{database.rule.query}', '{environment}' FROM c;""")
    yield
    pg.psql("DELETE FROM public.rag_sources WHERE title IN ('production', 'staging');")


@pytest.mark.asyncio
async def test_what_the_app_saved_is_found_beside_the_oldest_documents(search, saved_in_the_app):
    """The app saves as 'production'; Chat used to ask for 'default' and missed it."""
    for asked in ({}, {"filters": {"environment": "production"}}, {"filters": {"environment": "default"}}):
        assert await search(NOBODYS, **asked) == {"shared", "production"}
    assert await search(NOBODYS, filters={"environment": "staging"}) == {"staging"}
    assert await search(OUTSIDER, org=OTHER_ORG) == {"foreign"}


@pytest.mark.asyncio
@pytest.mark.parametrize("environment, found, missing", [("production", "production", "staging"), ("staging", "staging", "production")])
async def test_chat_reads_the_documents_of_the_environment_the_person_is_in(search, saved_in_the_app, monkeypatch, environment, found, missing):
    from app.config import get_settings
    from app.services import unified_turn_knowledge_context as chat

    monkeypatch.setattr(chat, "liveness_check_enabled", lambda *_a: False)
    text, _meta, _rows = await chat._retrieve_org_rag(org_id=ORG, query="refund policy", agent=None, settings=get_settings(), user_id=NOBODYS, environment_name=environment)
    assert f"from {found} text" in text
    assert f"from {missing} text" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("user", [ADMIN, FINANCE, NOBODYS, OUTSIDER, None], ids=["admin", "authorized", "unauthorized", "another workspace", "no person"])
@pytest.mark.parametrize("ask", [{}, {"agent_id": A_LABEL}, {"department_id": D_FINANCE}, {"source_id": BY_AGENT}, {"environment": "staging"}], ids=lambda a: ",".join(a) or "everything")
async def test_a_date_opens_nothing_and_a_date_before_everything_hides_nothing(search, saved_in_the_app, user, ask):
    """rag_search_since repeats rag_search's rule; this is what keeps the two alike."""
    assert await search(user, filters={**ask, "changed_since": "2000-01-01T00:00:00+00:00"}) == await search(user, filters=ask)
    assert await search(user, filters={**ask, "changed_since": "2100-01-01T00:00:00+00:00"}) == set()


@pytest.mark.asyncio
@pytest.mark.parametrize("metadata", [
    {"notion_last_edited_time": "2026-12-20T10:00:00.000Z"}, {"confluence_version_created_at": "2026-12-20T10:00:00Z"}, {"zendesk_updated_at": "2026-12-20T10:00:00Z"},
    {"hubspot_lastmodified": "2026-12-20T10:00:00Z"}, {"hubspot_lastmodified": "1797760800000"},
])
async def test_the_date_is_when_the_page_changed_where_it_lives(search, database, metadata):
    """Not when it was copied here: every page is copied again by a full sync."""
    from datetime import datetime, timezone

    pg = database.rule.pg
    when = datetime.fromtimestamp(1797760800, timezone.utc)
    assert when.date().isoformat() == "2026-12-20"
    pg.psql(f"UPDATE public.rag_documents SET metadata = '{json.dumps(metadata)}', created_at = '2026-12-31' WHERE source_id = '{SHARED}';")
    try:
        assert await search(NOBODYS, filters={"changed_since": "2026-12-19T00:00:00+00:00"}) == {"shared"}
        assert await search(NOBODYS, filters={"changed_since": "2026-12-21T00:00:00+00:00"}) == set()
    finally:
        pg.psql("UPDATE public.rag_documents SET metadata = NULL, created_at = '2020-01-01';")


@pytest.mark.parametrize("said", ["soon", "", "2026-02-30T00:00:00Z", "2026-99-99", "99999999999999", None])
def test_a_page_without_a_usable_date_has_the_day_it_was_saved(database, said):
    metadata = json.dumps({"notion_last_edited_time": said})
    got = database.rule.pg.value(f"SELECT public.document_changed_at(jsonb_populate_record(d, jsonb_build_object('metadata', '{metadata}'::jsonb))) = d.created_at FROM public.rag_documents d LIMIT 1;")
    assert got == "t"


def test_each_dated_search_is_planned_for_its_own_dates(database):
    """The plan the database would otherwise share after five calls took 14 seconds with 40,000 passages, not 0.4."""
    assert "force_custom_plan" in database.rule.pg.value("SELECT proconfig::text FROM pg_proc WHERE proname = 'rag_search_since';")


def test_only_the_backend_may_ask_the_database_by_date(database):
    for role in ("anon", "authenticated"):
        for name in ("rag_search_since(uuid,text,integer,timestamptz,uuid,uuid,text,uuid,uuid,uuid[])", "document_changed_at(public.rag_documents)"):
            assert database.rule.pg.value(f"SELECT has_function_privilege('{role}', 'public.{name}', 'EXECUTE');") == "f"


@pytest.mark.asyncio
async def test_a_passage_is_judged_by_its_own_source_with_a_date_or_without(search, database):
    """The app gives a passage its document's source. If they ever differ, the passage's own decides."""
    pg = database.rule.pg
    pg.psql(f"UPDATE public.rag_chunks SET source_id = '{BY_AGENT}' WHERE source_id = '{SHARED}';")
    try:
        for filters in ({}, {"changed_since": "2000-01-01T00:00:00+00:00"}):
            assert "shared" not in await search(NOBODYS, filters=filters)
            assert "shared" in await search(FINANCE, filters=filters)
    finally:
        pg.psql(f"UPDATE public.rag_chunks c SET source_id = d.source_id FROM public.rag_documents d WHERE d.id = c.document_id AND c.content LIKE '%from shared text';")


def test_among_very_many_passages_the_nearest_are_taken_and_too_few_is_said(database):
    """Above 5,000 passages they aren't all compared."""
    pg, org = database.rule.pg, "99999999-0000-4000-8000-000000000001"
    pg.psql(f"""
        INSERT INTO public.rag_sources (id, org_id, title, environment, access) VALUES ('{org}', '{org}', 'many', 'production', 'workspace');
        WITH d AS (INSERT INTO public.rag_documents (org_id, source_id, title, environment, is_active, created_at)
                   SELECT '{org}', '{org}', 'many', 'production', true, CASE WHEN g <= 5001 THEN '2026-12-20'::timestamptz ELSE '2020-01-01' END FROM generate_series(1, 5600) g RETURNING id),
             c AS (INSERT INTO public.rag_chunks (org_id, document_id, source_id, content, environment) SELECT '{org}', id, '{org}', 'x', 'production' FROM d RETURNING id)
        INSERT INTO public.rag_embeddings (chunk_id, org_id, embedding, environment) SELECT id, '{org}', '{database.rule.query}', 'production' FROM c;""")

    def ask(top_k: int, since: str) -> dict:
        return json.loads(pg.value(f"SELECT public.rag_search_since('{org}', '{database.rule.query}', {top_k}, '{since}');"))

    try:
        assert (lambda got: (len(got["rows"]), got["complete"]))(ask(8, "2026-12-01")) == (8, True)
        assert ask(400, "2026-12-01")["complete"] is (len(ask(400, "2026-12-01")["rows"]) == 400)
        assert ask(401, "2026-12-01")["complete"] is False
        assert ask(8, "2027-01-01") == {"rows": [], "complete": True}
        assert ask(8, "2026-12-01")["rows"][0].keys() == {"chunk_id", "content", "source_id", "document_id", "chunk_index", "score", "source_title", "document_title"}
    finally:
        pg.psql(f"DELETE FROM public.rag_sources WHERE id = '{org}';")
