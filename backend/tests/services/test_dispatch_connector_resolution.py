"""S2 3c: a sealed canvas write with no bound connector dispatches on the org's resolved connector.

Before: ``invoke_tool`` bound the durable recovery context to ``params.connector_id`` or
``ctx.connector_id`` only. A canvas step binds neither (the connector is a routing key outside
the approval seal), so ``bind_write_recovery_context`` refused the empty connector after the
claim, the claim was released as failed, and no approved canvas write ever reached the provider.
The executor itself would have used the org's connector for the action's system.

Now the connector is resolved once, before anything is claimed: the explicit one, else the org's
usable connector for the system in the run's environment. The recovery context and the provider
call both use it. If none resolves, the write is refused before the claim with
``write_connector_unresolved`` and nothing is sent. The empty-connector refusal itself is
unchanged.
"""
from __future__ import annotations

import json
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services import tool_service
from app.services.tool_types import NormalizedResult
from app.services.write_invoke_idempotency import (
    WriteClaimResult,
    WriteDispatchResult,
    WriteFinalizeResult,
)

ACTION = "hubspot.deals.update"
ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
RUN = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def _run(args, *, by_type=None, by_type_error=None, vendor_rows=(), bucket=None):
    """The real worker → canvas handler → invoke_tool path; ledger RPCs and provider simulated.

    ``bind_write_recovery_context`` refuses an empty connector, as the real RPC wrapper does.
    """
    from app.workers.workflow_queue import WorkflowRunJob
    from app.workers.workflow_worker import process_workflow_run_job
    from app.workflows import handlers
    from app.workflows.registry import StepContext

    sent: list[dict] = []
    seen: dict = {}

    def executor(ctx, params):
        if bucket is not None:  # the HubSpot executor's own token check, as _hubspot_connector_and_token runs it
            tool_service._enforce_tool_rate_limit(
                ctx, "hubspot", str(params.get("connector_id") or ctx.connector_id or ""))
        sent.append(dict(params))
        return NormalizedResult(success=True, action=ACTION, data={"id": params.get("id")},
                                connector_id=params.get("connector_id"))

    if bucket is not None:
        # Stands in for the HubSpot executor: bound to its account and admitted under its key.
        executor.__module__ = "app.services.tool_service"

    def run_workflow(**kwargs):
        step = StepContext(
            settings=kwargs["settings"], org_id=kwargs["org_id"], user_id=kwargs["user_id"],
            run_id=kwargs["run_id"], environment_name=kwargs["environment_name"], step_id="fix-deal",
            step_type="invoke_tool", step_index=0, config={}, parameters=kwargs["parameters"],
            step_outputs={}, client=kwargs["client"], is_dry_run=False,
        )
        try:
            seen["result"] = handlers._invoke_canvas_registered_tool(step, ACTION, dict(args))
        except Exception as exc:  # noqa: BLE001 - a pre-claim refusal propagates, as the old bind refusal did
            seen["result"] = SimpleNamespace(success=False, error_code=getattr(exc, "code", None), exc=exc)
        return ("completed", [], [], False)

    def lookup(*_a, **_k):
        if by_type_error:
            raise by_type_error
        if not by_type:
            return None
        return {"org_id": ORG, "environment": "acceptance", **({"type": "hubspot"} if bucket is not None else {}),
                **by_type}

    settings = SimpleNamespace(write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
                               private_connector_runtime_enabled=False, disable_connectors=False)
    run = {"id": RUN, "status": "running", "triggered_by": "actor", "definition_snapshot": {"steps": []},
           "parameters": {"_autonomous_run": True}, "environment": "acceptance"}
    row = {"approval_status": "approved", "required_approvals": 1, "definition_snapshot": {}, "parameters": {}}
    job = json.dumps(WorkflowRunJob(run_id=RUN, org_id=ORG, workflow_id="wf-1").__dict__)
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
            ("app.workers.workflow_queue.assert_current_workflow_claim_live", {}),
            ("app.connectors.repository.get_connector_by_type", {"side_effect": lookup}),
            ("app.connectors.repository.get_connector", {"return_value": {"id": "x", "status": "active"}}),
            ("app.services.write_connector_readiness._vendor_rows", {"return_value": list(vendor_rows)}),
        ):
            stack.enter_context(patch(target, **kwargs))
        stack.enter_context(patch.object(tool_service, "_resolve_tool_executor", return_value=executor))
        stack.enter_context(patch.object(tool_service, "assert_agent_tool_permission"))
        stack.enter_context(patch.object(tool_service, "_write_tool_audit"))
        claim = stack.enter_context(patch(
            "app.services.write_invoke_idempotency.claim_approved_autonomous_write",
            return_value=WriteClaimResult(outcome="claimed", claim_token="t", claim_generation=1,
                                          status="in_progress")))
        bind = stack.enter_context(patch(
            "app.services.write_invoke_idempotency.bind_write_recovery_context",
            side_effect=lambda *a, **k: bool(k.get("connector_id"))))
        commit = stack.enter_context(patch("app.services.write_invoke_idempotency.commit_run_write_dispatch",
                                           return_value=WriteDispatchResult("committed")))
        finalize = stack.enter_context(patch("app.services.write_invoke_idempotency.finalize_write_invoke",
                                             return_value=WriteFinalizeResult(outcome="finalized")))
        if bucket is not None:
            from app.services import managed_service_desk_tools as desk

            stack.enter_context(patch("app.connectors.rate_limit._consume", side_effect=bucket.consume))
            stack.enter_context(patch.object(desk, "_clock", bucket.now))
            stack.enter_context(patch.object(desk, "_sleep", bucket.sleep))
            stack.enter_context(patch.object(tool_service, "_RETRY_BACKOFF_SEC", ()))
        process_workflow_run_job(settings, job)
    return SimpleNamespace(result=seen["result"], sent=sent, claim=claim, bind=bind, commit=commit,
                           finalize=finalize)


