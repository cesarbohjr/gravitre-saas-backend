"""Objective-first acceptance: one sentence to a governed, verifiable plan, for every department."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.services import objective_capability_composer as oc
from app.services.capability_availability import record_unavailable

ORG = "00000000-0000-4000-8000-0000000000a1"

CASES = [
    ("Help me generate 150 qualified leads per month.", {"hubspot", "apollo"}, "qualified_leads", 150.0, "month"),
    ("Grow organic clicks by 20% this quarter", {"google_search_console"}, "organic_clicks", None, "quarter"),
    ("Help us close $500k in won revenue per quarter", {"salesforce"}, "won_revenue", 500000.0, "quarter"),
    ("Reduce our MTTR to 4 hours", {"freshservice"}, "mttr", 240.0, "month"),
    ("Help me retain 95 customers per month", {"stripe", "hubspot"}, "customers_retained", 95.0, "month"),
]


def _plan(text, vendors, store=None):
    with patch("app.capabilities.registry.connected_vendors", return_value=vendors):
        return oc.plan_objective(store or MemoryStore(), ORG, text)


@pytest.mark.parametrize("text,vendors,metric,target,period", CASES)
def test_objective_sentence_becomes_verifiable_plan(text, vendors, metric, target, period):
    assert oc.looks_like_objective(text)
    brief = _plan(text, vendors)
    contract = brief["contract"]
    assert contract["metricKey"] == metric
    assert contract["target"]["value"] == target
    assert contract["target"]["period"] == period
    assert contract["verificationRecipe"] or metric in {"mttr"}
    # No verified evidence yet: baseline is unknown, never zero.
    assert contract["baseline"]["value"] is None
    assert brief["feasibility"]["verdict"] == "achievable_plan"
    assert brief["feasibility"]["targetIsNotAPromise"] is True
    steps = brief["plan"]["steps"]
    assert steps and all(s["status"] in {"ready", "degraded"} for s in steps)
    assert any(s["movesPrimary"] for s in steps)
    # Plain-language summary: no internal ids or tool names.
    assert "." not in "".join(w for w in brief["summary"].split() if w.count(".") > 1)
    assert "_" not in brief["summary"]


def test_not_an_objective():
    assert not oc.looks_like_objective("what is our MQL count?")
    assert not oc.looks_like_objective("thanks!")


def test_plan_limit_replans_to_alternative_provider():
    store = MemoryStore()
    vendors = {"hubspot", "apollo", "pdl"}
    with patch("app.capabilities.registry.connected_vendors", return_value=vendors):
        brief = oc.plan_objective(store, ORG, "Help me generate 150 qualified leads per month.")
        saved = oc.save_objective(store, ORG, brief, status="active")
        step = next(s for s in brief["plan"]["steps"] if "prospect.discovery" in s["capabilityVendors"])
        assert step["capabilityVendors"]["prospect.discovery"] == "apollo"
        record_unavailable(store, ORG, action="apollo.people.search", state="plan_limit", reason="plan limit")
        result = oc.replan_objective(store, ORG, saved["objectiveId"], reason="provider_unavailable")
    assert result["changed"] is True
    changed = next(c for c in result["changes"] if c["playKey"] == step["playKey"])
    assert changed["after"]["prospect.discovery"] != "apollo"
    progress = oc.objective_progress(store, ORG, saved["objectiveId"])
    assert [h["revision"] for h in progress["planHistory"]] == [2, 1]
    assert progress["current"] is None and progress["remaining"] is None


def test_missing_connector_is_a_constraint_not_a_promise():
    brief = _plan("Help me generate 150 qualified leads per month.", set())
    assert brief["feasibility"]["verdict"] == "blocked"
    assert any(c["kind"] == "connect" for c in brief["feasibility"]["constraints"])


def test_planner_composes_real_resources():
    brief = _plan("Help me generate 150 qualified leads per month.", {"hubspot", "apollo"})
    state = oc.capability_resources_for_planner(brief)
    assert state["objective_contract"]["required_capabilities"]
    assert any(r["resource_id"] == "connector:hubspot" for r in state["capability_resources"])
    from app.services.cognitive_planner import CognitivePlanner

    plan = CognitivePlanner().plan("Help me generate 150 qualified leads per month.", state, None, None)
    assert plan["capability_composition"]["ready"] is True


def test_execution_requests_follow_play_runtime_modes():
    steps = [{"playKey": "a", "name": "A", "status": "ready", "capabilityVendors": {}}, {"playKey": "b", "name": "B", "status": "ready", "capabilityVendors": {}},
             {"playKey": "c", "name": "C", "status": "ready", "capabilityVendors": {"x": "y"}}]
    installs = {"b": {"id": "i-b", "operating_mode": "OBSERVE"}, "c": {"id": "i-c", "operating_mode": "ACT WITH APPROVAL"}}
    states = {r["playKey"]: r["state"] for r in oc.execution_requests(steps, installs, "obj")}
    assert states == {"a": "needs_setup", "b": "needs_action_mode", "c": "runnable"}


@pytest.mark.parametrize("text,vendors,metric,target,period", CASES)
def test_recommendations_in_any_domain_do_not_become_runnable_with_installation(text, vendors, metric, target, period):
    steps = _plan(text, vendors)["plan"]["steps"]
    installs = {step["playKey"]: {"id": step["playKey"], "operating_mode": "ACT WITH APPROVAL"} for step in steps}
    assert steps
    # Even a complete installation cannot promote research fallback, missing
    # legacy readiness, or a blocked step into a dispatched workflow.
    for step in steps:
        for status in ("degraded", "blocked", None):
            request, = oc.execution_requests([{**step, "status": status}], installs, "objective")
            assert request["state"] == "not_started"
            assert "recommendation-only" in request["reason"]



def test_open_pipeline_capability_is_qualified_not_a_generic_crm_allowlist():
    from app.capability_ontology.registry import get_capability
    from app.outcome_packs.manifests.growth_pipeline import PLAYS as growth
    from app.outcome_packs.manifests.sales_pipeline import PLAYS as sales

    assert {b.vendor for b in get_capability("crm.pipeline.open.read").bindings} == {"hubspot", "salesforce"}
    assert {b.vendor for b in get_capability("crm.pipeline.stages.read").bindings} == {"hubspot"}
    for play in (p for p in (*growth, *sales) if p["key"] in {"pipeline-progression", "stalled-deal-recovery"}):
        read = play["workflow_steps"][0]["config"]
        assert read["action"] == "capability.crm.pipeline.open.read"
        assert read["param_sources"] == {"max_records": 2000, "open_only": True}
        assert play["required_connector_groups"] == []
        assert play["workflow_steps"][-2]["type"] == "approval"
    for vendor in ("hubspot", "salesforce", "pipedrive"):
        brief = _plan("Help us close $500k in won revenue per quarter", {vendor})
        steps = {s["playKey"]: s for s in brief["plan"]["steps"]}
        for key in ("pipeline-progression", "stalled-deal-recovery"):
            if vendor == "pipedrive":
                assert key not in steps
            else:
                assert steps[key]["capabilityVendors"]["crm.pipeline.open.read"] == vendor
                assert steps[key]["capabilityVendors"]["crm.deal.update"] == vendor



def test_source_bound_planning_requires_jointly_available_read_and_write_provider():
    store = MemoryStore()
    vendors = {"hubspot", "salesforce"}
    goal = "Help us close $500k in won revenue per quarter"
    record_unavailable(store, ORG, action="hubspot.deals.update", state="plan_limit", reason="upgrade required")
    brief = _plan(goal, vendors, store)
    steps = {s["playKey"]: s for s in brief["plan"]["steps"]}
    for key in ("pipeline-progression", "stalled-deal-recovery"):
        assert steps[key]["capabilityVendors"]["crm.pipeline.open.read"] == "salesforce"
        assert steps[key]["capabilityVendors"]["crm.deal.update"] == "salesforce"
    record_unavailable(store, ORG, action="salesforce.query", state="plan_limit", reason="query entitlement missing")
    blocked = _plan(goal, vendors, store)
    steps = {s["playKey"]: s for s in blocked["plan"]["steps"]}
    assert "pipeline-progression" not in steps and "stalled-deal-recovery" not in steps
    assert any("one jointly available connected system" in c["message"]
               for c in blocked["feasibility"]["constraints"])
