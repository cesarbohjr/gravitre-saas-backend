"""A small workspace with one shared and two restricted documents, for testing every way a document is found or opened.

The double applies the filters it is given, as PostgREST does, and fails on one it does not know. What each person may read is
stated here (READS); that the database works out exactly that is proven in tests/db/test_document_access_pg.py.
"""
from __future__ import annotations

import copy
import hashlib
import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

from app.connectors.constants import connector_environment_candidates

ORG, OTHER_ORG = "a0000000-0000-4000-8000-000000000001", "a0000000-0000-4000-8000-000000000002"
# ADMIN sees everything. FINANCE is in the department that both restricted documents belong to. OUTSIDER is a member of the
# workspace and of no department. STRANGER is an admin of another workspace.
ADMIN, FINANCE, OUTSIDER, STRANGER = (f"b0000000-0000-4000-8000-00000000000{n}" for n in "1234")
AGENT, DEPARTMENT = "c0000000-0000-4000-8000-000000000001", "c0000000-0000-4000-8000-000000000002"
SHARED, OF_AGENT, OF_DEPARTMENT = (f"d0000000-0000-4000-8000-00000000000{n}" for n in "123")
SOURCES = {SHARED: "shared", OF_AGENT: "agent's", OF_DEPARTMENT: "department's"}
QUERY = "refund policy"
READS = {(ORG, ADMIN): (OF_AGENT, OF_DEPARTMENT), (ORG, FINANCE): (OF_AGENT, OF_DEPARTMENT)}
ALL = ["agent's", "department's", "shared"]
WHO = {"an admin": (ADMIN, ALL), "somebody of the department": (FINANCE, ALL), "another member": (OUTSIDER, ["shared"]),
       "nobody": (None, ["shared"]), "a stranger": (STRANGER, ["shared"])}


def document_of(source: str) -> str:
    return source.replace("d0000000", "e0000000")


def chunk_of(source: str) -> str:
    return source.replace("d0000000", "f0000000")


def text_of(source: str) -> str:
    return f"Our {QUERY} as written in the {SOURCES[source]} document. It says what needs attention."


def found_in(value: Any) -> list[str]:
    """Which documents' text or title is anywhere in a result."""
    return sorted({name for name in SOURCES.values() if f"the {name} document" in str(value) or f"Title {name}" in str(value)})


