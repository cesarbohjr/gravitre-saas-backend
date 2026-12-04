from dataclasses import asdict, replace
from fractions import Fraction

import pytest

from tests.master_qa.nexus_sales_benchmark import ARMS, PairedScore, Usage
from tests.master_qa.nexus_sales_evidence import EvaluationScope
from tests.master_qa.nexus_sales_reconciliation import (
    FrozenCohort, Invocation, LatencySummary, MeterEntry, Trace, assemble_blind_run, canonical_digest,
    cases_digest, committed_blind_digest, compare_frozen_run, labels_digest, quantify_frozen_run, score_frozen_run,
    _discordant_p,
    observed_answer_digest, summarize_frozen_latency,
)
from tests.master_qa.test_nexus_sales_benchmark import CASE, CUTOFF, LABELS, LATER, VERIFIERS

CASES = (CASE, LATER)
PLAN = FrozenCohort("offline-run", EvaluationScope("tenant", "env-uuid", "sandbox"), "f" * 40, "e" * 64,
                    "a" * 64, ("training-only",), ("crm:historical-only",), CUTOFF, cases_digest(CASES), labels_digest(LABELS),
                    tuple(sorted(VERIFIERS)), Usage(2, 60, 10), tuple(zip(sorted(ARMS), ["b" * 64, "c" * 64, "d" * 64], strict=True)))
APPROVED = canonical_digest(asdict(PLAN))
KEYS = tuple(Invocation(PLAN.run_id, PLAN.scope, c.case_id, arm) for c in CASES for arm in sorted(ARMS))
PINS = dict(PLAN.arm_pins)
TRACES = tuple(Trace(k, PINS[k.arm], (f"attempt-{i}-first", f"attempt-{i}-retry"), True)
               if k.arm != "current-nexus" else Trace(k, PINS[k.arm], (), True)
               for i, k in enumerate(KEYS))
ENTRIES = tuple(MeterEntry(t.invocation, attempt, f"receipt-{attempt}", 20, 2)
                for t in TRACES for attempt in t.observed_attempt_ids)
ANSWERS = {k: (None, 0.0) if k.arm == "current-nexus" else ("qualify", 0.75) for k in KEYS}


def _bind_fixture_answers(traces, answers):
    return tuple(replace(t, answer_sha256=observed_answer_digest(t.invocation, t.arm_pin, answers[t.invocation]))
                 for t in traces)


TRACES = _bind_fixture_answers(TRACES, ANSWERS)
REPLAY_TRACE = next(t for t in TRACES if t.observed_attempt_ids)


def _assemble(*, plan=PLAN, cases=CASES, **kwargs):
    defaults = dict(approved_manifest_digest=APPROVED, observed_source_sha=PLAN.source_sha,
                    observed_runner_sha256=PLAN.runner_sha256, traces=TRACES,
                    meter_entries=ENTRIES, answers=ANSWERS, blind_key=b"fixture-key-not-secret")
    return assemble_blind_run(plan, cases, **(defaults | kwargs))


def test_both_attempts_count_and_completed_zero_call_arm_remains_matched():
    run, reveal = _assemble(cases=CASES[::-1], meter_entries=ENTRIES[::-1])
    for blind_arm, rows in run.predictions:
        expected = Usage(0, 0, 0) if reveal[blind_arm] == "current-nexus" else Usage(2, 40, 4)
        assert len(rows) == 2 and all(row.usage == expected for row in rows)
    scores = score_frozen_run(PLAN, run, LABELS[::-1], approved_manifest_digest=APPROVED,
                              prelabel_run_digest=committed_blind_digest(run))
    assert len(scores) == 3 and all(score.total == 2 for score in scores.values())


