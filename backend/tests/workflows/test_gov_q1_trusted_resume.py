"""GOV-Q1: a run resumes only from the runtime's own checkpoint for its approved definition.

Four fences, each with refusals:
(a) a workflow run can be paused only while running, and only by an admin, on every
    route (the check is inside ``request_interrupt``);
(b) run creation drops planted resume keys;
(c) every resume path runs the run's definition_snapshot graph, never checkpoint node
    content, and accepts carried outputs only from batches that had already run;
(d) every resume path claims the run with a conditional status transition first.
"""
from __future__ import annotations

import copy
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

import app.workflows.execution_engine_runtime as rt
from app.services.agent_interrupt_service import PauseNotAuthorized, RunNotPausable, request_interrupt
from app.workflows import graph_model as gm
from app.workflows.graph_model import GraphValidationError
from app.workflows.repository import (
    RESUME_STATE_KEYS,
    create_execute_run,
    create_run,
    strip_resume_state,
    try_mark_run_paused,
    try_resume_run,
)

ADMIN = "app.services.agent_interrupt_service.actor_is_org_admin"

# ---------------------------------------------------------------- helpers


def _chain(data: list | None = None) -> MagicMock:
    m = MagicMock()
    for name in ("select", "eq", "in_", "order", "limit", "insert", "update"):
        getattr(m, name).return_value = m
    m.execute.return_value = MagicMock(data=data if data is not None else [], error=None)
    return m


DEFINITION = {
    "graph": {
        "nodes": [
            {"id": "read", "node_type": "connector", "name": "Read", "config": {"action": "get_ticket"}},
            {"id": "gate", "node_type": "approval", "name": "Gate", "config": {}},
            {"id": "write", "node_type": "connector", "name": "Write", "config": {"action": "update_ticket"}},
        ],
        "edges": [
            {"from_node_id": "read", "to_node_id": "gate"},
            {"from_node_id": "gate", "to_node_id": "write"},
        ],
    }
}


APPROVED_GATE = {"approved": True, "decision": "approved", "comment": None, "approval_context": {}}


@pytest.fixture(autouse=True)
def _gate_records(monkeypatch):
    """The resume's gate step-row write; tested on its own in test_gov_q1_gate_records."""
    recorder = MagicMock()
    monkeypatch.setattr(rt, "_record_gate_decision", recorder)
    return recorder


def _runtime_output(graph, node_id: str) -> dict:
    """What the runtime holds for a node that ran: its step output, or a gate's decision."""
    return dict(APPROVED_GATE) if rt._is_approval_node(graph.nodes_by_id[node_id]) else {"ok": True}


def _runtime_checkpoint(paused_at: str, *, pause_reason: str | None = None) -> dict:
    """The checkpoint exactly as ``_save_graph_checkpoint`` writes it for DEFINITION."""
    graph, batches = rt._graph_from_run({"definition_snapshot": DEFINITION})
    batch_index = rt._batch_index_for_node(batches, paused_at)
    done = [nid for batch in batches[:batch_index] for nid in batch]
    checkpoint = {
        "paused_at_node": paused_at,
        "batch_index": batch_index,
        "step_index": len(done),
        "node_outputs": {nid: _runtime_output(graph, nid) for nid in done},
        "skipped_nodes": [],
        "approval_context": {},
        "nodes": copy.deepcopy(list(graph.nodes_by_id.values())),
        "edges": gm.graph_edge_dicts(graph),
    }
    if pause_reason:
        checkpoint["pause_reason"] = pause_reason
    return checkpoint


def _honest_steps(definition: dict, paused_at: object) -> list[dict]:
    """The step rows the runtime wrote for every node that ran before ``paused_at``."""
    graph, batches = rt._graph_from_run({"definition_snapshot": definition})
    if paused_at not in graph.nodes_by_id:
        return []
    done = [nid for batch in batches[: rt._batch_index_for_node(batches, paused_at)] for nid in batch]
    # A gate that was decided has the decision row its resume wrote (GOV-Q1 round 2 A).
    return [
        {"step_id": nid, "step_index": i, "status": "completed", "output_snapshot": _runtime_output(graph, nid)}
        for i, nid in enumerate(done)
    ]


