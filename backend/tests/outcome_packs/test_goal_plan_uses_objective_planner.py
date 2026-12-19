"""The Goals "generate plan" endpoint plans measurable goals with the shared objective planner.

It used to ask an LLM to draft a workflow for every goal, which made it a second
planner with its own idea of steps, connectors and confidence. A measurable goal
now gets the same plan chat and voice produce; only a non-measurable goal falls
back to drafting a workflow resource.
"""
from __future__ import annotations

from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.routers.goals import GeneratePlanRequest, generate_plan

ORG = "00000000-0000-4000-8000-0000000000d1"


def _env(store: MemoryStore) -> ExitStack:
    stack = ExitStack()
    stack.enter_context(patch("app.routers.goals.create_client", return_value=store))
    stack.enter_context(patch("app.capabilities.registry.connected_vendors", return_value={"hubspot"}))
    stack.enter_context(patch("app.services.capability_availability.web_research_available", return_value=True))
    return stack


@pytest.mark.asyncio
async def test_measurable_goal_is_planned_by_the_objective_planner():
    store = MemoryStore()
    store.table("goals").insert({"id": "goal-1", "org_id": ORG}).execute()
    generator = AsyncMock()
    with _env(store), patch("app.routers.goals.get_goal_service", return_value=generator):
        out = await generate_plan(
            "goal-1",
            GeneratePlanRequest(objective="Help me generate 150 qualified leads per month."),
            {"user_id": "u"},
            ORG,
            SimpleNamespace(supabase_url="x", supabase_service_role_key="y"),
            "production",
        )
    generator.generate_workflow.assert_not_called()
    titles = [s["title"] for s in out["proposedSteps"]]
    assert "Outbound Sequence Launch" in titles
    assert "hubspot" in out["requiredConnectors"]
    impact = out["estimatedImpact"]
    assert impact["targetIsNotAPromise"] is True and impact["expectedLift"] is None
    assert impact["objectiveContract"]["target"]["value"] == 150
    assert store.rows("goal_plans")[0]["goal_id"] == "goal-1"


@pytest.mark.parametrize("available", [True, False])
def test_draft_http_preserves_required_system_across_tenant_availability(available):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routers import goals
    from app.services.goal_service import GoalService

    org = ORG if available else "other-tenant"
    store = MemoryStore()
    store.table("goals").insert({"id": "goal-1", "org_id": org}).execute()
    settings = SimpleNamespace(supabase_url="fixture", supabase_service_role_key="fixture")
    model = AsyncMock()
    model.complete.return_value = SimpleNamespace(parsed={
        "intent": "Organize tickets", "department": "support", "key_entities": ["ticket"],
        "required_systems": ["ZENDESK"], "complexity": "simple", "risk_factors": [],
        "success_metrics": [],
    })
    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides.update({
        goals.get_settings: lambda: settings, goals.get_org_context: lambda: org,
        goals.get_current_user: lambda: {"user_id": "reader"},
        goals.get_environment_context: lambda: "test",
    })
    inventory = {"slack", "zendesk"} if available else {"slack"}
    with (
        patch.object(goals, "shared_service_client", return_value=store),
        patch.object(goals, "get_goal_service", return_value=GoalService(model_router=model)),
        patch("app.capabilities.registry.connected_vendors", return_value=inventory) as lookup,
        TestClient(app) as http,
    ):
        response = http.post("/api/goals/goal-1/generate-plan", json={"objective": "Organize Zendesk tickets"})
    assert response.status_code == 200, response.text
    lookup.assert_called_once_with(store, org, "test", settings)
    result = response.json()
    assert result["requiredConnectors"] == ["zendesk"]
    impact = result["estimatedImpact"]
    assert impact["availableConnectors"] == sorted(inventory)
    assert impact["missingConnectors"] == ([] if available else ["zendesk"])
    assert store.rows("goal_plans")[0]["estimated_impact"] == impact


def test_workflow_from_goal_request_is_not_connector_inventory():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routers import workflows
    from app.services.goal_service import GoalService

    app = FastAPI()
    app.include_router(workflows.router)
    model = AsyncMock()
    model.complete.side_effect = RuntimeError("offline")
    settings = SimpleNamespace()
    store = MemoryStore()
    app.dependency_overrides.update({
        workflows.require_capability("create_agents_workflows"): lambda: ({"user_id": "owner"}, ORG),
        workflows.get_environment_context: lambda: "staging",
        workflows.get_settings: lambda: settings,
        workflows.get_goal_service: lambda: GoalService(model_router=model),
    })
    with (
        patch.object(workflows, "get_supabase_client", return_value=store),
        patch.object(workflows, "mirror_legacy_workflow_row_to_contract"),
        patch.object(workflows, "write_audit_event"),
        patch("app.capabilities.registry.connected_vendors", return_value={"slack"}) as lookup,
        TestClient(app) as http,
    ):
        response = http.post("/api/workflows/from-goal", json={
            "goal": "Organize tickets", "connectors": ["Zendesk"],
        })
    assert response.status_code == 201, response.text
    lookup.assert_called_once_with(store, ORG, "staging", settings)
    draft = response.json()["workflow"]
    assert draft["required_connectors"] == ["zendesk"]
    assert draft["missing_connectors"] == ["zendesk"]
    assert draft["available_connectors"] == ["slack"]
    assert store.rows("workflow_defs")[0]["status"] == "draft"
    prompt = model.complete.await_args.kwargs["prompt"]
    assert "Requested systems: ['zendesk']" in prompt
    assert "Verified available connectors: ['slack']" in prompt
