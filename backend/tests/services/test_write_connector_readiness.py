"""Nexus N4 gap 9: a disconnected connector stops a run write before dispatch, not after.

Before: the run dispatch commit went first and the executor's credential fetch then raised
``ToolConnectorNotConnectedError``. Nothing was sent, but the claim was finalized ``uncertain``
and the run needed reconciliation. Now the refusal comes before the commit: nothing is
committed, the claim settles as failed, and the error says the connector is not connected.
"""
from __future__ import annotations

import json
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services import tool_service
from app.services import write_connector_readiness as readiness
from app.services.tool_types import ToolConnectorNotConnectedError, ToolValidationError
from app.services.write_invoke_idempotency import (
    WriteClaimResult,
    WriteDispatchResult,
    WriteFinalizeResult,
)

ACTION = "hubspot.contacts.update"


def _ctx(connector_id=None, disable=False):
    return SimpleNamespace(client=MagicMock(), org_id="org-1", environment_name="production",
                           connector_id=connector_id, settings=SimpleNamespace(disable_connectors=disable))


@pytest.fixture
def lookups(monkeypatch):
    state = {"by_id": None, "by_type": None, "rows": []}
    monkeypatch.setattr("app.connectors.repository.get_connector", lambda *_a, **_k: state["by_id"])
    monkeypatch.setattr("app.connectors.repository.get_connector_by_type", lambda *_a, **_k: state["by_type"])
    monkeypatch.setattr(readiness, "_vendor_rows", lambda *_a, **_k: state["rows"])
    return state


@pytest.mark.parametrize("status", sorted(readiness.DISCONNECTED_STATUSES))
def test_a_named_connector_that_is_disconnected_is_refused(lookups, status):
    lookups["by_id"] = {"id": "c-1", "status": status}
    with pytest.raises(ToolConnectorNotConnectedError, match="nothing was sent"):
        readiness.assert_write_connector_ready(_ctx(), ACTION, {"connector_id": "c-1"})


def test_a_named_connector_that_no_longer_exists_is_refused(lookups):
    with pytest.raises(ToolConnectorNotConnectedError):
        readiness.assert_write_connector_ready(_ctx(connector_id="c-gone"), ACTION, {})


@pytest.mark.parametrize("status", ["active", "connected", "healthy", "syncing", "error"])
def test_a_named_connector_that_may_write_is_allowed(lookups, status):
    lookups["by_id"] = {"id": "c-1", "status": status}
    readiness.assert_write_connector_ready(_ctx(), ACTION, {"connector_id": "c-1"})


def test_the_vendors_only_rows_disconnected_is_refused(lookups):
    lookups["rows"] = [{"id": "c-1", "status": "disconnected"}, {"id": "c-2", "status": "expired"}]
    with pytest.raises(ToolConnectorNotConnectedError):
        readiness.assert_write_connector_ready(_ctx(), ACTION, {})


def test_an_active_connector_by_vendor_is_allowed(lookups):
    lookups["by_type"] = {"id": "c-1", "status": "active"}
    lookups["rows"] = [{"id": "c-2", "status": "disconnected"}]
    readiness.assert_write_connector_ready(_ctx(), ACTION, {})


@pytest.mark.parametrize("rows", [[], [{"id": "c-1", "status": "error"}]])
def test_when_it_cannot_tell_the_write_continues_as_before(lookups, rows):
    """No row for the vendor (a naming mismatch) or an unclear status: today's behaviour."""
    lookups["rows"] = rows
    readiness.assert_write_connector_ready(_ctx(), ACTION, {})


def test_an_action_outside_the_connector_catalog_is_not_checked(lookups):
    lookups["by_id"] = {"id": "c-1", "status": "disconnected"}
    readiness.assert_write_connector_ready(_ctx(), "not_a_vendor.do_thing", {"connector_id": "c-1"})


