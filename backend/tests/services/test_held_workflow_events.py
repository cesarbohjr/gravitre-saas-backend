"""An event that meets a busy workflow is saved, starts once in its turn, and a start whose answer is lost isn't repeated."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

import app.services.event_triggered_runs as etr
import app.services.held_workflow_events as held_events
from app.schedulers import held_events_scheduler

ON = SimpleNamespace(workflow_held_events_interval_seconds=15)
OFF = SimpleNamespace(workflow_held_events_interval_seconds=0)


class _Refused(Exception):
    def __init__(self, code: str, words: str = "") -> None:
        super().__init__(words)
        self.code = code


BUSY = _Refused("23505", f'violates unique constraint "{etr.ONE_OPEN_RUN_INDEX}"')
EXISTS = _Refused("23505", 'duplicate key value violates unique constraint "workflow_runs_pkey"')


class _Db:
    """The few calls these paths make, over lists of rows."""

    def __init__(self, **tables: list[dict[str, Any]]) -> None:
        self.tables = {"workflow_held_events": [], "webhook_event_receipts": [], "workflow_runs": [], "audit_events": [],
                       "workflow_defs": [{"id": "w", "org_id": "o", "status": "active", "definition": {"steps": [{"id": "s"}]}, "created_by": "maker"}],
                       "organization_members": [{"org_id": "o", "user_id": "admin", "role": "admin"}, {"org_id": "o", "user_id": "maker", "role": "member"}], **tables}
        self.fail: dict[tuple[str, str], Exception] = {}
        self.keep_failed_insert = False

    def table(self, name: str) -> _Query:
        return _Query(self, name)


class _Query:
    def __init__(self, db: _Db, table: str) -> None:
        self.db, self.name, self.op, self.tests, self.values = db, table, "select", [], None

    def select(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def _do(self, op: str, values: Any = None) -> _Query:
        self.op, self.values = op, values
        return self

    def insert(self, row: Any) -> _Query:
        return self._do("insert", row)

    def update(self, values: Any) -> _Query:
        return self._do("update", values)

    def upsert(self, row: Any, **_k: Any) -> _Query:
        return self._do("upsert", row)

    def delete(self) -> _Query:
        return self._do("delete")

    def eq(self, key: str, value: Any) -> _Query:
        read = (lambda r: (r.get("parameters") or {}).get(key.split("->>")[1])) if "->>" in key else (lambda r: r.get(key))
        self.tests.append(lambda r: read(r) == value)
        return self

    def in_(self, key: str, values: list[Any]) -> _Query:
        self.tests.append(lambda r: r.get(key) in values)
        return self

    def lt(self, key: str, value: str) -> _Query:
        self.tests.append(lambda r: str(r.get(key) or "") < value)
        return self

    def order(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def limit(self, _n: int) -> _Query:
        return self

    def execute(self) -> SimpleNamespace:
        failure = self.db.fail.get((self.name, self.op))
        rows = self.db.tables.setdefault(self.name, [])
        if failure and not (self.op == "insert" and self.db.keep_failed_insert):
            raise failure
        if self.op == "insert":
            if any(r.get("id") == self.values.get("id") for r in rows):
                raise _Refused("23505", "duplicate key value violates unique constraint")
            rows.append({"status": "waiting", "attempts": 0, "claimed_at": None, **self.values})
            if failure:
                raise failure
            return SimpleNamespace(data=[rows[-1]])
        if self.op == "upsert":
            if any(all(r[k] == v for k, v in self.values.items()) for r in rows):
                return SimpleNamespace(data=[])
            rows.append(self.values)
            return SimpleNamespace(data=[self.values])
        hits = [r for r in rows if all(test(r) for test in self.tests)]
        for row in hits:
            if self.op == "update":
                row.update(self.values)
            if self.op == "delete":
                rows.remove(row)
        return SimpleNamespace(data=hits)


def _receive(db: _Db, settings: Any = ON, event_id: str | None = "e1") -> dict[str, Any]:
    return asyncio.run(etr.start_event_triggered_run(
        settings, db, org_id="o", workflow_id="w", definition={}, parameters={"ticket": 7}, actor_id="admin",
        trigger_type="webhook", source="t", provider_event_id=event_id))


def _answers(monkeypatch: pytest.MonkeyPatch, *answers: Any) -> list[dict[str, Any]]:
    """What starting a run answers, in turn."""
    asked: list[dict[str, Any]] = []
    turns = iter(answers)

    async def start(_settings: Any, _client: Any, *, progress: dict[str, bool] | None = None, **asked_for: Any) -> dict[str, Any]:
        asked.append(asked_for)
        answer = next(turns)
        if isinstance(answer, Exception):
            if progress is not None:
                progress["run_write_attempted"] = True
            raise answer
        return answer

    monkeypatch.setattr(etr, "_start_event_triggered_run", start)
    return asked


def _claimed(db: _Db, **more: Any) -> dict[str, Any]:
    row = {"id": "h", "org_id": "o", "workflow_id": "w", "environment": "production", "trigger_type": "webhook", "source": "t", "event_id": "e1",
           "actor_id": "admin", "parameters": {"ticket": 7}, "status": "starting", "attempts": 1, "claimed_at": "2026-01-01T00:00:00+00:00", **more}
    db.tables["workflow_held_events"].append(row)
    return dict(row)


def _held(db: _Db) -> list[dict[str, Any]]:
    return db.tables["workflow_held_events"]


@pytest.fixture
def said(monkeypatch):
    told: list[tuple[str, str]] = []
    monkeypatch.setattr("app.workflows.repository.write_audit_event", lambda _c, **t: told.append((t["action"], t["metadata"]["reason"])))
    return told


@pytest.mark.parametrize("event_id", ["e1", None])
def test_a_busy_workflows_event_is_saved_and_not_asked_for_again(monkeypatch, event_id):
    db = _Db()
    asked = _answers(monkeypatch, BUSY)
    assert _receive(db, event_id=event_id) == {"workflow_id": "w", "status": "waiting", "reason": "workflow_busy"}
    saved = _held(db)[0]
    assert (saved["parameters"], saved["event_id"], saved["actor_id"], saved["environment"]) == ({"ticket": 7}, event_id, "admin", "production")
    assert saved["id"] == asked[0]["event_run_id"], "its run must have the id it was saved under"
    if event_id:
        assert _receive(db)["reason"] == "duplicate_event"
        assert len(_held(db)) == 1


def test_an_event_waits_behind_the_ones_that_came_first(monkeypatch):
    db = _Db()
    asked = _answers(monkeypatch, BUSY)
    _receive(db)
    assert _receive(db, event_id="e2")["status"] == "waiting"
    assert [r["event_id"] for r in _held(db)] == ["e1", "e2"] and len(asked) == 1


def test_an_events_run_id_is_its_own():
    same = etr.event_run_id("o", "w", "webhook", "e1")
    assert same == etr.event_run_id("o", "w", "webhook", "e1")
    others = [etr.event_run_id(*of) for of in (("p", "w", "webhook", "e1"), ("o", "v", "webhook", "e1"), ("o", "w", "hubspot", "e1"),
                                              ("o", "w", "webhook", "e2"), ("o", "w", "webhook", None), ("o", "w", "webhook", None))]
    assert len({same, *others}) == 7


@pytest.mark.parametrize("settings, failure", [(OFF, None), (ON, _Refused("PGRST205", "no such table"))])
def test_where_events_cannot_be_held_the_sender_is_asked_again(monkeypatch, settings, failure):
    db = _Db()
    if failure:
        db.fail = {("workflow_held_events", "insert"): failure, ("workflow_held_events", "select"): failure}
    _answers(monkeypatch, BUSY)
    assert _receive(db, settings)["retryable"] is True and db.tables["webhook_event_receipts"] == []


@pytest.mark.parametrize("lost", [TimeoutError(), _Refused("504", "<html>")])  # A gateway's status isn't the database's answer.
@pytest.mark.parametrize("written", [True, False])
def test_a_save_whose_answer_is_lost_never_gives_two(monkeypatch, lost, written):
    db = _Db()
    db.fail[("workflow_held_events", "insert")] = lost
    db.keep_failed_insert = written
    _answers(monkeypatch, BUSY, BUSY)
    first = _receive(db)
    db.fail.clear()
    if written:
        assert first["status"] == "waiting"
    else:
        assert first["retryable"] is True
        assert _receive(db)["status"] == "waiting"
    assert _receive(db)["reason"] == "duplicate_event"
    assert len(_held(db)) == 1


def test_a_saved_event_whose_receipt_was_dropped_is_still_a_repeat(monkeypatch):
    db = _Db()
    _answers(monkeypatch, BUSY)
    _receive(db)
    db.tables["webhook_event_receipts"].clear()
    _held(db)[0]["status"] = "started"
    assert _receive(db)["reason"] == "duplicate_event"


def test_an_unread_line_starts_nothing_out_of_turn(monkeypatch):
    db = _Db()
    db.fail[("workflow_held_events", "select")] = TimeoutError()
    asked = _answers(monkeypatch)
    assert _receive(db)["retryable"] is True and asked == [] and db.tables["webhook_event_receipts"] == []


def test_without_an_id_a_save_that_cannot_be_confirmed_is_not_asked_for_again(monkeypatch):
    db = _Db()
    db.fail[("workflow_held_events", "insert")] = TimeoutError()
    _answers(monkeypatch, BUSY)
    assert _receive(db, event_id=None) == {"workflow_id": "w", "status": "failed", "reason": "event_save_unconfirmed"}


def test_a_start_whose_answer_was_lost_is_kept_for_its_turn(monkeypatch):
    db = _Db()
    asked = _answers(monkeypatch, TimeoutError())
    assert _receive(db) == {"workflow_id": "w", "status": "waiting", "reason": "start_unconfirmed"}
    assert _held(db)[0]["id"] == asked[0]["event_run_id"]


@pytest.mark.parametrize("settings", [ON, OFF])
def test_a_start_and_a_save_that_both_fail_are_asked_for_again(monkeypatch, settings):
    db = _Db()
    db.fail[("workflow_held_events", "insert")] = TimeoutError()
    _answers(monkeypatch, TimeoutError(), {"run_id": "r", "status": "completed"})
    assert _receive(db, settings) == {"workflow_id": "w", "status": "failed", "reason": "start_unconfirmed", "retryable": True}
    db.fail.clear()
    assert _receive(db, settings)["run_id"] == "r"


def test_an_event_that_already_has_a_run_is_a_repeat(monkeypatch):
    _answers(monkeypatch, EXISTS)
    assert _receive(_Db())["reason"] == "duplicate_event"


def test_a_held_event_starts_with_its_own_content_and_id(monkeypatch):
    db = _Db()
    asked = _answers(monkeypatch, {"run_id": "h", "status": "pending_approval"})
    asyncio.run(held_events.start_held(ON, db, _claimed(db)))
    assert (asked[0]["parameters"], asked[0]["actor_id"], asked[0]["event_run_id"]) == ({"ticket": 7}, "admin", "h")
    assert (_held(db)[0]["status"], _held(db)[0]["parameters"]) == ("started", None)


@pytest.mark.parametrize("change, reason", [
    ({"workflow_defs": [{"id": "w", "org_id": "o", "status": "paused"}]}, "workflow_not_active"),
    ({"workflow_defs": [{"id": "w", "org_id": "another", "status": "active"}]}, "workflow_not_active"),
    ({"organization_members": []}, "no_accountable_member"),
])
def test_what_changed_while_it_waited_is_checked_again(monkeypatch, said, change, reason):
    db = _Db(**change)
    asked = _answers(monkeypatch)
    asyncio.run(held_events.start_held(ON, db, _claimed(db)))
    row = _held(db)[0]
    assert (row["status"], row["reason"], row["parameters"], asked) == ("not_started", reason, None, [])
    assert said == [("workflow.event.not_started", reason)], "nobody could find out that it never started"


def test_an_event_refused_as_it_comes_in_is_recorded_with_its_reason(monkeypatch, said):
    db = _Db()
    _answers(monkeypatch, {"status": "refused", "reason": "loop_list_missing", "error": "No list"})
    assert _receive(db)["error"] == "No list" and said == [("workflow.event.not_started", "loop_list_missing")] and not _held(db)


def test_someone_who_left_is_not_who_the_run_is_attributed_to(monkeypatch):
    db = _Db(organization_members=[{"org_id": "o", "user_id": "maker", "role": "member"}])
    asked = _answers(monkeypatch, {"run_id": "r"})
    asyncio.run(held_events.start_held(ON, db, _claimed(db)))
    assert asked[0]["actor_id"] == "maker"


@pytest.mark.parametrize("answer, tries, status, tries_after, reason", [
    (BUSY, 1, "waiting", 0, None),  # Another run got there first: not one of its tries.
    (EXISTS, 1, "started", 1, None),
    ({"status": "failed", "reason": "policy_unavailable", "retryable": True}, 1, "waiting", 1, "policy_unavailable"),
    ({"status": "skipped", "reason": "plan_required"}, 1, "waiting", 1, "plan_required"),
    ({"status": "skipped", "reason": "{'active_run_id': 'x'}"}, 1, "waiting", 1, "could_not_start"),
    (TimeoutError(), 1, "waiting", 1, "could_not_start"),
    (_Refused("23514"), 5, "not_started", 5, "could_not_start"),
    ({"status": "skipped", "reason": "published_version_empty"}, 1, "not_started", 1, "published_version_empty"),
    ({"status": "blocked", "reason": "Steps like X aren't allowed"}, 1, "not_started", 1, "policy_denied"),
    ({"status": "refused", "reason": "loop_list_too_long"}, 1, "not_started", 1, "loop_list_too_long"),  # The same list would be refused again.
])
def test_each_answer_leaves_the_event_where_it_belongs(monkeypatch, said, answer, tries, status, tries_after, reason):
    db = _Db()
    _answers(monkeypatch, answer)
    asyncio.run(held_events.start_held(ON, db, _claimed(db, attempts=tries)))
    row = _held(db)[0]
    assert (row["status"], row["attempts"], row.get("reason")) == (status, tries_after, reason)
    assert (row["parameters"] is None) == (status != "waiting")


@pytest.mark.parametrize("status", ["active", "paused"])
def test_a_run_that_was_written_after_all_is_never_called_not_started(monkeypatch, said, status):
    db = _Db(workflow_runs=[{"id": "h", "org_id": "o"}], workflow_defs=[{"id": "w", "org_id": "o", "status": status}])
    _answers(monkeypatch, TimeoutError())
    asyncio.run(held_events.start_held(ON, db, _claimed(db, attempts=5)))
    assert _held(db)[0]["status"] == "started" and said == []


def test_starts_that_never_reported_back_are_moved_on_one_by_one(monkeypatch):
    db = _Db(workflow_runs=[{"id": "h", "org_id": "o"}])
    _claimed(db, id="cannot be settled")
    _claimed(db)
    _claimed(db, id="never written")
    _claimed(db, id="just now", claimed_at="2999-01-01T00:00:00+00:00")
    again = held_events._again

    def one_fails(client: Any, held: dict[str, Any], reason: str) -> None:
        if held["id"] == "cannot be settled":
            raise RuntimeError
        again(client, held, reason)

    monkeypatch.setattr(held_events, "_again", one_fails)
    assert held_events.settle_unanswered(db) == 3
    assert [r["status"] for r in _held(db)] == ["starting", "started", "waiting", "starting"]


def test_a_later_claim_is_not_settled_by_an_earlier_one():
    db = _Db()
    earlier = _claimed(db)
    db.tables["workflow_held_events"][0]["claimed_at"] = "2026-01-02T00:00:00+00:00"
    held_events._settle(db, earlier, "started", run_id="r")
    assert db.tables["workflow_held_events"][0]["status"] == "starting"


def test_a_failed_settle_does_not_stop_the_starts(monkeypatch):
    started: list[Any] = []

    def broken(_client: Any) -> int:
        raise RuntimeError

    async def start(_settings: Any, _client: Any, held: Any) -> None:
        started.append(held)
        raise RuntimeError

    monkeypatch.setattr(held_events_scheduler, "settle_unanswered", broken)
    monkeypatch.setattr(held_events_scheduler, "claim_next", lambda _c, _n: [{"id": 1}])
    monkeypatch.setattr(held_events_scheduler, "start_held", start)

    async def run() -> None:
        running: set[asyncio.Task] = set()
        await held_events_scheduler.tick(ON, None, running)
        await asyncio.gather(*running)

    asyncio.run(run())
    assert started == [{"id": 1}]


def test_without_the_table_the_page_is_told_nothing_waits():
    from datetime import datetime

    db = _Db()
    db.fail[("workflow_held_events", "select")] = _Refused("PGRST205")
    assert held_events.held_summary(db, "o", "w", datetime(2026, 1, 1)) == {"waiting": 0, "not_started": 0}


def test_no_more_start_at_once_than_there_is_room_for(monkeypatch):
    limits: list[int] = []
    monkeypatch.setattr(held_events_scheduler, "settle_unanswered", lambda _c: 0)

    def claim(_client: Any, limit: int) -> list[dict[str, Any]]:
        limits.append(limit)
        return [{"id": n} for n in range(limit)]

    monkeypatch.setattr(held_events_scheduler, "claim_next", claim)

    async def run() -> None:
        go, running = asyncio.Event(), set()

        async def start(*_a: Any) -> None:
            await go.wait()

        monkeypatch.setattr(held_events_scheduler, "start_held", start)
        await held_events_scheduler.tick(ON, None, running)
        await held_events_scheduler.tick(ON, None, running)
        assert len(running) == 4 and limits == [4]
        go.set()
        await asyncio.gather(*running)
        await asyncio.sleep(0)
        assert not running

    asyncio.run(run())


def test_an_admin_drops_only_what_still_waits_in_their_own_workflow():
    db = _Db()
    _claimed(db)
    for org, workflow in (("o", "w"), ("o", "other"), ("another", "w")):
        _claimed(db, id=org + workflow, org_id=org, workflow_id=workflow, status="waiting")
    assert held_events.discard_waiting(db, "o", "w") == 1
    assert [(r["status"], r["parameters"]) for r in db.tables["workflow_held_events"]] == [
        ("starting", {"ticket": 7}), ("not_started", None), ("waiting", {"ticket": 7}), ("waiting", {"ticket": 7})]


def test_only_an_admin_may_discard_and_the_routes_need_a_workspace():
    from fastapi import HTTPException

    from app.auth.dependencies import require_admin
    from app.routers import held_events as routes

    drop = next(r for r in routes.router.routes if "DELETE" in r.methods)
    assert require_admin in [d.call for d in drop.dependant.dependencies]
    with pytest.raises(HTTPException) as refused:
        routes.held_events_route("w", {}, None, ON)
    assert refused.value.status_code == 403