@pytest.mark.parametrize("kwargs", [
    {"plan": replace(PLAN, budget=Usage(2, 61, 10))},
    {"plan": replace(PLAN, rubric_sha256="5" * 64)},
    {"observed_source_sha": "a" * 40},
    {"observed_runner_sha256": "a" * 64},
    {"cases": (CASE, replace(LATER, objective="Different question"))},
])
def test_run_must_match_frozen_inputs_code_rubric_runner_and_budget(kwargs):
    with pytest.raises(ValueError, match="frozen reviewed manifest"):
        _assemble(**kwargs)


@pytest.mark.parametrize("traces", [
    TRACES[:-1],
    TRACES + TRACES[:1],
    (replace(TRACES[0], complete=False), *TRACES[1:]),
    (replace(TRACES[0], arm_pin="5" * 64), *TRACES[1:]),
    tuple(replace(t, observed_attempt_ids=t.observed_attempt_ids * 2) if t == REPLAY_TRACE else t for t in TRACES),
])
def test_missing_incomplete_or_replayed_attempt_trace_fails(traces):
    with pytest.raises(ValueError):
        _assemble(traces=traces)


@pytest.mark.parametrize("entries", [
    ENTRIES[:-1],
    ENTRIES + ENTRIES[:1],
    (replace(ENTRIES[0], receipt_id=ENTRIES[1].receipt_id), *ENTRIES[1:]),
    (replace(ENTRIES[0], invocation=replace(ENTRIES[0].invocation, arm="current-nexus")), *ENTRIES[1:]),
    (replace(ENTRIES[0], invocation=replace(ENTRIES[0].invocation,
             scope=replace(PLAN.scope, environment_id="other-same-name"))), *ENTRIES[1:]),
    (replace(ENTRIES[0], attempt_id="not-observed"), *ENTRIES[1:]),
    (replace(ENTRIES[0], tokens=-1), *ENTRIES[1:]),
    (replace(ENTRIES[0], tokens=50), *ENTRIES[1:]),  # both calls are within cap individually
    (replace(ENTRIES[0], cost_micros=9), *ENTRIES[1:]),
])
def test_missing_cross_scope_replayed_and_over_budget_usage_fails(entries):
    with pytest.raises(ValueError):
        _assemble(meter_entries=entries)


def test_a_metered_invocation_cannot_be_omitted_from_answers():
    with pytest.raises(ValueError, match="answers must cover"):
        _assemble(answers={k: v for k, v in ANSWERS.items() if k != KEYS[0]})


def test_labels_cannot_be_changed_after_the_recommendations_are_frozen():
    run, _ = _assemble()
    labels = (replace(LABELS[0], correct_options=("qualify",)), LABELS[1])
    with pytest.raises(ValueError, match="frozen reviewed manifest"):
        score_frozen_run(PLAN, run, labels, approved_manifest_digest=APPROVED,
                         prelabel_run_digest=committed_blind_digest(run))


def test_answer_changes_after_commitment_are_rejected():
    run, _ = _assemble()
    commitment = committed_blind_digest(run)
    arm_id, values = run.predictions[0]
    changed = replace(run, predictions=((arm_id, (replace(values[0], option="defer", confidence=0.9),
                                                  *values[1:])), *run.predictions[1:]))
    with pytest.raises(ValueError, match="pre-label commitment"):
        score_frozen_run(PLAN, changed, LABELS, approved_manifest_digest=APPROVED, prelabel_run_digest=commitment)


def test_paired_result_uses_same_committed_answers_and_independent_meter():
    run, reveal = _assemble(cases=CASES[::-1], meter_entries=ENTRIES[::-1])
    args = dict(approved_manifest_digest=APPROVED, prelabel_run_digest=committed_blind_digest(run))
    comparison = compare_frozen_run(PLAN, run, LABELS[::-1], **args)
    totals = score_frozen_run(PLAN, run, LABELS, **args)
    assert len(comparison) == 3
    for (left, right), pair in comparison.items():
        assert pair.both_correct + pair.left_only == totals[left].correct
        assert pair.both_correct + pair.right_only == totals[right].correct
        assert pair.both_correct + pair.left_only + pair.right_only + pair.neither_correct == len(CASES)
        if "current-nexus" not in (reveal[left], reveal[right]):
            assert pair == PairedScore(1, 0, 0, 1)


