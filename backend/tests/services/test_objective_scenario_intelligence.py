"""Scenario results are counterfactuals over the real resolver, not dispatch grants."""
from copy import deepcopy
from uuid import UUID

import pytest
from postgrest.exceptions import APIError

from app.outcome_packs.memory_store import MemoryStore
from app.services import objective_capability_composer as composer
from app.services import objective_scenario_intelligence as scenario
from app.services.objective_capability_binding import BindingScope, FreshserviceTicketInput, persist_confirmed_binding

ORG = str(UUID(int=1))


def test_provider_outage_reuses_canonical_catalog_and_preserves_plan(monkeypatch):
    monkeypatch.setattr("app.capabilities.registry.connected_vendors", lambda *_: {"hubspot", "apollo", "salesforce"})
    monkeypatch.setattr("app.services.capability_availability.web_research_available", lambda *_: True)
    store = MemoryStore()
    brief = composer.plan_objective(store, ORG, "Help me generate 150 qualified leads per month.")
    plan, context = brief["plan"], brief["_context"]
    assessment = plan["scenarioIntelligence"]
    assert assessment["decisionAuthority"] == "review_only"
    assert assessment["businessOutcomeForecast"] is None
    assert assessment["baselineReadyPrimaryPlays"]
    before = deepcopy(context)
    for case in assessment["providerOutages"]:
        vendor = case["provider"]
        expected = composer.discover_resources(store, ORG, brief["contract"], context={
            **context, "connected": [v for v in context["connected"] if v != vendor],
            "webResearch": context["webResearch"] and vendor != "gravitre",
        })
        assert case["remainingReadyPrimaryPlays"] == sorted(scenario._ready_primary(expected))
        for alternate in case["alternativeBindings"]:
            assert vendor not in alternate["capabilityVendors"].values()
    assert assessment["providerOutages"]
    assert context == before
    assert composer.objective_plan_fields(brief, revision=1, reason="test")["estimated_impact"]["scenarioIntelligence"] == assessment
    assert assessment["approvalDeferral"]["alwaysApprovalPlays"]


def test_scenario_bounds_and_approval_deferral(monkeypatch):
    resources = [{"playKey": f"play-{i}", "movesPrimary": True, "status": "ready",
                  "capabilities": [{"vendor": f"vendor-{i:02}", "capability": "read"}],
                  "approvals": [{"approval": "always" if i == 0 else "policy"}]}
                 for i in range(15)]
    ctx = {"connected": [f"vendor-{i:02}" for i in range(15)], "webResearch": True}
    calls = []

    def resolve(_client, _org, _contract, *, context):
        calls.append(context)
        return [r for r in resources if r["capabilities"][0]["vendor"] in context["connected"]]

    monkeypatch.setattr(composer, "discover_resources", resolve)
    result = scenario.evaluate_scenarios(None, ORG, {}, context=ctx, resources=resources)
    assert len(calls) == scenario.MAX_PROVIDER_SCENARIOS == len(result["providerOutages"])
    assert result["untestedProviders"] == ["vendor-12", "vendor-13", "vendor-14"]
    assert result["approvalDeferral"]["alwaysApprovalPlays"] == ["play-0"]
    assert len(result["approvalDeferral"]["policyReviewPlays"]) == 14
    assert result["providerOutages"][0]["lostReadyPrimaryPlays"] == ["play-0"]
    assert not result["providerOutages"][0]["allPrimaryPathsLost"]


def test_no_ready_paths_never_implies_resilience():
    result = scenario.evaluate_scenarios(None, ORG, {}, context={"connected": [], "webResearch": False}, resources=[])
    assert result["baselineReadyPrimaryPlays"] == []
    assert result["providerOutages"] == []
    assert result["businessOutcomeForecast"] is None


@pytest.mark.parametrize("constraint, expected", [
    ("goal_plans_one_revision_successor", None),
    ("unrelated_unique_constraint", "raise"),
])
def test_concurrent_confirmation_loser_does_not_claim_saved_inputs(constraint, expected):
    class Client:
        def rpc(self, *_):
            return self
        def execute(self):
            raise APIError({"code": "23505", "message": f'violates unique constraint "{constraint}"'})
    scope = BindingScope(ORG, "synthetic", str(UUID(int=2)), str(UUID(int=3)), str(UUID(int=4)), str(UUID(int=5)), "play")
    selected = FreshserviceTicketInput(str(UUID(int=6)), 42, 4)
    if expected == "raise":
        with pytest.raises(APIError):
            persist_confirmed_binding(Client(), scope=scope, selected=selected, binding=None)
    else:
        assert persist_confirmed_binding(Client(), scope=scope, selected=selected, binding=None) is None
