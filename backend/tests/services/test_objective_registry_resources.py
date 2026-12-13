"""D06: the objective composer reuses saved workflows and agents from the shared registry."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.capabilities.registry import list_saved_workflows, workflow_step_actions
from app.services import objective_capability_composer as composer
from app.services.objective_capability_composer import compose_capability_resources
from app.services.objective_registry_resources import (
    agent_resource,
    reuse_lines,
    reused_assets,
    saved_resources,
    workflow_resource,
)

MESSAGE = "cs.customer.message"   # write; bound to intercom / gmail / hubspot
SEARCH = "crm.contact.search"     # read; bound to hubspot / salesforce / pipedrive


def _workflow(actions, *, status="active", wid="wf-1", name="Win-back email"):
    return {"id": wid, "name": name, "status": status, "actions": list(actions)}


def _agent(caps, *, mode="autonomous", status="active", aid="ag-1", name="Renewals agent"):
    return {"id": aid, "name": name, "status": status, "capabilities": list(caps), "executionMode": mode}


# --------------------------------------------------------------------------- workflows

def test_workflow_serves_the_capability_its_step_action_is_bound_to():
    r = workflow_resource(_workflow(["gmail.messages.send"]), connected={"gmail"}, capabilities={MESSAGE, SEARCH})
    assert r is not None and r.kind == "workflow" and r.resource_id == "workflow:wf-1"
    assert r.capabilities == frozenset({MESSAGE}) and r.writable and r.connected and r.verified


def test_workflow_with_a_disconnected_step_is_offered_as_unreachable_and_never_selected():
    wf = _workflow(["hubspot.contacts.search", "gmail.messages.send"])
    r = workflow_resource(wf, connected={"gmail"}, capabilities={MESSAGE})
    assert r is not None and r.connected is False
    out = compose_capability_resources(required_capabilities={MESSAGE}, resources=[r], write_capabilities={MESSAGE})
    assert out["selected"] == [] and out["missing_capabilities"] == [MESSAGE]


@pytest.mark.parametrize("wf", [
    _workflow(["gmail.messages.send"], status="draft"),
    _workflow(["gmail.messages.send"], status="archived"),
    _workflow([]),
    _workflow(["unknownvendor.do_thing"]),
])
def test_inactive_empty_or_unbound_workflows_are_not_resources(wf):
    assert workflow_resource(wf, connected={"gmail"}, capabilities={MESSAGE}) is None


def test_workflow_serves_only_capabilities_the_objective_requires():
    r = workflow_resource(_workflow(["gmail.messages.send"]), connected={"gmail"}, capabilities={SEARCH})
    assert r is None


def test_step_actions_follow_runtime_order_graph_then_nodes_then_steps():
    step = lambda action: {"id": action, "type": "invoke_tool", "config": {"action": action}}  # noqa: E731
    definition = {
        "graph": {"nodes": [step("gmail.messages.send")]},
        "nodes": [step("hubspot.contacts.search")],
        "steps": [step("salesforce.leads.search")],
    }
    assert workflow_step_actions(definition) == ["gmail.messages.send"]
    definition["graph"]["nodes"] = []
    assert workflow_step_actions(definition) == ["hubspot.contacts.search"]
    assert workflow_step_actions({"steps": [step("salesforce.leads.search"), {"type": "noop"},
                                            {"type": "slack_post_message", "config": {}}]}) == [
        "salesforce.leads.search", "slack.post_message"]
    assert workflow_step_actions(None) == []


# --------------------------------------------------------------------------- agents

def test_plan_only_agent_never_serves_a_write_capability():
    assert agent_resource(_agent([MESSAGE], mode="plan_only"), connected={"gmail"}, capabilities={MESSAGE}) is None
    r = agent_resource(_agent([MESSAGE, SEARCH], mode="plan_only"), connected={"gmail", "hubspot"},
                       capabilities={MESSAGE, SEARCH})
    assert r is not None and r.capabilities == frozenset({SEARCH}) and not r.writable


def test_autonomous_agent_serves_declared_capability_through_a_connected_binding():
    r = agent_resource(_agent([MESSAGE]), connected={"intercom"}, capabilities={MESSAGE})
    assert r is not None and r.writable and r.verified is False and r.priority > 10
    assert agent_resource(_agent([MESSAGE]), connected=set(), capabilities={MESSAGE}) is None


def test_agent_may_declare_a_catalog_action_instead_of_a_capability_id():
    r = agent_resource(_agent(["hubspot.contacts.search"]), connected={"hubspot"}, capabilities={SEARCH})
    assert r is not None and r.capabilities == frozenset({SEARCH})


def test_inactive_agent_is_not_a_resource():
    assert agent_resource(_agent([MESSAGE], status="paused"), connected={"gmail"}, capabilities={MESSAGE}) is None


# --------------------------------------------------------------------------- composition and brief

def _context(**extra):
    return {"connected": ["gmail", "hubspot"], "blocks": [], "webResearch": False, **extra}


def test_a_connector_covering_more_still_wins_over_a_narrower_saved_workflow():
    context = _context(savedWorkflows=[_workflow(["gmail.messages.send"])])
    resources = composer.capability_resources(context, {MESSAGE, SEARCH})
    out = compose_capability_resources(required_capabilities={MESSAGE, SEARCH}, resources=resources,
                                       write_capabilities={MESSAGE})
    assert [s["resource_id"] for s in out["selected"]] == ["connector:hubspot"]


def test_composer_selects_a_saved_workflow_and_the_brief_names_it():
    context = _context(savedWorkflows=[_workflow(["hubspot.contacts.search", "gmail.messages.send"])],
                       savedAgents=[])
    resources = composer.capability_resources(context, {MESSAGE, SEARCH})
    kinds = {r.resource_id: r.kind for r in resources}
    assert kinds.get("workflow:wf-1") == "workflow"
    out = compose_capability_resources(required_capabilities={MESSAGE, SEARCH}, resources=resources,
                                       write_capabilities={MESSAGE})
    assert out["ready"] and "workflow:wf-1" in [s["resource_id"] for s in out["selected"]]
    reused = reused_assets(out, context)
    assert [s["resource_id"] for s in out["selected"]] == ["workflow:wf-1"]
    assert [r["name"] for r in reused] == ["Win-back email"] and set(reused[0]["serves"]) == {MESSAGE, SEARCH}
    line, = reuse_lines(reused)
    assert line.startswith("Reuses your saved workflow “Win-back email” to ") and "message customer" in line


def test_without_saved_assets_composition_is_unchanged():
    base = composer.capability_resources(_context(), {MESSAGE, SEARCH})
    assert all(r.kind == "connector" for r in base)
    assert saved_resources(_context(), {MESSAGE}) == []


def test_saved_asset_names_never_come_from_unselected_resources():
    context = _context(savedWorkflows=[_workflow(["gmail.messages.send"])])
    assert reused_assets({"selected": [{"resource_id": "connector:gmail", "kind": "connector"}]}, context) == []


# --------------------------------------------------------------------------- registry listing

class _Client:
    pass


def test_list_saved_workflows_reads_active_versions_and_skips_inactive():
    rows = [{"id": "a", "name": "A", "status": "active"}, {"id": "b", "name": "B", "status": "draft"},
            {"id": "c", "name": "C", "status": "active"}]
    versions = {"a": {"id": "va", "definition": {"steps": [{"type": "invoke_tool",
                                                             "config": {"action": "gmail.messages.send"}}]}}}
    defs = {"c": {"definition": {"nodes": [{"type": "invoke_tool", "config": {"action": "hubspot.contacts.search"}}]}}}
    with patch("app.workflows.repository.list_workflows", return_value=rows), \
         patch("app.workflows.repository.get_active_workflow_version",
               side_effect=lambda c, o, w, e: versions.get(w)), \
         patch("app.workflows.repository.get_workflow_def", side_effect=lambda c, o, w: defs.get(w)):
        out = list_saved_workflows(_Client(), "org-1", "production")
    assert [(w["id"], w["actions"], w["versionId"]) for w in out] == [
        ("a", ["gmail.messages.send"], "va"), ("c", ["hubspot.contacts.search"], None)]


def test_org_context_keeps_composing_when_saved_assets_cannot_be_read():
    with patch("app.capabilities.registry.connected_vendors", return_value={"gmail"}), \
         patch("app.services.capability_availability.load_blocks", return_value=[]), \
         patch("app.services.capability_availability.web_research_available", return_value=False), \
         patch("app.capabilities.registry.list_agents", side_effect=RuntimeError("boom")):
        ctx = composer.org_context(_FailingClient(), "org-1")
    assert ctx["savedAgents"] == [] and ctx["savedWorkflows"] == [] and ctx["connected"] == ["gmail"]


class _FailingClient:
    def table(self, _name):
        raise RuntimeError("no db")
