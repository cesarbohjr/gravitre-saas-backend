from copy import deepcopy
from dataclasses import asdict
from uuid import UUID

import pytest

from app.services.objective_capability_binding import (
    BindingScope, CapabilityBindingRequired, compile_objective_approval_candidate,
)
from app.services.workflow_approval_scope import block_invoke_by_approval_scope

ORG, ENV, ACTOR, GOAL, REV, OLD, CONN = map(lambda n: str(UUID(int=n)), range(1, 8))
SCOPE = BindingScope(ORG, "stage", ENV, ACTOR, GOAL, REV, "play")
ACTION = "freshservice.tickets.update_status"
DEFINITION = {"steps": [{"id": "status", "type": "invoke_tool", "config": {
    "action": ACTION, "param_sources": {"ticket_id": "$TICKET_ID", "status": "$TARGET_STATUS"},
}}]}
PLAN = {"id": REV, "org_id": ORG, "goal_id": GOAL, "estimated_impact": {
    "environmentId": ENV, "bindingParentId": OLD, "bindingDispatchable": False,
    "capabilityInputBinding": {"version": 1, "scope": {**asdict(SCOPE), "revision_id": OLD},
        "action": ACTION, "connector_id": CONN, "connector_revision": "2026-12-07T00:00:00Z",
        "provider_workspace_id": 7, "provider_client_id": 9, "record_id": 42, "target_status": 4,
        "observed_status": 2, "due_by": "2026-12-08T12:00:00.123456789Z"},
}}


def test_existing_approval_gate_accepts_only_exact_materialized_arguments_and_binding():
    definition = deepcopy(DEFINITION)
    candidate = compile_objective_approval_candidate(scope=SCOPE, prepared_plan=PLAN, definition=definition)
    assert definition == DEFINITION
    args = {"connector_id": CONN, "ticket_id": 42, "status": 4}

    def block(actual, snapshot=candidate["definition"]):
        return block_invoke_by_approval_scope(
            invoke_action=ACTION, run_row={"required_approvals": 1, "approval_status": "approved", "status": "running"},
            run_parameters={"approval_scope": candidate["approval_scope"]}, definition=snapshot, invoke_params=actual,
        )

    assert block(args) is None
    for change in ({"ticket_id": 43}, {"connector_id": OLD}, {"status": 5}, {"status": "4"}):
        assert block(args | change)["error_code"] == "approval_scope_args_mismatch"
    changed = deepcopy(candidate["definition"])
    changed["_core_objective_binding"]["providerClientId"] = 10
    assert block(args, changed)["error_code"] == "approval_scope_digest_mismatch"


@pytest.mark.parametrize("cut", ["goal_revision", "actor", "parent", "template", "duplicate", "extra_write"])
def test_compiler_refuses_stale_or_ambiguous_inputs(cut):
    plan, workflow = deepcopy(PLAN), deepcopy(DEFINITION)
    impact = plan["estimated_impact"]
    if cut == "goal_revision":
        plan["id"] = OLD
    elif cut == "actor":
        impact["capabilityInputBinding"]["scope"]["actor_id"] = OLD
    elif cut == "parent":
        impact["bindingParentId"] = REV
    elif cut == "template":
        workflow["steps"][0]["config"]["param_sources"]["status"] = "$OTHER"
    elif cut == "duplicate":
        workflow["steps"].append(deepcopy(workflow["steps"][0]))
    else:
        workflow["steps"].append({"id": "extra", "type": "invoke_tool", "config": {
            "action": "hubspot.contacts.create", "params": {"email": "fixture@example.invalid"},
        }})
    with pytest.raises(CapabilityBindingRequired):
        compile_objective_approval_candidate(scope=SCOPE, prepared_plan=plan, definition=workflow)

