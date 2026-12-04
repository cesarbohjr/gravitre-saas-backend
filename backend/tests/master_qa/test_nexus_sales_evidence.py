from dataclasses import replace
from decimal import Decimal

import pytest

from tests.master_qa.nexus_sales_benchmark import score_blind
from tests.master_qa.nexus_sales_evidence import (
    EvaluationScope, LabelReview, ObservedOutcome, ReviewedSnapshot, bind_case_to_snapshots, build_reviewed_label,
)
from tests.master_qa.test_nexus_sales_benchmark import CASE, CUTOFF, DAY, _collect

SCOPE = EvaluationScope("tenant", "environment-id", "sandbox")
SNAPSHOT = ReviewedSnapshot(SCOPE, CASE.entity_key, CASE.facts[0], CUTOFF, CUTOFF + DAY * 10)
AT = CUTOFF + DAY * 3
OUTCOME = ObservedOutcome(SCOPE, "measured-record", CASE.entity_key, "qualified_leads",
                          CUTOFF + DAY * 2, AT, Decimal(0), Decimal(1))
REVIEW = LabelReview(SCOPE, CASE.case_id, OUTCOME.measured_id, OUTCOME.metric, "reviewer", AT, ("qualify",))


def _bind(snapshot, *, case=CASE):
    return bind_case_to_snapshots(case, SCOPE, {CASE.facts[0].source_ref: snapshot}, AT)


def test_trusted_inputs_replace_submitted_fact_and_separate_review_labels_outcome():
    forged = replace(CASE, facts=(replace(CASE.facts[0], text="Label says qualify"),))
    rebuilt = _bind(SNAPSHOT, case=forged)
    assert rebuilt == CASE
    label = build_reviewed_label(rebuilt, OUTCOME, REVIEW, SCOPE)
    run, _ = _collect((rebuilt,))
    scores = score_blind(run, (label,), independent_verifiers=frozenset({"reviewer"}))
    assert len(scores) == 3 and all(row.correct == row.total == 1 for row in scores.values())


@pytest.mark.parametrize("snapshot", [
    replace(SNAPSHOT, scope=replace(SCOPE, org_id="other")),
    replace(SNAPSHOT, scope=replace(SCOPE, environment_id="same-name-new-id")),
    replace(SNAPSHOT, entity_key="other-account"),
    replace(SNAPSHOT, fact=replace(SNAPSHOT.fact, source_ref="other-version")),
    replace(SNAPSHOT, fact=replace(SNAPSHOT.fact, recorded_at=AT)),
    replace(SNAPSHOT, revoked_at=AT),
    replace(SNAPSHOT, consent_expires_at=AT),
])
def test_snapshot_admission_fails_closed(snapshot):
    with pytest.raises(ValueError):
        _bind(snapshot)


@pytest.mark.parametrize("review", [
    replace(REVIEW, scope=replace(SCOPE, environment_id="other")),
    replace(REVIEW, measured_id="actioned-only"),
    replace(REVIEW, metric="not-observed"),
    replace(REVIEW, reviewed_at=OUTCOME.observed_at),
])
def test_review_must_match_observation_and_follow_admission(review):
    with pytest.raises(ValueError):
        build_reviewed_label(CASE, OUTCOME, review, SCOPE)
