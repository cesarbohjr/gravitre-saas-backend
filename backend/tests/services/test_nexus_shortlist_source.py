"""Which server-owned plans can supply a Nexus scoped-review shortlist (#638, 7661454504).

Test-only, provider-free. The authoritative source is the Objective's frozen
plan revision: ``goal_plans.proposed_steps`` (written by
objective_capability_composer.recommend_plan / objective_plan_fields; the
execute claim's ``revision`` is that row's id and its digest covers these
steps). A genuine option is one ready step's governed write action
(``invoke_action_requires_write_approval``), in the same key space as a Play
step's ``config.action``. Reads are never options (C1). Nothing is padded.

``DecisionIntelligenceService.review_scoped_recommendation`` needs 2-5 options.
Observed: the MSP SLA and MTTR objective plans carry exactly one governed write
(sla-rescue / freshservice.tickets.update_status), so no qualifying shortlist
exists for M1's objective; the leads and churn plans carry two.
"""
from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.services import objective_capability_composer as oc
from app.services.catalog_write_authority import invoke_action_requires_write_approval

ORG = "00000000-0000-4000-8000-000000000001"
VENDORS = {"freshservice", "hubspot", "salesforce", "slack", "gmail", "zendesk"}


def _governed_write_options(text: str) -> list[tuple[str, str]]:
    with ExitStack() as stack:
        stack.enter_context(patch("app.capabilities.registry.connected_vendors", return_value=VENDORS))
        stack.enter_context(patch("app.services.capability_availability.web_research_available", return_value=False))
        brief = oc.plan_objective(MemoryStore(), ORG, text)
    steps = oc.objective_plan_fields(brief, revision=1, reason="test")["proposed_steps"]
    return [
        (step["playKey"], action)
        for step in steps
        if step.get("status") == "ready"
        for action in (step.get("capabilityActions") or {}).values()
        if invoke_action_requires_write_approval(action)
    ]


@pytest.mark.parametrize("text", [
    "Improve SLA compliance to 95% this month.",
    "Resolve 10 more tickets within SLA this month.",
    "Resolve tickets faster: cut MTTR to 4 hours this month.",
])
def test_msp_sla_plans_have_one_governed_write_so_no_qualifying_shortlist(text: str) -> None:
    options = _governed_write_options(text)
    assert options == [("sla-rescue", "freshservice.tickets.update_status")], options
    assert not 2 <= len(options) <= 5


@pytest.mark.parametrize("text", [
    "Help me generate 150 qualified leads per month.",
    "Reduce churn to 3% this quarter.",
])
def test_some_plans_supply_two_genuine_governed_write_options(text: str) -> None:
    options = _governed_write_options(text)
    assert 2 <= len(options) <= 5, options
    assert len(set(options)) == len(options), options


def test_two_plays_can_share_one_action_so_selection_needs_the_play_key_too() -> None:
    options = _governed_write_options("Reduce churn to 3% this quarter.")
    actions = [action for _play, action in options]
    assert len(set(actions)) < len(actions), options