class _Query:
    def __init__(self, world: "World", table: str) -> None:
        self.world, self.table = world, table
        self.tests: list[Any] = []
        self.op, self.payload, self.count = "select", None, None
        self.columns = "*"

    def select(self, columns: str = "*", **kw: Any) -> "_Query":
        self.columns, self.count = columns, kw.get("count")
        return self

    def insert(self, payload: Any, **_kw: Any) -> "_Query":
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload: Any, **_kw: Any) -> "_Query":
        self.op, self.payload = "update", payload
        return self

    def delete(self) -> "_Query":
        self.op = "delete"
        return self

    def _get(self, row: dict[str, Any], column: str) -> Any:
        if "." in column:
            table, column = column.split(".", 1)
            row = self._embedded(row, table)
        if column not in row:
            raise AssertionError(f"{self.table} has no column {column}")
        return row[column]

    def _embedded(self, row: dict[str, Any], table: str) -> dict[str, Any]:
        key = {"rag_sources": "source_id", "rag_documents": "document_id"}[table]
        return next(r for r in self.world.tables[table] if r["id"] == row[key])

    def _add(self, test: Any) -> "_Query":
        self.tests.append(test)
        return self

    def eq(self, column: str, value: Any) -> "_Query":
        return self._add(lambda r: str(self._get(r, column)) == str(value))

    def neq(self, column: str, value: Any) -> "_Query":
        return self._add(lambda r: str(self._get(r, column)) != str(value))

    def lt(self, column: str, value: Any) -> "_Query":
        return self._add(lambda r: str(self._get(r, column)) < str(value))

    def in_(self, column: str, values: Any) -> "_Query":
        values = [str(v) for v in values]
        return self._add(lambda r: str(self._get(r, column)) in values)

    def gte(self, column: str, value: Any) -> "_Query":
        return self._add(lambda r: str(self._get(r, column)) >= str(value))

    def is_(self, column: str, value: Any) -> "_Query":
        assert value == "null"
        return self._add(lambda r: self._get(r, column) is None)

    def filter(self, column: str, operator: str, pattern: str) -> "_Query":
        assert operator == "imatch"
        return self._add(lambda r: re.search(pattern.replace("[^[:alnum:]_]", r"\W"), str(self._get(r, column) or ""), re.I) is not None)

    def ilike(self, column: str, pattern: str) -> "_Query":
        return self._add(lambda r: self._like(r, column, pattern))

    like = ilike

    def _like(self, row: dict[str, Any], column: str, pattern: str) -> bool:
        words = [w for w in re.split(r"[%*]", pattern) if w]
        return all(w.lower() in str(self._get(row, column) or "").lower() for w in words)

    def or_(self, rule: str, reference_table: str | None = None) -> "_Query":
        parts = re.findall(r"(\w+)\.(eq|in|ilike)\.(\([^)]*\)|[^,]+)", rule)
        assert parts, rule

        def test(row: dict[str, Any]) -> bool:
            row = self._embedded(row, reference_table) if reference_table else row
            return any({"eq": lambda: str(self._get(row, c)) == v, "in": lambda: str(self._get(row, c)) in v.strip("()").split(","),
                        "ilike": lambda: self._like(row, c, v.strip('"'))}[op]() for c, op, v in parts)
        return self._add(test)

    def text_search(self, _column: str, _query: str, _options: Any = None) -> "_Query":
        return self._add(lambda r: any(w in r["content"].lower() for w in QUERY.split()))

    def order(self, *_a: Any, **_kw: Any) -> "_Query":
        return self

    limit = range = order

    def execute(self) -> SimpleNamespace:
        self.world.reads.append(self.table)
        rows = self.world.tables.setdefault(self.table, [])
        if self.op == "insert":
            new = [{"id": f"new-{len(rows)}", **r} for r in (self.payload if isinstance(self.payload, list) else [self.payload])]
            rows.extend(new)
            return SimpleNamespace(data=copy.deepcopy(new), count=len(new), error=None)
        kept = [r for r in rows if all(test(r) for test in self.tests)]
        if self.op == "update":
            for row in kept:
                row.update(self.payload)
        if self.op == "delete":
            self.world.tables[self.table] = [r for r in rows if r not in kept]
        out = []
        for row in copy.deepcopy(kept):
            for table in re.findall(r"(\w+)!inner", self.columns):
                row[table] = copy.deepcopy(self._embedded(row, table))
            out.append(row)
        return SimpleNamespace(data=out, count=len(out), error=None)


