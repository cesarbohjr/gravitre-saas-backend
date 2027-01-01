"""An unpaid, paused or expired workspace starts nothing new, whichever way it is asked. Reading and stopping stay open."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.billing import entitlement_service as billing
from app.core import org_state_cache
from app.services import ai_guardrails
from tests.support.approval_rules import rules_unchanged  # noqa: F401

ORG = "aaaaaaaa-0000-4000-8000-000000000001"


@pytest.fixture
def unpaid(monkeypatch):
    def refuse(_client, _org):
        raise billing.PlanRequiredError("past_due")

    monkeypatch.setattr(billing, "assert_org_not_blocked", refuse)


REAL_RULE = billing.assert_org_can_start_work  # Taken before the fixture that lets bare stand-ins through.


class Rows:
    """A database with one workspace: its billing row, its settings, and nothing else."""

    def __init__(self, billing_row, settings=None):
        self.tables = {"org_billing": [billing_row] if billing_row else [], "organizations": [{"settings": settings or {}}]}

    def table(self, name):
        data = self.tables[name]  # Anything else is a write or a read the refusal should have come before.

        class Query:
            def __getattr__(self, _name):
                return lambda *_a, **_k: self

            def execute(self):
                return SimpleNamespace(data=data)

        return Query()


PAST = "2020-01-01T00:00:00+00:00"


@pytest.mark.parametrize("row, settings, refused", [
    ({"billing_status": "past_due"}, None, "past_due"), ({"billing_status": "canceled"}, None, "canceled"),
    ({"billing_status": "trialing", "current_period_end": PAST}, None, "trial_expired"),
    (None, {"billing": {"trial_ends_at": PAST}}, "trial_expired"),
    ({"billing_status": "active"}, None, None), (None, None, None), ({"billing_status": "past_due"}, {"marketplace": {"sandbox": True}}, None)])
def test_the_saved_billing_row_decides(row, settings, refused, monkeypatch):
    from app.workflows.repository import create_execute_run

    monkeypatch.setattr(billing, "assert_org_can_start_work", REAL_RULE)
    client = Rows(row, settings)
    monkeypatch.setattr("app.billing.service.get_supabase_client", lambda _s: client)
    ai = SimpleNamespace(ai_hard_budget_enabled=False)
    if refused:
        with pytest.raises(billing.PlanRequiredError) as said:
            create_execute_run(client, ORG, "wf", "u", {}, {}, "h", "running", "approved", 0, [])
        assert said.value.detail["subscription_status"] == refused
        with pytest.raises(ai_guardrails.AIBudgetExceededError):
            ai_guardrails.enforce_budget(ORG, ai)
    else:
        with pytest.raises(KeyError, match="workflow_runs"):  # Past the check, and on to saving the run.
            create_execute_run(client, ORG, "wf", "u", {}, {}, "h", "running", "approved", 0, [])
        ai_guardrails.enforce_budget(ORG, ai)


def test_a_fault_in_the_rule_is_not_mistaken_for_a_stand_in(monkeypatch):
    monkeypatch.setattr(billing, "resolve_billing_state", lambda **_k: None)
    with pytest.raises(TypeError):
        billing.assert_org_can_start_work(Rows({"billing_status": "active"}), ORG)


class NoWrites:
    def __getattr__(self, name):
        raise AssertionError(f"the database was used: {name}")


def test_no_run_is_created(unpaid):
    from app.workflows.repository import create_execute_run

    with pytest.raises(HTTPException) as refused:
        create_execute_run(NoWrites(), ORG, "wf", "u", {}, {}, "h", "running", "approved", 0, [])
    assert refused.value.status_code == 402


def test_no_model_is_called(unpaid, monkeypatch):
    monkeypatch.setattr("app.billing.service.get_supabase_client", lambda _s: object())
    with pytest.raises(ai_guardrails.AIBudgetExceededError, match="subscription"):
        ai_guardrails.enforce_budget(ORG, SimpleNamespace(ai_hard_budget_enabled=False))


def test_a_failed_lookup_does_not_take_ai_down(monkeypatch):
    def broken(*_a):
        raise RuntimeError("no database")

    monkeypatch.setattr("app.billing.service.get_supabase_client", broken)
    ai_guardrails.enforce_budget(ORG, SimpleNamespace(ai_hard_budget_enabled=False))


@pytest.mark.parametrize("path", [
    "/api/approvals/r1/approve", "/api/plays/sla/runs", "/api/goals/objectives", "/api/goals/objectives/o1/execute",
    "/api/goals/objectives/o1/replan", "/api/workflows/w1/execute", "/api/workflows/w1/ai/draft", "/api/voice/tts", "/api/voice/stt",
    "/api/voice/session/turn", "/api/voice-gateway/sessions", "/api/training/jobs", "/api/ml/models/m1/deploy",
    "/api/connectors/c1/notion-sync/run", "/api/knowledge/connectors/c1/sync", "/api/extension/chat", "/api/chat"])
def test_starting_work_is_refused_up_front(path):
    assert billing.should_gate_path(path, "POST")


@pytest.mark.parametrize("method, path", [
    ("GET", "/api/goals/objectives"), ("GET", "/api/plays/sla/runs"), ("GET", "/api/approvals"), ("POST", "/api/approvals/r1/reject"),
    ("POST", "/api/runs/r1/cancel"), ("POST", "/api/runs/r1/reject"), ("POST", "/api/goals/objectives/o1/pause"), ("DELETE", "/api/training/datasets/d1"),
    ("POST", "/api/training/jobs/j1/cancel"), ("POST", "/api/assistant/chat/stop"), ("POST", "/api/agent-jobs/j1/cancel"),
    ("POST", "/api/agent-jobs/j1/reject"), ("POST", "/api/agent-jobs/j1/pause"), ("POST", "/api/agent-swarm/s1/cancel"),
    ("POST", "/api/lite/tasks/t1/cancel"), ("POST", "/api/agents/a1/stop"), ("POST", "/api/runs/r1/pause"),
    ("DELETE", "/api/connectors/c1"), ("POST", "/api/billing/checkout"), ("DELETE", f"/api/organizations/{ORG}"), ("POST", "/api/voice/session/cancel")])
def test_reading_stopping_paying_and_leaving_stay_open(method, path):
    assert not billing.should_gate_path(path, method)


def test_a_paid_answer_is_remembered_until_billing_changes(monkeypatch):
    asked = []
    monkeypatch.setattr(org_state_cache, "cache_allowed", lambda _c: True)
    monkeypatch.setattr(billing, "assert_org_not_blocked", lambda _c, org: asked.append(org))
    org_state_cache.can_start_work_cache.clear()
    for _ in range(3):
        billing.assert_org_can_start_work(object(), ORG)
    assert asked == [ORG]
    org_state_cache.invalidate_org_state(ORG)
    billing.assert_org_can_start_work(object(), ORG)
    assert asked == [ORG, ORG]


class Socket:
    headers: dict = {}

    def __init__(self):
        self.said = []

    async def accept(self): ...
    async def send_json(self, body): self.said.append(body)
    async def close(self, code): self.said.append(code)


def broken(*_a):
    raise RuntimeError("no database")


@pytest.mark.parametrize("fault, error_class, code", [(None, "plan_required", 1008), (broken, "unavailable", 1011)])
def test_a_voice_session_is_refused_before_it_opens(fault, error_class, code, unpaid, monkeypatch):
    from app.routers import pipecat_voice as voice

    if fault:
        monkeypatch.setattr(billing, "assert_org_can_start_work", fault)

    monkeypatch.setattr(voice, "get_settings", lambda: SimpleNamespace(voice_pipecat_enabled=True))
    monkeypatch.setattr(voice, "_pipecat_available", lambda: True)
    monkeypatch.setattr(voice, "_token_from_websocket", lambda _w: "t")
    monkeypatch.setattr(voice, "decode_supabase_jwt", lambda *_a: {"sub": "u1"})
    monkeypatch.setattr(voice, "_resolve_session_access", lambda *_a, **_k: {"client": object(), "org_id": ORG, "agent": None})
    socket = Socket()
    asyncio.run(voice.pipecat_voice_ws(socket, None, None, None, None))
    assert [socket.said[0]["error_class"], socket.said[1]] == [error_class, code]
    assert "no database" not in json.dumps(socket.said[0]) and ("subscription" in json.dumps(socket.said[0])) == (not fault)


class OneRow(NoWrites):
    """Answers a read of one table, and nothing else."""

    def __init__(self, name, row):
        self.name, self.row = name, row

    def table(self, name):
        assert name == self.name, f"went on to {name}"
        row = self.row

        class Query:
            def __getattr__(self, asked):
                assert asked in ("select", "eq", "limit", "execute"), asked
                return (lambda: SimpleNamespace(data=[row])) if asked == "execute" else (lambda *_a, **_k: self)

        return Query()


@pytest.mark.parametrize("fault, code", [(None, 1008), (broken, 1011)])
def test_a_phone_call_is_closed_before_any_speech(fault, code, unpaid, monkeypatch):
    from app.routers import voice_gateway as phone

    if fault:
        monkeypatch.setattr(billing, "assert_org_can_start_work", fault)
    monkeypatch.setattr(phone, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(phone, "get_supabase_client", lambda _s: OneRow("voice_pstn_sessions", {"id": "c1", "org_id": ORG}))
    socket = Socket()
    asyncio.run(phone.pstn_media_stream_ws(socket, "c1"))
    assert socket.said == [code]


def _gate(monkeypatch, status):
    from app.routers import workflows

    run = {"id": "r1", "run_type": "execute", "status": status, "workflow_id": "w", "steps": [{"id": "s"}], "parameters": {}}
    for name, value in {
            "get_supabase_client": lambda _s: NoWrites(), "require_feature": lambda *_a: None, "get_plan_for_org": lambda *_a: {},
            "widen_to_member_role": lambda *_a: "admin", "_require_graph_approval_admin": lambda *_a: "admin", "has_capability": lambda *_a: True,
            "get_run_with_steps": lambda *_a: dict(run), "_refuse_unless_run_approver": lambda *_a, **_k: None,
            "_refuse_requester_write_approval": lambda *_a, **_k: None}.items():
        monkeypatch.setattr(workflows, name, value)
    return workflows


SETTINGS, USER, RUN = SimpleNamespace(disable_execute=False), {"user_id": "u"}, "11111111-0000-4000-8000-000000000001"


def test_approving_a_waiting_run_is_refused_before_it_is_saved(unpaid, monkeypatch):
    workflows = _gate(monkeypatch, "pending_approval")
    monkeypatch.setattr("app.services.interrupted_start_recovery.never_set_up", lambda *_a: False)
    monkeypatch.setattr("app.services.objective_review_eligibility.is_objective_run", lambda _r: False)
    with pytest.raises(HTTPException) as refused:
        workflows._decide_approval(RUN, SimpleNamespace(comment=None), USER, ORG, "production", SETTINGS)
    assert refused.value.status_code == 402


def _after_a_rejection(monkeypatch, writes):
    monkeypatch.setattr("app.workflows.execution_engine_runtime.paused_gate_rejection_releases_write", lambda *_a, **_k: writes)


@pytest.mark.parametrize("decision, writes_after_rejection, refused", [
    ("approved", False, True), ("rejected", False, False), ("rejected", True, True)])
def test_a_waiting_step_can_only_be_rejected_if_that_ends_it(decision, writes_after_rejection, refused, unpaid, monkeypatch):
    workflows = _gate(monkeypatch, "awaiting_approval")
    _after_a_rejection(monkeypatch, writes_after_rejection)
    resumed = []

    def resume(**asked):
        resumed.append(asked["decision"])
        raise HTTPException(status_code=418)

    monkeypatch.setattr("app.workflows.execution_engine.resume_workflow_graph", resume)
    with pytest.raises(HTTPException) as answer:
        workflows.resume_graph_run(RUN, SimpleNamespace(decision=decision, comment=None, target_confirmation=None), USER, ORG,
                                   "production", SETTINGS)
    assert (answer.value.status_code, resumed) == ((402, []) if refused else (418, ["rejected"]))


@pytest.mark.parametrize("already, decision, resume, writes_after_rejection, refused", [
    ("pending", "approved", False, False, True), ("approved", "approved", True, False, True), ("approved", "rejected", True, False, True),
    ("rejected", "rejected", True, False, False), ("rejected", "rejected", True, True, True), ("pending", "rejected", False, True, False)])
def test_a_batch_that_releases_work_is_refused_before_it_is_saved(already, decision, resume, writes_after_rejection, refused, unpaid, monkeypatch):
    workflows = _gate(monkeypatch, "awaiting_approval")
    _after_a_rejection(monkeypatch, writes_after_rejection)
    monkeypatch.setattr("app.workflows.approval_batch_service.get_active_batch_for_run", lambda *_a: {
        "id": "b", "items": [{"item_key": "a", "status": "pending"}, {"item_key": "b", "status": already}]})

    def save(*_a, **_k):
        raise HTTPException(status_code=418)

    monkeypatch.setattr("app.workflows.approval_batch_service.apply_batch_decisions", save)
    body = SimpleNamespace(resume=resume, decisions=[
        SimpleNamespace(item_key="a", decision=decision, route_to_node_id=None, model_dump=lambda **_k: {})])
    with pytest.raises(HTTPException) as answer:
        workflows.decide_run_approval_batch(RUN, body, USER, ORG, "production", SETTINGS)
    assert answer.value.status_code == (402 if refused else 418)


def test_a_schedule_missed_while_unpaid_is_skipped_not_saved_up(monkeypatch):
    from app.services import workflow_schedule_service as schedules

    moved = []

    def refuse(**_k):
        raise billing.PlanRequiredError("past_due")

    for name, value in {"_current_schedule": lambda *_a: {}, "_window_has_receipt": lambda *_a: False, "_admission_ready": lambda *_a: True,
                        "_execute_scheduled_workflow": refuse, "_advance_schedule": lambda *_a, **k: moved.append(k["last_run_at"])}.items():
        monkeypatch.setattr(schedules, name, value)
    out = schedules.dispatch_single_schedule(object(), object(), {"id": "s", "org_id": ORG, "workflow_id": "w", "next_run_at": PAST}, actor_id="u")
    assert (out["status"], out["reason"], moved) == ("skipped", "plan_required", [None])


def test_a_lite_task_is_refused_before_anything_is_saved(unpaid, monkeypatch):
    from app.routers import lite

    monkeypatch.setattr(lite, "shared_service_client", lambda *_a: OneRow("workflow_defs", {"id": "w", "definition": {}}))
    with pytest.raises(HTTPException) as refused:
        asyncio.run(lite.assign_lite_work({"workflow_id": RUN}, USER, ORG, "production", SimpleNamespace()))
    assert refused.value.status_code == 402


@pytest.mark.parametrize("then, on_reject, releases", [("write", "skip", True), ("read", "skip", False), ("write", "fail_workflow", False)])
def test_the_real_graph_says_whether_a_rejection_releases_work(then, on_reject, releases):
    from app.routers.workflows import _step_decision_releases_work
    from tests.routers import test_run_approver_rules_followup as graphs

    graph = graphs._with_on_reject(graphs.WRITE_GRAPH if then == "write" else graphs.READ_GRAPH, on_reject)
    assert _step_decision_releases_work(graphs._gate_run(graph), "rejected") is releases
