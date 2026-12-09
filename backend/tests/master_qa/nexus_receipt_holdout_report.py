"""Release case reconciliations only after the existing independent custody check."""
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import comb

from tests.master_qa.nexus_receipt_holdout import ReceiptPolicyPin, RouteChoice, assemble_receipt_holdout
from tests.master_qa.nexus_receipt_observed_runner import approved_wire_digest
from tests.master_qa.nexus_sales_benchmark import Case, Label, _evaluate_blind
from tests.master_qa.nexus_sales_custody import Custodian, CustodyReceipt, quantify_custodied_run
from tests.master_qa.nexus_sales_reconciliation import FrozenCohort, Invocation, LatencySummary, MeterEntry, Trace


@dataclass(frozen=True, slots=True)
class RouteImpact:
    disposition: str
    cases: int
    improved: int
    regressed: int
    tied: int


@dataclass(frozen=True, slots=True)
class ComparedTo:
    baseline: str
    cases: int
    improved: int
    regressed: int
    tied: int
    breakdown: tuple[RouteImpact, ...]

    @property
    def paired_accuracy_delta(self) -> Fraction:
        """Absolute accuracy difference, including abstentions as scored."""
        return Fraction(self.improved - self.regressed, self.cases)

    @property
    def paired_improvement_p(self) -> Fraction:
        """Exact directional McNemar diagnostic; not a certification verdict.

        This assumes independent case pairs. Shared incident/account clusters
        require cluster-aware analysis before inferring population-level lift.
        """
        discordant = self.improved + self.regressed
        return Fraction(sum(comb(discordant, n) for n in range(self.improved, discordant + 1)),
                        1 << discordant)


@dataclass(frozen=True, slots=True)
class ObservedArm:
    name: str
    latency: LatencySummary
    tokens: int
    total_cost_micros: int
    attempts: int
    retries: int
    terminal_failures: int
    abstained: int
    correct: int
    cost_micros_per_correct: Fraction | None


@dataclass(frozen=True, slots=True)
class ReceiptEvaluation:
    comparisons: tuple[ComparedTo, ComparedTo]
    arms: tuple[ObservedArm, ...]
    operating_limits_met: bool | None  # Not a decision-quality or launch verdict.
    preregistered_wire_match_verified: bool = False  # Historical diagnostic envelopes omit the opening.

    @property
    def paired_both_baselines_p(self) -> Fraction:
        """Intersection-union diagnostic for positive lift against both controls."""
        return max(row.paired_improvement_p for row in self.comparisons)


def adjudicate_receipt_routes(
    plan: FrozenCohort, cases: tuple[Case, ...], pin: ReceiptPolicyPin, labels: tuple[Label, ...], *,
    approved_manifest_digest: str, observed_source_sha: str, observed_runner_sha256: str,
    selections: Mapping[Invocation, RouteChoice], attempt_models: Mapping[str, str],
    attempt_outcomes: Mapping[str, str],
    traces: tuple[Trace, ...], meter_entries: tuple[MeterEntry, ...],
    answers: Mapping[Invocation, tuple[str | None, float]], blind_key: bytes,
    trusted_custodians: tuple[Custodian, Custodian, Custodian],
    approval: CustodyReceipt, execution: CustodyReceipt, release: CustodyReceipt,
    request_fingerprints: Mapping[str, str] | None = None,
    registered_runtime_sha256: str | None = None,
    approved_requests: Mapping[str, str] | None = None,
) -> ReceiptEvaluation:
    """Reassemble signed observations first; no caller-supplied arm reveal or disposition totals."""
    run, reveal, latency = assemble_receipt_holdout(
        plan, cases, pin, approved_manifest_digest=approved_manifest_digest,
        observed_source_sha=observed_source_sha, observed_runner_sha256=observed_runner_sha256,
        selections=selections, attempt_models=attempt_models, attempt_outcomes=attempt_outcomes, traces=traces,
        meter_entries=meter_entries, answers=answers, blind_key=blind_key, request_fingerprints=request_fingerprints,
    )
    quantify_custodied_run(plan, run, labels, trusted_custodians=trusted_custodians,
                           approval=approval, execution=execution, release=release)
    wire_match_verified = False
    if registered_runtime_sha256 is not None or approved_requests is not None:
        if approved_requests is None or registered_runtime_sha256 is None or request_fingerprints is None:
            raise ValueError("incomplete preregistered wire evidence")
        expected = dict(approved_requests)
        if (set(expected) != {case.case_id for case in cases}
                or approved_wire_digest(registered_runtime_sha256, expected) != pin.common_runtime_sha256):
            raise ValueError("wire commitments do not match the approved manifest")
        if any(request_fingerprints[attempt] != expected[trace.invocation.case_id]
               for trace in traces for attempt in trace.observed_attempt_ids):
            raise ValueError("observed wire inputs differ from preregistered requests")
        wire_match_verified = True
    scores, correct = _evaluate_blind(run, labels, independent_verifiers=frozenset(plan.independent_verifiers))
    results = {reveal[opaque]: decisions for opaque, decisions in correct.items()}
    candidate = results["decision-genome"]

    def against(baseline):
        groups = {name: [0, 0, 0] for name in ("same_model", "policy_fallback", "switched")}
        for case, later, earlier in zip(run.cases, candidate, results[baseline], strict=True):
            choice = selections[Invocation(plan.run_id, plan.scope, case.case_id, "decision-genome")]
            if choice.reason == "qualified_shadow_preference":
                category = "switched"
            elif choice.reason == "no_concrete_model_change":
                category = "same_model"
            else:
                category = "policy_fallback"
            index = 2 if later == earlier else 0 if later else 1
            groups[category][index] += 1
        breakdown = tuple(RouteImpact(name, sum(counts), *counts) for name, counts in groups.items())
        return ComparedTo(baseline, len(run.cases), *(sum(row[i] for row in groups.values()) for i in range(3)),
                          breakdown)

    arms = []
    for opaque, name in sorted(reveal.items(), key=lambda row: row[1]):
        arm_traces = [trace for trace in traces if trace.invocation.arm == name]
        meter = [row for row in meter_entries if row.invocation.arm == name]
        cost = sum(row.cost_micros for row in meter)
        score = scores[opaque]
        arms.append(ObservedArm(
            name, latency[opaque], sum(row.tokens for row in meter), cost, len(meter),
            len(meter) - len(arm_traces),
            sum(attempt_outcomes[t.observed_attempt_ids[-1]] != "completed" for t in arm_traces),
            score.abstained, score.correct, Fraction(cost, score.correct) if score.correct else None,
        ))
    limits = pin.operating_limits
    genome = next(arm for arm in arms if arm.name == "decision-genome")
    passes = None if limits is None else (
        genome.latency.p95_ns <= limits.p95_ns
        and genome.terminal_failures <= limits.max_terminal_failures
        and genome.cost_micros_per_correct is not None
        and genome.cost_micros_per_correct <= limits.max_cost_micros_per_correct
    )
    return ReceiptEvaluation((against("model-only"), against("current-nexus")), tuple(arms), passes, wire_match_verified)
