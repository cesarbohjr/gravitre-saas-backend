"""Offline regression coverage for the one-target Nexus review bridge."""
import asyncio
from dataclasses import dataclass, replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import nexus_pending_review as bridge
from app.services.nexus_planner_decision import DecisionScope, PlannerDecision


@dataclass(frozen=True)
class Target:
    org_id: str = "org-a"
    environment: str = "staging"
    environment_id: str = "env-a"
    action_key: str = "fixture.write"
    step_row_id: str = "step-a"


@dataclass(frozen=True)
class Option:
    org_id: str = "org-a"
    action_key: str = "fixture.write"
    recommendation_id: str = "rec-a"


def fixture(monkeypatch, *, target=None, decision=None, selected=None, shortlist=None, result="call-a"):
    target = target or Target()
    decision = decision or PlannerDecision(
        "decision-a", "env-a",
        DecisionScope("org-a", "staging", "model-selector", "v2", "sales", "llm:reasoning"),
        "fixture-model",
    )
    selected = selected or Option()
    shortlist = (selected,) if shortlist is None else shortlist
    reviewer = SimpleNamespace(review_scoped_recommendation=AsyncMock(return_value=result))
    monkeypatch.setattr(bridge, "resolve_provider_for_model", lambda _: "fixture-provider")
    bound = bridge.bind_pending_review(target, decision, selected, shortlist,
                                       reviewer=reviewer, router=object(), attestor_client=object())
    return target, decision, reviewer, bound


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [
    ("org_id", "org-b"), ("environment", "production"),
    ("environment_id", "env-b"), ("action_key", "fixture.other"),
    ("step_row_id", "step-b"),
])
async def test_substituted_target_never_reaches_reviewer(monkeypatch, field, value):
    target, _, reviewer, bound = fixture(monkeypatch)
    assert await bound(replace(target, **{field: value})) is None
    reviewer.review_scoped_recommendation.assert_not_awaited()
    assert await bound(target) is not None
    reviewer.review_scoped_recommendation.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("kwargs", [
    {"selected": Option(org_id="org-b")},
    {"selected": Option(action_key="fixture.other")},
    {"shortlist": (Option(recommendation_id="rec-b"),)},
    {"target": Target(environment_id="env-b")},
    {"target": Target(environment="production")},
    {"target": Target(org_id="org-b")},
])
async def test_invalid_bound_inputs_fail_closed(monkeypatch, kwargs):
    target, _, reviewer, bound = fixture(monkeypatch, **kwargs)
    assert await bound(target) is None
    reviewer.review_scoped_recommendation.assert_not_awaited()


@pytest.mark.asyncio
async def test_observation_preserves_identity_and_concurrent_replay_is_refused(monkeypatch):
    target, decision, reviewer, bound = fixture(monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed(*args, **kwargs):
        entered.set()
        await release.wait()
        return "call-a"

    reviewer.review_scoped_recommendation.side_effect = delayed
    task = asyncio.create_task(bound(target))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert await bound(target) is None
    finally:
        release.set()
        reviewed = await task
    assert reviewed is not None
    observation = reviewed._observation
    assert observation is not None
    assert (observation.decision_id, observation.environment_id, observation.scope) == (
        decision.decision_id, decision.environment_id, decision.scope)
    assert (observation.model, observation.provider, observation.model_call_id,
            observation.recommendation_id, observation.action_key) == (
        "fixture-model", "fixture-provider", "call-a", "rec-a", target.action_key)
    assert decision._observation is None
    assert await bound(target) is None
    reviewer.review_scoped_recommendation.assert_awaited_once()


@pytest.mark.asyncio
async def test_missing_attestation_cannot_be_retried_in_same_binding(monkeypatch):
    target, _, reviewer, bound = fixture(monkeypatch, result=None)
    assert await bound(target) is None
    assert await bound(target) is None
    reviewer.review_scoped_recommendation.assert_awaited_once()