def _run(status: str, checkpoint: dict | None, definition: dict | None = None,
         steps: list[dict] | None = None) -> dict:
    params: dict = {"ticket_id": 42}
    if checkpoint is not None:
        params["_graph_execution"] = checkpoint
        params["paused_at_node"] = checkpoint.get("paused_at_node")
    definition = definition or DEFINITION
    if steps is None:
        steps = _honest_steps(definition, (checkpoint or {}).get("paused_at_node"))
    return {
        "id": "run-1",
        "status": status,
        "parameters": params,
        "definition_snapshot": definition,
        "steps": steps,
    }


def _resume_paused(run: dict) -> dict:
    seen: dict = {}

    def fake_batches(ctx, batches, **kw):
        seen["outputs"] = dict(ctx.node_outputs)
        seen["kw"] = kw
        return "completed", [], False

    with patch.object(rt, "get_run_with_steps", return_value=run), \
         patch.object(rt, "merge_run_parameters") as merge, \
         patch.object(rt, "update_run") as upd, \
         patch.object(rt, "try_resume_run", return_value=True) as claim, \
         patch.object(rt, "_run_graph_batches", side_effect=fake_batches), \
         patch.object(rt, "_finalize_run", return_value=("completed", [], [], False)):
        rt.resume_paused_workflow_graph(MagicMock(), "org-1", "user-1", "run-1", client=MagicMock())
    seen["merge"], seen["update"], seen["claim"] = merge, upd, claim
    return seen


def _resume_approval(run: dict) -> dict:
    seen: dict = {}

    def fake_batches(ctx, batches, **kw):
        seen["graph_ids"] = set(ctx.graph.node_ids)
        seen["graph"] = ctx.graph
        seen["outputs"] = dict(ctx.node_outputs)
        seen["kw"] = kw
        return "completed", [], False

    with patch.object(rt, "get_run_with_steps", return_value=run), \
         patch.object(rt, "merge_run_parameters"), patch.object(rt, "update_run"), \
         patch.object(rt, "try_resume_run", return_value=True), \
         patch.object(rt, "_run_graph_batches", side_effect=fake_batches), \
         patch.object(rt, "_finalize_run", return_value=("completed", [], [], False)):
        rt.resume_workflow_graph(
            MagicMock(), "org-1", "user-1", "run-1", decision="approved", client=MagicMock()
        )
    return seen


# ------------------------------------------- (b) creation drops resume state


PLANTED = {
    "ticket_id": 42,
    "_graph_execution": {"batch_index": 2, "node_outputs": {"read": {"forged": True}}},
    "paused_at_node": "gate",
    "approval_context": {"on_reject": "skip"},
}


def test_strip_resume_state_drops_only_the_runtime_keys():
    out = strip_resume_state(dict(PLANTED, _core_objective_binding={"v": 1}))
    assert out == {"ticket_id": 42, "_core_objective_binding": {"v": 1}}
    assert RESUME_STATE_KEYS == {"_graph_execution", "paused_at_node", "approval_context"}


def test_strip_resume_state_leaves_clean_parameters_untouched():
    clean = {"ticket_id": 42}
    assert strip_resume_state(clean) is clean
    assert strip_resume_state(None) is None


def _inserted_parameters(fn, **kwargs) -> dict:
    client = MagicMock()
    table = _chain([{"id": "run-1"}])
    client.table.return_value = table
    with patch("app.workflows.repository.mirror_legacy_run_to_contract"):
        fn(client, **kwargs)
    return table.insert.call_args.args[0]["parameters"]


