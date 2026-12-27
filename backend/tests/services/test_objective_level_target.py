"""A percentage after "to" names the level to reach; after "by" it is a change. On a percent metric they aren't the same."""
from __future__ import annotations

import pytest

from app.services import objective_capability_composer as composer


@pytest.mark.parametrize(("words", "relative", "value"), [
    ("Raise SLA compliance to 95%", False, 95.0),
    ("Get SLA compliance to at least 95%", False, 95.0),
    ("Raise SLA compliance from 80% to 95%", False, 95.0),
    ("Raise SLA compliance from 80 to 95%", False, 95.0),
    ("Raise SLA compliance from 80% up to 95%", False, 95.0),
    ("Raise SLA compliance from about 80% to at least 95%", False, 95.0),
    ("Raise SLA compliance by 5 to 10%", False, None),
    ("Improve SLA compliance at least 10%", True, None),
    ("Grow SLA compliance by anywhere up to 10%", True, None),
    ("Raise SLA compliance by up to at least 10%", True, None),
    ("Raise SLA compliance by 5%", True, None),
    ("Improve SLA compliance by at least 10%", True, None),
    ("Increase SLA compliance by up to 10%", True, None),
])
def test_a_level_is_not_read_as_a_change(words, relative, value):
    contract = composer.build_objective_contract(None, "org", words)
    assert (contract["metricKey"], contract["unit"]) == ("sla_compliance", "percent")
    assert (contract["target"]["relative"], contract["target"]["value"]) == (relative, value)


def test_a_level_that_points_the_other_way_is_not_the_metrics_own():
    """5% breaches is not 5% compliance, so the number isn't taken as the metric's level."""
    contract = composer.build_objective_contract(None, "org", "Reduce SLA breaches to 5%")
    assert contract["target"]["value"] != 5.0


@pytest.mark.parametrize(("words", "target"), [
    ("Grow qualified leads from 100 to 200", 200.0),
    ("Grow revenue from $40k to $50k", 50_000.0),
    ("Cut resolution time from 8 hours to 4 hours", 4.0),
    ("Get 150 qualified leads a month", 150.0),
    ("Increase revenue by 10% from 2026 to 2027", 10.0),
    ("Increase revenue by $50k from 3 regions to 5 regions", 50_000.0),
])
def test_where_it_starts_is_not_the_target(words, target):
    assert composer.parse_objective(words)["target"] == target
