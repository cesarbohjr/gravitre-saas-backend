"""A server stopped while starting a run: what is left is closed or linked, its charge taken back, never run."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services import interrupted_start_recovery as isr

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
OLD, RECENT = (NOW - timedelta(minutes=30)).isoformat(), (NOW - timedelta(minutes=2)).isoformat()
STEPS = {"steps": [{"id": "a"}, {"id": "b"}]}


class Table:
    def __init__(self, rows):
        self.rows, self.tests, self.change, self.window = rows, [], None, None

    def select(self, *_a):
        return self

    def order(self, *_a):
        return self

    def update(self, change):
        self.change = change
        return self

    def range(self, low, high):
        self.window = (low, high + 1)
        return self

    @staticmethod
    def read(row, column):
        for part in column.replace("->>", "->").split("->"):
            row = (row or {}).get(part)
        return "{}" if row == [] else row

    def eq(self, column, value):
        self.tests.append(lambda r: self.read(r, column) == value)
        return self

    def neq(self, column, value):
        self.tests.append(lambda r: self.read(r, column) != value)
        return self

    def gte(self, column, value):
        self.tests.append(lambda r: self.read(r, column) >= value)
        return self

    def lt(self, column, value):
        self.tests.append(lambda r: self.read(r, column) < value)
        return self

    def execute(self):
        found = [r for r in self.rows if all(t(r) for t in self.tests)]
        if self.window:
            found = found[slice(*self.window)]
        if self.change is not None:
            for row in found:
                row.update(self.change)
        return type("Answer", (), {"data": [dict(r) for r in found]})()


class Db(dict):
    def table(self, name):
        return Table(self[name])

    def rpc(self, name, asked):
        """Stands in for the database's own check, which tests/db/test_unstarted_run_reversal_pg.py covers."""
        assert name == "close_unstarted_run"
        rows = [r for r in self["workflow_runs"] if r["id"] == asked["p_run_id"] and r["status"] == asked["p_from_status"]]
        for row in rows:
            row.update(status="failed", error_message=asked["p_message"])
        answer = type("Answer", (), {"data": "reversed" if rows else "changed"})()
        return type("Call", (), {"execute": lambda _self: answer})()


@pytest.fixture
def db(monkeypatch):
    made = Db(workflow_runs=[], workflow_steps=[], play_runs=[])
    made.audit = []
    monkeypatch.setattr(isr, "write_audit_event", lambda _c, **kw: made.audit.append((kw["action"], kw["resource_id"])))
    return made


TICKET = {"trigger_type": "webhook", "parameters": {"play": {"key": isr.PLAY}}}


def run(db, name, steps=2, **over):
    db["workflow_runs"].append({"id": name, "org_id": "o", "status": "pending_approval", "trigger_type": "manual", "created_at": OLD,
                                "definition_snapshot": STEPS, "parameters": {}, **over})
    db["workflow_steps"] += [{"id": f"{name}-{n}", "run_id": name, "status": "pending", "started_at": None} for n in range(steps)]


def play(db, name, **over):
    db["play_runs"].append({"id": name, "org_id": "o", "status": "running", "workflow_run_ids": [], "trigger_type": "manual",
                            "started_at": OLD, **over})


def sweep(db):
    return isr.recover_interrupted_starts(db, threshold_minutes=10, now=NOW)


def test_only_a_run_whose_start_never_finished_is_closed(db):
    run(db, "no-steps", steps=0)
    run(db, "half", steps=1)
    run(db, "ready")
    run(db, "still-starting", steps=0, created_at=RECENT)
    run(db, "ticket", steps=0, **TICKET)
    run(db, "other-webhook", steps=0, trigger_type="webhook")
    run(db, "working", steps=0, status="running")
    run(db, "paused-at-its-first-step", steps=1)
    db["workflow_steps"][-1].update(status="pending_approval", started_at=OLD)
    assert sweep(db) == {"run_closed": 3}
    closed = [r["id"] for r in db["workflow_runs"] if r["status"] == "failed"]
    assert closed == ["no-steps", "half", "other-webhook"] and [a[1] for a in db.audit] == closed
    assert sweep(db) == {}


def test_a_play_is_linked_to_its_finished_run_or_closed(db):
    play(db, "linked")
    run(db, "ready", parameters={"play": {"run_id": "linked"}})
    play(db, "half")
    run(db, "unfinished", steps=0, parameters={"play": {"run_id": "half"}})
    play(db, "nothing")
    play(db, "still-starting", started_at=RECENT)
    play(db, "ticket", trigger_type="webhook", play_key=isr.PLAY)
    play(db, "whole", workflow_run_ids=["x"])
    assert sweep(db) == {"run_closed": 1, "play_linked": 1, "play_closed": 2}
    assert {p["id"]: (p["status"], p["workflow_run_ids"]) for p in db["play_runs"]} == {
        "linked": ("awaiting_approval", ["ready"]), "half": ("failed", []), "nothing": ("failed", []),
        "still-starting": ("running", []), "ticket": ("running", []), "whole": ("running", ["x"])}


def test_a_run_decided_meanwhile_is_left_alone(db):
    run(db, "r", steps=0)
    row = dict(db["workflow_runs"][0])
    db["workflow_runs"][0]["status"] = "cancelled"
    assert isr._close_run(db, row, NOW) is False and db.audit == []


def test_a_play_waits_while_its_run_is_unfinished(db, monkeypatch):
    play(db, "just-before")
    run(db, "just-after", steps=0, created_at=RECENT, parameters={"play": {"run_id": "just-before"}})
    assert sweep(db) == {} and db["play_runs"][0]["workflow_run_ids"] == []
    db["workflow_runs"][0]["created_at"] = OLD
    with monkeypatch.context() as broken:
        broken.setattr(isr, "_close_run", lambda *_: 1 / 0)
        assert sweep(db) == {} and db["play_runs"][0]["status"] == "running"
    assert sweep(db) == {"run_closed": 1, "play_closed": 1}


def test_a_run_that_was_approved_and_then_failed_stays_linked(db):
    play(db, "p")
    run(db, "sent-something", status="failed", error_message="The app refused it", parameters={"play": {"run_id": "p"}})
    assert sweep(db) == {"play_linked": 1}
    assert (db["play_runs"][0]["status"], db["play_runs"][0]["workflow_run_ids"]) == ("failed", ["sent-something"])


def test_more_than_one_page_is_read(db):
    for n in range(1003):
        run(db, f"r{n}", steps=0)
    asked = []
    plain = Table.range
    Table.range = lambda self, low, high: (asked.append(low), plain(self, low, high))[1]
    try:
        assert sweep(db) == {"run_closed": 1003}
    finally:
        Table.range = plain
    assert asked[:3] == [0, 1000, 1003]
