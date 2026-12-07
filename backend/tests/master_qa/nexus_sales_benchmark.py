"""Offline-only input admission and blind scoring for a matched sales holdout.

The collector deliberately has no label parameter, and the scorer sees opaque
arm IDs. Adapter usage and label provenance must be independently verified on
real runs; these checks do not turn fixture declarations into live evidence.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from hmac import digest
from itertools import combinations
from math import isfinite

ARMS = frozenset({"model-only", "current-nexus", "decision-genome"})


@dataclass(frozen=True, slots=True)
class Fact:
    source_ref: str
    text: str
    happened_at: datetime
    made_available_at: datetime
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    entity_key: str
    decision_at: datetime
    objective: str
    allowed_options: tuple[str, ...]
    facts: tuple[Fact, ...]


@dataclass(frozen=True, slots=True)
class Usage:
    calls: int
    tokens: int
    cost_micros: int


@dataclass(frozen=True, slots=True)
class Prediction:
    option: str | None
    confidence: float
    usage: Usage


@dataclass(frozen=True, slots=True)
class Label:
    case_id: str
    source_ref: str
    verifier_id: str
    observed_at: datetime
    correct_options: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BlindRun:
    cases: tuple[Case, ...]
    predictions: tuple[tuple[str, tuple[Prediction, ...]], ...]
    execution_evidence_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class Score:
    correct: int
    total: int
    abstained: int
    answered_brier: float | None


@dataclass(frozen=True, slots=True)
class PairedScore:
    both_correct: int
    left_only: int
    right_only: int
    neither_correct: int


def _time_is_known(t: datetime) -> bool:
    return isinstance(t, datetime) and t.utcoffset() is not None


def _id(value: str) -> bool:
    return type(value) is str and bool(value) and value.strip() == value


def _budget_contains(cap: Usage, use: Usage) -> bool:
    return all(type(n) is int and type(m) is int and 0 <= n <= m
               for n, m in zip((use.calls, use.tokens, use.cost_micros),
                               (cap.calls, cap.tokens, cap.cost_micros), strict=True))


def _admit(cases: tuple[Case, ...], train_entities: frozenset[str], training_closed_at: datetime) -> None:
    if not _time_is_known(training_closed_at) or not cases:
        raise ValueError("holdout requires a known training cutoff and cases")
    if not all(_id(c.case_id) and _id(c.entity_key) for c in cases):
        raise ValueError("missing holdout identity")
    if len({c.case_id for c in cases}) != len(cases) or len({c.entity_key for c in cases}) != len(cases):
        raise ValueError("duplicate holdout case or entity")
    for case in cases:
        if case.entity_key in train_entities:
            raise ValueError("training entity in holdout")
        if not _time_is_known(case.decision_at) or case.decision_at <= training_closed_at:
            raise ValueError("holdout decision must follow training")
        if (not case.objective.strip() or not case.allowed_options or not all(map(_id, case.allowed_options))
                or len(set(case.allowed_options)) != len(case.allowed_options) or not case.facts):
            raise ValueError("missing objective, evidence, or governed options")
        refs = set()
        for fact in case.facts:
            times = (fact.happened_at, fact.made_available_at, fact.recorded_at)
            if (not all(map(_time_is_known, times))
                    or fact.happened_at > min(fact.made_available_at, fact.recorded_at)
                    or max(times) > case.decision_at):
                raise ValueError("future or unverifiable CRM fact")
            if not _id(fact.source_ref) or not fact.text.strip() or fact.source_ref in refs:
                raise ValueError("invalid or duplicated fact reference")
            refs.add(fact.source_ref)


def collect_blind(
    cases: tuple[Case, ...], *, training_entities: frozenset[str], training_closed_at: datetime,
    arms: Mapping[str, Callable[[Case, Usage], Prediction]], common_budget: Usage,
    blind_key: bytes,
) -> tuple[BlindRun, dict[str, str]]:
    """Finish all recommendations without loading any evaluator labels."""
    _admit(cases, training_entities, training_closed_at)
    if set(arms) != ARMS or not _budget_contains(common_budget, common_budget) or len(blind_key) < 16:
        raise ValueError("missing matched arms, budget, or blinding key")
    order = tuple(sorted(cases, key=lambda c: (c.decision_at, c.case_id)))
    # HMAC prevents a scorer with only the blinded run from enumerating IDs.
    reveal = {digest(blind_key, arm.encode(), sha256).hex(): arm for arm in sorted(ARMS)}
    collected = []
    for blind_id, arm in sorted(reveal.items()):
        results = []
        for case in order:
            result = arms[arm](case, common_budget)
            if not _budget_contains(common_budget, result.usage):
                raise ValueError("arm exceeded the common budget")
            if result.option is None:
                if result.confidence != 0:
                    raise ValueError("abstention cannot assert confidence")
            elif result.option not in case.allowed_options:
                raise ValueError("arm selected an unapproved option")
            if (type(result.confidence) not in (int, float) or not isfinite(result.confidence)
                    or not 0 <= result.confidence <= 1):
                raise ValueError("invalid confidence")
            results.append(result)
        collected.append((blind_id, tuple(results)))
    return BlindRun(order, tuple(collected)), reveal


def _evaluate_blind(
    run: BlindRun, labels: tuple[Label, ...], *, independent_verifiers: frozenset[str],
) -> tuple[dict[str, Score], dict[str, tuple[bool, ...]]]:
    by_id = {label.case_id: label for label in labels}
    if len(by_id) != len(labels) or set(by_id) != {case.case_id for case in run.cases}:
        raise ValueError("need exactly one independent label per case")
    if len({label.source_ref for label in labels}) != len(labels):
        raise ValueError("outcome record reused across cases")
    input_refs = {fact.source_ref for case in run.cases for fact in case.facts}
    for case in run.cases:
        label = by_id[case.case_id]
        if (not _id(label.verifier_id) or label.verifier_id not in independent_verifiers
                or label.verifier_id in ARMS or not _id(label.source_ref)
                or label.source_ref in input_refs
                or not _time_is_known(label.observed_at) or label.observed_at <= case.decision_at
                or not label.correct_options or len(set(label.correct_options)) != len(label.correct_options)
                or not set(label.correct_options) <= set(case.allowed_options)):
            raise ValueError("label is not eligible independent outcome evidence")

    scores = {}
    matched = {}
    for blind_id, rows in run.predictions:
        if len(rows) != len(run.cases) or blind_id in scores:
            raise ValueError("arms must cover the exact matched cohort")
        errors, successes, abstained = [], [], 0
        for case, result in zip(run.cases, rows, strict=True):
            if result.option is None:
                abstained += 1
                successes.append(False)
                continue
            is_correct = result.option in by_id[case.case_id].correct_options
            successes.append(is_correct)
            errors.append((result.confidence - is_correct) ** 2)
        matched[blind_id] = tuple(successes)
        scores[blind_id] = Score(sum(successes), len(run.cases), abstained,
                                 sum(errors) / len(errors) if errors else None)
    if len(scores) != len(ARMS):
        raise ValueError("missing matched arm")
    return scores, matched


def score_blind(
    run: BlindRun, labels: tuple[Label, ...], *, independent_verifiers: frozenset[str],
) -> dict[str, Score]:
    """Score the completed run before release of the arm-name mapping."""
    scores, _ = _evaluate_blind(run, labels, independent_verifiers=independent_verifiers)
    return scores


def compare_blind(
    run: BlindRun, labels: tuple[Label, ...], *, independent_verifiers: frozenset[str],
) -> dict[tuple[str, str], PairedScore]:
    """Report exact paired correctness for all opaque arm pairs, not promotion."""
    _, matched = _evaluate_blind(run, labels, independent_verifiers=independent_verifiers)
    comparisons = {}
    for left, right in combinations(sorted(matched), 2):
        counts = {(a, b): 0 for a in (False, True) for b in (False, True)}
        for pair in zip(matched[left], matched[right], strict=True):
            counts[pair] += 1
        comparisons[left, right] = PairedScore(
            counts[True, True], counts[True, False], counts[False, True], counts[False, False],
        )
    return comparisons