class World:
    """Use as the Supabase client."""

    def __init__(self, environment: str = "default") -> None:
        self.reads: list[str] = []
        self.reader_works = True
        self.dated_search_whole = True
        self.by_own_settings: dict[str, tuple[str, ...]] = {}  # Who it would be without the Knowledge panels.
        both = {OF_AGENT: {"agent_id": AGENT, "department_id": None}, OF_DEPARTMENT: {"agent_id": None, "department_id": DEPARTMENT}}
        common = {"org_id": ORG, "environment": environment, "created_at": "2026-12-01T00:00:00+00:00", "updated_at": "2026-12-01T00:00:00+00:00"}
        self.tables: dict[str, list[dict[str, Any]]] = {
            "rag_sources": [{**common, "id": s, "title": f"Title {n}", "name": f"Title {n}", "type": "manual", "status": "connected", "metadata": {},
                             "deleted_at": None, "access": "restricted" if s in both else "workspace", "connection_string_encrypted": None, "tables_count": 0,
                             "last_sync_at": None, **both.get(s, {"agent_id": None, "department_id": None})} for s, n in SOURCES.items()],
            "rag_documents": [{**common, "id": document_of(s), "source_id": s, "title": f"Title {n}", "external_id": None, "metadata": {}, "is_active": True, "document_changed_at": common["created_at"]}
                              for s, n in SOURCES.items()],
            "rag_chunks": [{**common, "id": chunk_of(s), "source_id": s, "document_id": document_of(s), "chunk_index": 0, "content": text_of(s)} for s in SOURCES],
            "agent_knowledge_assignments": [],
            "agents": [{"id": AGENT, "org_id": ORG, "name": "Ledger", "department": "Finance", "role": "Analyst", "status": "active", "created_by": ADMIN}],
            "departments": [{"id": DEPARTMENT, "org_id": ORG, "name": "Finance"}],
            "organization_members": [{"org_id": ORG, "user_id": u, "role": "admin" if u == ADMIN else "member"} for u in (ADMIN, FINANCE, OUTSIDER)],
            "users": [{"auth_user_id": u, "org_id": ORG, "full_name": n} for u, n in ((ADMIN, "Ada"), (FINANCE, "Fin"), (OUTSIDER, "Olu"))],
        }

    def table(self, name: str) -> _Query:
        return _Query(self, name)

    from_ = table

    def source(self, source_id: str) -> dict[str, Any]:
        return next(r for r in self.tables["rag_sources"] if r["id"] == source_id)

    def rpc(self, name: str, params: dict[str, Any] | None = None) -> SimpleNamespace:
        p = params or {}
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=getattr(self, f"_{name}")(p), error=None))

    def _restricted(self, org: str) -> list[str]:
        return sorted(r["id"] for r in self.tables["rag_sources"] if r["access"] == "restricted" and r["org_id"] == org)

    def _rag_reader(self, p: dict[str, Any]) -> dict[str, Any]:
        if not self.reader_works:
            raise RuntimeError("no answer")
        restricted = self._restricted(p["p_org_id"])
        if not restricted:
            return {"readable": [], "everything": False, "version": "none"}
        mine = READS.get((p["p_org_id"], p["p_user_id"]), ())
        return {"readable": [s for s in restricted if s in mine], "everything": (p["p_org_id"], p["p_user_id"]) == (ORG, ADMIN),
                "version": hashlib.md5(",".join(restricted).encode()).hexdigest()}

    def _rag_source_readers(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        if not p.get("p_count_panels", True):
            return [{"source_id": s, "user_id": u, "role": "member"} for s, users in self.by_own_settings.items() for u in users]
        return [{"source_id": s, "user_id": u, "role": "admin" if u == ADMIN else "member"}
                for (org, u), mine in READS.items() if org == p["p_org_id"] for s in self._restricted(org) if s in mine]

    def _rag_search(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for chunk in self.tables["rag_chunks"]:
            s = self.source(chunk["source_id"])
            if s["org_id"] != p["p_org_id"] or s["deleted_at"] or s["environment"] not in connector_environment_candidates(p["p_environment"]):
                continue
            if s["access"] != "workspace" and s["id"] not in p["p_readable_source_ids"]:
                continue
            if any(p.get(f"p_{k}") and s[k] not in (None, p[f"p_{k}"]) for k in ("department_id", "agent_id")):
                continue
            if (p.get("p_source_id") or s["id"]) != s["id"] or (p.get("p_document_id") or chunk["document_id"]) != chunk["document_id"]:
                continue
            out.append({"chunk_id": chunk["id"], "content": chunk["content"], "source_id": s["id"], "document_id": chunk["document_id"], "chunk_index": 0,
                        "score": 0.9, "source_title": s["title"], "document_title": s["title"]})
        return out

    def _rag_search_since(self, p: dict[str, Any]) -> dict[str, Any]:
        since = {d["id"] for d in self.tables["rag_documents"] if d["document_changed_at"] >= p["p_since"]}
        return {"rows": [found for found in self._rag_search(p) if found["document_id"] in since], "complete": self.dated_search_whole}

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            return lambda _p: []  # Any other database function: nothing.
        raise AttributeError(name)


def give_many(world: World, monkeypatch: Any, user: str, how_many: int = 180) -> None:
    """More restricted sources for this person, of another agent, all listed before the two that have documents."""
    more = [f"00000000-0000-4000-8000-{n:012d}" for n in range(how_many)]
    world.tables["rag_sources"] += [{**world.source(OF_AGENT), "id": i, "title": f"More {i}", "name": f"More {i}", "agent_id": OUTSIDER} for i in more]
    monkeypatch.setitem(READS, (ORG, user), (*more, *READS.get((ORG, user), ())))


class Cache:
    """One cache for the whole test, as the shared cache is for every person of a workspace."""

    def __init__(self):
        self.kept = {}

    def get_sync(self, namespace, *parts):
        return self.kept.get((namespace, *parts))

    def set_sync(self, namespace, value, _ttl, *parts):
        self.kept[(namespace, *parts)] = value

    async def record_hit(self, *_a):
        return None

    record_miss = record_event = record_hit


def connect(monkeypatch: Any, *, fallback: bool = False, environment: str = "default") -> World:
    """The real search services over this workspace. fallback: the query can't be embedded, so passages are found by their words."""
    from app.config import get_settings
    from app.rag import retrieval
    from app.rag.embedding import EmbeddingDimensionMismatchError
    from app.services import agent_memory_service, assistant_tools, rag_service, unified_retrieval_service
    from app.workflows import repository

    world, cache = World(environment), Cache()

    def refused(*_a: Any, **_k: Any) -> Any:
        raise ValueError("no network in these tests")

    def embed(*_a: Any, **_k: Any) -> Any:
        if fallback:
            raise EmbeddingDimensionMismatchError("1024 is not 1536")
        return [0.1], "openai"

    monkeypatch.setattr("app.services.real_token_counter._get_encoding", lambda _name: None)  # It would be downloaded.
    # A client an earlier test left behind would try its absent server four times, for seconds, inside the limits tested here.
    monkeypatch.setattr("socket.create_connection", refused)
    for module in (rag_service, repository, assistant_tools):
        monkeypatch.setattr(module, "get_supabase_client", lambda *_a, **_k: world)
    monkeypatch.setattr(retrieval, "create_client", lambda *_a, **_k: world)
    monkeypatch.setattr(rag_service, "embed_with_failover", embed)
    monkeypatch.setattr(agent_memory_service, "get_embedding", lambda *_a, **_k: [0.1])
    monkeypatch.setattr(rag_service, "get_cache_service", lambda *_a, **_k: cache)
    monkeypatch.setattr(rag_service, "get_org_learning_profile_service",
                        lambda *_a: SimpleNamespace(current_private_outcome_opt_in=AsyncMock(return_value=None)))
    monkeypatch.setattr(rag_service, "record_retrieval_outcomes", AsyncMock())
    monkeypatch.setattr(rag_service, "get_model_router", lambda *_a, **_k: SimpleNamespace(complete=AsyncMock(side_effect=RuntimeError("no model here"))))
    monkeypatch.setattr(rag_service, "rerank_rows", lambda _q, rows, top_k, settings=None: (rows[:top_k], "none"))
    rag = rag_service.RAGService()
    monkeypatch.setattr(rag_service, "get_rag_service", lambda *_a, **_k: rag)
    unified = unified_retrieval_service.UnifiedRetrievalService(get_settings(), rag_service=rag)
    monkeypatch.setattr(unified_retrieval_service, "get_unified_retrieval_service", lambda *_a, **_k: unified)
    world.fallback, world.cache, world.rag, world.unified, world.settings = fallback, cache, rag, unified, get_settings()
    return world


PEOPLE = [who for who in WHO if who not in ("nobody", "a stranger")]  # These are turned away before any route.


def serve(world: Any, monkeypatch: Any, *modules: Any) -> Any:
    """The world behind its real routes: world.call(user, method, path)."""
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from app.auth.dependencies import get_current_user, get_org_context, require_admin
    from app.db import get_supabase
    from app.services.rag_service import get_rag_service

    app = FastAPI()
    for module in modules:
        app.include_router(module.router)
        for name, value in (("shared_service_client", lambda *_a, **_k: world), ("get_rag_service", lambda *_a, **_k: world.rag),
                            ("get_unified_retrieval_service", lambda *_a, **_k: world.unified)):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, value)
    who = {}

    def admin() -> tuple[dict[str, Any], str]:
        if who["is"] != ADMIN:
            raise HTTPException(403, "Admin role required")
        return {"user_id": who["is"]}, ORG

    app.dependency_overrides.update({get_current_user: lambda: {"user_id": who["is"]}, get_org_context: lambda: ORG, require_admin: admin,
                                     get_rag_service: lambda: world.rag, get_supabase: lambda: world})
    client = TestClient(app)

    def call(user: str, method: str, path: str, **kw: Any) -> Any:
        who["is"] = user
        return client.request(method, path, **kw)

    world.call = call
    return world
