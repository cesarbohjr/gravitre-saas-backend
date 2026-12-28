"""Tests for the durable async agent-job queue (repo + endpoints)."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest

import app.operators.agent_jobs as jobs
import app.routers.agent_jobs as jobs_router
from app.auth.dependencies import get_current_user, get_org_context, require_capability
from app.config import get_settings
from app.main import app


class _Resp:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, store, table):
        self.store = store
        self.table = table
        self._op = None
        self._payload = None
        self._filters: list[tuple] = []
        self._order = None
        self._desc = False
        self._limit = None

    def insert(self, row):
        self._op, self._payload = "insert", row
        return self

    def select(self, *cols):
        self._op = "select"
        return self

    def update(self, payload):
        self._op, self._payload = "update", payload
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def lt(self, col, val):
        self._filters.append((col, "__lt__", val))
        return self

    def in_(self, col, vals):
        self._filters.append((col, "__in__", tuple(vals)))
        return self

    def order(self, col, desc=False):
        self._order = col
        self._desc = desc
        return self

    def limit(self, n):
        self._limit = n
        return self

    def _match(self, row):
        for filt in self._filters:
            if len(filt) == 3 and filt[1] == "__lt__":
                if not row.get(filt[0]) or row[filt[0]] >= filt[2]:
                    return False
            elif len(filt) == 3 and filt[1] == "__in__":
                col, _, vals = filt
                if row.get(col) not in vals:
                    return False
            else:
                col, val = filt
                if row.get(col) != val:
                    return False
        return True

    def execute(self):
        rows = self.store.setdefault(self.table, [])
        if self._op == "insert":
            r = dict(self._payload)
            r.setdefault("id", str(uuid.uuid4()))
            r.setdefault("attempts", r.get("attempts", 0) or 0)
            r.setdefault("max_attempts", r.get("max_attempts", 3))
            rows.append(r)
            return _Resp([dict(r)])
        if self._op == "select":
            res = [r for r in rows if self._match(r)]
            if self._order:
                res = sorted(res, key=lambda r: r.get(self._order) or "", reverse=self._desc)
            if self._limit:
                res = res[: self._limit]
            return _Resp([dict(r) for r in res])
        if self._op == "update":
            updated = []
            for r in rows:
                if self._match(r):
                    r.update(self._payload)
                    updated.append(dict(r))
            return _Resp(updated)
        return _Resp([])


class FakeSupabase:
    def __init__(self):
        self.store: dict = {}

    def table(self, name):
        return _Query(self.store, name)


# --- repository ------------------------------------------------------------


def test_create_get_scoped():
    c = FakeSupabase()
    job = jobs.create_job(c, "org-1", payload={"task": "do x"}, created_by="u1")
    assert job["status"] == "queued"
    assert jobs.get_job(c, "org-1", job["id"])["id"] == job["id"]
    assert jobs.get_job(c, "org-2", job["id"]) is None  # cross-org isolated


def test_claim_and_complete():
    c = FakeSupabase()
    jobs.create_job(c, "org-1", payload={"task": "x"})
    claimed = jobs.claim_next_job(c)
    assert claimed["status"] == "running" and claimed["attempts"] == 1
    assert jobs.claim_next_job(c) is None  # nothing left queued
    jobs.complete_job(c, claimed["id"], {"ok": True})
    assert jobs.get_job(c, "org-1", claimed["id"])["status"] == "completed"


def test_fail_requeue_then_fail():
    c = FakeSupabase()
    j = jobs.create_job(c, "org-1", payload={"task": "x"})
    j = jobs.claim_job_by_id(c, j["id"])  # under max(3) -> requeue
    jobs.fail_or_requeue_job(c, j, "boom")
    assert jobs.get_job(c, "org-1", j["id"])["status"] == "queued"
    j = jobs.claim_job_by_id(c, j["id"])
    jobs.fail_or_requeue_job(c, j, "boom")
    j = jobs.claim_job_by_id(c, j["id"])  # at max -> failed
    jobs.fail_or_requeue_job(c, j, "boom")
    assert jobs.get_job(c, "org-1", j["id"])["status"] == "failed"


async def test_a_job_whose_worker_died_is_closed_once_and_never_run_again(monkeypatch):
    c = FakeSupabase()

    def running(org, minutes, **kw):
        job = jobs.claim_job_by_id(c, jobs.create_job(c, org, created_by="u1", **kw)["id"])
        row = next(r for r in c.store["agent_jobs"] if r["id"] == job["id"])
        row["updated_at"] = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
        return dict(row)

    lost = running("org-1", 8, payload={"task": "x"})
    part = running("org-2", 8, kind="swarm_subtask", payload={"task": "y"})
    working = running("org-1", 6, payload={"task": "z"})
    allowed_longer = running("org-1", 8, payload={"task": "w", "timeout_seconds": 900})
    told, parents = [], []

    async def tell(settings, client, job, result):
        told.append((job["id"], job["status"], result["error"]))
        raise RuntimeError("mail is down")

    async def parent(settings, client, job):
        parents.append(job["id"])

    monkeypatch.setattr(jobs, "get_supabase_client", lambda settings: c)
    monkeypatch.setattr(jobs, "_notify_operator_job_finished", tell)
    monkeypatch.setattr(jobs, "_notify_swarm_job_finished", parent)
    for _ in range(2):
        await jobs._close_abandoned_jobs(None)

    assert sorted(told) == sorted((j["id"], "failed", jobs.ABANDONED_ERROR) for j in (lost, part))
    assert sorted(parents) == sorted([lost["id"], part["id"]])
    for job in (working, allowed_longer):
        assert jobs.get_job(c, "org-1", job["id"])["status"] == "running"
    assert jobs.claim_next_job(c) is None  # nothing went back in the queue
    # The old worker was only slow: its late result is refused.
    assert not jobs.complete_job(c, lost["id"], {"ok": True}, claim=lost)
    assert jobs.get_job(c, "org-1", lost["id"])["status"] == "failed"


def _long_running(c, org="org-1", **kw):
    job = jobs.claim_job_by_id(c, jobs.create_job(c, org, created_by="u1", payload={"task": "x"}, **kw)["id"])
    row = next(r for r in c.store["agent_jobs"] if r["id"] == job["id"])
    row["updated_at"] = (datetime.now(timezone.utc) - timedelta(minutes=8)).isoformat()
    return row


@pytest.mark.parametrize("change", [{"status": "completed"}, {"status": "cancelled"}, {"attempts": 2},
                                    {"updated_at": "2026-12-29T00:00:00+00:00"}])
def test_a_job_that_moved_on_after_it_was_read_is_left_alone(change):
    c = FakeSupabase()
    row = _long_running(c)
    read = dict(row)
    row.update(change)
    now = dict(row)
    assert jobs.fail_if_abandoned(c, read) is None
    assert row == now


async def test_one_bad_job_does_not_leave_another_closed_but_unreported(monkeypatch):
    c, told = FakeSupabase(), []
    rows = [_long_running(c) for _ in range(5)]
    rows[1]["payload"] = {"timeout_seconds": "soon"}
    close = jobs.fail_if_abandoned

    def flaky(client, job):
        if job["id"] == rows[2]["id"]:
            raise ConnectionError
        return close(client, job)

    async def tell(settings, client, job, result):
        told.append(job["id"])

    monkeypatch.setattr(jobs, "fail_if_abandoned", flaky)
    monkeypatch.setattr(jobs, "get_supabase_client", lambda settings: c)
    monkeypatch.setattr(jobs, "_notify_operator_job_finished", tell)
    await jobs._close_abandoned_jobs(None, limit=2)
    assert len(told) == 2  # a few per check
    await jobs._close_abandoned_jobs(None)
    assert sorted(told) == sorted(r["id"] for r in rows if r["status"] == "failed") == sorted(
        rows[i]["id"] for i in (0, 3, 4))


async def test_the_worker_checks_for_abandoned_jobs_and_still_runs_waiting_ones(monkeypatch):
    checked = []

    async def check(settings):
        checked.append(1)
        raise ConnectionError

    async def stop(timeout_seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr(jobs, "_close_abandoned_jobs", check)
    monkeypatch.setattr("app.workers.queue.dequeue_agent_execution_job", stop)
    with pytest.raises(asyncio.CancelledError):
        await jobs._worker_loop(1, None)
    assert checked == [1]


def test_a_lost_worker_cannot_finish_the_retry_of_its_job():
    c = FakeSupabase()
    lost = dict(_long_running(c))
    assert jobs.fail_if_abandoned(c, lost)
    assert jobs.retry_job(c, "org-1", lost["id"])["started_at"] is None
    retry = jobs.claim_job_by_id(c, lost["id"])
    assert retry["attempts"] == lost["attempts"]
    assert not jobs.complete_job(c, lost["id"], {"late": True}, claim=lost)
    assert jobs.complete_job(c, lost["id"], {"ok": True}, claim=retry)


def test_list_jobs_scoped_and_filtered():
    c = FakeSupabase()
    a = jobs.create_job(c, "org-1", payload={"task": "a"})
    jobs.create_job(c, "org-1", payload={"task": "b"})
    jobs.create_job(c, "org-2", payload={"task": "c"})  # other org
    org1 = jobs.list_jobs(c, "org-1", limit=10)
    assert len(org1) == 2
    assert all(j["org_id"] == "org-1" for j in org1)
    # status filter
    jobs.complete_job(c, a["id"], {"ok": True})
    completed = jobs.list_jobs(c, "org-1", status="completed")
    assert len(completed) == 1 and completed[0]["id"] == a["id"]


def test_cancel_and_retry():
    c = FakeSupabase()
    j = jobs.create_job(c, "org-1", payload={"task": "x"})
    assert jobs.cancel_job(c, "org-1", j["id"])["status"] == "cancelled"
    assert jobs.cancel_job(c, "org-1", j["id"]) is None  # already terminal
    assert jobs.retry_job(c, "org-1", j["id"])["status"] == "queued"
    assert jobs.retry_job(c, "org-2", j["id"]) is None  # cross-org cannot retry


# --- endpoints -------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clear():
    yield
    app.dependency_overrides.clear()


def _auth(org="org-1"):
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "u1"}
    app.dependency_overrides[get_org_context] = lambda: org
    app.dependency_overrides[require_capability("approve_writes")] = lambda: ({"user_id": "u1"}, org)


async def test_enqueue_returns_202(async_client, monkeypatch):
    _auth()
    fake = FakeSupabase()
    monkeypatch.setattr(jobs_router, "create_client", lambda *a, **k: fake)
    resp = await async_client.post(
        "/api/agent-jobs", headers={"Authorization": "Bearer t"}, json={"task": "investigate failures"}
    )
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "queued" and body["jobId"]
    assert body.get("kind") == "operator_task"


async def test_enqueue_with_agent_id_creates_agent_task(async_client, monkeypatch):
    _auth()
    fake = FakeSupabase()
    monkeypatch.setattr(jobs_router, "create_client", lambda *a, **k: fake)
    resp = await async_client.post(
        "/api/agent-jobs",
        headers={"Authorization": "Bearer t"},
        json={
            "task": "Reconcile CRM and billing for Acme",
            "agent_id": "agent-abc",
            "context": {"priority": "high", "useTrainingKnowledge": True},
        },
    )
    assert resp.status_code == 202
    body = resp.json()
    assert body["kind"] == "agent_task"
    assert body["status"] == "queued" and body["jobId"]
    stored = fake.store["agent_jobs"][0]
    assert stored["kind"] == "agent_task"
    assert stored["payload"]["agent_id"] == "agent-abc"
    assert stored["payload"]["context"]["priority"] == "high"
    assert stored["payload"]["context"]["agent_id"] == "agent-abc"


async def test_list_endpoint(async_client, monkeypatch):
    _auth()
    fake = FakeSupabase()
    monkeypatch.setattr(jobs_router, "create_client", lambda *a, **k: fake)
    await async_client.post("/api/agent-jobs", headers={"Authorization": "Bearer t"}, json={"task": "a"})
    await async_client.post("/api/agent-jobs", headers={"Authorization": "Bearer t"}, json={"task": "b"})
    resp = await async_client.get("/api/agent-jobs", headers={"Authorization": "Bearer t"})
    assert resp.status_code == 200
    assert len(resp.json()["jobs"]) == 2


async def test_get_missing_returns_404(async_client, monkeypatch):
    _auth()
    monkeypatch.setattr(jobs_router, "create_client", lambda *a, **k: FakeSupabase())
    resp = await async_client.get("/api/agent-jobs/nope", headers={"Authorization": "Bearer t"})
    assert resp.status_code == 404


async def test_unauthenticated_401(async_client):
    resp = await async_client.post("/api/agent-jobs", json={"task": "x"})
    assert resp.status_code == 401


async def test_cancel_then_retry_flow(async_client, monkeypatch):
    _auth()
    fake = FakeSupabase()
    monkeypatch.setattr(jobs_router, "create_client", lambda *a, **k: fake)
    enq = await async_client.post(
        "/api/agent-jobs", headers={"Authorization": "Bearer t"}, json={"task": "x"}
    )
    job_id = enq.json()["jobId"]
    cancelled = await async_client.post(f"/api/agent-jobs/{job_id}/cancel", headers={"Authorization": "Bearer t"})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    retried = await async_client.post(f"/api/agent-jobs/{job_id}/retry", headers={"Authorization": "Bearer t"})
    assert retried.status_code == 200 and retried.json()["status"] == "queued"
    # retry on a queued job is a 409 (not failed/cancelled)
    again = await async_client.post(f"/api/agent-jobs/{job_id}/retry", headers={"Authorization": "Bearer t"})
    assert again.status_code == 409


async def test_approve_and_reject_pending_job(async_client, monkeypatch):
    _auth()
    fake = FakeSupabase()
    monkeypatch.setattr(jobs_router, "create_client", lambda *a, **k: fake)
    enq = await async_client.post(
        "/api/agent-jobs", headers={"Authorization": "Bearer t"}, json={"task": "weekly report"}
    )
    job_id = enq.json()["jobId"]
    row = fake.store["agent_jobs"][0]
    row["status"] = "completed"
    row["result"] = {"requires_approval": True, "summary": "Weekly report ready"}

    approved = await async_client.post(
        f"/api/agent-jobs/{job_id}/approve",
        headers={"Authorization": "Bearer t"},
        json={"notes": "Looks good"},
    )
    assert approved.status_code == 200
    assert approved.json()["result"]["approval_status"] == "approved"

    row["result"] = {"requires_approval": True, "summary": "Needs another review"}
    rejected = await async_client.post(
        f"/api/agent-jobs/{job_id}/reject",
        headers={"Authorization": "Bearer t"},
        json={"reason": "Missing Q3 comparison"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["result"]["approval_status"] == "rejected"
    assert rejected.json()["status"] == "cancelled"


@pytest.mark.asyncio
async def test_run_operator_job_falls_back_when_ai_unavailable(monkeypatch):
    async def _boom(*args, **kwargs):
        raise RuntimeError("All AI providers failed")

    intel = type("I", (), {"execute_task": _boom})()
    monkeypatch.setattr("app.operators.agent_intelligence.get_agent_intelligence", lambda: intel)
    monkeypatch.setattr(
        "app.operators.agent_jobs.get_supabase_client",
        lambda settings: type("C", (), {"table": lambda self, name: type("Q", (), {"select": lambda *a, **k: self, "eq": lambda *a, **k: self, "limit": lambda *a, **k: self, "execute": lambda *a, **k: type("R", (), {"data": []})()})()})(),
    )
    monkeypatch.setattr("app.operators.agent_jobs._assert_job_runnable", lambda *a, **k: None)
    monkeypatch.setattr("app.operators.agent_jobs.apply_usage_with_overage", lambda **kwargs: None)
    monkeypatch.setattr("app.operators.agent_jobs.get_plan_for_org", lambda *a, **k: {})
    monkeypatch.setattr("app.operators.agent_jobs.get_current_period", lambda: ("2026-01-01", "2026-02-01"))
    monkeypatch.setattr(
        "app.operators.agent_jobs.build_ai_usage_metadata",
        lambda *a, **k: {"credits": 1},
    )

    job = {
        "id": "job-1",
        "org_id": "org-1",
        "environment": "production",
        "payload": {"task": "Monitor overdue invoices", "context": {"smoke": True}},
    }
    result = await jobs.run_operator_job(get_settings(), job)
    assert result["aiStatus"] == "degraded"
    assert result["finding_description"]
    assert result["action_title"]
    assert result["task"]["status"] == "planned"
    assert result["react_trace"] == []


@pytest.mark.asyncio
async def test_run_operator_job_includes_react_trace(monkeypatch):
    from app.operators.agent_intelligence import AgentResult

    async def _execute_task(*args, **kwargs):
        return AgentResult(
            summary="Weekly invoice monitoring plan ready.",
            answer="Weekly invoice monitoring plan ready.",
            react_status="completed",
            status="completed",
            confidence=82,
            persona="REVENUE_OPS",
            react_trace=[{"iteration": 1, "thought": "Drafted monitoring plan.", "action": None}],
            recommended_actions=["Schedule weekly finance digest"],
            model="gpt-5.5",
        )

    intel = type("I", (), {"execute_task": _execute_task})()
    monkeypatch.setattr("app.operators.agent_intelligence.get_agent_intelligence", lambda: intel)
    monkeypatch.setattr(
        "app.operators.agent_jobs.get_supabase_client",
        lambda settings: type("C", (), {"table": lambda self, name: type("Q", (), {"select": lambda *a, **k: self, "eq": lambda *a, **k: self, "limit": lambda *a, **k: self, "execute": lambda *a, **k: type("R", (), {"data": []})()})()})(),
    )
    monkeypatch.setattr("app.operators.agent_jobs._assert_job_runnable", lambda *a, **k: None)
    monkeypatch.setattr("app.operators.agent_jobs.apply_usage_with_overage", lambda **kwargs: None)
    monkeypatch.setattr("app.operators.agent_jobs.get_plan_for_org", lambda *a, **k: {})
    monkeypatch.setattr("app.operators.agent_jobs.get_current_period", lambda: ("2026-01-01", "2026-02-01"))
    monkeypatch.setattr(
        "app.operators.agent_jobs.build_ai_usage_metadata",
        lambda *a, **k: {"credits": 1},
    )

    job = {
        "id": "job-2",
        "org_id": "org-1",
        "environment": "production",
        "payload": {"task": "Monitor overdue invoices", "context": {"smoke": True}},
    }
    result = await jobs.run_operator_job(get_settings(), job)
    assert result["aiStatus"] == "ok"
    assert result["persona"] == "REVENUE_OPS"
    assert len(result["react_trace"]) == 1
    assert result["react_trace"][0]["thought"]
    assert result.get("report_content")
    assert result.get("destination") == "export"


def test_resolve_deliverable_content_uses_answer():
    content = jobs._resolve_deliverable_content(
        {
            "answer": "Found 2 Apollo lists ready for membership.",
            "summary": "ignored when answer present",
        }
    )
    assert "Apollo lists" in content


def test_resolve_push_destination_from_wizard_context():
    destination = jobs._resolve_push_destination(
        {"payload": {"context": {"destinations": ["HubSpot", "Slack"]}}, "result": {}},
        {},
    )
    assert destination == "hubspot"


def test_push_job_deliverable_export_without_connector(monkeypatch):
    store = {
        "agent_jobs": [
            {
                "id": "job-push-1",
                "org_id": "org-1",
                "status": "completed",
                "payload": {"context": {"destinations": ["Export"]}},
                "result": {
                    "answer": "Membership plan ready for MSP Prospects.",
                    "approval_status": "approved",
                },
            }
        ]
    }

    class _Client:
        def table(self, name):
            return _Query(store, name)

    client = _Client()
    monkeypatch.setattr(jobs, "get_job", lambda c, org, jid: store["agent_jobs"][0])
    out = jobs.push_job_deliverable(
        client,
        "org-1",
        "job-push-1",
        user_id="user-1",
        settings=get_settings(),
    )
    assert out["ok"] is True
    assert out["destination"] == "export"
    assert store["agent_jobs"][0]["result"]["push_status"] == "exported"


def _single_job_client(row):
    store = {"agent_jobs": [row]}

    class _Client:
        def table(self, name):
            return _Query(store, name)

    return _Client(), store


@pytest.mark.parametrize(
    ("status", "result", "fragment"),
    [
        ("completed", {"answer": "Plan", "requires_approval": True}, "Approve this output"),
        ("cancelled", {"answer": "Plan", "approval_status": "rejected"}, "rejected"),
        ("completed", {"answer": "Plan", "approval_status": "rejected"}, "rejected"),
        ("failed", {"answer": "Plan"}, "failed"),
        ("running", {"answer": "Plan"}, "not ready"),
    ],
)
def test_push_refuses_without_server_side_prerequisites(monkeypatch, status, result, fragment):
    row = {"id": "job-gate", "org_id": "org-1", "status": status, "payload": {}, "result": dict(result)}
    client, store = _single_job_client(row)
    monkeypatch.setattr(jobs, "get_job", lambda c, org, jid: store["agent_jobs"][0])
    with pytest.raises(jobs.DeliveryBlocked) as exc:
        jobs.push_job_deliverable(client, "org-1", "job-gate", user_id="u", settings=get_settings())
    assert fragment.lower() in str(exc.value).lower()
    assert "pushed_at" not in store["agent_jobs"][0]["result"]


def test_push_allowed_when_no_approval_was_required(monkeypatch):
    row = {"id": "job-free", "org_id": "org-1", "status": "completed", "payload": {}, "result": {"answer": "Plan"}}
    client, store = _single_job_client(row)
    monkeypatch.setattr(jobs, "get_job", lambda c, org, jid: store["agent_jobs"][0])
    out = jobs.push_job_deliverable(client, "org-1", "job-free", user_id="u", settings=get_settings())
    assert out["ok"] is True


def test_approve_records_decision_without_rewriting_output(monkeypatch):
    structured = {"summary": "Two accounts at risk", "risks": ["Churn"], "owner_note": None}
    row = {
        "id": "job-ap",
        "org_id": "org-1",
        "status": "completed",
        "payload": {},
        "result": {"answer": structured, "summary": "Raw summary", "requires_approval": True},
    }
    client, store = _single_job_client(row)
    monkeypatch.setattr(jobs, "get_job", lambda c, org, jid: store["agent_jobs"][0])
    monkeypatch.setattr(
        "app.services.approval_record_service.finalize_contract_approval", lambda *a, **k: None
    )
    jobs.approve_job(client, "org-1", "job-ap", approver_id="u")
    saved = store["agent_jobs"][0]
    assert saved["result"]["approval_status"] == "approved"
    assert saved["result"]["answer"] == structured
    assert saved["result"]["summary"] == "Raw summary"
    assert "pushed_at" not in saved["result"]
    assert "push_status" not in saved["result"]


def test_edit_keeps_original_answer_and_flags_post_approval_edit(monkeypatch):
    original = {"summary": "First draft", "extra": 3}
    row = {
        "id": "job-ed",
        "org_id": "org-1",
        "status": "completed",
        "payload": {},
        "result": {"answer": original, "approval_status": "approved"},
    }
    client, store = _single_job_client(row)
    monkeypatch.setattr(jobs, "get_job", lambda c, org, jid: store["agent_jobs"][0])
    jobs.update_job_deliverable(client, "org-1", "job-ed", content='{"summary": "Second", "extra": 3}')
    jobs.update_job_deliverable(client, "org-1", "job-ed", content='{"summary": "Third", "extra": 3}')
    saved = store["agent_jobs"][0]["result"]
    assert saved["original_answer"] == original
    assert saved["answer"] == '{"summary": "Third", "extra": 3}'
    assert saved["edited_after_approval"] is True


@pytest.mark.parametrize("status", ["cancelled", "failed", "running"])
def test_edit_refused_for_non_completed_jobs(monkeypatch, status):
    row = {"id": "job-x", "org_id": "org-1", "status": status, "payload": {}, "result": {"answer": "a"}}
    client, store = _single_job_client(row)
    monkeypatch.setattr(jobs, "get_job", lambda c, org, jid: store["agent_jobs"][0])
    with pytest.raises(jobs.DeliveryBlocked):
        jobs.update_job_deliverable(client, "org-1", "job-x", content="new")
    assert store["agent_jobs"][0]["result"] == {"answer": "a"}


def _slack_job_row():
    return {
        "id": "job-slack",
        "org_id": "org-1",
        "status": "completed",
        "payload": {"context": {"destinations": ["Slack"]}},
        "result": {"answer": "Plan", "approval_status": "approved"},
    }


def test_push_failure_is_not_recorded_as_sent(monkeypatch):
    import app.services.tool_service as tool_service
    from app.services.tool_types import NormalizedResult

    client, store = _single_job_client(_slack_job_row())
    monkeypatch.setattr(jobs, "get_job", lambda c, org, jid: store["agent_jobs"][0])
    monkeypatch.setattr(
        tool_service,
        "invoke_tool",
        lambda ctx, action, params: NormalizedResult(
            success=False, action=action, error_code="auth_expired", error_message="Slack token expired"
        ),
    )
    with pytest.raises(ValueError, match="Slack token expired"):
        jobs.push_job_deliverable(client, "org-1", "job-slack", user_id="u", settings=get_settings())
    persisted = store["agent_jobs"][0]["result"]
    assert "pushed_at" not in persisted
    assert persisted.get("push_status") != "sent"


def test_push_uncertain_outcome_is_recorded_and_not_claimed(monkeypatch):
    import app.services.tool_service as tool_service
    from app.services.tool_types import NormalizedResult

    client, store = _single_job_client(_slack_job_row())
    monkeypatch.setattr(jobs, "get_job", lambda c, org, jid: store["agent_jobs"][0])
    monkeypatch.setattr(
        tool_service,
        "invoke_tool",
        lambda ctx, action, params: NormalizedResult(
            success=False, action=action, error_code="outcome_uncertain", error_message="connection reset"
        ),
    )
    with pytest.raises(jobs.DeliveryBlocked, match="before pushing again"):
        jobs.push_job_deliverable(client, "org-1", "job-slack", user_id="u", settings=get_settings())
    persisted = store["agent_jobs"][0]["result"]
    assert persisted["push_status"] == "outcome_uncertain"
    assert "pushed_at" not in persisted


def test_persisted_uncertain_push_cannot_dispatch_again(monkeypatch):
    from unittest.mock import Mock

    import app.services.tool_service as tool_service

    row = _slack_job_row()
    row["result"]["push_status"] = "outcome_uncertain"
    row["result"]["push_attempted_at"] = "2026-12-08T12:00:00Z"
    client, store = _single_job_client(row)
    monkeypatch.setattr(jobs, "get_job", lambda c, org, jid: store["agent_jobs"][0])
    provider = Mock(side_effect=AssertionError("An unresolved delivery must not invoke the provider"))
    monkeypatch.setattr(tool_service, "invoke_tool", provider)
    before = dict(store["agent_jobs"][0]["result"])

    for user in ("original-requester", "another-authorized-requester"):
        with pytest.raises(jobs.DeliveryBlocked, match="before pushing again"):
            jobs.push_job_deliverable(client, "org-1", "job-slack", user_id=user, settings=get_settings())

    provider.assert_not_called()
    assert store["agent_jobs"][0]["result"] == before
