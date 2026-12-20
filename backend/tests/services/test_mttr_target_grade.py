"""MTTR target grade: a genuine improvement wins; a worse or unchanged result, or no usable target, does not."""
import pytest

from app.services.verified_play_learning import (
    _stored_grade_event,
    objective_target_grade,
)
from tests.support.fake_supabase import FakeSupabase

ORG, GOAL = "org-1", "goal-1"


def _client(contract, goals=1):
    client = FakeSupabase()
    client.tables["goals"] = [{"id": GOAL, "org_id": ORG, "success_metrics": {"contract": contract}}
                              for _ in range(goals)]
    return client


def _mttr(**target):
    return {"metricKey": "mttr", "unit": "minutes", "direction": "decrease", "target": target}


@pytest.mark.parametrize(("minutes", "beats"), [(60, True), (239.9, True), (240, False), (240.1, False), (2000, False)])
def test_only_a_resolution_faster_than_the_goal_target_beats_it(minutes, beats):
    grade = objective_target_grade(_client(_mttr(value=240)), ORG, GOAL, "mttr", minutes)
    assert grade == {"objective_id": GOAL, "metric_key": "mttr", "direction": "decrease",
                     "target": 240.0, "value": float(minutes), "beats_target": beats}


@pytest.mark.parametrize("contract", [
    {"metricKey": "mttr", "target": ["invalid"]},
    _mttr(relative=True, requested=20, value=240),
    _mttr(relative=True, requested=20),                                   # relative, no absolute target
    _mttr(),                                                              # no target
    _mttr(value=True),                                                    # boolean is not a number
    _mttr(value=float("nan")),
    {**_mttr(value=240), "metricKey": "tickets_rescued"},                 # another metric's Goal
    {**_mttr(value=240), "unit": "hours"},                                # another unit
    {**_mttr(value=240), "direction": "increase"},                        # contradicts the metric
], ids=["malformed-target", "relative-with-value", "relative", "missing", "bool", "nan", "other-metric", "other-unit", "other-direction"])
def test_no_usable_absolute_target_grades_nothing(contract):
    assert objective_target_grade(_client(contract), ORG, GOAL, "mttr", 60) is None


def test_only_mttr_is_target_graded_and_a_goal_must_resolve_uniquely_in_its_org():
    client = _client(_mttr(value=240))
    assert objective_target_grade(client, ORG, GOAL, "mtta", 60) is None
    assert objective_target_grade(client, ORG, None, "mttr", 60) is None
    assert objective_target_grade(client, "other-org", GOAL, "mttr", 60) is None
    assert objective_target_grade(client, ORG, GOAL, "mttr", True) is None
    assert objective_target_grade(_client(_mttr(value=240), goals=2), ORG, GOAL, "mttr", 60) is None


def _stored(minutes, goal_target=240, **changes):
    grade = objective_target_grade(_client(_mttr(value=goal_target)), ORG, GOAL, "mttr", minutes)
    return {"objective_id": GOAL, "objective_target_grade": {**grade, **changes}}, {"after_value": minutes}


def test_learning_reads_the_stored_grade_and_rechecks_its_numbers():
    assert _stored_grade_event(*_stored(60), "mttr") == "business_metric_improved"
    assert _stored_grade_event(*_stored(240), "mttr") is None
    assert _stored_grade_event(*_stored(300), "mttr") == "business_metric_declined"


@pytest.mark.parametrize("tamper", [
    {"beats_target": True},          # claims a win the numbers contradict
    {"value": 60},                   # value differs from the verified result
    {"value": 60, "beats_target": True},  # self-consistent grade of another value
    {"objective_id": "goal-2"},      # another Goal's grade
    {"metric_key": "mtta"},
    {"direction": "increase"},
    {"target": "240"},
], ids=["claimed-win", "value", "consistent-other-value", "objective", "metric", "direction", "target-type"])
def test_a_stored_grade_that_does_not_recheck_teaches_nothing(tamper):
    meta, verified = _stored(300, **tamper)
    assert _stored_grade_event(meta, verified, "mttr") is None


def test_a_result_without_a_stored_grade_teaches_nothing():
    assert _stored_grade_event({"objective_id": GOAL}, {"after_value": 60}, "mttr") is None


@pytest.mark.parametrize(("minutes", "event"), [(60, "business_metric_improved"), (120, None),
                                                (180, "business_metric_declined")],
                         ids=["improvement", "unchanged", "worse"])
def test_predeclared_controls_against_a_120_minute_reference(minutes, event):
    # NEXUS-DG-001 amendment 2: 60 improves, 120 is unchanged, 180 is worse; only 60 earns a positive vote.
    assert _stored_grade_event(*_stored(minutes, goal_target=120), "mttr") == event


@pytest.mark.parametrize("minutes", [-60, 0, -0.0], ids=["reversed", "zero", "negative-zero"])
def test_a_reversed_or_zero_resolution_time_grades_nothing(minutes):
    # Resolved before (or at) creation is not a faster resolution: inconclusive, no credit.
    assert objective_target_grade(_client(_mttr(value=120)), ORG, GOAL, "mttr", minutes) is None


@pytest.mark.parametrize("target", [0, -120], ids=["default-zero", "negative"])
def test_a_zero_or_negative_target_grades_nothing(target):
    assert objective_target_grade(_client(_mttr(value=target)), ORG, GOAL, "mttr", 60) is None


def test_a_stored_grade_of_a_reversed_resolution_teaches_nothing():
    meta = {"objective_id": GOAL, "objective_target_grade": {
        "objective_id": GOAL, "metric_key": "mttr", "direction": "decrease",
        "target": 120.0, "value": -60.0, "beats_target": True}}
    assert _stored_grade_event(meta, {"after_value": -60.0}, "mttr") is None
