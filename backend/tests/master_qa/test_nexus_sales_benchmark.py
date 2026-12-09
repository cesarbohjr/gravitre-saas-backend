from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from tests.master_qa.nexus_sales_benchmark import (
    ARMS, Case, Fact, Label, PairedScore, Prediction, Usage, collect_blind, compare_blind, score_blind,
)

DAY = timedelta(days=1)
CUTOFF = datetime(2026, 11, 30, tzinfo=timezone.utc)
BUDGET = Usage(2, 2000, 100)
ZERO = Usage(0, 0, 0)
CASE = Case("case-a", "account-a", CUTOFF + DAY, "Prepare next sales action", ("qualify", "defer"),
            (Fact("crm:fact-a", "Conversion history is incomplete", CUTOFF - DAY, CUTOFF, CUTOFF),))
LATER = replace(CASE, case_id="case-b", entity_key="account-b", decision_at=CUTOFF + DAY * 2,
                facts=(replace(CASE.facts[0], source_ref="crm:fact-b"),))
LABELS = (Label("case-a", "crm:outcome-a", "fixture-verifier", CUTOFF + DAY * 3, ("defer",)),
          Label("case-b", "crm:outcome-b", "fixture-verifier", CUTOFF + DAY * 3, ("qualify",)))
VERIFIERS = frozenset({"fixture-verifier"})


def _predict(_case, _budget):
    return Prediction("qualify", 0.75, Usage(1, 32, 1))


def _collect(cases=(CASE, LATER), **kwargs):
    settings = dict(training_entities=frozenset({"training-account"}), training_closed_at=CUTOFF,
                    arms=dict.fromkeys(ARMS, _predict), common_budget=BUDGET, blind_key=b"fixture-key-not-secret")
    return collect_blind(cases, **(settings | kwargs))


def test_matched_blind_scoring_keeps_abstentions_and_never_passes_labels_to_arms():
    observed = {arm: [] for arm in ARMS}

    def adapt(arm):
        def call(case, budget):
            assert case in (CASE, LATER) and budget is BUDGET
            observed[arm].append(case)
            if arm == "decision-genome":
                return Prediction("defer" if case == CASE else "qualify", 1.0, ZERO)
            if arm == "current-nexus":
                return Prediction(None, 0.0, ZERO)
            return _predict(case, budget)
        return call

    run, reveal = _collect((LATER, CASE), arms={arm: adapt(arm) for arm in ARMS})
    assert all(tuple(seen) == (CASE, LATER) for seen in observed.values())
    assert set(reveal).isdisjoint(ARMS)
    out = {reveal[key]: value for key, value in score_blind(run, LABELS, independent_verifiers=VERIFIERS).items()}
    assert (out["decision-genome"].correct, out["decision-genome"].answered_brier) == (2, 0.0)
    assert out["current-nexus"].total == out["current-nexus"].abstained == 2
    assert out["current-nexus"].answered_brier is None
    assert out["model-only"].correct == 1
    assert out["model-only"].answered_brier == 0.3125


@pytest.mark.parametrize("field", ["happened_at", "made_available_at", "recorded_at"])
def test_future_effective_availability_or_recording_is_rejected_before_any_arm(field):
    future = CASE.decision_at + timedelta(microseconds=1)
    bad = replace(CASE, facts=(replace(CASE.facts[0], **{field: future}),))

    def should_not_run(*_):
        pytest.fail("invalid evidence reached an adapter")

    with pytest.raises(ValueError, match="CRM fact"):
        _collect((bad,), arms=dict.fromkeys(ARMS, should_not_run))


@pytest.mark.parametrize(("cases", "match"), [
    ((CASE, replace(LATER, case_id=CASE.case_id)), "duplicate"),
    ((CASE, replace(LATER, entity_key=CASE.entity_key)), "duplicate"),
    ((replace(CASE, entity_key="training-account"),), "training entity"),
    ((replace(CASE, decision_at=CUTOFF),), "follow training"),
    ((replace(CASE, decision_at=CASE.decision_at.replace(tzinfo=None)),), "follow training"),
    ((replace(CASE, allowed_options=("qualify", "qualify")),), "governed options"),
    ((replace(CASE, facts=CASE.facts * 2),), "duplicated fact"),
])
def test_holdout_identity_time_and_permissions_gate(cases, match):
    with pytest.raises(ValueError, match=match):
        _collect(cases)


