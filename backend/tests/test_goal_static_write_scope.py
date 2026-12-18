import pytest
from app.services.tool_service import params_for_step
from app.services.workflow_approval_scope import seal_approval_scope, block_invoke_by_approval_scope

@pytest.mark.parametrize("surface", ["objective", "play", "canvas"])
@pytest.mark.parametrize("change", [None, "contact_id", "properties", "connector_id", "extra"])
def test_goal_write_arguments_stay_bound(change, surface):
    action = "hubspot.contacts.update"
    cfg = {"action": action, "connector_id": "fixture", "params": {"contact_id": "one", "properties": {"firstname": "A"}}}
    definition = {"steps": [{"id": "one", "type": "invoke_tool", "config": cfg}]}
    context = {"approval_scope": seal_approval_scope(definition), "upstream_outputs": {"other": {}}, "skipped_nodes": []}
    if surface in {"play", "objective"}:
        context["play"] = {"key": "fixture"}
    if surface == "objective":
        context["_core_objective_environment"] = "fixture"
    payload = params_for_step("invoke_tool", cfg, context)
    assert "play" not in payload and "_core_objective_environment" not in payload
    assert "upstream_outputs" not in payload and "skipped_nodes" not in payload
    if change:
        payload[change] = "two"
    blocked = block_invoke_by_approval_scope(invoke_action=action, run_row={"required_approvals":1}, run_parameters=context, definition=definition, invoke_params=payload)
    assert (blocked["error_code"] if blocked else None) == ("approval_scope_args_mismatch" if change else None)


@pytest.mark.parametrize("scoped", [False, True])
def test_sources_only_write_omits_inherited_play_but_resolves_declared_inputs(scoped):
    play = {"key": "fixture", "execution_authority": "canonical_workflow_runtime"}
    inputs = {"play": play, "ticket": "one"}
    if scoped:
        inputs["approval_scope"] = {"fixture": True}
    cfg = {"action": "hubspot.contacts.update", "param_sources": {"contact_id": "$ticket"}}
    args = params_for_step("invoke_tool", cfg, inputs)
    assert args["contact_id"] == "one"
    assert "play" not in args
    assert inputs["play"] is play
    cfg["param_sources"]["play"] = {"source": "declared"}
    assert params_for_step("invoke_tool", cfg, inputs)["play"] == {"source": "declared"}