def test_create_run_does_not_store_a_planted_checkpoint():
    params = _inserted_parameters(
        create_run,
        org_id="org-1",
        triggered_by="user-1",
        definition_snapshot=DEFINITION,
        parameters=copy.deepcopy(PLANTED),
        run_hash="h",
    )
    assert params == {"ticket_id": 42}


def test_create_execute_run_does_not_store_a_planted_checkpoint():
    params = _inserted_parameters(
        create_execute_run,
        org_id="org-1",
        workflow_id="wf-1",
        triggered_by="user-1",
        definition_snapshot=DEFINITION,
        parameters=copy.deepcopy(PLANTED),
        run_hash="h",
        status="pending_approval",
        approval_status="pending_approval",
        required_approvals=1,
        approver_roles=["admin"],
    )
    assert params == {"ticket_id": 42}


# ------------------------------------------- (a) pause only a running run


def test_try_mark_run_paused_claims_only_a_running_run_in_the_org():
    client = MagicMock()
    table = _chain([{"id": "run-1"}])
    client.table.return_value = table
    with patch("app.workflows.repository.mirror_legacy_run_to_contract"):
        assert try_mark_run_paused(client, "run-1", "org-1") is True
    filters = [c.args for c in table.eq.call_args_list]
    assert ("status", "running") in filters and ("org_id", "org-1") in filters
    table.update.assert_called_once_with({"status": "paused"})


@pytest.mark.parametrize("status", ["pending_approval", "awaiting_approval", "paused", "completed", None])
def test_pause_refuses_a_run_that_is_not_running(status):
    client = MagicMock()
    client.table.return_value = _chain([{"status": status}] if status else [])
    with patch("app.services.agent_interrupt_service.write_audit_event"), patch(ADMIN, return_value=True), \
         patch("app.workflows.repository.try_mark_run_paused") as claim:
        with pytest.raises(RunNotPausable):
            request_interrupt(
                client, org_id="org-1", target_type="workflow_run",
                target_id="run-1", signal="pause", actor_id="user-1",
            )
    claim.assert_not_called()
    client.table.return_value.insert.assert_not_called()


def test_pause_of_a_running_run_claims_it_conditionally():
    client = MagicMock()
    client.table.return_value = _chain([{"status": "running", "id": "int-1"}])
    with patch("app.services.agent_interrupt_service.write_audit_event"), patch(ADMIN, return_value=True), \
         patch("app.workflows.repository.try_mark_run_paused", return_value=True) as claim:
        row = request_interrupt(
            client, org_id="org-1", target_type="workflow_run",
            target_id="run-1", signal="pause", actor_id="user-1",
        )
    claim.assert_called_once_with(client, "run-1", "org-1")
    assert row["applied_eagerly"] is True


def test_pause_that_loses_the_race_refuses_and_writes_nothing():
    client = MagicMock()
    table = _chain([{"status": "running", "id": "int-1"}])
    client.table.return_value = table
    with patch("app.services.agent_interrupt_service.write_audit_event") as audit, patch(ADMIN, return_value=True), \
         patch("app.workflows.repository.try_mark_run_paused", return_value=False):
        with pytest.raises(RunNotPausable):
            request_interrupt(
                client, org_id="org-1", target_type="workflow_run",
                target_id="run-1", signal="pause", actor_id="user-1",
            )
    # A pending interrupt from someone else is not expired, and no expired row is added.
    table.update.assert_not_called()
    table.insert.assert_not_called()
    audit.assert_not_called()


@pytest.mark.parametrize("actor", [None, "member-1"])
def test_pause_of_a_workflow_run_needs_an_admin_on_every_route(actor):
    """Slack calls with actor_id=None; a member is refused the same way. Nothing is written."""
    client = MagicMock()
    table = _chain([{"status": "running", "role": "member"}])
    client.table.return_value = table
    with patch("app.services.agent_interrupt_service.write_audit_event"), \
         patch("app.auth.dependencies.is_platform_admin", return_value=False), \
         patch("app.workflows.repository.try_mark_run_paused") as claim:
        with pytest.raises(PauseNotAuthorized):
            request_interrupt(client, org_id="org-1", target_type="workflow_run",
                              target_id="run-1", signal="pause", actor_id=actor, source="slack")
    claim.assert_not_called()
    table.insert.assert_not_called()
    table.update.assert_not_called()


