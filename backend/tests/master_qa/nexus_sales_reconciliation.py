"""Offline-only whole-arm run reconciliation and frozen cohort manifest validation.

Run envelopes must come from a trusted execution observer, not a model adapter.
No adapter here collects live data or invokes a provider.
"""
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from fractions import Fraction
from hashlib import sha256
from hmac import compare_digest, digest
import json
from math import isfinite
import re

from tests.master_qa.nexus_sales_benchmark import (
    ARMS, BlindRun, Case, Label, PairedScore, Prediction, Score, Usage, _budget_contains,
    collect_blind, compare_blind, score_blind,
)
from tests.master_qa.nexus_sales_evidence import EvaluationScope


@dataclass(frozen=True, slots=True)
class FrozenCohort:
    run_id: str
    scope: EvaluationScope
    source_sha: str
    runner_sha256: str
    rubric_sha256: str
    training_entities: tuple[str, ...]
    # Canonical references for every source consumed during training. The
    # independent custodian attests inventory completeness outside this evaluator.
    training_source_refs: tuple[str, ...]
    training_closed_at: datetime
    inputs_sha256: str
    labels_sha256: str
    independent_verifiers: tuple[str, ...]
    budget: Usage
    # Trusted pre-run configuration digests, including each arm's model/cache/retry policy.
    arm_pins: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Invocation:
    run_id: str
    scope: EvaluationScope
    case_id: str
    arm: str


@dataclass(frozen=True, slots=True)
class Trace:
    invocation: Invocation
    arm_pin: str
    observed_attempt_ids: tuple[str, ...]
    complete: bool
    # Whole recommendation elapsed time from the independent monotonic observer.
    elapsed_ns: int | None = None
    # Sealed by the execution observer before exporting the adapter answer.
    answer_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class MeterEntry:
    invocation: Invocation
    attempt_id: str
    receipt_id: str
    # A trusted meter must explicitly account for failed or billable retries too.
    tokens: int
    cost_micros: int


def canonical_digest(value) -> str:
    def serialize(obj):
        if isinstance(obj, datetime) and obj.utcoffset() is not None:
            return obj.astimezone(timezone.utc).isoformat()
        raise TypeError("manifest requires canonical, timezone-aware values")

    encoded = json.dumps(value, default=serialize, sort_keys=True, ensure_ascii=False,
                         allow_nan=False, separators=(",", ":")).encode("utf-8")
    return sha256(encoded).hexdigest()


def observed_answer_digest(
    invocation: Invocation, arm_pin: str, answer: tuple[str | None, float],
) -> str:
    """Bind the terminal answer to the exact run, case, scope and arm configuration."""
    if type(answer) is not tuple or len(answer) != 2:
        raise ValueError("invalid observed recommendation")
    option, confidence = answer
    if (option is not None and (type(option) is not str or not option or option.strip() != option)
            or type(confidence) not in (int, float) or not 0 <= confidence <= 1
            or not isfinite(confidence) or (option is None and confidence != 0)):
        raise ValueError("invalid observed recommendation")
    return canonical_digest({
        "schema": "gravitre.nexus-observed-answer.v1",
        "invocation": asdict(invocation),
        "arm_pin": arm_pin,
        "option": option,
        # Canonicalize numeric representation, including negative zero.
        "confidence": float(confidence) if confidence else 0.0,
    })


def cases_digest(cases: tuple[Case, ...]) -> str:
    return canonical_digest([asdict(c) for c in sorted(cases, key=lambda c: c.case_id)])


def labels_digest(labels: tuple[Label, ...]) -> str:
    return canonical_digest([asdict(label) for label in sorted(labels, key=lambda x: x.case_id)])


