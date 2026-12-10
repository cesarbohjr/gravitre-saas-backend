from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from tests.master_qa.nexus_sales_benchmark import Case, Fact
from tests.master_qa.nexus_sales_evidence import EvaluationScope, ReviewedSnapshot, bind_case_to_snapshots


@pytest.mark.parametrize("reverse", [False, True], ids=["primary-first", "sibling-first"])
@pytest.mark.parametrize("delay_us", [0, 1], ids=["at-cutoff", "late"])
def test_two_source_availability(reverse, delay_us):
    decision = datetime(2026, 1, 2, tzinfo=timezone.utc)
    prior = decision - timedelta(days=1)
    scope = EvaluationScope("fixture-org", "fixture-env", "synthetic")
    first = Fact("primary", "observed", prior, prior, prior)
    sibling = replace(first, source_ref="sibling", made_available_at=decision + timedelta(microseconds=delay_us))
    facts = (sibling, first) if reverse else (first, sibling)
    case = Case("case", "entity", decision, "review", ("review",), facts)
    snapshots = {
        fact.source_ref: ReviewedSnapshot(scope, case.entity_key, fact, prior, decision + timedelta(days=1))
        for fact in facts
    }
    if delay_us:
        with pytest.raises(ValueError, match="snapshot is late or not consented"):
            bind_case_to_snapshots(case, scope, snapshots, decision)
    else:
        assert bind_case_to_snapshots(case, scope, snapshots, decision) == case