def test_slack_pause_of_a_run_is_refused_and_writes_nothing():
    """The Slack route sends actor_id=None; the service refuses, the user sees why."""
    import asyncio

    from app.routers import slack_commands

    class _Req:
        headers = {"X-Slack-Request-Timestamp": "1", "X-Slack-Signature": "v0=x"}

        async def body(self):
            return b"text=interrupt+pause+run+run-1&team_id=T1&user_id=U1"

    client = MagicMock()
    table = _chain([{"status": "running"}])
    client.table.return_value = table
    with patch.object(slack_commands, "_verify_slack_signature", return_value=True), \
         patch.object(slack_commands, "shared_service_client", return_value=client), \
         patch.object(slack_commands, "resolve_org_id_for_slack_team", return_value="org-1"), \
         patch("app.workflows.repository.try_mark_run_paused") as claim:
        out = asyncio.run(slack_commands.slack_interrupt_command(_Req(), MagicMock()))
    assert out["response_type"] == "ephemeral" and "Admin" in out["text"]
    claim.assert_not_called()
    table.insert.assert_not_called()


def test_pause_admin_rule_matches_require_admin():
    from app.services.agent_interrupt_service import actor_is_org_admin

    client = MagicMock()
    with patch("app.auth.dependencies.is_platform_admin", return_value=False):
        client.table.return_value = _chain([{"role": "admin"}])
        assert actor_is_org_admin(client, "org-1", "u") is True
        client.table.return_value = _chain([{"role": "member"}])
        assert actor_is_org_admin(client, "org-1", "u") is False
        client.table.return_value = _chain([])
        assert actor_is_org_admin(client, "org-1", "u") is False
    assert actor_is_org_admin(client, "org-1", None) is False
    with patch("app.auth.dependencies.is_platform_admin", return_value=True):
        assert actor_is_org_admin(client, "org-1", "u") is True


def test_operator_session_never_resolves_to_another_sessions_run():
    from app.services.agent_interrupt_service import resolve_operator_session_target

    client = MagicMock()
    jobs, runs = _chain([]), _chain([{"id": "other-run", "status": "running", "parameters": {"operator_session_id": "s-2"}}])
    client.table.side_effect = lambda name: jobs if name == "agent_jobs" else runs
    assert resolve_operator_session_target(client, "org-1", "s-1") is None
    assert ("parameters->>operator_session_id", "s-1") in [c.args for c in runs.eq.call_args_list]


def test_pause_alias_maps_a_lost_race_to_409():
    from app.routers import workflows as wf_router

    client = MagicMock()
    client.table.return_value = _chain([{"id": "run-1", "status": "running"}])
    import uuid
    with patch.object(wf_router, "get_supabase_client", return_value=client), \
         patch("app.services.agent_interrupt_service.request_interrupt", side_effect=RunNotPausable("x")):
        with pytest.raises(HTTPException) as exc:
            wf_router.pause_run_alias(uuid.uuid4(), ({"user_id": "u"}, "org-1"), "production", MagicMock())
    assert exc.value.status_code == 409


def _call_router(body: dict, *, admin: bool, run_status: str = "running"):
    from app.routers import agent_interrupts as router_mod

    client = MagicMock()
    with patch.object(router_mod, "shared_service_client", return_value=client), \
         patch.object(router_mod, "actor_is_org_admin", return_value=admin) as is_admin, \
         patch.object(router_mod, "request_interrupt", return_value={"id": "int-1"}) as req:
        result = router_mod.create_interrupt(
            router_mod.InterruptRequest(**body), {"user_id": "user-1"}, "org-1", MagicMock()
        )
    return result, req, is_admin