def _assert_disjoint_training_sources(
    plan: FrozenCohort, cases: tuple[Case, ...], labels: tuple[Label, ...] = (),
) -> None:
    refs = plan.training_source_refs
    if (type(refs) is not tuple
            or (bool(plan.training_entities) and not refs)
            or any(type(ref) is not str or not ref or ref.strip() != ref for ref in refs)
            or len(set(refs)) != len(refs)):
        raise ValueError("invalid frozen training source inventory")
    training = frozenset(refs)
    if any(fact.source_ref in training for case in cases for fact in case.facts):
        raise ValueError("holdout input reuses a frozen training source")
    if any(label.source_ref in training for label in labels):
        raise ValueError("holdout label reuses a frozen training source")


def verify_frozen_cohort(plan: FrozenCohort, cases: tuple[Case, ...], *,
                         approved_manifest_digest: str, observed_source_sha: str,
                         observed_runner_sha256: str) -> dict[str, str]:
    pins = dict(plan.arm_pins)
    hashes = (*pins.values(), plan.runner_sha256, plan.rubric_sha256, plan.inputs_sha256, plan.labels_sha256)
    if (not re.fullmatch(r"[0-9a-f]{40}", plan.source_sha)
            or not all(re.fullmatch(r"[0-9a-f]{64}", digest) for digest in hashes)
            or len(plan.arm_pins) != len(ARMS) or set(pins) != ARMS or not plan.run_id
            or len(set(plan.training_entities)) != len(plan.training_entities)
            or not plan.independent_verifiers or ARMS.intersection(plan.independent_verifiers)
            or not all(plan.independent_verifiers)
            or len(set(plan.independent_verifiers)) != len(plan.independent_verifiers)
            or not all((plan.scope.org_id, plan.scope.environment_id, plan.scope.environment))
            or canonical_digest(asdict(plan)) != approved_manifest_digest
            or observed_source_sha != plan.source_sha or observed_runner_sha256 != plan.runner_sha256
            or cases_digest(cases) != plan.inputs_sha256):
        raise ValueError("run does not match the frozen reviewed manifest")
    _assert_disjoint_training_sources(plan, cases)
    return pins


def reconcile_meter(plan: FrozenCohort, cases: tuple[Case, ...], pins: dict[str, str],
                    traces: tuple[Trace, ...], entries: tuple[MeterEntry, ...]) -> dict[Invocation, Usage]:
    invocations = {Invocation(plan.run_id, plan.scope, case.case_id, arm)
                   for case in cases for arm in ARMS}
    by_invocation = {trace.invocation: trace for trace in traces}
    if len(by_invocation) != len(traces) or set(by_invocation) != invocations:
        raise ValueError("meter traces must cover every arm and case exactly once")
    observed: dict[str, Invocation] = {}
    totals = dict.fromkeys(invocations, Usage(0, 0, 0))
    for invocation, trace in by_invocation.items():
        if trace.complete is not True or trace.arm_pin != pins[invocation.arm]:
            raise ValueError("incomplete trace or wrong arm configuration")
        for attempt in trace.observed_attempt_ids:
            if not attempt or attempt in observed:
                raise ValueError("attempt is missing or replayed")
            observed[attempt] = invocation

    seen_attempts, seen_receipts = set(), set()
    for row in entries:
        if (not row.receipt_id or row.receipt_id in seen_receipts or row.attempt_id in seen_attempts
                or row.attempt_id not in observed or observed[row.attempt_id] != row.invocation):
            raise ValueError("meter receipt is extra, duplicated, or from another invocation")
        if type(row.tokens) is not int or type(row.cost_micros) is not int or min(row.tokens, row.cost_micros) < 0:
            raise ValueError("meter receipt is missing valid usage")
        seen_attempts.add(row.attempt_id)
        seen_receipts.add(row.receipt_id)
        total = totals[row.invocation]
        totals[row.invocation] = Usage(total.calls + 1, total.tokens + row.tokens,
                                       total.cost_micros + row.cost_micros)
    if seen_attempts != set(observed):
        raise ValueError("a recorded attempt has no meter receipt")
    if not all(_budget_contains(plan.budget, usage) for usage in totals.values()):
        raise ValueError("reconciled total exceeds the common budget")
    return totals