@pytest.mark.parametrize("cut", ["none", "pending", "cancelled", "removed", "replaced", "args", "scope"])
def test_fresh_dispatch_rechecks_the_approved_snapshot(cut):
    from app.services.tool_types import ToolValidationError
    from app.services.workflow_approval_scope import require_unchanged_objective_write_scope

    compiled = compile_objective_approval_candidate(scope=SCOPE, prepared_plan=PLAN, definition=DEFINITION)
    original = compiled["definition"]
    fresh = {"definition_snapshot": deepcopy(original), "parameters": {"approval_scope": compiled["approval_scope"]},
             "required_approvals": 1, "approval_status": "approved", "status": "running"}
    args = {"connector_id": CONN, "ticket_id": 42, "status": 4}
    if cut == "pending":
        fresh["approval_status"] = "pending"
    elif cut == "cancelled":
        fresh["status"] = "cancelled"
    elif cut == "removed":
        fresh["definition_snapshot"].pop("_core_objective_binding")
    elif cut == "replaced":
        fresh["definition_snapshot"]["_core_objective_binding"]["providerClientId"] = 123
    elif cut == "args":
        args["status"] = 3
    elif cut == "scope":
        fresh["required_approvals"] = 0
    def verify():
        require_unchanged_objective_write_scope(original_definition=original, fresh_run=fresh,
                                                invoke_action=ACTION, invoke_params=args)
    if cut == "none":
        verify()
    else:
        with pytest.raises(ToolValidationError):
            verify()


def test_pending_run_insert_contains_exact_compiled_seal_before_follow_up(monkeypatch):
    from app.routers import workflows

    compiled = compile_objective_approval_candidate(scope=SCOPE, prepared_plan=PLAN, definition=DEFINITION)
    captured = {}
    stop = RuntimeError("simulated worker loss after pending insert")

    def insert(**payload):
        captured.update(payload)
        return {"id": OLD}

    def crash(*_args):
        raise stop

    monkeypatch.setattr(workflows, "create_execute_run", insert)
    monkeypatch.setattr(workflows, "_record_workflow_run_usage", crash)
    caller_input = {"approval_scope": {"forged": True}, "play": {"objective_id": GOAL}}
    with pytest.raises(RuntimeError) as interrupted:
        workflows._open_pending_approval_run(
            client=object(), plan={}, org_id=ORG, environment_name="stage", workflow_id=REV,
            definition=compiled["definition"], parameters=caller_input, run_hash="hash", actor_id=ACTOR,
            required_approvals=1, approver_roles=["admin"], approval_floor_applied=False, trigger_type="fixture",
        )
    assert interrupted.value is stop
    assert captured["status"] == "pending_approval"
    assert captured["definition_snapshot"] == compiled["definition"]
    assert captured["parameters"]["approval_scope"] == compiled["approval_scope"]
    assert caller_input["approval_scope"] == {"forged": True}


@pytest.mark.parametrize("cut", ["none", "client", "workspace", "ticket", "status", "stale", "late", "timeout"])
def test_readback_checks_provider_identity_and_revalidates_authority(monkeypatch, cut):
    from types import SimpleNamespace
    from app.services import objective_capability_binding as binding, canvas_write_gate
    from app.services.tool_types import ToolError

    compiled = compile_objective_approval_candidate(scope=SCOPE, prepared_plan=PLAN, definition=DEFINITION)
    run = {"definition_snapshot": compiled["definition"], "parameters": {"approval_scope": compiled["approval_scope"]},
           "required_approvals": 1, "approval_status": "approved", "status": "running"}
    monkeypatch.setattr(canvas_write_gate, "require_approved_authority_run", lambda **kw: run)
    expected = binding._ConnectorScope("2026-12-07T00:00:00+00:00", 7, 9)
    altered = binding._ConnectorScope("2026-12-07T00:00:01+00:00", 7, 9)
    sequence = iter([altered if cut == "stale" else expected, altered if cut == "late" else expected])
    monkeypatch.setattr(binding, "_scope_for_freshservice", lambda *_: next(sequence))
    calls = []

    def read(_ctx, args):
        calls.append(args)
        if cut == "timeout":
            raise ToolError("fixture timeout")
        return SimpleNamespace(success=True, connector_id=CONN, data={"ticket": {
            "id": 43 if cut == "ticket" else 42, "workspace_id": 8 if cut == "workspace" else 7,
            "client_id": 10 if cut == "client" else 9, "status": 3 if cut == "status" else 4,
            "description": "private fixture",
        }})

    monkeypatch.setattr(binding, "_freshservice_tickets_get", read)
    ctx = binding.ToolContext(settings=object(), client=object(), org_id=ORG, actor_id=ACTOR,
                              run_id=OLD, environment_name="stage", connector_id=CONN)
    evidence = binding.readback_bound_freshservice_write(
        ctx, approved_definition=compiled["definition"], invoke_args={"connector_id": CONN, "ticket_id": 42, "status": 4},
    )
    assert evidence.verified is (cut == "none")
    assert len(calls) == (0 if cut == "stale" else 1)
    assert "private fixture" not in repr(evidence.as_dict())
    assert (evidence.resource_id, evidence.observed) == (("42", "4") if cut == "none" else (None, None))