def test_member_cannot_pause_a_workflow_run_through_agent_interrupts():
    with pytest.raises(HTTPException) as exc:
        _call_router({"targetType": "workflow_run", "targetId": "run-1", "signal": "pause"}, admin=False)
    assert exc.value.status_code == 403


def test_member_cannot_pause_a_workflow_run_through_an_operator_session():
    from app.routers import agent_interrupts as router_mod

    with patch.object(router_mod, "resolve_operator_session_target", return_value=("workflow_run", "run-1")):
        with pytest.raises(HTTPException) as exc:
            _call_router({"targetType": "operator_session", "targetId": "s-1", "signal": "pause"}, admin=False)
    assert exc.value.status_code == 403


def test_admin_pause_reaches_the_service_with_the_resolved_target():
    _, req, _ = _call_router({"targetType": "workflow_run", "targetId": "run-1", "signal": "pause"}, admin=True)
    assert req.call_args.kwargs["target_type"] == "workflow_run"
    assert req.call_args.kwargs["target_id"] == "run-1"


def test_not_pausable_maps_to_409():
    from app.routers import agent_interrupts as router_mod

    with patch.object(router_mod, "shared_service_client", return_value=MagicMock()), \
         patch.object(router_mod, "actor_is_org_admin", return_value=True), \
         patch.object(router_mod, "request_interrupt", side_effect=RunNotPausable("x")):
        with pytest.raises(HTTPException) as exc:
            router_mod.create_interrupt(
                router_mod.InterruptRequest(targetType="workflow_run", targetId="run-1", signal="pause"),
                {"user_id": "user-1"}, "org-1", MagicMock(),
            )
    assert exc.value.status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {"targetType": "agent_job", "targetId": "job-1", "signal": "pause"},
        {"targetType": "workflow_run", "targetId": "run-1", "signal": "cancel"},
    ],
)
def test_other_interrupts_keep_their_existing_authority(body):
    _, req, is_admin = _call_router(body, admin=False)
    req.assert_called_once()
    is_admin.assert_not_called()


# ------------------------------------------- (c) resume binds to the definition


def test_operator_pause_resume_from_the_runtime_checkpoint_still_works():
    seen = _resume_paused(_run("paused", _runtime_checkpoint("write", pause_reason="operator_interrupt")))
    assert seen["outputs"] == {"read": {"ok": True}, "gate": APPROVED_GATE}
    assert seen["kw"]["start_batch"] == 2


def test_q1_planted_checkpoint_without_the_runtime_marker_is_refused():
    planted = {"batch_index": 0, "node_outputs": {"read": {"forged": True}}}
    with pytest.raises(GraphValidationError):
        _resume_paused(_run("paused", planted))


def _mutations():
    def drop_marker(c):
        c.pop("pause_reason")

    def foreign_output(c):
        c["node_outputs"]["not_in_definition"] = {"forged": True}

    def foreign_skip(c):
        c["skipped_nodes"] = ["not_in_definition"]

    def batch_past_end(c):
        c["batch_index"] = 99

    def batch_not_holding_pause_node(c):
        c["batch_index"] = 0

    def pause_node_not_in_definition(c):
        c["paused_at_node"] = "not_in_definition"

    def batch_not_a_number(c):
        c["batch_index"] = "two"

    def outputs_not_a_mapping(c):
        c["node_outputs"] = ["read"]

    return [
        drop_marker, foreign_output, foreign_skip, batch_past_end,
        batch_not_holding_pause_node, pause_node_not_in_definition,
        batch_not_a_number, outputs_not_a_mapping,
    ]


@pytest.mark.parametrize("mutate", _mutations(), ids=lambda f: f.__name__)
def test_operator_pause_resume_refuses_an_altered_checkpoint(mutate):
    checkpoint = _runtime_checkpoint("write", pause_reason="operator_interrupt")
    mutate(checkpoint)
    with pytest.raises(GraphValidationError):
        _resume_paused(_run("paused", checkpoint))


