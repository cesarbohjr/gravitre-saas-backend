"""The audit log tells a person's own act from what Gravitre did for them (W9)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.logging import user_id_ctx
from app.workflows import audit, repository

ORG, ANA, RUN, VERSION = (str(uuid4()) for _ in range(4))


class _Rows:
    def __init__(self, log: list, table: str) -> None:
        self.log, self.name, self.row = log, table, None

    def insert(self, row):
        self.row = row
        return self

    def select(self, *_a, **_k):
        return self

    eq = limit = select

    def execute(self):
        if self.row is not None:
            self.log.append((self.name, self.row))
            return SimpleNamespace(data=[{"id": str(uuid4()), **self.row}])
        return SimpleNamespace(data=[{"workflow_version_id": VERSION}] if self.name == "workflow_runs" else [])


@pytest.fixture
def log():
    rows: list = []
    return SimpleNamespace(rows=rows, client=SimpleNamespace(table=lambda name: _Rows(rows, name)))


@pytest.fixture
def signed_in():
    token = user_id_ctx.set(ANA)
    yield
    user_id_ctx.reset(token)


def said(log) -> dict:
    found = [row for name, row in log.rows if name == "audit_logs"]
    assert len(found) == 1
    return found[0]["details"]


def write(log, actor=ANA, **metadata) -> dict:
    audit.write_audit_event(log.client, ORG, actor, "workflow.updated", "workflow", RUN, metadata)
    return said(log)


def test_a_persons_own_request_says_a_person_did_it(log, signed_in):
    assert write(log)["done_by"] == "person"


def test_what_gravitre_does_for_someone_says_so_even_inside_their_request(log, signed_in):
    with audit.by_itself():
        details = write(log)
    assert (details["done_by"], details["done_for"]) == ("gravitre", ANA)


def test_the_system_has_no_one_to_name(log):
    details = write(log, actor="system")
    assert details["done_by"] == "gravitre" and "done_for" not in details


def test_when_it_isnt_known_nothing_is_claimed(log, signed_in):
    assert "done_by" not in write(log, actor=str(uuid4()))


def test_a_failure_inside_ends_the_marking(log, signed_in):
    with pytest.raises(ValueError), audit.by_itself():
        raise ValueError
    assert write(log)["done_by"] == "person"


def test_a_task_the_server_starts_by_itself_keeps_saying_so_and_others_dont(log, signed_in):
    async def server():
        audit.by_itself_from_here()
        return await asyncio.create_task(asyncio.to_thread(audit._who_did_it, ANA))

    async def both():
        return await asyncio.create_task(server()), audit._who_did_it(ANA)

    assert asyncio.run(both()) == ({"done_by": "gravitre", "done_for": ANA}, {"done_by": "person"})


@pytest.mark.parametrize(("decision", "comment", "reason"), [
    ("approved", "Looks right", None), ("rejected", "Wrong customer", "Wrong customer"), ("rejected", None, None)])
def test_a_step_decision_names_the_person_the_step_and_the_version(log, signed_in, decision, comment, reason):
    repository.emit_step_decision(log.client, ORG, ANA, RUN, "ask-finance", decision, comment)
    details = said(log)
    assert details["approval_status"] == decision and details["step_id"] == "ask-finance"
    assert details["version_id"] == VERSION and details["done_by"] == "person" and details.get("reason") == reason


def test_a_step_nobody_answered_is_not_put_on_a_person(log):
    repository.emit_step_decision(log.client, ORG, "system", RUN, "ask-finance", "expired", "approval_gate_expired")
    details = said(log)
    assert details["done_by"] == "gravitre" and details["reason"] == "approval_gate_expired"


def test_a_rejected_run_keeps_its_reason_and_version(log, signed_in):
    repository.emit_execute_rejected(log.client, ORG, ANA, RUN, "Not this month")
    details = said(log)
    assert details["reason"] == "Not this month" and details["version_id"] == VERSION


def test_a_version_that_cant_be_read_doesnt_lose_the_decision(log, signed_in, monkeypatch):
    table = log.client.table
    monkeypatch.setattr(log.client, "table", lambda name: 1 / 0 if name == "workflow_runs" else table(name))
    repository.emit_step_decision(log.client, ORG, ANA, RUN, "ask-finance", "approved", None)
    assert "version_id" not in said(log)


def test_a_batch_decision_names_its_step_its_items_and_the_reason(log, signed_in, monkeypatch):
    from app.routers import workflows as wf

    run = {"id": RUN, "org_id": ORG, "status": wf.RUN_STATUS_AWAITING_APPROVAL, "parameters": {}}
    for name, value in {"get_supabase_client": lambda _s: log.client, "_require_graph_approval_admin": lambda *a, **k: "admin", "_refuse_if_unpaid": lambda *a, **k: None,
                        "_under_rules_now": lambda *a: run, "_refuse_unless_run_approver": lambda *a, **k: None, "get_run_with_steps": lambda *a, **k: run,
                        "_refuse_requester_write_approval": lambda *a, **k: None}.items():
        monkeypatch.setattr(wf, name, value)
    batch = {"id": "b", "run_id": RUN, "node_id": "check-list", "status": "pending", "items": [{"item_key": k, "label": k, "status": "pending"} for k in ("one", "two", "three")]}
    monkeypatch.setattr("app.workflows.approval_batch_service.get_active_batch_for_run", lambda *a, **k: batch)
    monkeypatch.setattr("app.workflows.approval_batch_service.apply_batch_decisions", lambda *a, **k: batch)
    body = wf.ApprovalBatchDecideRequest(resume=False, decisions=[{"itemKey": "one", "decision": "approved", "comment": "fine"}, {"itemKey": "two", "decision": "rejected", "comment": "Wrong price"}])
    wf.decide_run_approval_batch(RUN, body, {"user_id": ANA}, ORG, "production", SimpleNamespace(disable_execute=False))
    yes, no = [row["details"] for name, row in log.rows if name == "audit_logs"]
    assert {k: yes[k] for k in ("approval_status", "step_id", "items", "version_id", "done_by")} == {
        "approval_status": "approved", "step_id": "check-list", "items": ["one"], "version_id": VERSION, "done_by": "person"}
    assert (no["approval_status"], no["items"], no["reason"], "reason" in yes) == ("rejected", ["two"], "Wrong price", False)


@pytest.mark.parametrize("run", [RUN, None], ids=["in a run", "outside one"])  # The id is made up each time; the name must not be.
def test_a_failure_says_where_to_look_and_not_what_an_app_answered(log, run):
    from app.services import execution_outcome as outcome

    event = outcome.ExecutionOutcomeEvent(
        org_id=ORG, status="failed", source="workflow", actor_id=ANA, run_id=run, error_summary='Request failed (422): {"message": "Jane Doe"}',
        metadata={"conversation_id": RUN, "action_args": {"to": "Jane Doe"}, "step_results": ["Jane Doe"], "invoke_action": "linear.issues.get"})
    outcome._write_audit(log.client, event, "failed")
    details = said(log)
    assert "Jane" not in str(details) and details["error_message"] == outcome.FAILED_SEE_THE_RECORD
    assert run or details["invoke_action"] == "linear.issues.get"


@pytest.mark.parametrize(("error", "kept"), [("app", False), ("own", True)])
def test_a_tool_that_fails_keeps_gravitres_reason_and_not_the_apps(monkeypatch, error, kept):
    """Some connectors put the app's whole answer in the error itself."""
    from unittest.mock import MagicMock

    from app.services import tool_service
    from app.services.tool_types import ToolContext, ToolValidationError

    noted = []
    monkeypatch.setattr(tool_service, "_write_tool_audit", lambda _ctx, _action, _cid, name, details=None: noted.append((name, details)))

    def fails(*_a, **_k):
        raise ToolValidationError("Request failed (422): Jane Doe", details={"body": "Jane Doe", "status_code": 422})

    monkeypatch.setattr(tool_service, "_resolve_tool_executor", lambda *_a, **_k: fails if error == "app" else lambda *_x: None)
    if error == "own":
        monkeypatch.setattr(tool_service, "refuse_fields_the_app_does_not_have", fails)
    monkeypatch.setattr("app.services.read_preflight.enforce_invoke_preflight", lambda _ctx, _action, params: params)
    settings = SimpleNamespace(write_authority_mode="shadow", write_invoke_idempotency_enabled=False, private_connector_runtime_enabled=False, disable_connectors=False)
    found = tool_service.invoke_tool(ToolContext(settings=settings, client=MagicMock(), org_id=ORG, actor_id=ANA), "freshservice.tickets.get", {"ticket_id": 1})
    details = dict(noted)["tool.invoke.failed"]
    assert not found.success and "Jane" in str(found.error_message)  # Whoever asked still sees it.
    assert ("Jane" in details["error"]) is kept and details["vendor_details"] == {"status_code": 422} and details["error_code"]
