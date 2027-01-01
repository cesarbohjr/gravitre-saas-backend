"""An event's run that never began is gone on with once, or closed. The whole path runs in scripts/ci/m2/events.py."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from app.services import unstarted_event_runs as again
from app.services.write_invoke_idempotency import (
    begun_under_older_key,
    build_write_idempotency_key,
)

OLD = (datetime.now(UTC) - timedelta(minutes=11)).isoformat()


class _Query:
    def __init__(self, store: dict[str, list[dict]], table: str) -> None:
        self.rows, self.keep, self.change, self.most = store.setdefault(table, []), [], None, None

    def select(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def order(self, *_a: Any, **_k: Any) -> _Query:
        return self

    def update(self, change: dict) -> _Query:
        self.change = change
        return self

    def limit(self, n: int) -> _Query:
        self.most = n
        return self

    def eq(self, key: str, value: Any) -> _Query:
        self.keep.append(lambda r: r.get(key) == value)
        return self

    def in_(self, key: str, values: list) -> _Query:
        self.keep.append(lambda r: r.get(key) in values)
        return self

    def lt(self, key: str, value: str) -> _Query:
        self.keep.append(lambda r: r[key] < value)
        return self

    @property
    def not_(self) -> SimpleNamespace:
        return SimpleNamespace(is_=lambda key, _null: self._has(key))

    def _has(self, key: str) -> _Query:
        self.keep.append(lambda r: r.get(key) is not None)
        return self

    def execute(self) -> SimpleNamespace:
        found = [r for r in self.rows if all(k(r) for k in self.keep)][: self.most]
        for row in found if self.change else []:
            row.update(self.change)
        return SimpleNamespace(data=[dict(r) for r in found])


@pytest.fixture
def db(monkeypatch):
    store = {"workflow_runs": [{"id": "r", "org_id": "o", "workflow_id": "w", "status": "running", "trigger_type": "webhook", "triggered_by": "u",
                                "running_since": OLD, "parameters": {"event": "e"}, "required_approvals": 1}],
             "workflow_steps": [{"run_id": "r", "status": "pending", "started_at": None}],
             "workflow_defs": [{"id": "w", "org_id": "o", "status": "active", "created_by": "u"}]}
    client = SimpleNamespace(table=lambda name: _Query(store, name), store=store, closed=[], did=[])
    monkeypatch.setattr("app.billing.entitlement_service.assert_org_can_start_work", lambda *_a: None)
    monkeypatch.setattr("app.services.automation_actor.resolve_automation_actor", lambda *_a, configured_by, **_k: configured_by)
    monkeypatch.setattr("app.services.interrupted_start_recovery.close_unstarted_run", lambda _c, run, why, *_a: client.closed.append(why))
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda _c, **k: store.setdefault("audit_logs", []).append(
        {"id": "a", "org_id": k["org_id"], "action": k["action"], "resource_id": k["resource_id"]}) or True)
    monkeypatch.setattr("app.workflows.execute.execute_workflow_steps", lambda *a: client.did.append((a[3], a[8])) or client.store.update(carried=a[4]))
    return client


def _found(db) -> list[str]:
    return [r["id"] for r in again.unstarted(db, datetime.now(UTC))]


def test_two_servers_that_read_it_together_go_on_with_it_once(db):
    run = again.unstarted(db, datetime.now(UTC))[0]
    assert [again._ready(db, run), again._ready(db, run)] == [True, False]
    assert _found(db) == []  # Just taken, so it gets its ten minutes again.
    again._carry_out(SimpleNamespace(), db, run)
    assert db.did == [("r", True)]  # The steps made when it was created for approval are used, not made again.


@pytest.mark.parametrize(("approvals", "edges"), [(0, [("a", "z")]), (1, [])])
def test_steps_nobody_connected_run_in_the_order_they_did_the_first_time(db, approvals, edges):
    """Without an approval the first start puts them one after another. An approved run is carried out as it was saved."""
    nodes = [{"id": n, "type": "noop", "name": n, "config": {}} for n in ("a", "z")]
    db.store["workflow_runs"][0].update(required_approvals=approvals, definition_snapshot={"graph": {"nodes": nodes, "edges": []}, "steps": nodes})
    again._carry_out(SimpleNamespace(), db, again.unstarted(db, datetime.now(UTC))[0])
    assert [(e["from_node_id"], e["to_node_id"]) for e in db.store["carried"]["graph"]["edges"]] == edges


@pytest.mark.parametrize("change", [
    {"running_since": datetime.now(UTC).isoformat()}, {"status": "awaiting_approval"}, {"trigger_type": "manual"}, {"started_step_removed": True},
    {"completed_at": OLD}, {"parameters": {"_graph_execution": {"x": 1}}}, {"parameters": {"_core_objective_environment": "e"}},
])
def test_a_run_that_may_have_begun_or_isnt_an_events_own_is_left_alone(db, change):
    db.store["workflow_runs"][0].update(change)
    assert _found(db) == []


def test_a_step_or_a_sent_change_shows_it_began(db):
    run = again.unstarted(db, datetime.now(UTC))[0]
    db.store["write_invoke_idempotency"] = [{"idempotency_key": "k", "authority_run_id": "r"}]
    assert again._ready(db, run) is False
    db.store["write_invoke_idempotency"] = []
    db.store["workflow_steps"][0].update(status="running", started_at=OLD)
    assert again._ready(db, run) is False and _found(db) == [] and db.closed == []
    assert db.store["workflow_runs"][0]["running_since"] == OLD  # Left as it was for the recovery of runs that did begin.


@pytest.mark.parametrize("case", ["off", "person", "plan", "tries"])
def test_one_that_may_not_go_on_is_closed_and_says_why(db, monkeypatch, case):
    from fastapi import HTTPException

    def unpaid(*_a):
        raise HTTPException(status_code=402)

    if case == "off":
        db.store["workflow_defs"][0]["status"] = "archived"
    elif case == "person":
        monkeypatch.setattr("app.services.automation_actor.resolve_automation_actor", lambda *_a, **_k: "someone else")
    elif case == "plan":
        monkeypatch.setattr("app.billing.entitlement_service.assert_org_can_start_work", unpaid)
    else:
        db.store["audit_logs"] = [{"id": n, "org_id": "o", "action": again.STARTED_AGAIN, "resource_id": "r"} for n in range(again.MAX_STARTS)]
    assert again._ready(db, again.unstarted(db, datetime.now(UTC))[0]) is False
    assert {"off": "switched off", "person": "the person it ran for", "plan": "plan", "tries": "4 times"}[case] in db.closed[0]
    assert db.closed[0].endswith("Nothing was changed.") and db.did == []


def test_a_start_that_cant_be_recorded_doesnt_happen(db, monkeypatch):
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda *_a, **_k: False)
    assert again._ready(db, again.unstarted(db, datetime.now(UTC))[0]) is False


def test_runs_that_may_be_waiting_in_the_queue_are_not_looked_at(db):
    off = {"disable_execute": False, "event_trigger_use_workflow_queue": False}
    assert len(again.find(SimpleNamespace(**off), db)) == 1
    assert again.find(SimpleNamespace(**{**off, "event_trigger_use_workflow_queue": True}), db) == []
    assert again.find(SimpleNamespace(**{**off, "disable_execute": True}), db) == []


def test_a_change_an_earlier_server_began_for_this_run_is_not_sent_again(db):
    ctx = SimpleNamespace(org_id="o", conversation_id="c", run_id="r", step_id="s", turn_id=None, connector_id="k", client=db)
    key, _ = build_write_idempotency_key(ctx, "hubspot.deals.update", {"deal_id": "1"})
    older, _ = build_write_idempotency_key(ctx, "hubspot.deals.update", {"deal_id": "1"}, _without_step=True)
    assert key != older and not begun_under_older_key(ctx, "hubspot.deals.update", {"deal_id": "1"}, key)
    for run, begun in (("another", False), ("r", True)):
        db.store["write_invoke_idempotency"] = [{"idempotency_key": older, "org_id": "o", "authority_run_id": run}]
        assert begun_under_older_key(ctx, "hubspot.deals.update", {"deal_id": "1"}, key) is begun
    plain = SimpleNamespace(**{**vars(ctx), "conversation_id": None, "client": None})
    assert not begun_under_older_key(plain, "hubspot.deals.update", {"deal_id": "1"}, build_write_idempotency_key(plain, "hubspot.deals.update", {"deal_id": "1"})[0])