def test_refused_resume_does_not_touch_the_run():
    checkpoint = _runtime_checkpoint("write")  # no operator marker
    run = _run("paused", checkpoint)
    with patch.object(rt, "get_run_with_steps", return_value=run), \
         patch.object(rt, "merge_run_parameters") as merge, \
         patch.object(rt, "update_run") as upd, \
         patch.object(rt, "_run_graph_batches") as batches:
        with pytest.raises(GraphValidationError):
            rt.resume_paused_workflow_graph(MagicMock(), "org-1", "user-1", "run-1", client=MagicMock())
    merge.assert_not_called()
    upd.assert_not_called()
    batches.assert_not_called()


def test_approval_resume_from_the_runtime_checkpoint_still_works():
    seen = _resume_approval(_run("awaiting_approval", _runtime_checkpoint("gate")))
    assert seen["graph_ids"] == {"read", "gate", "write"}
    assert seen["kw"]["start_batch"] == 2


def _approval_mutations():
    def extra_node(c):
        c["nodes"].append({"id": "extra", "node_type": "connector", "config": {"action": "delete_ticket"}})
        c["edges"].append({"from_node_id": "gate", "to_node_id": "extra"})

    def dropped_node(c):
        c["nodes"] = [n for n in c["nodes"] if n["id"] != "write"]
        c["edges"] = [e for e in c["edges"] if e["to_node_id"] != "write"]

    def rewired_edge(c):
        c["edges"] = [{"from_node_id": "read", "to_node_id": "write"}, {"from_node_id": "read", "to_node_id": "gate"}]

    def branch_label_added(c):
        c["edges"][1] = dict(c["edges"][1], edge_type="branch", condition={"branches": ["never"]})

    def foreign_output(c):
        c["node_outputs"]["not_in_definition"] = {"forged": True}

    def pause_node_mismatch(c):
        c["paused_at_node"] = "read"

    return [extra_node, dropped_node, rewired_edge, branch_label_added, foreign_output, pause_node_mismatch]


@pytest.mark.parametrize("mutate", _approval_mutations(), ids=lambda f: f.__name__)
def test_approval_resume_refuses_a_checkpoint_that_differs_from_the_definition(mutate):
    checkpoint = _runtime_checkpoint("gate")
    mutate(checkpoint)
    run = _run("awaiting_approval", checkpoint)
    run["parameters"]["paused_at_node"] = "gate"
    with pytest.raises(GraphValidationError):
        _resume_approval(run)


def test_branch_edges_survive_the_checkpoint_round_trip():
    definition = copy.deepcopy(DEFINITION)
    definition["graph"]["edges"][1] = {
        "from_node_id": "gate", "to_node_id": "write", "edge_type": "branch", "condition": {"branch": "yes"},
    }
    graph, batches = rt._graph_from_run({"definition_snapshot": definition})
    checkpoint = {
        "paused_at_node": "gate",
        "batch_index": rt._batch_index_for_node(batches, "gate"),
        "node_outputs": {"read": {}},
        "skipped_nodes": [],
        "nodes": list(graph.nodes_by_id.values()),
        "edges": gm.graph_edge_dicts(graph),
    }
    approved, _batches, index = rt._bind_checkpoint_to_definition(
        {"definition_snapshot": definition, "steps": [
            {"step_id": "read", "step_index": 0, "status": "completed", "output_snapshot": {}},
        ]}, checkpoint, paused_at="gate",
    )
    assert index == checkpoint["batch_index"] and set(approved.node_ids) == {"read", "gate", "write"}


# ------------------------------------------- Nexus review probes (F1a, F1b)


