"""The search that answers use, against real PostgreSQL: the backend's own code finds the passages, and the database's own rule
says who may have them. By meaning, and by words when the question can't be embedded.

The rule, for every kind of assignment, is in test_document_access_pg.py; this uses its workspace."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from tests.db.pg_harness import requires_pg
from tests.db.test_document_access_pg import A_LABEL, ADMIN, BY_AGENT, D_FINANCE, FINANCE, NOBODYS, ORG, OTHER_ORG, OUTSIDER, SHARED, _world
from tests.db.test_document_access_pg import World as Rule
from tests.support import document_world

pytestmark = requires_pg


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

    def is_(self, column: str, _null: str) -> "_Read":
        return self._and(f"{self._column(column)} IS NULL")

    def or_(self, rule: str, reference_table: str | None = None) -> "_Read":
        import re

        parts = []
        for column, op, value in re.findall(r"(\w+)\.(eq|in|ilike)\.(\([^)]*\)|[^,]+)", rule):
            name = self._column(f"{reference_table}.{column}" if reference_table else column)
            parts.append({"eq": lambda: f"{name}::text = {_text(value)}", "ilike": lambda: f"{name} ILIKE {_text(value)}",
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
                return _text(self.rule.query)
            return f"ARRAY[{','.join(map(_text, v))}]::uuid[]" if isinstance(v, list) else str(v) if isinstance(v, int) else _text(v)

        call = f"public.{name}({', '.join(f'{k} => {value(k, v)}' for k, v in params.items())})"
        sql = f"SELECT {call};" if name == "rag_reader" else f"SELECT coalesce(jsonb_agg(to_jsonb(r)), '[]') FROM {call} r;"
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=json.loads(self.rule.pg.value(sql)), error=None))


@pytest.fixture(scope="module")
def database():
    with _world(False) as pg:
        rule = Rule(pg, False)
        rule.migrate()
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
