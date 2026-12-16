"""task_state reads and read-modify-writes both leave the event loop.

The read-modify-write runs on one worker thread under a per-conversation
lock, so nothing can interleave between its read and its write.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from app.services.conversation_state_service import ConversationStateService


class _Query:
    def __init__(self, db: "_Db", op: str, payload=None) -> None:
        self.db, self.op, self.payload = db, op, payload

    def select(self, *_a, **_k):
        return self

    def update(self, payload):
        return _Query(self.db, "update", payload)

    def eq(self, *_a, **_k):
        return self

    def filter(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    def execute(self):
        self.db.threads.append((self.op, threading.current_thread()))
        if self.op == "update":
            self.db.state = self.payload["task_state"]
            return SimpleNamespace(data=[{}])
        return SimpleNamespace(data=[{"task_state": self.db.state}])


class _Db:
    def __init__(self) -> None:
        self.state = {"clarified_params": {"a": 1}}
        self.threads: list[tuple[str, threading.Thread]] = []

    def table(self, _name):
        return _Query(self, "select")


@pytest.mark.asyncio
async def test_plain_read_runs_off_the_event_loop(mock_settings):
    db = _Db()
    state = await ConversationStateService(mock_settings).get_task_state("c1", "o1", client=db)
    assert state["clarified_params"] == {"a": 1}
    assert db.threads[0][0] == "select"
    assert db.threads[0][1] is not threading.current_thread()


@pytest.mark.asyncio
async def test_merge_reads_and_writes_off_the_loop_on_one_thread(mock_settings):
    db = _Db()
    svc = ConversationStateService(mock_settings)
    await svc.update_task_state("c1", "o1", {"clarified_params": {"b": 2}}, client=db)
    loop_thread = threading.current_thread()
    assert [op for op, _ in db.threads] == ["select", "update"]
    (_, read_thread), (_, write_thread) = db.threads
    assert read_thread is write_thread
    assert read_thread is not loop_thread
    assert db.state["clarified_params"] == {"a": 1, "b": 2}
    await svc.get_task_state("c1", "o1", client=db)
    assert db.threads[-1][1] is not loop_thread


@pytest.mark.asyncio
async def test_revision_conflict_reloads_and_preserves_other_replica_patch(mock_settings):
    class RacingQuery(_Query):
        def update(self, payload):
            return RacingQuery(self.db, "update", payload)

        def execute(self):
            if self.op == "update" and not self.db.conflicted:
                self.db.conflicted = True
                self.db.state = {**self.db.state, "task_revision": 7, "other_replica": "preserved"}
                return SimpleNamespace(data=[])
            return super().execute()

    class RacingDb(_Db):
        conflicted = False
        def table(self, _name):
            return RacingQuery(self, "select")

    db = RacingDb()
    await ConversationStateService(mock_settings).update_task_state("c1", "o1", {"clarified_params": {"b": 2}}, client=db)
    assert db.state["other_replica"] == "preserved"
    assert db.state["task_revision"] == 8
    assert db.state["clarified_params"] == {"a": 1, "b": 2}


@pytest.mark.asyncio
@pytest.mark.parametrize("race", ["unrelated", "draft", "plan", "ambiguous", "before_read"])
async def test_claim_fences_concurrent_authority(mock_settings, race):
    from copy import deepcopy
    from tests.services.fake_supabase_db import FakeSupabaseDB, _Query as Query

    pending = {"status": "awaiting_confirm", "actor_id": "u1", "params": {"args": {"name": "first"}}}

    class RacingQuery(Query):
        def execute(self):
            if self._op == "update" and not self._db.raced:
                self._db.raced = True
                state = self._db.tables["conversations"][0]["task_state"]
                if race == "ambiguous":
                    super().execute()
                    raise ConnectionError("ack lost")
                if race == "draft":
                    state["pending_task"] = {**pending, "params": {"args": {"name": "changed"}}}
                if race == "plan":
                    state["execution_plan"] = {"terminal_status": "cancelled"}
                state.update(task_revision=9, topic="committed")
            return super().execute()

    class RacingDB(FakeSupabaseDB):
        raced = False
        def table(self, name):
            return RacingQuery(self, name)

    db = RacingDB()
    db.tables["conversations"] = [
        {"id": "c1", "org_id": "o1", "task_state": {"task_revision": 8, "pending_task": deepcopy(pending)}},
        {"id": "c1", "org_id": "other", "task_state": {"task_revision": 1}},
    ]
    if race == "before_read":
        db.tables["conversations"][0]["task_state"]["pending_task"]["params"] = {"args": {"name": "changed"}}
    claimed = await ConversationStateService(mock_settings).compare_and_set_pending_status(
        "c1", "o1", expected_status="awaiting_confirm", actor_id="u1",
        expected_pending=pending, client=db,
        updates={"pending_task": {**pending, "status": "executing", "execution_claim_id": "claim"}},
    )
    stored = db.tables["conversations"][0]["task_state"]
    assert claimed is (race == "unrelated")
    assert db.tables["conversations"][1]["task_state"] == {"task_revision": 1}
    if race == "unrelated":
        assert stored["topic"] == "committed" and stored["task_revision"] == 10
        assert stored["pending_task"]["execution_claim_id"] == "claim"
    elif race == "ambiguous":
        assert len(db.writes) == 1 and stored["pending_task"]["execution_claim_id"] == "claim"
    else:
        assert stored["pending_task"]["status"] == "awaiting_confirm"


def test_sync_writer_retries_conflict(mock_settings):
    from tests.services.fake_supabase_db import FakeSupabaseDB, _Query as Query

    class RaceQuery(Query):
        def execute(self):
            if self._op == "update" and not self._db.raced:
                self._db.raced = True
                self._db.tables["conversations"][0]["task_state"].update(task_revision=9, topic="new")
            return super().execute()

    class DB(FakeSupabaseDB):
        raced = False
        def table(self, name):
            return RaceQuery(self, name)

    db = DB()
    db.tables["conversations"] = [{"id": "c1", "org_id": "o1", "task_state": {"task_revision": 8}}]
    assert ConversationStateService(mock_settings).apply_task_state_change_sync(
        "c1", "o1", lambda state: state.update(preferred_connector="gmail"), client=db,
    )
    stored = db.tables["conversations"][0]["task_state"]
    assert (stored["topic"], stored["task_revision"], stored["preferred_connector"]) == ("new", 10, "gmail")