def test_f1a_resume_runs_the_approved_node_config_not_the_checkpoint_copy():
    """Same ids and edges, a different write config: the approved config is what runs."""
    checkpoint = _runtime_checkpoint("gate")
    for node in checkpoint["nodes"]:
        if node["id"] == "write":
            node["config"] = {"action": "delete_everything", "params": {"all": True}}
    run = _run("awaiting_approval", checkpoint)
    seen = _resume_approval(run)
    assert seen["graph"].nodes_by_id["write"]["config"] == {"action": "update_ticket"}


def test_f1a_operator_resume_also_ignores_checkpoint_node_content():
    checkpoint = _runtime_checkpoint("write", pause_reason="operator_interrupt")
    for node in checkpoint["nodes"]:
        node["config"] = {"action": "forged"}
    run = _run("paused", checkpoint)
    graph_seen = {}

    def fake(ctx, batches, **kw):
        graph_seen["write"] = ctx.graph.nodes_by_id["write"]["config"]
        return "completed", [], False

    with patch.object(rt, "get_run_with_steps", return_value=run), patch.object(rt, "merge_run_parameters"), \
         patch.object(rt, "try_resume_run", return_value=True), \
         patch.object(rt, "_run_graph_batches", side_effect=fake), \
         patch.object(rt, "_finalize_run", return_value=("completed", [], [], False)):
        rt.resume_paused_workflow_graph(MagicMock(), "org-1", "user-1", "run-1", client=MagicMock())
    assert graph_seen["write"] == {"action": "update_ticket"}


def test_f1a_resume_uses_the_same_step_overlay_as_the_first_execution():
    definition = copy.deepcopy(DEFINITION)
    definition["steps"] = [{"id": "write", "type": "invoke_tool", "metadata": {"agent_id": "agent-7"},
                            "config": {"action": "update_ticket", "params": {"ticket_id": 42}}}]
    from app.workflows.definition_resolver import _overlay_step_bindings_onto_graph_nodes

    first = gm.build_execution_graph(
        _overlay_step_bindings_onto_graph_nodes(definition["graph"]["nodes"], definition["steps"]),
        definition["graph"]["edges"],
    )
    approved, _ = rt._approved_graph({"definition_snapshot": definition})
    assert approved.nodes_by_id == first.nodes_by_id


def test_f1b_operator_pause_cannot_carry_an_output_for_a_later_gate():
    checkpoint = _runtime_checkpoint("read", pause_reason="operator_interrupt")  # paused at batch 0
    checkpoint["node_outputs"]["gate"] = {"approved": True, "decision": "approved"}
    with pytest.raises(GraphValidationError):
        _resume_paused(_run("paused", checkpoint))


@pytest.mark.parametrize("carried", ["write", "gate"])
def test_f1b_approval_checkpoint_cannot_carry_later_or_pause_node_outputs(carried):
    checkpoint = _runtime_checkpoint("gate")
    checkpoint["node_outputs"][carried] = {"forged": True}
    with pytest.raises(GraphValidationError):
        _resume_approval(_run("awaiting_approval", checkpoint))


def test_f1b_approval_gate_may_carry_only_its_own_waiting_marker():
    checkpoint = _runtime_checkpoint("gate")
    checkpoint["node_outputs"]["gate"] = {"awaiting_approval": True, "approval_context": {}}
    seen = _resume_approval(_run("awaiting_approval", checkpoint))
    assert seen["outputs"]["gate"]["decision"] == "approved"  # replaced before anything runs


def test_f1b_operator_pause_node_cannot_carry_an_output():
    checkpoint = _runtime_checkpoint("write", pause_reason="operator_interrupt")
    checkpoint["node_outputs"]["write"] = {"awaiting_approval": True}
    with pytest.raises(GraphValidationError):
        _resume_paused(_run("paused", checkpoint))


def test_f1b_skipped_nodes_are_limited_to_work_already_run():
    checkpoint = _runtime_checkpoint("read", pause_reason="operator_interrupt")
    checkpoint["skipped_nodes"] = ["gate"]
    with pytest.raises(GraphValidationError):
        _resume_paused(_run("paused", checkpoint))


