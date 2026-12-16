from __future__ import annotations

from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from unittest.mock import MagicMock, patch

import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.services import workflow_schedule_service as svc
from app.workflows.repository import create_execute_run
from app.workflows.schedule_identity import scheduled_run_id

NOW = datetime(2026, 5, 29, 8, 5, tzinfo=timezone.utc)
FIRE = "2026-05-29T08:00:00+00:00"


def schedule(**kw):
    return {"id": "sid", "org_id": "org", "environment": "production", "workflow_id": "wf",
            "cron_expression": "0 * * * *", "next_run_at": FIRE, "created_by": "user", "enabled": True,
            "updated_at": FIRE, **kw}


class LockedStore(MemoryStore):
    def __init__(self):
        super().__init__()
        self.lock = Lock()
        self.tables["workflow_schedules"] = [schedule()]
        self.tables["organizations"] = [{"id": "org", "settings": {}}]

    def table(self, name):
        q = super().table(name)
        # The shared fixture compares booleans as strings; model SQL boolean equality here.
        eq = q.eq
        def equals(key, value):
            if isinstance(value, bool):
                q.filters.append(lambda row: row.get(key) is value)
                return q
            return eq(key, value)
        q.eq = equals
        execute = q.execute
        def locked():
            with self.lock:
                return execute()
        q.execute = locked
        return q


def dispatch(db, row=None):
    return svc.dispatch_single_schedule(db, MagicMock(), row or schedule(), actor_id="user", now=NOW)


def create_run(db, params, *, status="running", approval="approved"):
    return create_execute_run(db, "org", "wf", "user", {}, params, "hash", status, approval,
        int(approval=="pending_approval"), [], environment_name="production", trigger_type="schedule", schedule_id="sid")


def test_schedule_identity_canonicalizes_offsets_and_separates_scope():
    assert svc.schedule_window_key("sid", FIRE) == svc.schedule_window_key("sid", "2026-05-29T01:00:00-07:00")
    window = svc.schedule_window_key("sid", FIRE)
    assert scheduled_run_id("org", "production", "sid", window) != scheduled_run_id("org", "sandbox", "sid", window)
    with pytest.raises(ValueError): scheduled_run_id("org", "production", "other", window)


def test_list_due_workflow_schedules_filters_disabled_and_paginates():
    client = MagicMock()
    chain = client.table.return_value.select.return_value.eq.return_value.lte.return_value.not_.is_.return_value
    paged = chain.order.return_value.order.return_value.range.return_value.execute
    paged.side_effect = [MagicMock(data=[schedule(id=f"s{i}") for i in range(200)]),
                         MagicMock(data=[schedule(id="last"), schedule(id="disabled", is_enabled=False)])]
    due = svc.list_due_workflow_schedules(client, now=NOW)
    assert len(due) == 201 and due[-1]["id"] == "last"
    assert chain.order.return_value.order.return_value.range.call_count == 2


def test_advance_schedule_cas_preserves_concurrent_edit():
    db = LockedStore()
    db.tables["workflow_schedules"][0]["updated_at"] = NOW.isoformat()
    svc._advance_schedule(db, schedule(), now=NOW, last_run_at=NOW.isoformat(), updated_by="user")
    assert db.rows("workflow_schedules")[0]["next_run_at"] == FIRE


def test_advance_schedule_writes_enabled_only():
    db = LockedStore()
    db.tables["workflow_schedules"] = [schedule(schedule_type="once", cron_expression="@once")]
    svc._advance_schedule(db, db.rows("workflow_schedules")[0], now=NOW, last_run_at=NOW.isoformat(), updated_by="user")
    row = db.rows("workflow_schedules")[0]
    assert row["enabled"] is False and row["next_run_at"] is None and "is_enabled" not in row


@pytest.mark.parametrize("approval", [False, True])
def test_concurrent_dispatcher_uses_one_durable_run_even_after_completion(approval):
    db = LockedStore()
    gate = Barrier(2)
    starts = []
    def execute(**kw):
        gate.wait(timeout=5)
        run = create_run(db, kw["parameters"], status="pending_approval" if approval else "completed",
                         approval="pending_approval" if approval else "approved")
        starts.append(run["id"])
        return {"run_id": run["id"], "status": run["status"]}
    with patch.object(svc, "_execute_scheduled_workflow", side_effect=execute), patch("app.workflows.repository.mirror_legacy_run_to_contract"):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: dispatch(db), range(2)))
    assert len(starts) == len(db.rows("workflow_runs")) == 1
    assert {x["status"] for x in results} == {"ok", "skipped"}
    assert db.rows("workflow_schedules")[0]["next_run_at"] != FIRE


def test_ambiguous_error_with_receipt_reconciles_without_replay():
    db = LockedStore()
    def execute(**kw):
        create_run(db, kw["parameters"])
        raise TimeoutError("lost acknowledgement")
    with patch.object(svc, "_execute_scheduled_workflow", side_effect=execute) as call, patch("app.workflows.repository.mirror_legacy_run_to_contract"):
        assert dispatch(db)["reason"] == "receipt_reconciled"
        assert dispatch(db)["reason"] == "schedule_changed"
        assert call.call_count == 1
    assert len(db.rows("workflow_runs")) == 1


def test_unconfirmed_dispatch_does_not_advance_and_can_retry():
    db = LockedStore()
    with patch.object(svc, "_execute_scheduled_workflow", side_effect=TimeoutError):
        assert dispatch(db)["status"] == "deferred"
    assert db.rows("workflow_schedules")[0]["next_run_at"] == FIRE
    assert not db.rows("workflow_runs")


def test_existing_legacy_window_is_not_dispatched_again():
    db = LockedStore()
    db.tables["workflow_runs"] = [{"id": "legacy", "org_id": "org", "workflow_id": "wf", "schedule_id": "sid",
        "environment": "production", "trigger_type": "schedule", "parameters": {"schedule_window": f"sid:{FIRE}"}}]
    with patch.object(svc, "_execute_scheduled_workflow") as call:
        assert dispatch(db)["reason"] == "idempotent"
        call.assert_not_called()


def test_fair_order_interleaves_tenants_and_preserves_age():
    rows = [schedule(id="a1", org_id="a"), schedule(id="a2", org_id="a"), schedule(id="b1", org_id="b"), schedule(id="b2", org_id="b")]
    assert [r["id"] for r in svc._fair_order(rows)] == ["a1", "b1", "a2", "b2"]


def test_configured_scheduling_policy_does_not_bypass_missing_database_gate():
    db = LockedStore()
    db.tables["organizations"][0]["settings"] = {"enterprise": {"workflowScheduling": {"maxActiveScheduledRuns": 1}}}
    with patch.object(svc, "_execute_scheduled_workflow") as call:
        result = dispatch(db)
    assert result["reason"] == "admission_unavailable"
    call.assert_not_called()
    assert db.rows("workflow_schedules")[0]["next_run_at"] == FIRE