@pytest.mark.parametrize("changed", ["labels", "answers", "cost", "case-order", "manifest"])
def test_paired_result_cannot_bypass_the_reviewed_scoring_gate(changed):
    run, _ = _assemble()
    args = dict(approved_manifest_digest=APPROVED, prelabel_run_digest=committed_blind_digest(run))
    labels, plan = LABELS, PLAN
    arm, rows = run.predictions[0]
    if changed == "labels":
        labels = (replace(labels[0], correct_options=("qualify",)), labels[1])
    elif changed in {"answers", "cost"}:
        update = (dict(option="defer") if changed == "answers"
                  else dict(usage=replace(rows[0].usage, cost_micros=99)))
        first = replace(rows[0], **update)
        run = replace(run, predictions=((arm, (first, *rows[1:])), *run.predictions[1:]))
    elif changed == "case-order":
        run = replace(run, cases=run.cases[::-1])
    else:
        plan = replace(plan, rubric_sha256="5" * 64)
    with pytest.raises(ValueError, match="frozen reviewed manifest|pre-label commitment"):
        compare_frozen_run(plan, run, labels, **args)


def test_opaque_arms_are_stable_within_manifest_and_distinct_for_new_scope():
    _, reveal = _assemble()
    _, replay = _assemble(cases=CASES[::-1], meter_entries=ENTRIES[::-1])
    assert reveal == replay
    # Same name, different immutable environment; independently approved manifest.
    scope = replace(PLAN.scope, environment_id="another-env-uuid")
    plan = replace(PLAN, scope=scope)
    def next_invocation(invocation):
        return replace(invocation, scope=scope)
    _, other = _assemble(
        plan=plan, approved_manifest_digest=canonical_digest(asdict(plan)),
        traces=_bind_fixture_answers(tuple(replace(t, invocation=next_invocation(t.invocation)) for t in TRACES),
                                     {next_invocation(k): v for k, v in ANSWERS.items()}),
        meter_entries=tuple(replace(m, invocation=next_invocation(m.invocation)) for m in ENTRIES),
        answers={next_invocation(k): v for k, v in ANSWERS.items()},
    )
    assert set(reveal.values()) == set(other.values()) == ARMS
    assert set(reveal).isdisjoint(other)


def test_scope_derivation_does_not_accept_a_short_blinding_secret():
    with pytest.raises(ValueError, match="blinding key"):
        _assemble(blind_key=b"short")


TIMED_TRACES = tuple(replace(t, elapsed_ns=(5 + i) * 1_000_000) for i, t in enumerate(TRACES))


def _timing(**kwargs):
    defaults = dict(approved_manifest_digest=APPROVED, observed_source_sha=PLAN.source_sha,
                    observed_runner_sha256=PLAN.runner_sha256, traces=TIMED_TRACES,
                    meter_entries=ENTRIES, blind_key=b"fixture-key-not-secret")
    return summarize_frozen_latency(PLAN, CASES, **(defaults | kwargs))


def test_whole_arm_latency_uses_opaque_ids_and_preserves_zero_call_arm():
    _, reveal = _assemble()
    report = _timing(traces=TIMED_TRACES[::-1])
    assert set(report) == set(reveal)
    for opaque, result in report.items():
        ms = sorted(t.elapsed_ns for t in TIMED_TRACES if t.invocation.arm == reveal[opaque])
        assert result == LatencySummary(2, ms[0], ms[1], ms[1])
    assert all(t.observed_attempt_ids == () for t in TIMED_TRACES if t.invocation.arm == "current-nexus")


@pytest.mark.parametrize("value", [None, 0, -1, True, 1.0])
def test_whole_arm_latency_refuses_missing_or_invalid_observation(value):
    traces = (*TIMED_TRACES[:-1], replace(TIMED_TRACES[-1], elapsed_ns=value))
    with pytest.raises(ValueError, match="timing is incomplete"):
        _timing(traces=traces)


