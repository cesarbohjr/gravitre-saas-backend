"""Lite is another door to the same work: it starts, stops and names a run as every other surface does."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.routers import lite, workflows

ORG, USER, RUN = "00000000-0000-4000-8000-00000000000a", {"user_id": "u"}, "00000000-0000-4000-8000-000000000001"


class Rows:
    """One stored run. Any direct write to it is a second way to stop work, so it fails the test."""

    def __init__(self, *rows):
        self.rows = list(rows)

    def table(self, _name):
        return self

    def __getattr__(self, name):
        if name in {"update", "insert", "upsert", "delete"}:
            raise AssertionError(f"Lite wrote to the database itself: {name}")
        return lambda *_a, **_k: self

    def execute(self):
        return SimpleNamespace(data=self.rows, error=None)


@pytest.fixture
def stored(monkeypatch):
    def use(*rows):
        monkeypatch.setattr(lite, "shared_service_client", lambda *_a: Rows(*rows))
    return use


def test_starting_goes_through_approval(stored, monkeypatch):
    stored()
    monkeypatch.setattr("app.billing.entitlement_service.assert_org_can_start_work", lambda *_a: None)
    start = AsyncMock(return_value={"run_id": RUN, "status": "pending_approval", "approval_required": True})
    monkeypatch.setattr(workflows, "_execute_workflow", start)
    out = asyncio.run(lite.assign_lite_work({"workflow_id": RUN, "inputs": {"ticket": 7}, "notes": "n"}, USER, ORG, "production", object()))
    assert out == {"task_id": RUN, "queued": False, "status": "pending_approval", "approval_required": True}
    body, *rest = start.await_args.args
    assert str(body.workflow_id) == RUN and rest[:3] == [USER, ORG, "production"]
    assert body.parameters == {"ticket": 7, "inputs": {"ticket": 7}, "notes": "n", "lite_mode": True}


@pytest.mark.parametrize("status", ["running", "pending_approval", "paused"])
def test_stopping_uses_the_shared_stop(stored, monkeypatch, status):
    stored({"id": RUN, "status": status})
    asked = []
    monkeypatch.setattr("app.services.agent_interrupt_service.request_interrupt", lambda _c, **k: asked.append(k))
    assert lite.cancel_lite_task(RUN, USER, ORG, object()) == {"ok": True}
    assert [(k["org_id"], k["target_id"], k["signal"], k["actor_id"]) for k in asked] == [(ORG, RUN, "cancel", "u")]


@pytest.mark.parametrize("status", ["completed", "failed", "verification_inconclusive", "rejected", "verifying"])
def test_a_run_that_has_ended_is_not_rewritten(stored, monkeypatch, status):
    stored({"id": RUN, "status": status})
    monkeypatch.setattr("app.services.agent_interrupt_service.request_interrupt", lambda *_a, **_k: pytest.fail("stopped"))
    with pytest.raises(HTTPException) as refused:
        lite.cancel_lite_task(RUN, USER, ORG, object())
    assert refused.value.status_code == 409


@pytest.mark.parametrize("status, group", [
    ("pending_approval", "waiting"), ("queued", "pending"), ("running", "processing"), ("completed", "completed"),
    ("verification_inconclusive", "review"), ("partial_success", "review"), ("something_new", "review"),
    ("failed", "failed"), ("rejected", "cancelled"), ("cancelled", "cancelled")])
def test_a_run_is_named_by_its_own_state_with_no_invented_progress(status, group):
    out = lite._build_task_out({"id": RUN, "status": status}, "W")
    assert (out["status"], out["run_status"]) == (group, status)
    assert "progress" not in out


@pytest.mark.parametrize("statuses, rate", [
    ([], None), (["running", "pending_approval", "cancelled"], None), (["completed", "failed", "running"], 50.0)])
def test_the_success_rate_counts_only_finished_work(stored, statuses, rate):
    stored(*({"id": str(i), "status": s} for i, s in enumerate(statuses)))
    summary = lite.get_lite_results(USER, ORG, object(), "30d")["summary"]
    assert (summary["success_rate"], summary["avg_completion_time_hours"]) == (rate, None)