def test_a_sealed_write_without_a_connector_dispatches_on_the_resolved_one():
    out = _run({"id": "9001000", "amount": 16000}, by_type={"id": "conn-hubspot", "status": "active"})
    assert out.result.success is True
    out.claim.assert_called_once()
    assert out.bind.call_args.kwargs["connector_id"] == "conn-hubspot"
    assert out.bind.call_args.kwargs["original_args"] == {"id": "9001000", "amount": 16000}
    (provider_params,) = out.sent
    assert provider_params["connector_id"] == "conn-hubspot"  # the same connector the recovery is bound to


def test_no_resolvable_connector_is_refused_before_the_claim():
    out = _run({"id": "9001000", "amount": 16000}, by_type=None)
    assert out.result.success is False and out.result.error_code == "write_connector_unresolved"
    out.claim.assert_not_called()
    out.bind.assert_not_called()
    assert out.sent == []


def test_a_failed_connector_lookup_resolves_nothing_and_sends_nothing():
    out = _run({"id": "9001000", "amount": 16000}, by_type_error=RuntimeError("database unavailable"))
    assert out.result.error_code == "write_connector_unresolved"
    out.claim.assert_not_called()
    assert out.sent == []


@pytest.mark.parametrize("unusable", [
    {"environment": "production"},
    {"org_id": "another-org"},
    {"status": "disconnected"},
])
def test_a_different_scope_or_disconnected_fallback_is_refused_before_claim(unusable):
    out = _run({"id": "9001000"}, by_type={"id": "c-1", "status": "active", **unusable})
    assert out.result.error_code == "write_connector_unresolved"
    out.claim.assert_not_called()
    assert out.sent == []


def test_a_known_disconnected_connector_still_says_so_before_the_claim():
    out = _run({"id": "9001000"}, by_type=None, vendor_rows=[{"id": "c-1", "status": "disconnected"}])
    assert out.result.error_code == "connector_not_connected"
    out.claim.assert_not_called()
    assert out.sent == []


def test_control_an_explicit_connector_is_used_unchanged():
    out = _run({"id": "9001000", "connector_id": "conn-explicit"}, by_type={"id": "conn-other", "status": "active"})
    assert out.result.success is True
    assert out.bind.call_args.kwargs["connector_id"] == "conn-explicit"
    assert out.sent[0]["connector_id"] == "conn-explicit"


@pytest.mark.parametrize("explicit", [None, "conn-explicit"])
def test_the_idempotency_key_is_unchanged_by_resolution(explicit):
    """The key is built from the request as approved; resolution adds the connector afterwards."""
    from app.services.write_invoke_idempotency import build_write_idempotency_key

    ctx = SimpleNamespace(org_id=ORG, run_id=RUN, step_id="fix-deal", turn_id=None, conversation_id=None,
                          connector_id=None)
    args = {"id": "9001000", **({"connector_id": explicit} if explicit else {})}
    with patch("app.services.write_invoke_idempotency.build_write_idempotency_key",
               wraps=build_write_idempotency_key) as key:
        _run(args, by_type={"id": "conn-hubspot", "status": "active"})
    assert key.call_args.args[2].get("connector_id") == explicit
    assert build_write_idempotency_key(ctx, ACTION, args)[0].startswith("invoke:")


# --- the write's token is taken before the commit ------

class _Bucket:
    """A connector bucket of capacity 1 that the sealed pre-write read has just drained."""

    def __init__(self, free_after: float | None):
        self.t = 0.0
        self.free_at = None if free_after is None else free_after
        self.taken: list[tuple] = []
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds

    def consume(self, _client, org_id, step_type, connector_type, connector_id):
        from app.connectors.rate_limit import RateLimitError

        if self.free_at is None or self.t < self.free_at or self.taken:
            raise RateLimitError("Rate limit exceeded")
        self.taken.append((org_id, step_type, connector_type, connector_id))


def test_a_write_whose_bucket_the_read_drained_waits_then_dispatches_with_one_token():
    bucket = _Bucket(free_after=1.0)  # refill 1/s
    out = _run({"id": "9001000", "amount": 16000}, by_type={"id": "conn-hubspot", "status": "active"},
               bucket=bucket)
    assert out.result.success is True
    assert len(out.sent) == 1  # the provider request went out
    assert len(bucket.taken) == 1 and bucket.taken[0][2:] == ("hubspot", "conn-hubspot")  # exactly one token
    assert bucket.sleeps == [1.0]  # admission waited for the refill, before anything was committed
    out.commit.assert_called_once()


def test_a_throttle_that_never_frees_is_refused_before_the_commit():
    bucket = _Bucket(free_after=None)
    out = _run({"id": "9001000", "amount": 16000}, by_type={"id": "conn-hubspot", "status": "active"},
               bucket=bucket)
    assert out.result.success is False
    assert out.sent == [] and bucket.taken == []
    out.commit.assert_not_called()  # nothing claimed as dispatched
    assert sum(bucket.sleeps) <= 3.0
    statuses = [c.kwargs.get("status") for c in out.finalize.call_args_list]
    assert statuses and "uncertain" not in statuses  # the receipt is an ordinary failure, not uncertain
