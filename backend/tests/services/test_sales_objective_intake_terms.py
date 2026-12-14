"""The recognized commerce metrics remain distinct at Objective intake."""
import pytest

from app.services.objective_capability_composer import parse_objective


@pytest.mark.parametrize(("text", "metric"), [
    ("Increase sales next month", "won_revenue"),
    ("Increase closed-won revenue next month", "won_revenue"),
    ("Increase sales pipeline next month", "qualified_pipeline_value"),
    ("Increase sales opportunities next month", "opportunities_created"),
])
def test_sales_objective_names_the_requested_metric_without_choosing_an_action(text, metric):
    parsed = parse_objective(text)
    assert parsed["period"] == "month"
    assert parsed["candidates"][0]["metricKey"] == metric
    assert parsed["target"] is None


def test_explicit_periodic_target_and_metric_are_preserved():
    parsed = parse_objective("Increase sales pipeline by 10% next month")
    assert parsed["candidates"][0]["metricKey"] == "qualified_pipeline_value"
    assert parsed["period"] == "month" and parsed["target"] == 10 and parsed["relative"] is True
