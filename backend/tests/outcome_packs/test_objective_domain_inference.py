"""Open business language reaches the shared objective engine (M1 S2 intake; NEXUS-DG-001 stage 1).

"Increase sales next month" names no metric synonym. Before this correction the
composer asked the user to pick a metric and POST /objectives returned 422. The
engine's own domain taxonomy already reads it as sales / grow_revenue, so intake
now proposes the catalog metric that measures that, as a labelled assumption.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.services import objective_capability_composer as oc

ORG = "00000000-0000-4000-8000-0000000000a1"
SALES = "Increase sales next month"


def test_open_sales_language_infers_a_revenue_metric_as_an_assumption():
    parsed = oc.parse_objective(SALES)
    keys = [c["metricKey"] for c in parsed["candidates"]]
    assert keys[0] == "won_revenue"
    assert len(keys) >= 2 and "qualified_pipeline_value" in keys
    assert all(c["inferred"] for c in parsed["candidates"])
    assert parsed["metricInference"] == {"source": "domain_taxonomy", "department": "sales",
                                         "businessObjective": "grow_revenue", "confidence": 0.7,
                                         "assumption": True, "supportedMetric": True}
    assert parsed["period"] == "month"
    assert oc.looks_like_objective(SALES)


def test_contract_is_proposed_with_an_explicit_unconfirmed_assumption():
    contract = oc.build_objective_contract(None, ORG, SALES)
    assert contract["status"] == "proposed"
    assert contract["metricKey"] == "won_revenue"
    assert contract["metricInference"]["assumption"] is True
    assert contract["definitionConfirmed"] is False
    assert contract["target"]["period"] == "month"
    assert "qualified_pipeline_value" in {a["metricKey"] for a in contract["alternatives"]}


def test_open_sales_objective_plans_through_the_same_engine():
    with patch("app.capabilities.registry.connected_vendors", return_value={"salesforce"}):
        brief = oc.plan_objective(MemoryStore(), ORG, SALES)
    contract = brief["contract"]
    assert contract["metricKey"] == "won_revenue" and contract["metricInference"]["assumption"] is True
    assert contract["baseline"]["value"] is None  # unknown, never zero
    steps = brief["plan"]["steps"]
    assert steps and any(s["movesPrimary"] for s in steps)


@pytest.mark.parametrize("text,metric", [
    ("Grow revenue next month", "won_revenue"),
    ("Help me generate 150 qualified leads per month.", "qualified_leads"),
])
def test_declared_synonyms_still_win_and_are_not_marked_inferred(text, metric):
    parsed = oc.parse_objective(text)
    assert parsed["candidates"][0]["metricKey"] == metric
    assert parsed["metricInference"] is None
    assert not any(c.get("inferred") for c in parsed["candidates"])


def test_an_explicit_metric_key_carries_no_inference():
    contract = oc.build_objective_contract(None, ORG, SALES, metric_key="deals_won")
    assert contract["metricKey"] == "deals_won" and contract["metricInference"] is None


@pytest.mark.parametrize("text", [
    "increase sales",                # no target or period: no stated ambition
    "What were sales last month?",   # a lookup, not an objective
    "thanks!",
])
def test_inference_does_not_turn_lookups_or_vague_wishes_into_objectives(text):
    assert not oc.looks_like_objective(text)


def test_unclassifiable_language_still_asks_for_the_metric():
    contract = oc.build_objective_contract(None, ORG, "Make things better next month")
    assert contract["status"] == "needs_metric"


def test_inference_failure_falls_back_to_asking():
    with patch("app.services.domain_intelligence_service.DomainIntelligenceService.classify_text",
               side_effect=RuntimeError("taxonomy unavailable")):
        assert oc.build_objective_contract(None, ORG, SALES)["status"] == "needs_metric"


def test_a_recognised_domain_without_a_related_metric_says_so():
    """No unrelated same-department metric is guessed; the reading is kept for a recommendation-only answer."""
    parsed = oc.parse_objective("Improve hiring next quarter")
    assert parsed["candidates"] == []
    assert parsed["metricInference"]["department"] == "hr" and parsed["metricInference"]["supportedMetric"] is False
    assert oc.looks_like_objective("Improve hiring next quarter") is False
    contract = oc.build_objective_contract(None, ORG, "Improve hiring next quarter")
    assert contract["status"] == "needs_metric" and "hr objective" in contract["question"]
    assert contract["metricInference"]["supportedMetric"] is False


def test_open_language_generalizes_across_departments():
    finance = oc.parse_objective("Improve cash flow next month")
    assert finance["metricInference"]["department"] == "finance"
    assert finance["candidates"] and all(c["inferred"] for c in finance["candidates"])
    assert finance["candidates"][0]["metricKey"] == "cash_collected"



# The taxonomy reads a business objective from an increase/decrease verb acting on
# an objective noun, so "grow" or "boost" work as well as "increase". The phrases
# below appear nowhere in the taxonomy as literal keywords.
@pytest.mark.parametrize("statement", ["Grow sales by 10% this quarter", "Boost sales"])
def test_verb_object_sales_language_infers_grow_revenue(statement):
    parsed = oc.parse_objective(statement)
    assert parsed["candidates"][0]["metricKey"] == "won_revenue"
    assert parsed["metricInference"]["businessObjective"] == "grow_revenue"
    assert parsed["metricInference"]["assumption"] is True


@pytest.mark.parametrize("statement,expected", [
    ("Cut our cloud spend", "reduce_cost"),
    ("Lower operating expenses this year", "reduce_cost"),
    ("Drive bookings up next quarter", "grow_revenue"),
    # Object before the verb, or a noun form of the verb, does not compose.
    ("Our sales team should grow", None),
    ("Plan for sales growth", None),
])
def test_taxonomy_verb_object_composition(statement, expected):
    from app.services.domain_intelligence_service import DomainIntelligenceService
    from app.domain.loader import load_taxonomy

    assert DomainIntelligenceService._infer_business_objective(statement.lower(), load_taxonomy()) == expected
