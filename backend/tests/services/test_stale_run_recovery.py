"""Stale run recovery: honest terminal states, never a re-run."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from app.services import stale_run_recovery as srr

NOW = datetime(2026, 10, 13, 12, 0, tzinfo=timezone.utc)
OLD = (NOW - timedelta(days=30)).isoformat()
RECENT = (NOW - timedelta(minutes=5)).isoformat()
T = timedelta(minutes=60)
VT = timedelta(hours=24)


def _run(status="running", created=OLD, rid="r1"):
    return {"id": rid, "org_id": "o1", "status": status, "created_at": created}


def test_running_without_write_in_flight_fails_with_reason():
    steps = [{"id": "s1", "step_type": "noop", "status": "completed", "completed_at": OLD}]
    d = srr.decide(_run(), steps, now=NOW, threshold=T, verifying_threshold=VT)
    assert d.to_status == "failed" and not d.write_in_flight
    assert "Nothing was re-run" in d.reason


def test_running_with_write_step_in_flight_is_flagged_for_review():
    steps = [{"id": "s1", "step_type": "invoke_tool", "status": "running", "started_at": OLD,
              "input_snapshot": {"action": "freshservice.tickets.update_status"}}]
    d = srr.decide(_run(), steps, now=NOW, threshold=T, verifying_threshold=VT)
    assert d.to_status == "flagged_for_review" and d.write_in_flight
    assert d.interrupted_steps == ["s1"]


def test_running_send_step_in_flight_is_flagged():
    steps = [{"id": "s1", "step_type": "slack_post_message", "status": "running", "started_at": OLD}]
    assert srr.decide(_run(), steps, now=NOW, threshold=T, verifying_threshold=VT).to_status == "flagged_for_review"


def test_running_read_step_in_flight_fails_and_marks_step():
    steps = [{"id": "s1", "step_type": "invoke_tool", "status": "running", "started_at": OLD,
              "input_snapshot": {"action": "freshservice.tickets.get"}}]
    d = srr.decide(_run(), steps, now=NOW, threshold=T, verifying_threshold=VT)
    assert d.to_status == "failed" and d.interrupted_steps == ["s1"]


def test_missing_action_snapshot_requires_reconciliation():
    steps = [{"id": "s1", "step_type": "invoke_tool", "status": "running", "started_at": OLD}]
    d = srr.decide(_run(), steps, now=NOW, threshold=T, verifying_threshold=VT)
    assert d.to_status == "flagged_for_review"
    assert d.write_in_flight is True


def test_retired_or_unknown_action_requires_reconciliation():
    steps = [{"id": "s1", "step_type": "invoke_tool", "status": "running", "started_at": OLD,
              "input_snapshot": {"action": "retired_vendor.unknown_operation"}}]
    d = srr.decide(_run(), steps, now=NOW, threshold=T, verifying_threshold=VT)
    assert d.to_status == "flagged_for_review"
    assert d.write_in_flight is True


def test_recent_activity_is_left_alone():
    steps = [{"id": "s1", "step_type": "noop", "status": "running", "started_at": RECENT}]
    assert srr.decide(_run(), steps, now=NOW, threshold=T, verifying_threshold=VT) is None


def test_verifying_becomes_inconclusive_only_after_its_longer_threshold():
    two_hours = (NOW - timedelta(hours=2)).isoformat()
    assert srr.decide(_run("verifying", two_hours), [], now=NOW, threshold=T, verifying_threshold=VT) is None
    d = srr.decide(_run("verifying"), [], now=NOW, threshold=T, verifying_threshold=VT)
    assert d.to_status == "verification_inconclusive"


def test_old_run_gets_full_verification_window_from_persisted_handoff():
    run = {**_run("verifying"), "verification_started_at": RECENT}
    assert srr.decide(run, [], now=NOW, threshold=T, verifying_threshold=VT) is None
    decision = srr.decide(run, [], now=NOW + VT, threshold=T, verifying_threshold=VT)
    assert decision is not None and decision.to_status == "verification_inconclusive"
    assert RECENT in decision.reason


def test_invalid_or_future_verification_handoff_falls_back_to_legacy_age():
    for started in ("not-a-timestamp", (NOW + timedelta(hours=1)).isoformat()):
        run = {**_run("verifying"), "verification_started_at": started}
        decision = srr.decide(run, [], now=NOW, threshold=T, verifying_threshold=VT)
        assert decision is not None and decision.to_status == "verification_inconclusive"


def test_other_statuses_untouched():
    for status in ("pending_approval", "paused", "completed", "partial_success"):
        assert srr.decide(_run(status), [], now=NOW, threshold=T, verifying_threshold=VT) is None


class _Q:
    def __init__(self, db, name):
        self.db, self.name, self.op, self.payload, self.f = db, name, "select", None, {}

    def __getattr__(self, attr):
        if attr in ("select", "order", "range", "limit", "lt", "in_", "gt"):
            return lambda *a, **k: self
        raise AttributeError(attr)

    def eq(self, k, v):
        self.f[k] = v
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def execute(self):
        rows = self.db.rows[self.name]
        match = [r for r in rows if all(r.get(k) == v for k, v in self.f.items())]
        if self.op == "update":
            for r in match:
                r.update(self.payload)
            return SimpleNamespace(data=match)
        if self.name == "workflow_runs":
            match = [r for r in rows if r["status"] in ("running", "verifying")]
        return SimpleNamespace(data=[dict(r) for r in match])


class _DB:
    def __init__(self):
        self.rows: dict[str, list[dict[str, Any]]] = {
            "workflow_runs": [_run(rid="r1"), _run(rid="r2")],
            "workflow_steps": [
                {"id": "s1", "run_id": "r1", "step_type": "invoke_tool", "status": "running", "started_at": OLD,
                 "input_snapshot": {"action": "freshservice.tickets.update_status"}},
                {"id": "s2", "run_id": "r2", "step_type": "noop", "status": "completed", "completed_at": OLD},
            ],
        }

    def table(self, name):
        return _Q(self, name)


def test_candidate_scan_does_not_skip_rows_when_an_earlier_run_finishes():
    db = _DB()
    db.rows["workflow_runs"] = [_run(rid=rid) for rid in ("r1", "r2", "r3", "r4")]
    pages_read = 0

    class PagedQuery(_Q):
        bounds = (0, 100)
        after = None
        order_field = "created_at"

        def order(self, key):
            self.order_field = key
            return self

        def range(self, first, last):
            self.bounds = (first, last + 1)
            return self

        def limit(self, count):
            self.bounds = (0, count)
            return self

        def gt(self, key, value):
            assert key == "id"
            self.after = value
            return self

        def execute(self):
            nonlocal pages_read
            pages_read += 1
            items = super().execute().data
            items.sort(key=lambda r: r[self.order_field])
            if self.after is not None:
                items = [r for r in items if r["id"] > self.after]
            if pages_read == 1:
                # A worker's terminal status removes r1 from the scan, after
                # this page's snapshot but before the next network request.
                db.rows["workflow_runs"][0]["status"] = "completed"
            return SimpleNamespace(data=items[slice(*self.bounds)])

    with (
        patch.object(srr, "_PAGE", 2),
        patch.object(db, "table", side_effect=lambda name: PagedQuery(db, name)),
    ):
        rows = srr._candidates(db, NOW - T)

    assert [r["id"] for r in rows] == ["r1", "r2", "r3", "r4"]
    assert pages_read == 3


def test_verification_threshold_cannot_bypass_the_five_minute_recovery_floor():
    db = _DB()
    db.rows["workflow_steps"] = []
    db.rows["workflow_runs"] = [{
        **_run("verifying"),
        "verification_started_at": (NOW - timedelta(minutes=2)).isoformat(),
    }]
    before = srr.recover_stale_runs(
        db, threshold_minutes=1, verifying_threshold_minutes=1, now=NOW,
    )
    after = srr.recover_stale_runs(
        db, threshold_minutes=1, verifying_threshold_minutes=1, now=NOW + timedelta(minutes=3),
    )

    assert before["candidates"] == 0
    assert after["by_outcome"] == {"verification_inconclusive": 1}


def test_dry_run_changes_nothing():
    db = _DB()
    out = srr.recover_stale_runs(db, dry_run=True, now=NOW)
    assert out["candidates"] == 2 and out["applied"] == 0
    assert out["by_outcome"] == {"flagged_for_review": 1, "failed": 1}
    assert {r["status"] for r in db.rows["workflow_runs"]} == {"running"}


def test_apply_transitions_marks_steps_and_audits():
    db = _DB()
    audits: list = []
    with (
        patch("app.workflows.audit.write_audit_event", side_effect=lambda *a, **k: audits.append(k)),
        patch("app.workflows.repository.mirror_legacy_run_to_contract"),
    ):
        out = srr.recover_stale_runs(db, dry_run=False, now=NOW)
    assert out["applied"] == 2
    runs = {r["id"]: r for r in db.rows["workflow_runs"]}
    assert runs["r1"]["status"] == "flagged_for_review" and runs["r2"]["status"] == "failed"
    step = db.rows["workflow_steps"][0]
    assert step["status"] == "failed" and step["error_code"] == "interrupted" and step["is_retryable"] is False
    assert {a["action"] for a in audits} == {"workflow.run.recovered"}


def test_recovery_preserves_completed_write_and_prevents_retry_before_reconciliation():
    db = _DB()
    db.rows["workflow_runs"] = [_run()]
    steps = db.rows["workflow_steps"]
    steps[0].update(status="completed", completed_at=OLD)
    steps[1].update(run_id="r1", status="running", started_at=OLD)
    steps[1].pop("completed_at")
    with (
        patch("app.workflows.audit.write_audit_event") as audit,
        patch("app.workflows.repository.mirror_legacy_run_to_contract"),
    ):
        outcome = srr.recover_stale_runs(db, dry_run=False, now=NOW)
    assert outcome["applied"] == 1
    assert outcome["by_outcome"] == {"flagged_for_review": 1}
    assert "Reconcile any prior changes" in outcome["runs"][0]["reason"]
    assert outcome["runs"][0]["write_in_flight"] is False
    assert steps[0]["status"] == "completed"
    assert steps[0]["completed_at"] == OLD
    assert steps[1]["status"] == "failed"
    assert steps[1]["is_retryable"] is False
    audit.assert_called_once()


def test_run_finished_by_worker_meanwhile_is_not_overwritten():
    db = _DB()
    decision = srr.decide(db.rows["workflow_runs"][1], [], now=NOW, threshold=T, verifying_threshold=VT)
    db.rows["workflow_runs"][1]["status"] = "completed"  # worker finished after the scan
    with patch("app.workflows.audit.write_audit_event") as audit:
        assert srr._apply(db, decision, NOW) is False
    assert db.rows["workflow_runs"][1]["status"] == "completed"
    audit.assert_not_called()


def test_step_write_timeout_does_not_hide_committed_recovery_or_block_other_steps():
    db = _DB()
    db.rows["workflow_runs"] = [_run()]
    db.rows["workflow_steps"] = [
        {**db.rows["workflow_steps"][0], "id": step}
        for step in ("s1", "s2", "s3")
    ]

    class PartialStepUpdate(_Q):
        def execute(self):
            if self.name == "workflow_steps" and self.op == "update":
                if self.f.get("id") == "s1":
                    raise TimeoutError("interrupted step update timed out")
                if self.f.get("id") == "s2":
                    # The worker finished this step after the recovery read.
                    db.rows["workflow_steps"][1]["status"] = "completed"
            return super().execute()

    with (
        patch.object(db, "table", side_effect=lambda name: PartialStepUpdate(db, name)),
        patch("app.workflows.audit.write_audit_event") as audit,
        patch("app.workflows.repository.mirror_legacy_run_to_contract") as mirror,
    ):
        outcome = srr.recover_stale_runs(db, dry_run=False, now=NOW)

    assert outcome["applied"] == 1
    assert db.rows["workflow_runs"][0]["status"] == "flagged_for_review"
    assert [row["status"] for row in db.rows["workflow_steps"]] == [
        "running", "completed", "failed",
    ]
    assert db.rows["workflow_steps"][2]["is_retryable"] is False
    mirror.assert_called_once_with(db, "r1")
    audit.assert_called_once()
    assert audit.call_args.kwargs["metadata"]["step_updates_failed"] == ["s1"]
    assert audit.call_args.kwargs["metadata"]["step_updates_skipped"] == ["s2"]


def test_unreadable_steps_leave_that_run_untouched_but_do_not_block_other_runs():
    db = _DB()

    class FailingStepsQuery(_Q):
        def execute(self):
            if self.name == "workflow_steps" and self.f.get("run_id") == "r1":
                raise TimeoutError("step query timed out")
            return super().execute()

    with (
        patch.object(db, "table", side_effect=lambda name: FailingStepsQuery(db, name)),
        patch("app.workflows.audit.write_audit_event") as audit,
        patch("app.workflows.repository.mirror_legacy_run_to_contract"),
        patch.object(srr.logger, "warning") as warning,
    ):
        outcome = srr.recover_stale_runs(db, dry_run=False, now=NOW)

    assert outcome["scan_failures"] == 1
    assert outcome["candidates"] == outcome["applied"] == 1
    assert outcome["runs"][0]["run_id"] == "r2"
    assert [r["status"] for r in db.rows["workflow_runs"]] == ["running", "failed"]
    assert db.rows["workflow_steps"][0]["status"] == "running"
    audit.assert_called_once()
    assert audit.call_args.kwargs["resource_id"] == "r2"
    warning.assert_called_once_with(
        "stale_run_recovery_scan_failed run_id=%s error_type=%s", "r1", "TimeoutError"
    )


def test_scheduler_is_off_by_default():
    from app.config import Settings
    from app.schedulers import stale_run_recovery_scheduler as sched

    assert Settings.model_fields["stale_run_recovery_enabled"].default is False
    with patch.object(sched, "get_settings", return_value=SimpleNamespace(
        stale_run_recovery_enabled=False, stale_run_recovery_interval_seconds=600)):
        assert sched.start_stale_run_recovery_scheduler() is None
