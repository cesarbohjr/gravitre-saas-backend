"""Worker -> workflow handler -> production tool context acceptance.

This test deliberately uses the actual worker entrypoint and workflow handler.
It verifies the guarded invoke boundary, not external provider exactly-once delivery.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.workers.workflow_worker import process_workflow_run_job
from app.workers.workflow_queue import WorkflowRunJob
from app.workflows.registry import StepContext


def test_worker_dispatch_preserves_autonomous_guard_to_handler_and_invoker():
    from app.workflows import handlers
    import json

    run_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    org_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    action = "hubspot.contacts.update"
    run = {
        "id": run_id, "status": "running", "triggered_by": "actor",
        "definition_snapshot": {"steps": []},
        "parameters": {"_autonomous_run": True},
        "environment": "acceptance",
    }
    seen = []

    def execute(**kwargs):
        step = StepContext(
            settings=kwargs["settings"], org_id=kwargs["org_id"],
            user_id=kwargs["user_id"], run_id=kwargs["run_id"],
            environment_name=kwargs["environment_name"],
            step_id="step-1", step_type="invoke_tool", step_index=0,
            config={}, parameters=kwargs["parameters"], step_outputs={},
            client=kwargs["client"], is_dry_run=False,
        )
        handlers._invoke_canvas_registered_tool(step, action, {"id": "contact-1"})
        return ("completed", [], [], False)

    def invoke(ctx, act, params):
        seen.append((ctx.autonomous_write_guarded, ctx.run_id, ctx.org_id, act))
        return SimpleNamespace(success=True)

    settings = SimpleNamespace()
    job = WorkflowRunJob(run_id=run_id, org_id=org_id, workflow_id="wf-1")
    with (
        patch("app.workers.workflow_worker.get_supabase_client", return_value=MagicMock()),
        patch("app.workers.workflow_worker.get_run_with_steps", return_value=run),
        patch("app.workers.workflow_worker.execute_workflow_steps", side_effect=execute),
        patch("app.services.canvas_write_gate.bind_f1_write_hmac_context",
              side_effect=lambda **k: (k["tool_ctx"], k["params"])),
        patch("app.services.sealed_read_execution.bind_read_preflight",
              side_effect=lambda ctx, act, params, **kw: (ctx, params, None)),
        patch.object(handlers, "invoke_tool", side_effect=invoke),
    ):
        assert process_workflow_run_job(settings, json.dumps(job.__dict__)) is True
    assert seen == [(True, run_id, org_id, action)]


def test_cancelled_or_rejected_worker_redelivery_never_invokes_provider_or_outcome():
    """Real worker entrypoint must short-circuit terminal runs before dispatch."""
    import json
    from app.services.outcome_completion_gate import outcome_claim_from_state
    org_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    run_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    job = WorkflowRunJob(run_id=run_id, org_id=org_id, workflow_id="wf-1")
    for status in ("cancelled", "rejected", "failed", "completed"):
        run = {
            "id": run_id, "status": status, "triggered_by": "actor",
            "definition_snapshot": {"steps": [{"type": "invoke_tool"}]},
            "parameters": {"_autonomous_run": True}, "environment": "acceptance",
        }
        with (
            patch("app.workers.workflow_worker.get_supabase_client", return_value=MagicMock()),
            patch("app.workers.workflow_worker.get_run_with_steps", return_value=run),
            patch("app.workers.workflow_worker.execute_workflow_steps") as dispatch,
            patch("app.services.execution_outcome.finalize_execution_outcome") as outcome,
        ):
            for _ in range(3):
                assert process_workflow_run_job(SimpleNamespace(), json.dumps(job.__dict__)) is True
            dispatch.assert_not_called()
            outcome.assert_not_called()
        if status != "completed":
            claim = outcome_claim_from_state({"pending_task": {"status": status}})
            assert claim.may_claim_complete is False


def test_live_approval_revoked_after_queue_before_provider_dispatch():
    """The canonical authority check must re-read live scoped run state."""
    import pytest
    from app.services.canvas_write_gate import require_approved_authority_run
    from app.services.tool_types import ToolValidationError
    run_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    org_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    class Query:
        def __init__(self, state):
            self.state=state
            self.filters=[]
        def select(self,*args): return self
        def eq(self,key,value):
            self.filters.append((key,value))
            return self
        def limit(self,*args): return self
        def execute(self):
            if ("id",run_id) not in self.filters or ("org_id",org_id) not in self.filters:
                return SimpleNamespace(data=[])
            return SimpleNamespace(data=[{"id":run_id,"status":"running",
                "required_approvals":1,"approval_status":self.state["approval"]}])
    class Client:
        def __init__(self): self.state={"approval":"approved"}
        def table(self,name):
            assert name=="workflow_runs"
            return Query(self.state)
    client=Client()
    assert require_approved_authority_run(client=client,org_id=org_id,
        run_id=run_id,authority_ref=run_id)["approval_status"]=="approved"
    client.state["approval"]="revoked"
    for _ in range(3):
        with pytest.raises(ToolValidationError):
            require_approved_authority_run(client=client,org_id=org_id,
                run_id=run_id,authority_ref=run_id)
    with pytest.raises(ToolValidationError):
        require_approved_authority_run(client=client,org_id="other-org",
            run_id=run_id,authority_ref=run_id)


# --- Recovered from historical PR #610 (a2fd2540), CH-52 ---
# The PR patched tool_service.get_tool_registry, which development does not have;
# the provider boundary here is _resolve_tool_executor.

def test_revocation_at_shared_connector_invoke_boundary_blocks_retries():
    """Use the real invoke_tool entrypoint, not a mocked provider authorization check."""
    import pytest
    from app.services.tool_service import invoke_tool
    from app.services.tool_types import ToolValidationError
    from app.services.write_authority import WriteAuthority
    run_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    org_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    ctx=SimpleNamespace(
        settings=SimpleNamespace(),client=MagicMock(),org_id=org_id,
        actor_id="actor",run_id=run_id,autonomous_write_guarded=True,
    )
    authority=WriteAuthority(kind="run",ref=run_id)
    with (
        patch("app.connectors.action_catalog.f1_write_slice.is_f1_write_action",return_value=False),
        patch("app.services.capability_availability.is_capability_action",return_value=False),
        patch("app.services.voice_barge_in_write.raise_if_speculative_blocks_invoke"),
        patch("app.services.voice_barge_in_write.raise_if_barge_in_blocks_invoke"),
        patch("app.capability_ontology.resolver.resolve_capability_invoke_action",return_value=None),
        patch("app.services.write_authority.check_write_authority",return_value=authority),
        patch("app.services.tool_service._is_write_invoke",return_value=True),
        patch("app.services.canvas_write_gate.require_approved_authority_run",
              side_effect=ToolValidationError("approval revoked",code="workflow_approval_invalid")) as live_gate,
        patch("app.services.tool_service._resolve_tool_executor") as provider,
    ):
        for _ in range(3):
            with pytest.raises(ToolValidationError,match="approval revoked"):
                invoke_tool(ctx,"hubspot.contacts.update",{"id":"contact-1"})
        assert live_gate.call_count==3
        provider.assert_not_called()
