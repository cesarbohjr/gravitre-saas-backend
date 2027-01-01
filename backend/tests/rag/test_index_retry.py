"""A page that can't be indexed while the embedding service is down is indexed when it is back, and never over a newer one."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.rag import ingest, worker
from app.rag.embedding import EmbeddingUnavailableError

PERSON = "0a2b7a4e-55a8-4f6c-9c29-6f3f2a5f0001"
SETTINGS = SimpleNamespace(embedding_model="m", openai_embedding_dimension=3, rag_ingest_checksum_skip_enabled=False)


class _Db:
    """Answers each read from ``newer`` and keeps what is written."""

    def __init__(self, newer: bool = False) -> None:
        self.newer, self.wrote, self.op = newer, [], ""

    def table(self, _name: str) -> _Db:
        self.op, self.gt_asked = "select", False
        return self

    def update(self, row: dict[str, Any]) -> _Db:
        self.wrote.append(row)
        return self

    def insert(self, row: dict[str, Any]) -> _Db:
        self.wrote.append(row)
        return self

    def select(self, *_a: Any) -> _Db:
        return self

    def gt(self, *_a: Any) -> _Db:
        self.gt_asked = True
        return self

    eq = neq = limit = select

    def execute(self) -> SimpleNamespace:
        return SimpleNamespace(data=[{"id": "1", "created_at": "2027"}] if not self.gt_asked or self.newer else [])


@pytest.fixture
def ends(monkeypatch):
    """Each way a job ended: (status, error code)."""
    seen: list[tuple[str, str | None]] = []
    monkeypatch.setattr(worker, "finalize_ingest_job", lambda _c, **k: seen.append((k["status"], k.get("error_code"))))
    monkeypatch.setattr(worker, "write_audit_event", lambda *_a, **_k: None)
    monkeypatch.setattr(worker, "_heartbeat_job", lambda *_a: None)
    monkeypatch.setattr(worker, "enrichment_enabled", lambda _s: False)
    monkeypatch.setattr(worker, "upsert_document", lambda *_a, **_k: {"id": "d"})
    monkeypatch.setattr(worker, "cleanup_document_version", lambda *_a: None)
    return seen


def _job(tries: int = 0) -> dict[str, Any]:
    return {"id": "j", "org_id": "o", "source_id": "s", "external_id": "e", "worker_id": "w",
            "request_payload": {"chunks": ["text"], **({"_tries": tries} if tries else {})}}


def _embedding_fails(monkeypatch, error: Exception) -> None:
    def fail(*_a: Any, **_k: Any) -> int:
        raise error

    monkeypatch.setattr(worker, "replace_chunks_and_embeddings", fail)


@pytest.mark.parametrize("error, tries, ended, kept", [
    (EmbeddingUnavailableError("down"), 0, [], 1),
    (EmbeddingUnavailableError("down"), 10, [], 11),
    (EmbeddingUnavailableError("down"), 11, [("failed", "embedding_unavailable")], None),
    (ValueError("too long"), 0, [("failed", "validation")], None),
])
def test_only_an_outage_is_tried_again_and_not_for_ever(monkeypatch, ends, error, tries, ended, kept):
    _embedding_fails(monkeypatch, error)
    db = _Db()
    worker.process_job(SETTINGS, db, _job(tries))
    assert ends == ended
    assert [row["request_payload"] for row in db.wrote] == ([{"chunks": ["text"], "_tries": kept}] if kept else [])


def test_a_waiting_page_never_replaces_the_newer_one(monkeypatch, ends):
    _embedding_fails(monkeypatch, AssertionError("indexed"))
    worker.process_job(SETTINGS, _Db(newer=True), _job(tries=2))
    assert ends == [("completed", None)]


def test_nor_one_that_came_while_it_was_indexed(monkeypatch, ends):
    dropped: list[str] = []
    answers = iter([False, True])
    monkeypatch.setattr(worker, "_a_newer_one_came", lambda *_a: next(answers))
    monkeypatch.setattr(worker, "replace_chunks_and_embeddings", lambda *_a, **_k: 1)
    monkeypatch.setattr(worker, "_discard_if_source_deleted", lambda *_a: False)
    monkeypatch.setattr(worker, "cleanup_document_version", lambda _c, _o, doc: dropped.append(doc))
    monkeypatch.setattr(worker, "activate_document_version", lambda *_a: pytest.fail("the older one was put in place"))
    worker.process_job(SETTINGS, _Db(), _job(tries=2))
    assert (ends, dropped) == ([("completed", None)], ["d"])


@pytest.mark.parametrize("who, saved", [("system", None), ("", None), (PERSON, PERSON)])
def test_what_the_scheduler_starts_is_saved_without_a_person(who, saved):
    db = _Db()
    ingest.create_ingest_job(db, "o", "s", "e", who)
    ingest.create_source(db, "o", "t", "hubspot", None, who)
    assert [row["created_by"] for row in db.wrote] == [saved, saved]
