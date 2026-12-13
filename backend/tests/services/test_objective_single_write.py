"""The one-governed-write lineage rule (founder Option A for the SLA Objective).

Each negative changes exactly one condition from the positive case and must leave
the write refused (``single_write_exemption`` returns None).
"""
from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.services import objective_single_write as rule

ORG, RUN, OBJ, REV, ENV = "org-1", "run-1", "obj-1", "rev-2", "env-1"
REQUESTER, REVIEWER = "user-requester", "user-reviewer"
WRITE, READ, OTHER_WRITE = "freshservice.tickets.update_status", "freshservice.tickets.get", "hubspot.sequences.enroll"
STEP = "sla-approved-status-update"
ACTIVITIES = "freshservice.tickets.activities"


class _Query:
    def __init__(self, rows):
        self._rows, self._filters = rows, []

    def select(self, *_a):
        return self

    def eq(self, column, value):
        self._filters.append((column, value))
        return self

    def limit(self, _n):
        return self

    def execute(self):
        return SimpleNamespace(data=[r for r in self._rows if all(r.get(c) == v for c, v in self._filters)])


class _Client:
    def __init__(self, tables, fail_insert=False):
        self.tables, self.inserted, self.fail_insert = tables, [], fail_insert

    def table(self, name):
        client = self

        class T(_Query):
            def insert(self, row):
                if client.fail_insert:
                    raise RuntimeError("audit unavailable")
                client.inserted.append((name, row))
                return SimpleNamespace(execute=lambda: SimpleNamespace(data=[row]))

            def upsert(self, row, on_conflict="", ignore_duplicates=False):
                if client.fail_insert:
                    raise RuntimeError("audit unavailable")
                assert on_conflict == "id" and ignore_duplicates  # never overwrite a recorded decision
                if not any(r[1].get("id") == row["id"] for r in client.inserted):
                    client.inserted.append((name, row))
                return SimpleNamespace(execute=lambda: SimpleNamespace(data=[row]))
        return T(self.tables.get(name, []))


CONN = "conn-1"
SEALED = {"connector_id": CONN, "ticket_id": 42, "status": 4}


def _definition(steps=None, action=WRITE):
    return {
        "steps": steps or [
            {"id": "sla-ticket-context", "type": "invoke_tool",
             "config": {"action": READ, "params": {"connector_id": CONN, "ticket_id": 42, "include": "stats"}}},
            {"id": "sla-ticket-activities", "type": "invoke_tool",
             "config": {"action": ACTIVITIES, "params": {"connector_id": CONN, "ticket_id": 42}}},
            {"id": "sla-rescue-analyze", "type": "agent", "config": {}},
            {"id": STEP, "type": "invoke_tool", "config": {"action": WRITE, "params": dict(SEALED)}},
        ],
        "_core_objective_binding": {
            "version": 1, "action": action, "arguments": dict(SEALED),
            "scope": {"org_id": ORG, "environment_name": "production", "environment_id": ENV, "actor_id": REQUESTER,
                      "objective_id": OBJ, "revision_id": REV, "play_key": "sla-rescue"},
        },
    }


def _plan(extra_steps=()):
    return {"id": REV, "org_id": ORG, "goal_id": OBJ, "estimated_impact": {"environmentId": ENV},
            "proposed_steps": [
                {"playKey": "sla-rescue", "status": "ready",
                 "capabilityActions": {"read": READ, "write": WRITE}},
                {"playKey": "client-communication-manager", "status": "needs_setup",
                 "capabilityActions": {"write": OTHER_WRITE}},
                *extra_steps]}


def _world():
    run_row = {"id": RUN, "status": "running", "approval_status": "approved", "required_approvals": 1,
               "parameters": {"_core_objective_environment": ENV}, "definition_snapshot": _definition()}
    tables = {
        "workflow_runs": [{"id": RUN, "org_id": ORG, "triggered_by": REQUESTER}],
        "run_approvals": [{"run_id": RUN, "approver_id": REVIEWER, "status": "approved"}],
        "goal_plans": [_plan()],
    }
    return run_row, tables


@pytest.fixture(autouse=True)
def _current_revision(monkeypatch):
    state = {"current": True}
    monkeypatch.setattr("app.services.objective_review_eligibility.objective_revision_current",
                        lambda *_a, **_k: state["current"])
    return state


def _decide(run_row, tables, **over):
    args = {"run_id": RUN, "step_key": STEP, "action": WRITE, **over}
    return rule.single_write_exemption(_Client(tables), ORG, run_row, **args)