@pytest.mark.parametrize("verified,ack", [(True, True), (True, False), (False, True)])
def test_bound_receipt_withholds_success_without_readback_and_durable_ack(monkeypatch, verified, ack):
    from types import SimpleNamespace
    from app.services import objective_capability_binding, write_invoke_idempotency
    from app.services.outcome_verification import VerificationEvidence
    from app.services.tool_service import _apply_bound_objective_readback, _finalize_dispatched_write

    captured = []
    proof = VerificationEvidence(verified, "entity_get+field_assert", resource_id="42")
    monkeypatch.setattr(objective_capability_binding, "readback_bound_freshservice_write", lambda *_a, **_k: proof)
    monkeypatch.setattr(write_invoke_idempotency, "finalize_write_invoke", lambda *_a, **kw: (
        captured.append(kw) or SimpleNamespace(outcome="finalized" if ack else "error")
    ))
    ctx = SimpleNamespace(client=object(), org_id=ORG)
    normalized = _apply_bound_objective_readback(
        ctx, ACTION, {"connector_id": CONN}, {}, SimpleNamespace(success=True, data={"raw": "private ticket body"}),
    )
    out = _finalize_dispatched_write(ctx, ACTION, normalized, key="claim", token="token", connector_id=CONN, audit_unconfirmed=False)
    assert len(captured) == 1
    assert captured[0]["status"] == ("completed" if verified else "uncertain")
    assert captured[0]["idempotency_key"] == "claim" and captured[0]["claim_token"] == "token"
    assert "private ticket body" not in repr(captured)
    assert out.success is (verified and ack)
    if not out.success:
        assert out.error_code == "outcome_uncertain"


def test_bound_write_enters_shared_effect_audit_and_receipt_path():
    import ast
    import inspect
    from app.services.tool_service import invoke_tool

    source = inspect.getsource(invoke_tool)
    block = next(node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.If)
                 and (
                     ast.unparse(node.test) == "bound_objective"
                     or ("_core_objective_binding" in ast.unparse(node.test)
                         and any("_settle_bound_objective_write" in ast.unparse(statement) for statement in node.body))
                 ))
    assert not any(isinstance(child, ast.Return) for child in ast.walk(block)), (
        "bound provider response bypasses shared receipt, effect completion and audit")


@pytest.mark.parametrize("status,deadline,permitted", [
    (2, "2026-12-08T04:00:00.1234567890-08:00", True),
    (2, "2026-12-08T12:00:00.123456788Z", False),
    (2, None, False),
    (2, "2026-12-08T12:00:00", False),
    (4, "2026-12-08T12:00:00.123456789Z", False),
])
def test_dispatch_precondition_requires_original_status_and_deadline(monkeypatch, status, deadline, permitted):
    from types import SimpleNamespace
    from app.services import objective_capability_binding as binding, canvas_write_gate
    from app.services.tool_types import ToolValidationError

    compiled = compile_objective_approval_candidate(scope=SCOPE, prepared_plan=PLAN, definition=DEFINITION)
    run = {"definition_snapshot": compiled["definition"], "parameters": {"approval_scope": compiled["approval_scope"]},
           "required_approvals": 1, "approval_status": "approved", "status": "running"}
    checks = []
    monkeypatch.setattr(canvas_write_gate, "require_approved_authority_run",
                        lambda **_: checks.append("approval") or run)
    monkeypatch.setattr(binding, "_scope_for_freshservice", lambda *_:
                        binding._ConnectorScope("2026-12-07T00:00:00+00:00", 7, 9))
    monkeypatch.setattr(binding, "_freshservice_tickets_get", lambda *_: SimpleNamespace(
        success=True, connector_id=CONN, data={"ticket": {"id": 42, "workspace_id": 7, "client_id": 9, "status": status, "due_by": deadline}},
    ))
    ctx = binding.ToolContext(settings=object(), client=object(), org_id=ORG, actor_id=ACTOR,
                              run_id=OLD, environment_name="stage", connector_id=CONN)

    def verify():
        binding.require_bound_freshservice_dispatch_precondition(
            ctx, approved_definition=compiled["definition"], invoke_args={"connector_id": CONN, "ticket_id": 42, "status": 4},
        )

    if permitted:
        verify()
        assert checks == ["approval", "approval"]
    else:
        with pytest.raises(ToolValidationError) as blocked:
            verify()
        assert blocked.value.code == "objective_binding_precondition_failed"