@dataclass(frozen=True, slots=True)
class LatencySummary:
    count: int
    p50_ns: int
    p95_ns: int
    p99_ns: int


def _cohort_blind_key(blind_key: bytes, approved_manifest_digest: str) -> bytes:
    if type(blind_key) is not bytes or len(blind_key) < 16:
        raise ValueError("missing blinding key")
    return digest(blind_key, b"nexus-reviewed-holdout-v1:" + bytes.fromhex(approved_manifest_digest), sha256)


def summarize_frozen_latency(
    plan: FrozenCohort, cases: tuple[Case, ...], *, approved_manifest_digest: str,
    observed_source_sha: str, observed_runner_sha256: str,
    traces: tuple[Trace, ...], meter_entries: tuple[MeterEntry, ...], blind_key: bytes,
) -> dict[str, LatencySummary]:
    """Summarize full-arm elapsed time only for a complete, independently metered cohort."""
    pins = verify_frozen_cohort(plan, cases, approved_manifest_digest=approved_manifest_digest,
                                observed_source_sha=observed_source_sha,
                                observed_runner_sha256=observed_runner_sha256)
    reconcile_meter(plan, cases, pins, traces, meter_entries)
    cohort_key = _cohort_blind_key(blind_key, approved_manifest_digest)
    arms: dict[str, list[int]] = {arm: [] for arm in ARMS}
    for trace in traces:
        n = trace.elapsed_ns
        if type(n) is not int or n <= 0:
            raise ValueError("whole-arm timing is incomplete or invalid")
        arms[trace.invocation.arm].append(n)

    result = {}
    for arm, samples in arms.items():
        opaque = digest(cohort_key, arm.encode(), sha256).hex()
        samples.sort()
        count = len(samples)
        if not count or count != len(cases):
            raise ValueError("timing must cover the exact matched cohort")
        # Nearest rank: leave units integer and never interpolate unobserved timings.
        ranks = [(p * count + 99) // 100 - 1 for p in (50, 95, 99)]
        result[opaque] = LatencySummary(count, *(samples[i] for i in ranks))
    return result


def assemble_blind_run(
    plan: FrozenCohort, cases: tuple[Case, ...], *, approved_manifest_digest: str,
    observed_source_sha: str, observed_runner_sha256: str,
    traces: tuple[Trace, ...], meter_entries: tuple[MeterEntry, ...],
    answers: Mapping[Invocation, tuple[str | None, float]], blind_key: bytes,
) -> tuple[BlindRun, dict[str, str]]:
    """Assemble a matched run from independent trace/meter artifacts and frozen answers."""
    pins = verify_frozen_cohort(plan, cases, approved_manifest_digest=approved_manifest_digest,
                                observed_source_sha=observed_source_sha, observed_runner_sha256=observed_runner_sha256)
    cohort_key = _cohort_blind_key(blind_key, approved_manifest_digest)
    totals = reconcile_meter(plan, cases, pins, traces, meter_entries)
    if set(answers) != set(totals):
        raise ValueError("answers must cover the exact metered cohort")

    for trace in traces:
        observed = trace.answer_sha256
        expected = observed_answer_digest(trace.invocation, trace.arm_pin, answers[trace.invocation])
        if (type(observed) is not str or re.fullmatch(r"[0-9a-f]{64}", observed) is None
                or not compare_digest(observed, expected)):
            raise ValueError("recommendation differs from the observed terminal answer")

    def arm_adapter(arm):
        def read_answer(case, _budget):
            key = Invocation(plan.run_id, plan.scope, case.case_id, arm)
            option, confidence = answers[key]
            return Prediction(option, confidence, totals[key])
        return read_answer

    return collect_blind(cases, training_entities=frozenset(plan.training_entities),
                         training_closed_at=plan.training_closed_at, common_budget=plan.budget,
                         arms={name: arm_adapter(name) for name in ARMS}, blind_key=cohort_key)


def committed_blind_digest(run: BlindRun) -> str:
    body = asdict(run)
    if body["execution_evidence_sha256"] is None:
        # Preserve the digest of existing signed v1 comparisons.
        del body["execution_evidence_sha256"]
    return canonical_digest(body)


def _verify_frozen_scoring(plan: FrozenCohort, run: BlindRun, labels: tuple[Label, ...], *,
                           approved_manifest_digest: str, prelabel_run_digest: str) -> None:
    if (canonical_digest(asdict(plan)) != approved_manifest_digest
            or cases_digest(run.cases) != plan.inputs_sha256 or labels_digest(labels) != plan.labels_sha256):
        raise ValueError("scoring cohort or labels differ from the frozen reviewed manifest")
    if committed_blind_digest(run) != prelabel_run_digest:
        raise ValueError("blinded answers differ from the pre-label commitment")
    _assert_disjoint_training_sources(plan, run.cases, labels)


def score_frozen_run(plan: FrozenCohort, run: BlindRun, labels: tuple[Label, ...], *,
                     approved_manifest_digest: str, prelabel_run_digest: str) -> dict[str, Score]:
    _verify_frozen_scoring(plan, run, labels, approved_manifest_digest=approved_manifest_digest,
                           prelabel_run_digest=prelabel_run_digest)
    return score_blind(run, labels, independent_verifiers=frozenset(plan.independent_verifiers))


def compare_frozen_run(plan: FrozenCohort, run: BlindRun, labels: tuple[Label, ...], *,
                       approved_manifest_digest: str,
                       prelabel_run_digest: str) -> dict[tuple[str, str], PairedScore]:
    """Compute paired results only from the reviewed cohort and committed answers."""
    _verify_frozen_scoring(plan, run, labels, approved_manifest_digest=approved_manifest_digest,
                           prelabel_run_digest=prelabel_run_digest)
    return compare_blind(run, labels, independent_verifiers=frozenset(plan.independent_verifiers))


@dataclass(frozen=True, slots=True)
class PairedUncertainty:
    counts: PairedScore
    accuracy_delta: Fraction
    exact_p: Fraction
    holm_adjusted_p: Fraction


def _discordant_p(left_only: int, right_only: int) -> Fraction:
    """Two-sided exact McNemar under the equal paired-error null."""
    total = left_only + right_only
    tail = min(left_only, right_only)
    if 2 * tail >= total - 1:
        return Fraction(1)
    # Accumulate exact binomial terms without repeatedly calling comb.
    term, cumulative = 1, 1
    for k in range(1, tail + 1):
        term = term * (total - k + 1) // k
        cumulative += term
    return Fraction(2 * cumulative, 1 << total)


def quantify_frozen_run(
    plan: FrozenCohort, run: BlindRun, labels: tuple[Label, ...], *,
    approved_manifest_digest: str, prelabel_run_digest: str,
) -> dict[tuple[str, str], PairedUncertainty]:
    """Report all three predeclared opaque pairs; not an acceptance or rollout gate.

    Exact paired tests assume independent cases and do not establish causal
    business impact. Adjust the entire blinded family before revealing the arms.
    Abstentions remain non-successes as in the canonical paired scorer.
    """
    pairs = compare_frozen_run(
        plan, run, labels, approved_manifest_digest=approved_manifest_digest,
        prelabel_run_digest=prelabel_run_digest,
    )
    raw = {pair: _discordant_p(counts.left_only, counts.right_only) for pair, counts in pairs.items()}
    adjusted = {}
    previous = Fraction(0)
    for rank, pair in enumerate(sorted(raw, key=lambda pair: (raw[pair], pair))):
        previous = max(previous, min(Fraction(1), (len(raw) - rank) * raw[pair]))
        adjusted[pair] = previous
    return {
        pair: PairedUncertainty(
            counts, Fraction(counts.left_only - counts.right_only, len(run.cases)), raw[pair], adjusted[pair],
        )
        for pair, counts in pairs.items()
    }
