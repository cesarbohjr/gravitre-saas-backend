"""G3-1: a plain "increase sales" objective resolves to a metric through declared synonyms.

Gate 3 (S2) stopped at its first step because "Increase sales next month" matched no
canonical metric. The word is declared on ``won_revenue`` in the outcome-pack
registry; no objective is hard-coded. Neighbouring intents that also say "sales"
keep their own metric as the first candidate.
"""
import pytest

from app.services.objective_capability_composer import looks_like_objective, parse_objective


def _top(statement: str) -> str | None:
    candidates = parse_objective(statement)["candidates"]
    return candidates[0]["metricKey"] if candidates else None


@pytest.mark.parametrize("statement", [
    "Increase sales next month",
    "Grow sales by 10% this quarter",
    "Increase total sales next month",
    "Increase sales revenue next month",
    "Boost sales",
])
def test_sales_objectives_resolve_to_won_revenue(statement):
    assert _top(statement) == "won_revenue"
    assert looks_like_objective(statement)


@pytest.mark.parametrize(("statement", "metric"), [
    ("Increase sales pipeline by 10% next month", "qualified_pipeline_value"),
    ("Book more sales meetings next month", "meetings_booked"),
    ("Reduce sales cycle length", "sales_cycle_days"),
    ("Reduce our sales cycle", "sales_cycle_days"),
    ("Increase sales qualified leads", "qualified_leads"),
    ("Increase sales opportunities next month", "opportunities_created"),
    ("Increase pipeline next month", "qualified_pipeline_value"),
    ("Increase revenue next month", "won_revenue"),
])
def test_other_sales_intents_keep_their_own_metric(statement, metric):
    assert _top(statement) == metric


def test_g3_1_contract_has_a_metric_instead_of_a_clarifying_question():
    from unittest.mock import MagicMock, patch

    from app.services import objective_capability_composer as composer

    with patch.object(composer, "_definition_for", return_value={"direction": "increase", "unit": "currency"}), \
         patch.object(composer, "_baseline", return_value={"value": None, "status": "insufficient_data",
                                                          "reason": "", "range": "30d", "verifiedResultCount": 0}):
        contract = composer.build_objective_contract(MagicMock(), "org-1", "Increase sales next month")
    assert contract.get("status") != "needs_metric"
    assert contract["metricKey"] == "won_revenue"