@pytest.mark.parametrize("usage", [Usage(3, 2, 1), Usage(1, 2001, 1), Usage(1, 2, 101), Usage(True, 2, 1)])
def test_arm_cannot_exceed_common_caps(usage):
    with pytest.raises(ValueError, match="common budget"):
        _collect(arms=dict.fromkeys(ARMS, lambda *_: Prediction("qualify", 0.5, usage)))


@pytest.mark.parametrize(("prediction", "match"), [
    (Prediction("invented", 0.5, ZERO), "unapproved option"),
    (Prediction("qualify", float("nan"), ZERO), "invalid confidence"),
    (Prediction(None, 0.5, ZERO), "abstention"),
])
def test_arm_outputs_fail_closed(prediction, match):
    with pytest.raises(ValueError, match=match):
        _collect(arms=dict.fromkeys(ARMS, lambda *_: prediction))


@pytest.mark.parametrize(("labels", "match"), [
    (LABELS[:1], "exactly one"),
    (LABELS + LABELS[:1], "exactly one"),
    ((replace(LABELS[0], source_ref=LABELS[1].source_ref), LABELS[1]), "reused"),
    ((replace(LABELS[0], source_ref=CASE.facts[0].source_ref), LABELS[1]), "not eligible"),
    ((replace(LABELS[0], source_ref=LATER.facts[0].source_ref), LABELS[1]), "not eligible"),
    ((replace(LABELS[0], correct_options=("defer", "defer")), LABELS[1]), "not eligible"),
    ((replace(LABELS[0], verifier_id="decision-genome"), LABELS[1]), "not eligible"),
    ((replace(LABELS[0], observed_at=CASE.decision_at), LABELS[1]), "not eligible"),
    ((replace(LABELS[0], correct_options=("not-governed",)), LABELS[1]), "not eligible"),
])
def test_label_requires_independent_later_outcome_for_each_case(labels, match):
    run, _ = _collect()
    with pytest.raises(ValueError, match=match):
        score_blind(run, labels, independent_verifiers=VERIFIERS | ARMS)


def test_missing_arm_or_dropped_prediction_cannot_shrink_comparison():
    with pytest.raises(ValueError, match="matched arms"):
        _collect(arms={"current-nexus": _predict})
    run, _ = _collect()
    key, rows = run.predictions[0]
    incomplete = replace(run, predictions=((key, rows[:1]), *run.predictions[1:]))
    with pytest.raises(ValueError, match="exact matched cohort"):
        score_blind(incomplete, LABELS, independent_verifiers=VERIFIERS)


def test_paired_report_discloses_equal_totals_on_different_cases_without_unblinding():
    arms = {
        "model-only": _predict,
        "current-nexus": lambda case, _: Prediction("qualify" if case == LATER else None, 0.0, ZERO),
        "decision-genome": lambda case, _: Prediction("defer" if case == CASE else None, 0.0, ZERO),
    }
    run, reveal = _collect((LATER, CASE), arms=arms)
    comparisons = compare_blind(run, LABELS, independent_verifiers=VERIFIERS)
    assert len(comparisons) == 3
    for (left, right), pair in comparisons.items():
        assert left < right and left in reveal and right in reveal
        if {reveal[left], reveal[right]} == {"current-nexus", "model-only"}:
            assert pair == PairedScore(1, 0, 0, 1)
        else:
            assert pair == PairedScore(0, 1, 1, 0)


def test_paired_report_keeps_direction_and_does_not_reward_abstention():
    arms = {
        "model-only": _predict,
        "current-nexus": lambda *_: Prediction(None, 0.0, ZERO),
        "decision-genome": lambda *_: Prediction(None, 0.0, ZERO),
    }
    run, reveal = _collect(arms=arms)
    for (left, right), pair in compare_blind(run, LABELS, independent_verifiers=VERIFIERS).items():
        assert pair == PairedScore(0, int(reveal[left] == "model-only"),
                                   int(reveal[right] == "model-only"),
                                   2 if "model-only" not in (reveal[left], reveal[right]) else 1)


def test_paired_report_rejects_unmatched_cohort_and_label_evidence():
    run, _ = _collect()
    key, rows = run.predictions[0]
    incomplete = replace(run, predictions=((key, rows[:1]), *run.predictions[1:]))
    with pytest.raises(ValueError, match="exact matched cohort"):
        compare_blind(incomplete, LABELS, independent_verifiers=VERIFIERS)
    with pytest.raises(ValueError, match="exactly one"):
        compare_blind(run, LABELS[:1], independent_verifiers=VERIFIERS)