def test_the_plans_only_governed_write_is_exempt_with_evidence():
    run_row, tables = _world()
    got = _decide(run_row, tables)
    assert got is not None
    assert (got["reason"], got["nexus_review"], got["revision_id"], got["play_key"], got["action"], got["step_key"]) == (
        "single_eligible_governed_write", "not_applicable", REV, "sla-rescue", WRITE, STEP)
    assert got["approvers"] == [REVIEWER] and len(got["plan_steps_digest"]) == 64
    assert (got["basis"], got["catalog_options"]) == ("frozen_sla_objective", [WRITE])


def _mutate(case, run_row, tables, state):
    if case == "second_ready_write_in_plan":  # a genuine shortlist exists: Nexus applies, so no exemption
        tables["goal_plans"] = [_plan([{"playKey": "lead-gen", "status": "ready",
                                        "capabilityActions": {"write": OTHER_WRITE}}])]
    elif case == "plan_write_is_another_play":
        tables["goal_plans"][0]["proposed_steps"][0]["playKey"] = "other-play"
    elif case == "plan_has_no_ready_write":
        tables["goal_plans"][0]["proposed_steps"][0]["status"] = "needs_setup"
    elif case == "plan_other_objective":
        tables["goal_plans"][0]["goal_id"] = "obj-other"
    elif case == "plan_other_environment":
        tables["goal_plans"][0]["estimated_impact"] = {"environmentId": "env-other"}
    elif case == "plan_missing":
        tables["goal_plans"] = []
    elif case == "binding_other_action":
        run_row["definition_snapshot"] = _definition(action=OTHER_WRITE)
    elif case == "binding_other_org":
        run_row["definition_snapshot"]["_core_objective_binding"]["scope"]["org_id"] = "org-other"
    elif case == "binding_missing":
        run_row["definition_snapshot"].pop("_core_objective_binding")
    elif case == "binding_version":
        run_row["definition_snapshot"]["_core_objective_binding"]["version"] = 2
    elif case == "not_approved":
        run_row["approval_status"] = "pending_approval"
    elif case == "zero_required_approvals":
        run_row["required_approvals"] = 0
    elif case == "not_objective_run":
        run_row["parameters"] = {}
    elif case == "only_requester_approved":
        tables["run_approvals"] = [{"run_id": RUN, "approver_id": REQUESTER, "status": "approved"}]
    elif case == "approval_not_approved":
        tables["run_approvals"][0]["status"] = "rejected"
    elif case == "run_other_org":
        tables["workflow_runs"][0]["org_id"] = "org-other"
    elif case == "revision_not_current":
        state["current"] = False
    elif case == "another_play":  # an unrelated one-option Objective: same single write, another Play
        run_row["definition_snapshot"]["_core_objective_binding"]["scope"]["play_key"] = "stale-ticket-recovery"
        for step in tables["goal_plans"][0]["proposed_steps"]:
            if step["playKey"] == "sla-rescue":
                step["playKey"] = "stale-ticket-recovery"
    elif case == "edited_plan_write_only":
        run_row["definition_snapshot"]["steps"] = [s for s in run_row["definition_snapshot"]["steps"] if s["id"] == STEP]
    elif case == "edited_plan_extra_read":
        run_row["definition_snapshot"]["steps"].insert(
            0, {"id": "sla-extra", "type": "invoke_tool", "config": {"action": "freshservice.tickets.list"}})
    elif case == "edited_plan_renamed_write":
        for step in run_row["definition_snapshot"]["steps"]:
            if step["id"] == STEP:
                step["id"] = "write-1"
    elif case == "edited_literal_binding":  # a catalog literal changed (include=stats -> all)
        run_row["definition_snapshot"]["steps"][0]["config"]["params"]["include"] = "all"
    elif case == "reads_another_ticket":  # $TICKET_ID bound to two different tickets
        run_row["definition_snapshot"]["steps"][1]["config"]["params"]["ticket_id"] = 43
    elif case == "write_not_the_approved_arguments":
        run_row["definition_snapshot"]["steps"][3]["config"]["params"]["status"] = 5
    elif case == "write_param_missing":
        run_row["definition_snapshot"]["steps"][3]["config"]["params"].pop("status")
    elif case == "read_extra_param":
        run_row["definition_snapshot"]["steps"][1]["config"]["params"]["filter"] = "all"
    elif case == "catalog_gained_a_second_write":
        state["catalog"] = frozenset({WRITE, "freshservice.tickets.add_note"})
    elif case == "graph_two_writes":
        steps = copy.deepcopy(run_row["definition_snapshot"]["steps"])
        steps.append({"id": "extra-write", "type": "invoke_tool", "config": {"action": OTHER_WRITE}})
        run_row["definition_snapshot"]["steps"] = steps
    return {}