def test_registered_sla_rescue_materializes_both_read_and_write_inputs():
    from app.marketplace.marketplace3.msp_service_desk import build_msp_service_desk_outcome_pack_config
    from app.workflows.binding_validation import missing_external_tool_inputs
    from app.services.workflow_approval_scope import definition_digest_matches

    play = next(p for p in build_msp_service_desk_outcome_pack_config()["plays"] if p["key"] == "sla-rescue")
    template = {"steps": play["workflow_steps"]}
    assert missing_external_tool_inputs(template, {}) == ["TARGET_STATUS", "TICKET_ID"]
    candidate = compile_objective_approval_candidate(scope=SCOPE, prepared_plan=PLAN, definition=template)
    assert missing_external_tool_inputs(candidate["definition"], {}) == []
    actions = {step["config"]["action"]: step["config"]["params"]
               for step in candidate["definition"]["steps"] if step.get("type") == "invoke_tool"}
    assert actions == {
        "freshservice.tickets.get": {"connector_id": CONN, "ticket_id": 42, "include": "stats"},
        "freshservice.tickets.activities": {"connector_id": CONN, "ticket_id": 42},
        ACTION: {"connector_id": CONN, "ticket_id": 42, "status": 4},
    }
    assert definition_digest_matches(candidate["approval_scope"], candidate["definition"])
    actions["freshservice.tickets.get"]["ticket_id"] = 43
    assert not definition_digest_matches(candidate["approval_scope"], candidate["definition"])
    changed = deepcopy(template)
    changed["steps"][0]["config"]["param_sources"]["ticket_id"] = "$OTHER_TICKET"
    with pytest.raises(CapabilityBindingRequired, match="ticket read"):
        compile_objective_approval_candidate(scope=SCOPE, prepared_plan=PLAN, definition=changed)


