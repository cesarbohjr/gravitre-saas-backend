"""A finished sync has read its pages. The history says how many of them can't be found yet."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import knowledge_sync_service as service
from app.services.source_lifecycle import SOURCE_DELETED_ERROR_CODE

ORG = "org"


class _Table:
    def __init__(self, db, name):
        self.db, self.name, self.tests, self.window = db, name, [], None

    def select(self, _columns):
        return self

    def eq(self, column, value):
        self.tests.append(lambda r: r[column] == value)
        return self

    def in_(self, column, values):
        self.tests.append(lambda r: r[column] in values)
        return self

    def gte(self, column, value):
        self.tests.append(lambda r: r[column] >= value)
        return self

    def order(self, column, desc=False):
        self.sort = (column, desc) if desc else getattr(self, "sort", None)
        return self

    def limit(self, most):
        self.window = (0, most)
        return self

    def range(self, start, end):
        self.window = (start, end + 1)
        return self

    def execute(self):
        self.db.reads.append(self.name)
        if self.name in self.db.broken:
            raise RuntimeError("no answer")
        rows = [r for r in self.db.rows[self.name] if all(t(r) for t in self.tests)]
        if getattr(self, "sort", None):
            rows.sort(key=lambda r: r[self.sort[0]], reverse=True)
        return SimpleNamespace(data=[dict(r) for r in (rows[slice(*self.window)] if self.window else rows)])


class _Db:
    def __init__(self):
        self.reads, self.broken = [], set()
        self.rows = {
            "connectors": [{"id": c, "org_id": ORG, "type": "notion", "config": {"notion_rag_source_id": s}} for c, s in (("c1", "s1"), ("c2", "s2"))],
            "knowledge_sync_jobs": [], "rag_ingest_jobs": [],
        }

    def table(self, name):
        return _Table(self, name)

    def sync(self, name, at, *, connector="c1", status="completed", queued=2, errors=None):
        self.rows["knowledge_sync_jobs"].append({"id": name, "org_id": ORG, "connector_id": connector, "status": status, "created_at": at, "ingest_jobs_queued": queued, "page_errors": errors})

    def page(self, status, at, *, source="s1", org=ORG, error=None):
        self.rows["rag_ingest_jobs"].append({"id": str(len(self.rows["rag_ingest_jobs"])), "org_id": org, "source_id": source, "status": status, "error_code": error, "created_at": at})

    def history(self, **kw):
        return {j["id"]: j for j in service.list_recent_sync_jobs(self, ORG, **kw)}


@pytest.fixture
def db():
    return _Db()


def test_each_sync_has_its_own_pages(db):
    db.sync("old", "2026-12-01T10:00")
    db.page("failed", "2026-12-01T10:01")
    db.page("completed", "2026-12-01T10:01")
    db.sync("new", "2026-12-02T10:00", queued=3)
    db.page("queued", "2026-12-02T10:01")
    db.page("running", "2026-12-02T10:01")
    db.page("completed", "2026-12-02T10:01")
    db.sync("other", "2026-12-01T09:00", connector="c2", queued=1)
    db.page("completed", "2026-12-01T09:01", source="s2")
    db.page("failed", "2026-12-02T10:01", org="another")
    got = db.history()
    assert got["old"]["indexing"] == {"waiting": 0, "running": 0, "failed": 1}
    assert got["new"]["indexing"] == {"waiting": 2, "running": 1, "failed": 0}
    assert got["other"]["indexing"] == {"waiting": 0, "running": 0, "failed": 0}


def test_a_page_removed_from_its_source_isnt_a_failure(db):
    db.sync("a", "2026-12-01T10:00")
    db.page("failed", "2026-12-01T10:01", error=SOURCE_DELETED_ERROR_CODE)
    assert db.history()["a"]["indexing"] == {"waiting": 0, "running": 0, "failed": 0}


def test_pages_of_a_sync_still_running_or_failed_arent_given_to_the_one_before(db):
    db.sync("before", "2026-12-01T10:00")
    db.sync("now", "2026-12-02T10:00", status="running", queued=0)
    db.page("queued", "2026-12-02T10:01")
    got = db.history()
    assert got["before"]["indexing"] == {"waiting": 0, "running": 0, "failed": 0} and got["now"]["indexing"] is None


def test_what_isnt_known_isnt_called_indexed(db):
    db.sync("a", "2026-12-01T10:00", errors=["page 1: no answer"])
    db.broken = {"rag_ingest_jobs"}
    got = db.history()["a"]
    assert got["indexing"] is None and got["read_problems"] == 1 and "page_errors" not in got
    db.broken = set()
    db.rows["connectors"][0]["config"] = {}
    assert db.history()["a"]["indexing"] is None


def test_too_many_to_count_isnt_known_and_a_long_list_is_counted_whole(db):
    db.sync("a", "2026-12-01T10:00", queued=9999)
    for _ in range(2500):
        db.page("queued", "2026-12-01T10:01")
    assert db.history()["a"]["indexing"] == {"waiting": 2500, "running": 0, "failed": 0}
    for _ in range(8000):
        db.page("queued", "2026-12-01T10:01")
    assert db.history()["a"]["indexing"] is None


def test_nothing_more_is_read_when_no_sync_queued_a_page(db):
    db.sync("a", "2026-12-01T10:00", queued=0)
    assert db.history()["a"]["indexing"] is None
    assert db.reads == ["knowledge_sync_jobs"]