@pytest.mark.parametrize("case", [
    "second_ready_write_in_plan", "plan_write_is_another_play", "plan_has_no_ready_write", "plan_other_objective",
    "plan_other_environment", "plan_missing", "binding_other_action", "binding_other_org", "binding_missing",
    "binding_version", "not_approved", "zero_required_approvals", "not_objective_run", "only_requester_approved",
    "approval_not_approved", "run_other_org", "revision_not_current", "graph_two_writes",
    "another_play", "edited_plan_write_only", "edited_plan_extra_read", "edited_plan_renamed_write", "edited_literal_binding", "reads_another_ticket",
    "write_not_the_approved_arguments", "write_param_missing", "read_extra_param",
    "catalog_gained_a_second_write",
])
def test_each_condition_is_required(case, _current_revision, monkeypatch):
    run_row, tables = _world()
    _mutate(case, run_row, tables, _current_revision)
    if "catalog" in _current_revision:
        monkeypatch.setattr(rule, "catalog_governed_writes", lambda vendor: _current_revision["catalog"])
    assert _decide(run_row, tables) is None


def test_the_frozen_sla_preparation_is_the_identity_the_rule_accepts():
    """The real SLA preparation path (catalog asset, sealed graph copies) passes the frozen identity check."""
    from app.services import objective_capability_binding as binding
    from tests.services import test_objective_approved_run_arguments as sla

    compiled = binding.compile_objective_approval_candidate(
        scope=sla.SCOPE, prepared_plan=sla._prepared_plan(), definition=sla._stored_definition())["definition"]
    assert rule.frozen_sla_identity(compiled, "sla-rescue", WRITE)
    assert not rule.frozen_sla_identity(compiled, "stale-ticket-recovery", WRITE)
    assert rule.catalog_governed_writes("freshservice") == frozenset({WRITE})
    assert len(rule.catalog_governed_writes("hubspot")) >= 2


def _installed_sla_definition(monkeypatch):
    """The SLA Play after a builder save (the canvas re-save, or install's canvas
    materialization): the real builder sync, where every canvas row (and so every
    step id) gets a database UUID, as create_workflow_node does. Install's final
    active version keeps the catalog ids; the next canvas save replaces it."""
    import uuid

    from app.marketplace.seed_catalog import catalog_assets_by_slug
    from app.marketplace.workflow_contract import steps_to_rich_contract
    from app.workflows import builder_sync

    def node(_c, **kw):
        return {"id": str(uuid.uuid4()), **{k: v for k, v in kw["payload"].items() if k != "id"}}

    def edge(_c, **kw):
        return {"id": str(uuid.uuid4()), **kw["payload"]}

    class _Client:
        def table(self, _name):
            return self

        def __getattr__(self, _name):
            return lambda *_a, **_k: self

        def execute(self):
            return type("R", (), {"data": []})()

    for name, value in (("create_workflow_node", node), ("create_workflow_edge", edge),
                        ("delete_workflow_graph", lambda *_a, **_k: None),
                        ("create_workflow_version", lambda *_a, **_k: {"id": "v1", "version": 1}),
                        ("get_next_workflow_version_number", lambda *_a, **_k: 1),
                        ("set_active_workflow_version", lambda *_a, **_k: None),
                        ("sync_legacy_workflow_to_contract", lambda *_a, **_k: None)):
        monkeypatch.setattr(builder_sync, name, value)
    steps = catalog_assets_by_slug()["msp3-play-sla-rescue"].config["workflow_steps"]
    nodes, edges = steps_to_rich_contract(steps)
    edges = [{"from_node_id": e.get("from") or e.get("from_node_id"), "to_node_id": e.get("to") or e.get("to_node_id")}
             for e in edges]
    _n, _e, definition = builder_sync.sync_builder_graph(
        _Client(), org_id=ORG, workflow_id="wf-1", environment_name="production", nodes=nodes, edges=edges,
        created_by=REQUESTER, declared_parameters={"TICKET_ID", "TARGET_STATUS"})
    return definition


def test_the_sla_play_after_a_builder_save_with_uuid_step_ids_is_the_identity(monkeypatch):
    """A builder save renames every step to a row UUID; the identity must not depend on catalog step ids."""
    from app.services import objective_capability_binding as binding
    from tests.services import test_objective_approved_run_arguments as sla

    stored = _installed_sla_definition(monkeypatch)
    ids = {str(s.get("id")) for s in stored["steps"]}
    assert not ids & {"sla-ticket-context", "sla-ticket-activities", "sla-approved-status-update"}
    compiled = binding.compile_objective_approval_candidate(
        scope=sla.SCOPE, prepared_plan=sla._prepared_plan(), definition=stored)["definition"]
    assert rule.frozen_sla_identity(compiled, "sla-rescue", WRITE)
    write_ids = [k for k, a in rule._graph_writes(compiled) if a == WRITE]
    assert len(write_ids) == 1 and write_ids[0] not in {"sla-approved-status-update"}