@pytest.mark.parametrize("component", ["compensation", "billing", "transparency", "completion"])
def test_post_settlement_compensation_failure_does_not_refinalize(monkeypatch, component):
    from types import SimpleNamespace
    from unittest.mock import MagicMock, Mock
    from app.services import tool_service
    from app.services.tool_types import NormalizedResult, ToolContext
    from app.services.write_authority import write_authority
    from app.services.write_invoke_idempotency import WriteClaimResult, WriteFinalizeResult

    compiled = compile_objective_approval_candidate(scope=SCOPE, prepared_plan=PLAN, definition=DEFINITION)
    run = {"definition_snapshot": compiled["definition"], "parameters": {"approval_scope": compiled["approval_scope"]},
           "required_approvals": 1, "approval_status": "approved", "status": "running"}
    provider = Mock(return_value=NormalizedResult(success=True, action=ACTION, connector_id=CONN))
    finalize = Mock(return_value=WriteFinalizeResult(outcome="finalized"))
    failure = RuntimeError("private provider detail")
    compensation = Mock(side_effect=failure if component == "compensation" else None)
    billing = Mock(side_effect=failure if component == "billing" else None)
    transparency = Mock(side_effect=failure if component == "transparency" else None)
    effect = Mock(side_effect=failure if component == "completion" else None)
    audit = Mock()
    mocks = {
        "app.services.conversation_write_guard.assert_org_write_allowed": Mock(),
        "app.services.write_preflight.enforce_invoke_write_preflight": lambda c, a, p: p,
        "app.services.tool_service._resolve_tool_executor": lambda *_: provider,
        "app.services.hipaa_service.enforce_hipaa_for_tool_invoke": Mock(),
        "app.services.agent_guardrail_limits.enforce_agent_guardrail_limits": Mock(),
        "app.services.tool_service.assert_agent_tool_permission": Mock(),
        "app.services.tool_service._write_tool_audit": audit,
        "app.services.canvas_write_gate.require_approved_authority_run": lambda **_: run,
        "app.services.write_invoke_idempotency.claim_approved_autonomous_write": lambda *_a, **_k:
            WriteClaimResult(outcome="claimed", claim_token="claim", claim_generation=1),
        "app.services.write_invoke_idempotency.bind_write_recovery_context": lambda *_a, **_k: True,
        "app.services.write_invoke_idempotency.commit_run_write_dispatch": lambda *_a, **_k: SimpleNamespace(outcome="committed"),
        "app.services.write_invoke_idempotency.finalize_write_invoke": finalize,
        "app.services.objective_capability_binding.require_bound_freshservice_dispatch_precondition": Mock(),
        "app.services.objective_capability_binding.readback_bound_freshservice_write": lambda *_a, **_k:
            SimpleNamespace(verified=True, resource_id="42", as_dict=lambda: {"verified": True}),
        "app.services.compensation_service.should_track_compensation": lambda *_: True,
        "app.services.compensation_service.prepare_forward_snapshot": lambda *_: {},
        "app.services.compensation_service.record_compensatable_action": compensation,
        "app.services.marketplace_billing_service.record_marketplace_usage_for_invoke": billing,
        "app.services.transparency_service.append_tool_invocation": transparency,
        "app.services.voice_barge_in_write.finish_write_effect": effect,
        "app.workers.workflow_queue.assert_current_workflow_claim_live": Mock(),
    }
    for name, replacement in mocks.items():
        monkeypatch.setattr(name, replacement)
    ctx = ToolContext(settings=SimpleNamespace(write_authority_mode="enforce"), client=MagicMock(), org_id=ORG,
                      actor_id=ACTOR, run_id=OLD, environment_name="stage", connector_id=CONN,
                      transparency_log_id="fixture")
    with write_authority("run", OLD):
        result = tool_service.invoke_tool(ctx, ACTION, {"ticket_id": 42, "status": 4, "connector_id": CONN})
    assert result.success
    provider.assert_called_once()
    finalize.assert_called_once()
    assert finalize.call_args.kwargs["status"] == "completed"
    if component != "completion":
        compensation.assert_called_once()
        billing.assert_called_once()
        transparency.assert_called_once()
    assert [call.args[1] for call in effect.call_args_list] == ["completed"]
    assert any(call.args[3] == "tool.invoke.post_settlement_bookkeeping_failed"
               and call.args[4]["component"] == component for call in audit.call_args_list)
    assert "private provider detail" not in repr(audit.call_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize("isolated", [False, True])
async def test_prepared_goal_only_routes_selected_play_in_connector_disabled_lane(monkeypatch, isolated):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app.routers import goals, plays
    from app.services import objective_capability_composer as composer, objective_execution_scope as execution

    fixture = SimpleNamespace(app_env="test", core_trusted_play_delivery_enabled=True, disable_connectors=isolated,
                              domain_adaptive_learning_enabled=False, outcome_learning_handler_enabled=False,
                              nexus_durable_core_handoff_enabled=False, core_partial_play_step_outcomes_enabled=False,
                              supabase_url="http://127.0.0.1:12345")
    objective = {"success_metrics": {"contract": {"environmentId": ENV}}, "plan": deepcopy(PLAN)}
    objective["plan"]["proposed_steps"] = [{"playKey": "other"}, {"playKey": SCOPE.play_key}]

    def requests(steps, *_):
        assert steps == [{"playKey": SCOPE.play_key}]
        return [{"playKey": SCOPE.play_key, "installationId": OLD, "state": "runnable", "capabilityVendors": {}}]

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: object())
    monkeypatch.setattr(composer, "load_objective", lambda *_: objective)
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: {"playInstallations": {}})
    monkeypatch.setattr(composer, "execution_requests", requests)
    monkeypatch.setattr(execution, "active_environment_id", lambda *_: ENV)
    run = AsyncMock(return_value={"objectiveReplay": True, "playRunId": OLD, "status": "awaiting_approval"})
    monkeypatch.setattr(plays, "_run_play", run)

    result = await goals.execute_objective(GOAL, ({"user_id": ACTOR}, ORG, "admin"), "stage", fixture)
    if isolated:
        run.assert_awaited_once()
        assert run.call_args.kwargs["prepared_objective"] is True
        claim = run.call_args.kwargs["objective_claim"]
        assert (claim.objective_id, claim.revision, claim.environment_id) == (GOAL, REV, ENV)
        assert result["steps"][0]["state"] == "existing_execution"
    else:
        run.assert_not_called()
        assert result["steps"][0]["state"] == "clarification_required"