@pytest.mark.parametrize("defect", ["case", "budget", "wrong-environment", "missing-meter"])
def test_latency_cannot_report_an_unmatched_or_unverified_cohort(defect):
    traces, entries = TIMED_TRACES, ENTRIES
    if defect == "case":
        traces = traces[:-1]
    elif defect == "wrong-environment":
        inv = replace(traces[0].invocation, scope=replace(PLAN.scope, environment_id="same-name-new-id"))
        traces = (replace(traces[0], invocation=inv), *traces[1:])
    elif defect == "budget":
        entries = (replace(entries[0], cost_micros=99), *entries[1:])
    else:
        entries = entries[:-1]
    with pytest.raises(ValueError):
        _timing(traces=traces, meter_entries=entries)


@pytest.mark.parametrize(("left", "right", "expected"), [
    (0, 0, 1), (0, 1, 1), (1, 2, 1), (1, 3, Fraction(5, 8)),
    (5, 0, Fraction(1, 16)), (0, 5, Fraction(1, 16)),
    (0, 1000, Fraction(1, 1 << 999)),
])
def test_exact_discordant_test_handles_ties_tiny_cohorts_and_tail_precision(left, right, expected):
    assert _discordant_p(left, right) == expected


def test_blind_uncertainty_is_paired_and_two_cases_cannot_support_a_win_claim():
    run, reveal = _assemble()
    report = quantify_frozen_run(PLAN, run, LABELS, approved_manifest_digest=APPROVED,
                                 prelabel_run_digest=committed_blind_digest(run))
    assert len(report) == 3
    for pair, measure in report.items():
        names = [reveal[key] for key in pair]
        expected = 0 if "current-nexus" not in names else Fraction(-1 if names[0] == "current-nexus" else 1, 2)
        assert measure.accuracy_delta == expected
        assert measure.exact_p == measure.holm_adjusted_p == 1


def test_uncertainty_report_requires_the_prelabel_answer_commitment():
    run, _ = _assemble()
    with pytest.raises(ValueError, match="pre-label commitment"):
        quantify_frozen_run(PLAN, run, LABELS, approved_manifest_digest=APPROVED, prelabel_run_digest="0" * 64)


def test_family_correction_includes_equal_wins_against_both_blinded_baselines():
    cases = tuple(replace(CASE, case_id=f"case-{i}", entity_key=f"entity-{i}",
                          facts=(replace(CASE.facts[0], source_ref=f"fact-{i}"),))
                  for i in range(6))
    labels = tuple(replace(LABELS[0], case_id=c.case_id, source_ref=f"outcome-{i}",
                           correct_options=("qualify",)) for i, c in enumerate(cases))
    plan = replace(PLAN, inputs_sha256=cases_digest(cases), labels_sha256=labels_digest(labels))
    invocations = tuple(Invocation(plan.run_id, plan.scope, c.case_id, arm) for c in cases for arm in sorted(ARMS))
    traces = tuple(Trace(k, PINS[k.arm], (), True) for k in invocations)
    answers = {k: ("qualify", 0.9) if k.arm == "decision-genome" else (None, 0.0) for k in invocations}
    manifest = canonical_digest(asdict(plan))
    run, reveal = _assemble(plan=plan, cases=cases, approved_manifest_digest=manifest,
                            traces=_bind_fixture_answers(traces, answers), meter_entries=(), answers=answers)
    result = quantify_frozen_run(plan, run, labels, approved_manifest_digest=manifest,
                                 prelabel_run_digest=committed_blind_digest(run))
    for pair, measure in result.items():
        if any(reveal[arm] == "decision-genome" for arm in pair):
            assert abs(measure.accuracy_delta) == 1
            assert measure.exact_p == Fraction(1, 32)
            assert measure.holm_adjusted_p == Fraction(3, 32)
        else:
            assert measure.accuracy_delta == 0 and measure.exact_p == measure.holm_adjusted_p == 1