def _prepared(monkeypatch, path):
    from app.services import objective_capability_binding as binding
    from tests.services import test_objective_approved_run_arguments as sla

    stored = sla._stored_definition() if path == "catalog_ids" else _installed_sla_definition(monkeypatch)
    return binding.compile_objective_approval_candidate(
        scope=sla.SCOPE, prepared_plan=sla._prepared_plan(), definition=stored)["definition"]


def _graph_node(holder, action):
    nodes = [n for n in holder["nodes"] if (n.get("config") or {}).get("action") == action]
    assert len(nodes) == 1, nodes
    return nodes[0]


@pytest.mark.parametrize("copy_at", ["graph_nodes", "top_level_nodes"])
@pytest.mark.parametrize("path", ["catalog_ids", "builder_saved_uuid_ids"])
@pytest.mark.parametrize("edit", ["none", "read_other_ticket", "literal_changed", "write_status", "write_ticket",
                                  "read_param_added", "graph_tool_action_swapped"])
def test_the_executed_graph_copy_is_held_to_the_same_parameters(monkeypatch, path, edit, copy_at):
    """The runtime executes graph.nodes, else top-level nodes; editing only that copy (steps untouched) must refuse."""
    compiled = _prepared(monkeypatch, path)
    assert compiled["graph"]["nodes"], "prepared SLA definitions carry the executed graph"
    if copy_at == "top_level_nodes":  # _graph_from_run falls back to definition.nodes when graph.nodes is empty
        compiled["nodes"], compiled["edges"] = compiled["graph"]["nodes"], compiled["graph"]["edges"]
        compiled["graph"] = {"nodes": [], "edges": []}
        graph_holder = compiled
    else:
        graph_holder = compiled["graph"]
    if edit == "read_other_ticket":
        _graph_node(graph_holder, ACTIVITIES)["config"]["params"]["ticket_id"] = 43
    elif edit == "literal_changed":
        _graph_node(graph_holder, READ)["config"]["params"]["include"] = "all"
    elif edit == "write_status":
        _graph_node(graph_holder, WRITE)["config"]["params"]["status"] = 5
    elif edit == "write_ticket":
        _graph_node(graph_holder, WRITE)["config"]["params"]["ticket_id"] = 43
    elif edit == "read_param_added":
        _graph_node(graph_holder, ACTIVITIES)["config"]["params"]["filter"] = "all"
    elif edit == "graph_tool_action_swapped":
        node = _graph_node(graph_holder, ACTIVITIES)
        node["config"]["action"] = node["config"]["tool_action"] = "freshservice.tickets.list"
    assert rule.frozen_sla_identity(compiled, "sla-rescue", WRITE) is (edit == "none")


@pytest.mark.parametrize("over", [{"step_key": "sla-ticket-context"}, {"action": READ}, {"action": OTHER_WRITE},
                                  {"run_id": ""}, {"step_key": ""}])
def test_only_the_bound_write_step_itself(over):
    run_row, tables = _world()
    assert _decide(run_row, tables, **over) is None


def test_an_unreadable_run_never_exempts():
    _run_row, tables = _world()
    assert _decide(None, tables) is None


def test_record_writes_the_decision_on_the_run_or_reports_failure():
    run_row, tables = _world()
    exemption = _decide(run_row, tables)
    client = _Client({})
    assert rule.record_single_write_exemption(client, ORG, "actor-1", exemption) is True
    (table, row), = client.inserted
    assert table == "audit_events" and row["action"] == "objective.nexus_review.not_applicable"
    assert row["resource_type"] == "workflow_run" and row["resource_id"] == RUN and row["metadata"] == exemption
    # No acting user: the approving reviewer is recorded as the actor.
    client = _Client({})
    assert rule.record_single_write_exemption(client, ORG, None, exemption) is True
    assert client.inserted[0][1]["actor_id"] == REVIEWER
    assert rule.record_single_write_exemption(_Client({}, fail_insert=True), ORG, "actor-1", exemption) is False


def test_a_resumed_worker_records_the_same_waiver_once():
    # Kill/restart: the resumed worker re-enters the write path with another actor; one decision row stays.
    run_row, tables = _world()
    exemption = _decide(run_row, tables)
    client = _Client({})
    assert rule.record_single_write_exemption(client, ORG, "actor-1", exemption) is True
    assert rule.record_single_write_exemption(client, ORG, "worker-2", exemption) is True
    (_, row), = client.inserted
    assert row["actor_id"] == "actor-1" and row["id"] == rule.waiver_record_id(ORG, exemption)
    # Different evidence (another plan) is a different decision, never folded into the first.
    changed = {**exemption, "plan_steps_digest": "0" * 64}
    assert rule.waiver_record_id(ORG, changed) != row["id"]
    assert rule.waiver_record_id("other-org", exemption) != row["id"]
