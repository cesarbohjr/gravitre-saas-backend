"""Follow-ups to the shared approver rule (Nexus 7682413993 F2/F3; owner 7682337319).

F2/F3: every run-creation call site records where the approver list came from, on every new run
(pending or not), with the resolved list as the snapshot. Removing the record at any one site would
silently turn safe-default runs back into admin/owner-only, or widen a policy run.

Owner extension: on a governed Objective run the requester may consent to read-only work
continuing, but never approves a write: at ``/runs/{id}/resume`` and per write item in
``approval-batch/decide``. Rejecting stays allowed, and another approver is unaffected.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

import app.operators  # noqa: F401 - load routers.workflows before patch targets resolve
from app.routers import workflows as wf
from app.services import run_approver_rules as rules
from app.services.objective_review_eligibility import OBJECTIVE_RUN_MARKER
from app.workflows import policy
from app.workflows.constants import RUN_STATUS_AWAITING_APPROVAL, RUN_TYPE_EXECUTE
from tests.support.approval_rules import rules_unchanged  # noqa: F401


class _Reached(Exception):
    pass


# --- F2/F3: every creation call site records the source --------------------------------------------

DEFINITION = {"schema_version": "v1", "steps": [{"id": "s1", "type": "noop"}]}


@pytest.fixture
def creation(monkeypatch):
    """Stubs everything before ``create_execute_run``; records its keyword arguments."""
    captured: dict = {}
    state: dict = {}

    def create(**kwargs):
        captured.update(kwargs)
        raise _Reached

    ident = lambda value, *_a, **_k: value
    monkeypatch.setattr(wf, "create_execute_run", create)
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: object())
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *a, **k: "enterprise")
    monkeypatch.setattr(wf, "require_feature", lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_workflow_def", lambda *a, **k: {"id": "wf-1"})
    monkeypatch.setattr(wf, "get_active_workflow_version",
                        lambda *a, **k: {"id": "ver-1", "definition": DEFINITION, "schema_version": "v1"})
    monkeypatch.setattr(wf, "validate_definition", ident)
    monkeypatch.setattr(wf, "validate_execute_steps", lambda *_a: None)
    monkeypatch.setattr(wf, "validate_parameters", lambda p: dict(p or {}))
    monkeypatch.setattr(wf, "enrich_vertical_workflow_parameters", lambda _o, _w, p, *_a, **_k: p)
    monkeypatch.setattr(wf, "get_user_role", lambda *a, **k: "admin")
    monkeypatch.setattr(wf, "check_concurrency", lambda *a, **k: None)
    monkeypatch.setattr(wf, "resolve_policy", lambda *a, **k: state["resolution"])
    monkeypatch.setattr(wf, "_evaluate_run_policy", lambda _s, **kw: SimpleNamespace(
        allowed=True, required_approvals=kw["required_approvals"], approver_roles=list(kw["approver_roles"]),
        approval_floor_applied=False, status_code=None, message=None))
    from app.services import org_approval_rules
    from app.workflows import definition_resolver

    monkeypatch.setattr(definition_resolver, "resolve_executable_definition", lambda _c, _o, _w, d, _e: d)
    monkeypatch.setattr(org_approval_rules, "required_approvals_for_definition", lambda _c, _o, _d, n: n)
    settings = SimpleNamespace(disable_execute=False, disable_connectors=False, policy_allowed_envs="",
                               policy_max_steps=0, policy_max_runtime_seconds=0,
                               event_trigger_use_workflow_queue=False)

    def call(site: str, resolution):
        captured.clear()
        state["resolution"] = resolution
        if site == "manual":
            body = wf.ExecuteRequest(workflow_id=uuid4(), parameters={})
            coro = wf._execute_workflow(body, {"user_id": "user-1"}, "org-1", "production", settings)
            with pytest.raises(_Reached):
                asyncio.run(coro)
        elif site == "context":
            with pytest.raises(_Reached):
                wf._execute_workflow_with_context(
                    client=object(), settings=settings, org_id="org-1", environment_name="production",
                    workflow_id="wf-1", parameters={}, actor_id="user-1", trigger_type="schedule")
        else:
            from app.services import event_triggered_runs

            monkeypatch.setattr(event_triggered_runs, "create_execute_run", create)
            monkeypatch.setattr(event_triggered_runs, "get_active_workflow_version", wf.get_active_workflow_version)
            monkeypatch.setattr(policy, "resolve_policy", lambda *a, **k: state["resolution"])
            from app.billing import service as billing

            monkeypatch.setattr(billing, "get_plan_for_org", lambda *a, **k: "enterprise")
            with pytest.raises(_Reached):
                asyncio.run(event_triggered_runs._start_event_triggered_run(
                    settings, object(), org_id="org-1", workflow_id="wf-1", definition=DEFINITION,
                    parameters={}, actor_id="user-1", trigger_type="webhook", source="test"))
        return dict(captured)

    return call


SITES = ["manual", "context", "event"]


def test_a_run_that_waits_is_created_with_what_may_be_approved(creation):
    """In the same insert: a stop between two writes would leave a run waiting for approval of nothing in particular."""
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY, seal_approval_scope

    waits = creation("manual", policy.PolicyResolution(1, ["admin"], rules.SOURCE_POLICY))
    assert waits["parameters"][APPROVAL_SCOPE_KEY] == seal_approval_scope(DEFINITION)
    from app.workflows.schema import compute_run_hash

    assert waits["run_hash"] == compute_run_hash(DEFINITION, {}, "v1")  # The scope isn't one of the run's inputs.
    assert APPROVAL_SCOPE_KEY not in creation("manual", policy.PolicyResolution(0, ["admin"], rules.SOURCE_POLICY))["parameters"]


@pytest.mark.parametrize("site", SITES)
@pytest.mark.parametrize("required", [1, 0])  # a pending run, and one that opens without approval (F3)
def test_every_creation_site_records_the_safe_default_source(creation, site, required):
    kwargs = creation(site, policy.PolicyResolution(required, ["admin", "owner"], rules.SOURCE_SAFE_DEFAULT))
    assert kwargs["approver_roles_source"] == rules.SOURCE_SAFE_DEFAULT
    assert sorted(kwargs["approver_roles"]) == ["admin", "owner"]


@pytest.mark.parametrize("site", SITES)
@pytest.mark.parametrize("required", [1, 0])
def test_every_creation_site_records_a_policy_list_as_written(creation, site, required):
    kwargs = creation(site, policy.PolicyResolution(required, ["member"], rules.SOURCE_POLICY))
    assert kwargs["approver_roles_source"] == rules.SOURCE_POLICY
    # The resolved list is the snapshot even with no initial approval, so a later gate enforces it.
    assert kwargs["approver_roles"] == ["member"]


@pytest.mark.parametrize("required", [1, 0])
def test_a_safe_default_run_opened_without_approval_lets_a_member_decide_its_gate(creation, required):
    kwargs = creation("context", policy.PolicyResolution(required, ["admin", "owner"], rules.SOURCE_SAFE_DEFAULT))
    run_parameters = {rules.SOURCE_KEY: kwargs["approver_roles_source"]}
    run = {"approver_roles": kwargs["approver_roles"], "parameters": run_parameters}
    assert rules.role_may_approve(run, "member") is True


# --- owner extension: the requester never approves an Objective write --------------------------------

WRITE_GRAPH = {"graph": {
    "nodes": [{"id": "gate", "node_type": "approval"},
              {"id": "write", "node_type": "connector",
               "config": {"action": "hubspot.contacts.update"}}],
    "edges": [{"from": "gate", "to": "write"}]}}
READ_GRAPH = {"graph": {
    "nodes": [{"id": "gate", "node_type": "approval"},
              {"id": "read", "node_type": "connector",
               "config": {"action": "hubspot.contacts.get"}}],
    "edges": [{"from": "gate", "to": "read"}]}}
# A write behind a second gate is that gate's decision, not this one's.
LATER_GATE_GRAPH = {"graph": {
    "nodes": [{"id": "gate", "node_type": "approval"},
              {"id": "read", "node_type": "connector",
               "config": {"action": "hubspot.contacts.get"}},
              {"id": "gate2", "node_type": "approval"},
              {"id": "write", "node_type": "connector",
               "config": {"action": "hubspot.contacts.update"}}],
    "edges": [{"from": "gate", "to": "read"}, {"from": "read", "to": "gate2"}, {"from": "gate2", "to": "write"}]}}

REQUESTER = "user-1"


def _gate_run(definition, *, objective=True, triggered_by=REQUESTER):
    parameters = {rules.SOURCE_KEY: rules.SOURCE_SAFE_DEFAULT,
                  "_graph_execution": {"paused_at_node": "gate", "batch_index": 0}}
    if objective:
        parameters[OBJECTIVE_RUN_MARKER] = "env-1"
    return {"id": "run-1", "org_id": "org-1", "run_type": RUN_TYPE_EXECUTE, "status": RUN_STATUS_AWAITING_APPROVAL,
            "approver_roles": ["admin", "owner"], "triggered_by": triggered_by, "parameters": parameters,
            "definition_snapshot": definition}


@pytest.fixture
def gate(monkeypatch):
    state: dict = {}
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: object())
    monkeypatch.setattr(wf, "require_feature", lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *a, **k: "enterprise")
    monkeypatch.setattr(wf, "get_run_with_steps", lambda *a, **k: state["run"])
    monkeypatch.setattr(wf, "get_user_role", lambda *a, **k: "owner")
    monkeypatch.setattr(wf, "has_capability", lambda *a, **k: True)

    def reached(*_a, **kw):
        state["applied"] = kw.get("decisions")
        raise _Reached

    from app.workflows import approval_batch_service, execution_engine

    monkeypatch.setattr(execution_engine, "resume_workflow_graph", reached)
    monkeypatch.setattr(approval_batch_service, "get_active_batch_for_run", lambda *a, **k: {"id": "batch-1"})
    monkeypatch.setattr(approval_batch_service, "apply_batch_decisions", reached)
    settings = SimpleNamespace(disable_execute=False, disable_connectors=False)

    def call(point: str, run: dict, *, user=REQUESTER, decision="approved", decisions=None):
        state["run"], state["applied"] = run, None
        current = {"user_id": user}
        if point == "resume":
            body = wf.ResumeGraphRunRequest(decision=decision)
            return wf.resume_graph_run(uuid4(), body, current, "org-1", "production", settings)
        body = wf.ApprovalBatchDecideRequest(decisions=decisions or [{"itemKey": "a", "decision": decision}])
        return wf.decide_run_approval_batch(uuid4(), body, current, "org-1", "production", settings)

    call.state = state
    return call


def _requester_refused(exc) -> None:
    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "objective_reviewer_ineligible"
    assert exc.value.detail["reason"] == "requester"


def test_the_requester_cannot_approve_an_objective_write_at_resume(gate):
    with pytest.raises(HTTPException) as exc:
        gate("resume", _gate_run(WRITE_GRAPH))  # an owner, and still refused
    _requester_refused(exc)


def test_requester_consent_to_continue_read_only_work_is_still_accepted(gate):
    with pytest.raises(_Reached):
        gate("resume", _gate_run(READ_GRAPH))
    with pytest.raises(_Reached):
        gate("resume", _gate_run(LATER_GATE_GRAPH))


def test_another_approver_may_approve_the_write_gate(gate):
    with pytest.raises(_Reached):
        gate("resume", _gate_run(WRITE_GRAPH), user="reviewer-2")
    with pytest.raises(_Reached):
        gate("batch", _gate_run(WRITE_GRAPH), user="reviewer-2")


def test_the_requester_may_still_reject(gate):
    with pytest.raises(_Reached):
        gate("resume", _gate_run(WRITE_GRAPH), decision="rejected")
    with pytest.raises(_Reached):
        gate("batch", _gate_run(WRITE_GRAPH), decision="rejected")


def test_a_batch_write_item_decided_by_the_requester_is_refused_and_never_applied(gate):
    decisions = [{"itemKey": "a", "decision": "approved"}, {"itemKey": "b", "decision": "rejected"}]
    with pytest.raises(HTTPException) as exc:
        gate("batch", _gate_run(WRITE_GRAPH), decisions=decisions)
    _requester_refused(exc)
    assert exc.value.detail["items"] == ["a"]
    assert gate.state["applied"] is None  # nothing recorded for any item


def test_a_batch_of_read_only_items_decided_by_the_requester_is_allowed(gate):
    with pytest.raises(_Reached):
        gate("batch", _gate_run(READ_GRAPH), decisions=[{"itemKey": "a", "decision": "approved"},
                                                         {"itemKey": "b", "decision": "approved"}])
    assert [d["item_key"] for d in gate.state["applied"]] == ["a", "b"]


def test_runs_that_are_not_objective_runs_are_unaffected(gate):
    with pytest.raises(_Reached):
        gate("resume", _gate_run(WRITE_GRAPH, objective=False))


@pytest.mark.parametrize("parameters", [
    {"_graph_execution": {}},                                   # no paused gate recorded
    {"_graph_execution": {"paused_at_node": "unknown"}},        # a gate not in the approved graph
])
def test_an_unreadable_gate_counts_as_a_write(gate, parameters):
    run = _gate_run(READ_GRAPH)
    run["parameters"] = {**run["parameters"], **parameters}
    with pytest.raises(HTTPException) as exc:
        gate("resume", run)
    _requester_refused(exc)


def test_the_release_check_reads_the_approved_graph():
    from app.workflows.execution_engine_runtime import paused_gate_releases_write

    assert paused_gate_releases_write(_gate_run(WRITE_GRAPH)) is True
    assert paused_gate_releases_write(_gate_run(READ_GRAPH)) is False
    assert paused_gate_releases_write(_gate_run(LATER_GATE_GRAPH)) is False
    assert paused_gate_releases_write(_gate_run({"graph": {"nodes": "bad"}})) is True


# --- F2: the initial approval routes, for a safe-default Objective run and through the alias ---------

@pytest.fixture
def approve(monkeypatch):
    from app.services import objective_review_eligibility as objective_review

    state: dict = {}
    monkeypatch.setattr(wf, "get_supabase_client", lambda _s: object())  # no approvals table: a run approval
    monkeypatch.setattr(wf, "require_feature", lambda *a, **k: None)
    monkeypatch.setattr(wf, "get_plan_for_org", lambda *a, **k: "enterprise")
    monkeypatch.setattr(wf, "get_run_with_steps", lambda *a, **k: state["run"])
    monkeypatch.setattr(wf, "get_user_role", lambda *a, **k: state["role"])
    monkeypatch.setattr(wf, "has_capability", lambda *a, **k: True)
    monkeypatch.setattr(objective_review, "_current_role", lambda *a: state["role"])

    def reached(*_a, **_k):
        raise _Reached

    monkeypatch.setattr(wf, "insert_run_approval", reached)
    settings = SimpleNamespace(disable_execute=False, disable_connectors=False)

    def call(route: str, role: str, source: str, *, objective=True, user="reviewer-2"):
        parameters = {rules.SOURCE_KEY: source}
        if objective:
            parameters[OBJECTIVE_RUN_MARKER] = "env-1"
        state["role"] = role
        state["run"] = {"id": "run-1", "org_id": "org-1", "run_type": RUN_TYPE_EXECUTE,
                        "status": "pending_approval", "approver_roles": ["admin", "owner"],
                        "triggered_by": REQUESTER, "parameters": parameters}
        fn = wf.approve_run if route == "approve" else wf.approve_run_alias
        return asyncio.run(fn(uuid4(), SimpleNamespace(comment=None), {"user_id": user}, "org-1",
                              "production", settings))

    return call


@pytest.mark.parametrize("route", ["approve", "alias"])
@pytest.mark.parametrize("objective", [True, False])
def test_a_member_may_approve_a_safe_default_run(approve, route, objective):
    with pytest.raises(_Reached):
        approve(route, "member", rules.SOURCE_SAFE_DEFAULT, objective=objective)


@pytest.mark.parametrize("route", ["approve", "alias"])
@pytest.mark.parametrize("objective", [True, False])
def test_a_member_may_not_approve_a_policy_run_listing_admin_and_owner(approve, route, objective):
    with pytest.raises(HTTPException) as exc:
        approve(route, "member", rules.SOURCE_POLICY, objective=objective)
    assert exc.value.status_code == 403


@pytest.mark.parametrize("route", ["approve", "alias"])
def test_the_objective_requester_is_refused_through_either_route(approve, route):
    with pytest.raises(HTTPException) as exc:
        approve(route, "owner", rules.SOURCE_SAFE_DEFAULT, user=REQUESTER)
    _requester_refused(exc)


# --- Nexus 7683183061: M1 (a releasing rejection), M2 (parallel branches), L1 (fail-closed branches) ---

def _with_on_reject(definition, on_reject):
    graph = definition["graph"]
    nodes = [{**n, "config": {**(n.get("config") or {}), "on_reject": on_reject}} if n["id"] == "gate" else n
             for n in graph["nodes"]]
    return {"graph": {**graph, "nodes": nodes}}


@pytest.mark.parametrize("on_reject", ["skip", "route_upstream"])
def test_the_requester_cannot_reject_a_gate_whose_rejection_releases_a_write(gate, on_reject):
    with pytest.raises(HTTPException) as exc:
        gate("resume", _gate_run(_with_on_reject(WRITE_GRAPH, on_reject)), decision="rejected")
    _requester_refused(exc)
    with pytest.raises(HTTPException) as exc:
        gate("batch", _gate_run(_with_on_reject(WRITE_GRAPH, on_reject)), decision="rejected")
    _requester_refused(exc)
    assert exc.value.detail["items"] == ["a"]
    assert gate.state["applied"] is None


def test_the_requester_may_reject_a_skip_gate_that_releases_only_reads(gate):
    with pytest.raises(_Reached):
        gate("resume", _gate_run(_with_on_reject(READ_GRAPH, "skip")), decision="rejected")


def test_another_reviewer_may_reject_a_skip_gate(gate):
    with pytest.raises(_Reached):
        gate("resume", _gate_run(_with_on_reject(WRITE_GRAPH, "skip")), user="reviewer-2", decision="rejected")


def test_rejection_release_reads_the_approved_gate_policy():
    from app.workflows.execution_engine_runtime import (
        paused_gate_rejection_releases_write as releases,
    )

    assert releases(_gate_run(WRITE_GRAPH)) is False  # fail_workflow ends the run
    assert releases(_gate_run(_with_on_reject(WRITE_GRAPH, "skip"))) is True
    assert releases(_gate_run(_with_on_reject(READ_GRAPH, "skip"))) is False
    assert releases(_gate_run(_with_on_reject(WRITE_GRAPH, "route_upstream"))) is True  # no route node
    unknown = _gate_run(WRITE_GRAPH)
    unknown["parameters"]["_graph_execution"]["paused_at_node"] = "nope"
    assert releases(unknown) is True  # unreadable counts as a write


# A write on a branch parallel to the gate starts in a later batch once the gate resumes.
PARALLEL_WRITE_GRAPH = {"graph": {
    "nodes": [{"id": "gate", "node_type": "approval"},
              {"id": "read", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}},
              {"id": "a", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}},
              {"id": "b", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}},
              {"id": "write", "node_type": "connector", "config": {"action": "hubspot.contacts.update"}}],
    "edges": [{"from": "gate", "to": "read"}, {"from": "a", "to": "b"}, {"from": "b", "to": "write"}]}}
PARALLEL_GATED_WRITE_GRAPH = {"graph": {
    "nodes": [{"id": "gate", "node_type": "approval"},
              {"id": "read", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}},
              {"id": "a", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}},
              {"id": "gate2", "node_type": "approval"},
              {"id": "write", "node_type": "connector", "config": {"action": "hubspot.contacts.update"}}],
    "edges": [{"from": "gate", "to": "read"}, {"from": "a", "to": "gate2"}, {"from": "gate2", "to": "write"}]}}
GATE_READ_WRITE_GRAPH = {"graph": {
    "nodes": [{"id": "gate", "node_type": "approval"},
              {"id": "read", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}},
              {"id": "write", "node_type": "connector", "config": {"action": "hubspot.contacts.update"}}],
    "edges": [{"from": "gate", "to": "read"}, {"from": "read", "to": "write"}]}}


def test_a_parallel_write_released_by_resuming_counts(gate):
    from app.workflows.execution_engine_runtime import paused_gate_releases_write

    assert paused_gate_releases_write(_gate_run(PARALLEL_WRITE_GRAPH)) is True
    with pytest.raises(HTTPException) as exc:
        gate("resume", _gate_run(PARALLEL_WRITE_GRAPH))
    _requester_refused(exc)


def test_a_parallel_write_behind_another_gate_is_that_gates_decision():
    from app.workflows.execution_engine_runtime import paused_gate_releases_write

    assert paused_gate_releases_write(_gate_run(PARALLEL_GATED_WRITE_GRAPH)) is False


def test_a_write_after_a_read_after_the_gate_counts():
    from app.workflows.execution_engine_runtime import paused_gate_releases_write

    assert paused_gate_releases_write(_gate_run(GATE_READ_WRITE_GRAPH)) is True


def test_a_released_node_missing_from_the_graph_counts_as_a_write(monkeypatch):
    from app.workflows import execution_engine_runtime as rt

    graph, _batches = rt._approved_graph(_gate_run(READ_GRAPH))
    monkeypatch.setattr(rt, "_bind_checkpoint_to_definition",
                        lambda *a, **k: (graph, [["gate"], ["read", "ghost"]], 0))
    assert rt.paused_gate_releases_write(_gate_run(READ_GRAPH)) is True


def test_a_released_node_that_cannot_be_mapped_counts_as_a_write(monkeypatch):
    from app.workflows import execution_engine_runtime as rt

    def _boom(*_a, **_k):
        raise ValueError("unmappable")

    monkeypatch.setattr(rt, "_node_to_step", _boom)
    assert rt.paused_gate_releases_write(_gate_run(READ_GRAPH)) is True


def test_planted_skipped_nodes_cannot_hide_a_released_write():
    from app.workflows.execution_engine_runtime import paused_gate_releases_write

    run = _gate_run(PARALLEL_WRITE_GRAPH)
    run["parameters"]["_graph_execution"]["skipped_nodes"] = ["write"]
    # A checkpoint carrying state the runtime did not record is untrusted: still counted as a write.
    assert paused_gate_releases_write(run) is True


# --- Nexus 7683618325: F1 (a write reachable around a later gate), F2 (route-upstream reruns) ---

def _cond_graph(merge_write: bool):
    nodes = [{"id": "gate", "node_type": "approval"},
             {"id": "cond", "node_type": "condition", "config": {"condition": "x > 1"}},
             {"id": "gate2", "node_type": "approval"},
             {"id": "read", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}},
             {"id": "write", "node_type": "connector", "config": {"action": "hubspot.contacts.update"}}]
    edges = [{"from": "gate", "to": "cond"}, {"from": "cond", "to": "gate2", "condition": "true"},
             {"from": "cond", "to": "read", "condition": "false"}, {"from": "gate2", "to": "write"}]
    if merge_write:
        edges.append({"from": "read", "to": "write"})
    return {"graph": {"nodes": nodes, "edges": edges}}


def test_a_write_reachable_around_a_later_gate_is_released(gate):
    from app.workflows.execution_engine_runtime import paused_gate_releases_write

    assert paused_gate_releases_write(_gate_run(_cond_graph(merge_write=True))) is True
    assert paused_gate_releases_write(_gate_run(_cond_graph(merge_write=False))) is False
    with pytest.raises(HTTPException) as exc:
        gate("resume", _gate_run(_cond_graph(merge_write=True)))
    _requester_refused(exc)


def _route_graph(route_meta=True, write_upstream=True):
    w = ({"id": "w", "node_type": "connector", "config": {"action": "hubspot.contacts.update"}} if write_upstream
         else {"id": "w", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}})
    g = {"id": "gate", "node_type": "approval", "config": {"on_reject": "route_upstream"},
         "metadata": {"reject_route_node_id": "src"} if route_meta else {}}
    return {"graph": {
        "nodes": [{"id": "src", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}}, w, g,
                  {"id": "after", "node_type": "connector", "config": {"action": "hubspot.contacts.get"}}],
        "edges": [{"from": "src", "to": "w"}, {"from": "w", "to": "gate"}, {"from": "gate", "to": "after"}]}}


def _route_run(definition):
    """Paused at ``gate`` (batch 2) after ``src`` and ``w`` ran: a checkpoint the resume trusts."""
    run = _gate_run(definition)
    outputs = {"src": {"ok": 1}, "w": {"ok": 2}}
    run["parameters"]["_graph_execution"].update(batch_index=2, node_outputs=dict(outputs))
    run["steps"] = [{"step_id": node, "step_index": i, "status": "completed", "output_snapshot": out}
                    for i, (node, out) in enumerate(outputs.items())]
    return run


def test_a_route_upstream_rejection_that_reruns_a_write_is_refused(gate):
    from app.workflows.execution_engine_runtime import _paused_gate_state
    from app.workflows.execution_engine_runtime import (
        paused_gate_rejection_releases_write as releases,
    )

    _paused_gate_state(_route_run(_route_graph()))  # the fixture's checkpoint is trusted, not failing closed

    assert releases(_route_run(_route_graph())) is True
    assert releases(_route_run(_route_graph(write_upstream=False))) is False
    with pytest.raises(HTTPException) as exc:
        gate("resume", _route_run(_route_graph()), decision="rejected")
    _requester_refused(exc)
    with pytest.raises(_Reached):
        gate("resume", _route_run(_route_graph(write_upstream=False)), decision="rejected")


def test_a_partial_batch_on_a_fail_workflow_gate_judges_the_rerun(gate, monkeypatch):
    from app.workflows import approval_batch_service

    definition = _route_graph()
    definition["graph"]["nodes"][2]["config"] = {}  # fail_workflow; the rejected item names the route
    monkeypatch.setattr(approval_batch_service, "get_active_batch_for_run", lambda *a, **k: {
        "id": "batch-1", "items": [{"item_key": "a", "status": "approved"},
                                   {"item_key": "b", "status": "pending", "route_to_node_id": "src"}]})
    with pytest.raises(HTTPException) as exc:
        gate("batch", _route_run(definition), decisions=[{"itemKey": "b", "decision": "rejected"}])
    _requester_refused(exc)
    assert exc.value.detail["items"] == ["b"] and gate.state["applied"] is None


def test_a_requester_rejection_that_leaves_items_pending_releases_nothing_yet(gate, monkeypatch):
    from app.workflows import approval_batch_service

    monkeypatch.setattr(approval_batch_service, "get_active_batch_for_run", lambda *a, **k: {
        "id": "batch-1", "items": [{"item_key": "a", "status": "pending"}, {"item_key": "b", "status": "pending"}]})
    with pytest.raises(_Reached):
        gate("batch", _gate_run(_with_on_reject(WRITE_GRAPH, "skip")),
             decisions=[{"itemKey": "b", "decision": "rejected"}])


def test_a_batch_rejection_without_resume_releases_nothing(gate):
    import app.routers.workflows as wfm

    body = wfm.ApprovalBatchDecideRequest(decisions=[{"itemKey": "a", "decision": "rejected"}], resume=False)
    gate.state["run"], gate.state["applied"] = _gate_run(_with_on_reject(WRITE_GRAPH, "skip")), None
    with pytest.raises(_Reached):
        wfm.decide_run_approval_batch(uuid4(), body, {"user_id": REQUESTER}, "org-1", "production",
                                      SimpleNamespace(disable_execute=False, disable_connectors=False))


def test_a_requester_approval_that_completes_a_partial_batch_judges_the_rerun(gate, monkeypatch):
    """Nexus 7683740731: rejecting first with resume=false, then approving with resume=true,
    must not reach a rerun of a write. The completing call is judged by the predicted outcome."""
    import app.routers.workflows as wfm
    from app.workflows import approval_batch_service

    items = [{"item_key": "a", "status": "pending", "route_to_node_id": "src"},
             {"item_key": "b", "status": "pending"}]
    monkeypatch.setattr(approval_batch_service, "get_active_batch_for_run",
                        lambda *a, **k: {"id": "batch-1", "items": [dict(i) for i in items]})
    settings = SimpleNamespace(disable_execute=False, disable_connectors=False)
    run = _route_run(_route_graph())  # approving releases only a read; the rerun from src runs the write

    # 1. The requester's rejection without resume releases nothing and is recorded.
    first = wfm.ApprovalBatchDecideRequest(decisions=[{"itemKey": "a", "decision": "rejected"}], resume=False)
    gate.state["run"], gate.state["applied"] = run, None
    with pytest.raises(_Reached):
        wfm.decide_run_approval_batch(uuid4(), first, {"user_id": REQUESTER}, "org-1", "production", settings)
    items[0]["status"] = "rejected"

    # 2. The requester's approval that completes the batch and resumes reruns the write: refused.
    with pytest.raises(HTTPException) as exc:
        gate("batch", _route_run(_route_graph()), decisions=[{"itemKey": "b", "decision": "approved"}])
    _requester_refused(exc)
    assert exc.value.detail["items"] == ["b"] and gate.state["applied"] is None

    # A separate eligible reviewer may complete it: that reviewer authorizes the resume.
    with pytest.raises(_Reached):
        gate("batch", _route_run(_route_graph()), user="reviewer-2",
             decisions=[{"itemKey": "b", "decision": "approved"}])
    # Without a write in the rerun, the requester's completing approval stays allowed.
    with pytest.raises(_Reached):
        gate("batch", _route_run(_route_graph(write_upstream=False)),
             decisions=[{"itemKey": "b", "decision": "approved"}])


def test_a_completing_call_is_judged_on_every_recorded_state_not_only_its_own(gate, monkeypatch):
    """A requester's resume that completes a batch an earlier call already partly rejected, under
    ``skip``, is judged as the all-rejected outcome it completes."""
    from app.workflows import approval_batch_service
    from app.workflows.execution_engine_runtime import (
        paused_gate_rejection_releases_write,
    )

    run = _gate_run(_with_on_reject(WRITE_GRAPH, "skip"))
    assert paused_gate_rejection_releases_write(run) is True
    monkeypatch.setattr(approval_batch_service, "get_active_batch_for_run", lambda *a, **k: {
        "id": "batch-1", "items": [{"item_key": "a", "status": "rejected"}, {"item_key": "b", "status": "pending"}]})
    with pytest.raises(HTTPException) as exc:
        gate("batch", run, decisions=[{"itemKey": "b", "decision": "rejected"}])
    _requester_refused(exc)
    assert gate.state["applied"] is None


@pytest.mark.parametrize("on_reject,refused", [("skip", True), ("route_upstream", True), ("fail_workflow", False)])
def test_the_run_page_offers_a_rejection_only_where_the_server_takes_one(gate, on_reject, refused):
    run = _gate_run(_with_on_reject(WRITE_GRAPH, on_reject))
    steps = run.pop("steps", [])
    assert wf._viewer_may_reject(run, steps, REQUESTER) is (not refused)
    whole = {**run, "steps": steps}
    if refused:
        with pytest.raises(HTTPException):
            wf._refuse_requester_write_approval(whole, REQUESTER, decision="rejected")
    else:
        wf._refuse_requester_write_approval(whole, REQUESTER, decision="rejected")
    assert wf._viewer_may_reject(run, steps, "reviewer-2") is None  # This rule isn't about anyone else.
    assert wf._viewer_may_reject({**run, "status": "running"}, steps, REQUESTER) is None


def test_a_scheduled_or_repeated_start_whose_queue_never_answered_is_not_run_here_too(creation, monkeypatch):
    from app.workers.workflow_queue import QueueAnswerUnknown

    def lost(*_a, **_k):
        raise QueueAnswerUnknown("no answer")

    monkeypatch.setattr(wf, "create_execute_run", lambda **_k: {"id": "run-1"})
    monkeypatch.setattr(wf, "resolve_policy", lambda *a, **k: (0, []))
    for name in ("_record_workflow_run_usage", "emit_execute_created", "emit_execute_started"):
        monkeypatch.setattr(wf, name, lambda *_a, **_k: None)
    monkeypatch.setattr(wf, "try_enqueue_workflow_run_sync", lost)
    monkeypatch.setattr(wf, "execute_workflow_steps", lambda **_k: pytest.fail("ran here too"))
    said = wf._execute_workflow_with_context(
        client=object(), settings=SimpleNamespace(), org_id="org-1", environment_name="production", workflow_id="wf-1",
        parameters={}, actor_id="user-1", trigger_type="schedule")
    assert (said["run_id"], said["queued"], said["start_confirmed"]) == ("run-1", True, False)


def test_a_start_by_hand_whose_queue_never_answered_is_not_run_twice_or_called_failed(monkeypatch):
    from app.workers.workflow_queue import QueueAnswerUnknown

    async def lost(*_a, **_k):
        raise QueueAnswerUnknown("no answer")

    monkeypatch.setattr(wf, "_open_workflow_run", lambda *_a, **_k: (object(), "run-1", DEFINITION, {}, 0.0))
    monkeypatch.setattr(wf, "try_enqueue_workflow_run", lost)
    monkeypatch.setattr(wf, "execute_workflow_steps", lambda **_k: pytest.fail("ran here too"))
    said = asyncio.run(wf._execute_workflow(wf.ExecuteRequest(workflow_id=uuid4(), parameters={}), {"user_id": "user-1"},
                                            "org-1", "production", SimpleNamespace()))
    assert (said["run_id"], said["queued"], said["start_confirmed"]) == ("run-1", True, False)
    assert "isn't confirmed" in said["message"] and "cancel it" in said["message"]
