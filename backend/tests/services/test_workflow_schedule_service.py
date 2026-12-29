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



def _refused(kind="left"):
    """The refusals the real route gives, made the way it makes them."""
    from fastapi import HTTPException

    from app.routers.workflows import _refuse_if_not_member
    from app.workflows.policy import MembershipNotFound, PolicyResolutionError

    try:
        try:
            raise MembershipNotFound("gone") if kind == "left" else PolicyResolutionError("viewer")
        except PolicyResolutionError as e:
            _refuse_if_not_member(e)
            raise HTTPException(status_code=500, detail="Role validation failed") from e
    except HTTPException as refused:
        return refused


@pytest.mark.parametrize("kind, reason, says", [("left", "creator_left", "no longer in this workspace"), ("viewer now", "creator_role_changed", "role")])
def test_a_schedule_its_maker_cannot_run_is_turned_off_and_said_once(kind, reason, says, monkeypatch):
    db, told = LockedStore(), []
    db.tables["workflow_schedules"].append(schedule(id="other", created_by="still-here"))
    db.tables["workflow_defs"] = [{"id": "wf", "org_id": "org", "name": "Weekly report"}]
    db.tables["organization_members"] = [{"org_id": "org", "user_id": "boss", "role": "owner"}, {"org_id": "org", "user_id": "ann", "role": "member"},
                                         {"org_id": "elsewhere", "user_id": "stranger", "role": "owner"}]
    monkeypatch.setattr("app.services.ops_notifications.emit_notification", lambda _c, **kw: told.append(kw) or "n")
    with patch.object(svc, "_execute_scheduled_workflow", side_effect=_refused(kind)) as call:
        assert dispatch(db)["reason"] == reason
        assert dispatch(db)["reason"] == "schedule_changed"  # The next poll doesn't even try.
    assert call.call_count == 1 and not db.rows("workflow_runs")
    assert [(r["id"], r["enabled"]) for r in db.rows("workflow_schedules")] == [("sid", False), ("other", True)]
    assert [(t["org_id"], t["user_id"], t["event_type"], t["title"]) for t in told] == [
        ("org", "boss", "scheduled_run_failed", "The schedule for Weekly report was turned off")]
    assert says in told[0]["body"]


@pytest.mark.parametrize("fault", ["another refusal", "another 500", "outage", "edited meanwhile"])
def test_nothing_else_turns_a_schedule_off(fault, monkeypatch):
    from fastapi import HTTPException

    db, told = LockedStore(), []
    monkeypatch.setattr("app.services.ops_notifications.notify_schedule_turned_off", lambda *_a, **_k: told.append(1))

    def execute(**_kw):
        if fault == "edited meanwhile":
            db.tables["workflow_schedules"][0]["updated_at"] = NOW.isoformat()
            raise _refused()
        raise TimeoutError if fault == "outage" else HTTPException(status_code=403 if fault == "another refusal" else 500, detail="Role validation failed")
    with patch.object(svc, "_execute_scheduled_workflow", side_effect=execute):
        dispatch(db)
    assert db.rows("workflow_schedules")[0]["enabled"] is True and db.rows("workflow_schedules")[0]["next_run_at"] == FIRE and not told


def test_a_schedule_whose_makers_account_is_gone_is_turned_off_by_the_poll(monkeypatch):
    db, told = LockedStore(), []
    db.tables["workflow_schedules"] = [schedule(created_by=None)]
    monkeypatch.setattr("app.services.ops_notifications.notify_schedule_turned_off", lambda *_a, **_k: told.append(1))
    with patch.object(svc, "_execute_scheduled_workflow") as call:
        out = svc.dispatch_single_schedule(db, MagicMock(), schedule(created_by=None), actor_id="system", now=NOW)
    assert out["reason"] == "creator_left" and told == [1] and not db.rows("workflow_schedules")[0]["enabled"]
    call.assert_not_called()


@pytest.mark.parametrize("role, reason", [(None, "creator_left"), ("viewer", "creator_role_changed")])
def test_the_real_route_refuses_in_a_way_the_poll_understands(role, reason, monkeypatch):
    """Runs the real scheduled path as far as its role check, so a reworded or unchained refusal is caught here."""
    from app.routers import workflows as wf

    db = LockedStore()
    db.tables["organization_members"] = [{"org_id": "org", "user_id": "user", "role": role}] if role else []
    db.tables["approval_policies"] = [{"org_id": "org", "workflow_id": "wf", "required_approvals": 0, "approver_roles": [], "run_types": ["execute"]}]
    monkeypatch.setattr("app.services.ops_notifications.notify_schedule_turned_off", lambda *_a, **_k: None)
    monkeypatch.setattr("app.workflows.definition_resolver.resolve_executable_definition", lambda _c, _o, _w, definition, _e: definition)
    made = MagicMock()
    for name, value in {"get_plan_for_org": lambda *_a: "enterprise", "require_feature": lambda *_a: None, "get_workflow_def": lambda *_a: {"id": "wf"},
                        "get_active_workflow_version": lambda *_a: {"id": "v", "definition": {"steps": []}}, "validate_definition": lambda d: d,
                        "validate_execute_steps": lambda _d: None, "validate_parameters": lambda p: p,
                        "enrich_vertical_workflow_parameters": lambda _o, _w, p, *_a, **_k: p, "create_execute_run": made}.items():
        monkeypatch.setattr(wf, name, value)
    assert dispatch(db)["reason"] == reason
    assert db.rows("workflow_schedules")[0]["enabled"] is False
    made.assert_not_called()