@pytest.mark.parametrize("change", ["option", "confidence", "missing", "malformed", "case", "arm", "run", "environment"])
def test_terminal_answer_must_match_observation_before_blinding(change):
    key = next(k for k in KEYS if k.arm == "decision-genome")
    trace = next(t for t in TRACES if t.invocation == key)
    answers = dict(ANSWERS)
    commitment = trace.answer_sha256
    if change == "option":
        answers[key] = ("defer", answers[key][1])
    elif change == "confidence":
        answers[key] = (answers[key][0], 0.99)
    elif change == "missing":
        commitment = None
    elif change == "malformed":
        commitment = "oops"
    else:
        substituted = {
            "case": replace(key, case_id="different-case"),
            "arm": replace(key, arm="model-only"),
            "run": replace(key, run_id="another-run"),
            "environment": replace(key, scope=replace(key.scope, environment_id="same-label-other-id")),
        }[change]
        commitment = observed_answer_digest(substituted, trace.arm_pin, answers[key])
    traces = tuple(replace(t, answer_sha256=commitment) if t == trace else t for t in TRACES)
    with pytest.raises(ValueError, match="observed terminal answer"):
        _assemble(traces=traces, answers=answers)


@pytest.mark.parametrize("answer", [
    (None, 0.1), (" ", 0.5), ("qualify", True), ("qualify", float("nan")),
    ("qualify", float("inf")), ("qualify", -0.1), ("qualify", 1.1), ["qualify", 0.5],
])
def test_observed_answer_commitment_requires_canonical_valid_output(answer):
    key = KEYS[0]
    with pytest.raises(ValueError, match="invalid observed recommendation"):
        observed_answer_digest(key, PINS[key.arm], answer)


def test_numeric_confidence_has_one_canonical_representation():
    key = KEYS[0]
    pin = PINS[key.arm]
    assert observed_answer_digest(key, pin, (None, -0.0)) == observed_answer_digest(key, pin, (None, 0))
    assert observed_answer_digest(key, pin, ("qualify", 1)) == observed_answer_digest(key, pin, ("qualify", 1.0))
    assert observed_answer_digest(key, pin, ("qualify", 1)) != observed_answer_digest(key, "0" * 64, ("qualify", 1))


@pytest.mark.parametrize("inventory", [(), ("",), (" crm:training",), ("crm:x", "crm:x"), ("crm:x", 42)])
def test_reviewed_manifest_cannot_omit_or_malform_nonempty_training_source_inventory(inventory):
    plan = replace(PLAN, training_source_refs=inventory)
    with pytest.raises(ValueError, match="training source inventory"):
        _assemble(plan=plan, approved_manifest_digest=canonical_digest(asdict(plan)))


def test_frozen_manifest_binds_training_source_inventory():
    with pytest.raises(ValueError, match="frozen reviewed manifest"):
        _assemble(plan=replace(PLAN, training_source_refs=("crm:other",)))


def test_new_entity_name_cannot_hide_training_source_reuse_in_inputs():
    source = CASE.facts[0].source_ref
    plan = replace(PLAN, training_source_refs=(source,))
    with pytest.raises(ValueError, match="holdout input reuses"):
        _assemble(plan=plan, approved_manifest_digest=canonical_digest(asdict(plan)))


@pytest.mark.parametrize("score", [score_frozen_run, compare_frozen_run, quantify_frozen_run])
def test_outcome_label_reuse_is_rejected_even_for_an_independently_frozen_manifest(score):
    plan = replace(PLAN, training_source_refs=(LABELS[0].source_ref,))
    approval = canonical_digest(asdict(plan))
    run, _ = _assemble(plan=plan, approved_manifest_digest=approval)
    with pytest.raises(ValueError, match="holdout label reuses"):
        score(plan, run, LABELS, approved_manifest_digest=approval, prelabel_run_digest=committed_blind_digest(run))