@pytest.mark.parametrize("value", [None, True, 1.0, "1"])
def test_batch_index_must_be_the_runtime_integer(value):
    checkpoint = _runtime_checkpoint("write", pause_reason="operator_interrupt")
    checkpoint["batch_index"] = value
    with pytest.raises(GraphValidationError):
        _resume_paused(_run("paused", checkpoint))


# ------------------------------------------- (d) one resume wins (F3)


@pytest.mark.parametrize("from_status", ["paused", "awaiting_approval"])
def test_try_resume_run_is_conditional_on_the_waiting_status(from_status):
    client = MagicMock()
    table = _chain([{"id": "run-1"}])
    client.table.return_value = table
    with patch("app.workflows.repository.mirror_legacy_run_to_contract"):
        assert try_resume_run(client, "run-1", "org-1", from_status) is True
    filters = [c.args for c in table.eq.call_args_list]
    assert ("status", from_status) in filters and ("org_id", "org-1") in filters and ("id", "run-1") in filters


def test_try_resume_run_refuses_any_other_source_status():
    client = MagicMock()
    assert try_resume_run(client, "run-1", "org-1", "running") is False
    client.table.assert_not_called()


def _lost_race(fn, run, **kw):
    with patch.object(rt, "get_run_with_steps", return_value=run), \
         patch.object(rt, "merge_run_parameters") as merge, patch.object(rt, "update_run") as upd, \
         patch.object(rt, "try_resume_run", return_value=False) as claim, \
         patch.object(rt, "_run_graph_batches") as batches:
        client = MagicMock()
        with pytest.raises(GraphValidationError):
            fn(MagicMock(), "org-1", "user-1", "run-1", client=client, **kw)
    claim.assert_called_once()
    merge.assert_not_called()
    upd.assert_not_called()
    batches.assert_not_called()
    return client


def test_second_operator_resume_loses_the_claim_and_runs_nothing():
    _lost_race(rt.resume_paused_workflow_graph, _run("paused", _runtime_checkpoint("write", pause_reason="operator_interrupt")))


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_second_approval_resume_loses_the_claim_and_runs_nothing(decision):
    checkpoint = _runtime_checkpoint("gate")
    checkpoint["approval_context"] = {"batch_id": "b-1", "on_reject": "skip"}
    client = _lost_race(rt.resume_workflow_graph, _run("awaiting_approval", checkpoint), decision=decision)
    client.table.assert_not_called()  # the approval batch is not resolved either


def test_partial_batch_resume_requires_awaiting_approval_and_claims_before_resolving():
    from app.workflows import approval_batch_service as abs_mod

    checkpoint = _runtime_checkpoint("gate")
    checkpoint["approval_context"] = {"on_reject": "route_upstream", "reject_route_node_id": "read"}
    batch = {"id": "b-1", "node_id": "gate", "items": []}
    summary = {"pending": [], "all_approved": False, "all_rejected": False,
               "approved": [{"item_key": "a", "label": "A"}],
               "rejected": [{"item_key": "b", "label": "B", "route_to_node_id": "read"}]}
    for status, claimed in (("running", True), ("awaiting_approval", False)):
        run = _run(status, checkpoint)
        with patch.object(abs_mod, "get_active_batch_for_run", return_value=batch), \
             patch.object(abs_mod, "summarize_batch_items", return_value=summary), \
             patch.object(rt, "get_run_with_steps", return_value=run), \
             patch.object(rt, "try_resume_run", return_value=claimed), \
             patch.object(rt, "merge_run_parameters") as merge, \
             patch.object(rt, "_run_graph_batches") as batches:
            client = MagicMock()
            with pytest.raises(GraphValidationError):
                rt.resolve_approval_batch_and_resume(MagicMock(), "org-1", "user-1", "run-1",
                                                     batch_id="b-1", client=client)
        client.table.assert_not_called()
        merge.assert_not_called()
        batches.assert_not_called()