def test_a_failed_lookup_is_not_knowledge_and_the_write_continues(monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("database unavailable")
    monkeypatch.setattr("app.connectors.repository.get_connector", broken)
    readiness.assert_write_connector_ready(_ctx(), ACTION, {"connector_id": "c-1"})


def test_connectors_disabled_is_refused(lookups):
    with pytest.raises(ToolValidationError, match="nothing was sent"):
        readiness.assert_write_connector_ready(_ctx(disable=True), ACTION, {})


def test_a_disconnected_connector_never_commits_and_is_not_fenced_uncertain():
    """The real worker → handler → invoke_tool path, with the ledger RPCs simulated."""
    from app.workers.workflow_queue import WorkflowRunJob
    from app.workers.workflow_worker import process_workflow_run_job
    from app.workflows import handlers
    from app.workflows.registry import StepContext

    org_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    run_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    sent = []

    def executor(ctx, params):
        # As the HubSpot executor does: the credential fetch finds no usable connector.
        raise ToolConnectorNotConnectedError("No active HubSpot connector found for org")

    outcome = {}

    def run_workflow(**kwargs):
        step = StepContext(
            settings=kwargs["settings"], org_id=kwargs["org_id"], user_id=kwargs["user_id"],
            run_id=kwargs["run_id"], environment_name=kwargs["environment_name"], step_id="write-1",
            step_type="invoke_tool", step_index=0, config={}, parameters=kwargs["parameters"],
            step_outputs={}, client=kwargs["client"], is_dry_run=False,
        )
        try:
            outcome["result"] = handlers._invoke_canvas_registered_tool(step, ACTION, {"id": "contact-1"})
        except ToolConnectorNotConnectedError as exc:  # refused before the claim (S2 3c)
            outcome["result"] = SimpleNamespace(success=False, error_code=exc.code)
        return ("failed", [], [], False)

    settings = SimpleNamespace(write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
                               private_connector_runtime_enabled=False, disable_connectors=False)
    run = {"id": run_id, "status": "running", "triggered_by": "actor", "definition_snapshot": {"steps": []},
           "parameters": {"_autonomous_run": True}, "environment": "acceptance"}
    row = {"approval_status": "approved", "required_approvals": 1, "definition_snapshot": {}, "parameters": {}}
    job = json.dumps(WorkflowRunJob(run_id=run_id, org_id=org_id, workflow_id="wf-1").__dict__)
    with ExitStack() as stack:
        for target, kwargs in (
            ("app.workers.workflow_worker.get_supabase_client", {"return_value": MagicMock()}),
            ("app.workers.workflow_worker.get_run_with_steps", {"return_value": run}),
            ("app.workers.workflow_worker.execute_workflow_steps", {"side_effect": run_workflow}),
            ("app.services.canvas_write_gate.bind_f1_write_hmac_context",
             {"side_effect": lambda **k: (k["tool_ctx"], k["params"])}),
            ("app.services.sealed_read_execution.bind_read_preflight",
             {"side_effect": lambda ctx, act, params, **kw: (ctx, params, None)}),
            ("app.services.execution_outcome.finalize_execution_outcome", {}),
            ("app.services.capability_availability.is_capability_action", {"return_value": False}),
            ("app.capability_ontology.resolver.resolve_capability_invoke_action", {"return_value": None}),
            ("app.services.canvas_write_gate.require_approved_authority_run", {"return_value": row}),
            ("app.services.conversation_write_guard.assert_org_write_allowed", {}),
            ("app.services.agent_interrupt_service.enforce_interrupt", {}),
            ("app.services.write_preflight.enforce_invoke_write_preflight",
             {"side_effect": lambda ctx, act, params: params}),
            ("app.services.hipaa_service.enforce_hipaa_for_tool_invoke", {}),
            ("app.services.agent_guardrail_limits.enforce_agent_guardrail_limits", {}),
            ("app.services.workflow_approval_scope.block_invoke_by_approval_scope", {"return_value": None}),
            ("app.services.compensation_service.should_track_compensation", {"return_value": False}),
            ("app.services.write_invoke_idempotency.claim_approved_autonomous_write",
             {"return_value": WriteClaimResult(outcome="claimed", claim_token="t", claim_generation=1,
                                               status="in_progress")}),
            ("app.services.write_invoke_idempotency.bind_write_recovery_context", {"return_value": True}),
            ("app.workers.workflow_queue.assert_current_workflow_claim_live", {}),
            # The org's only HubSpot connector was disconnected after approval.
            ("app.connectors.repository.get_connector_by_type", {"return_value": None}),
            ("app.services.write_connector_readiness._vendor_rows",
             {"return_value": [{"id": "c-1", "status": "disconnected"}]}),
        ):
            stack.enter_context(patch(target, **kwargs))
        stack.enter_context(patch.object(tool_service, "_resolve_tool_executor", return_value=executor))
        stack.enter_context(patch.object(tool_service, "assert_agent_tool_permission"))
        stack.enter_context(patch.object(tool_service, "_write_tool_audit"))
        stack.enter_context(patch("app.services.run_dispatch_authority.current_dispatch_authority"))
        dispatch = stack.enter_context(patch("app.services.write_invoke_idempotency.commit_run_write_dispatch",
                                             return_value=WriteDispatchResult("committed")))
        finalize = stack.enter_context(patch("app.services.write_invoke_idempotency.finalize_write_invoke",
                                             return_value=WriteFinalizeResult(outcome="finalized")))
        process_workflow_run_job(settings, job)
    assert sent == []
    dispatch.assert_not_called()
    # S2 3c: with no connector resolving, the refusal now comes before the claim, so there is
    # no claim to settle (previously the claim was taken and then released as failed).
    assert finalize.call_args_list == []
    result = outcome["result"]
    assert result.success is False and result.error_code == "connector_not_connected"
