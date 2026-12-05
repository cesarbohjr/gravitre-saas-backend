"""Offline decision-quality gate; never promotes, updates, or certifies a learner."""

from dataclasses import asdict, dataclass
from fractions import Fraction
from re import fullmatch
from typing import Mapping

from tests.master_qa.nexus_sales_benchmark import Case, Label
from tests.master_qa.nexus_sales_custody import Custodian, CustodyReceipt, quantify_custodied_run
from tests.master_qa.nexus_sales_reconciliation import (
    FrozenCohort, Invocation, MeterEntry, Trace, assemble_blind_run, canonical_digest,
)


@dataclass(frozen=True, slots=True)
class QualityThresholds:
    min_cases: int
    min_lift_basis_points: int
    max_holm_p_basis_points: int

    def digest(self, label_rubric_sha256: str) -> str:
        if (type(self.min_cases) is not int or self.min_cases < 2
                or type(self.min_lift_basis_points) is not int
                or not 1 <= self.min_lift_basis_points <= 10000
                or type(self.max_holm_p_basis_points) is not int
                or not 1 <= self.max_holm_p_basis_points <= 500):
            raise ValueError("invalid preregistered decision-quality thresholds")
        if type(label_rubric_sha256) is not str or not fullmatch(r"[0-9a-f]{64}", label_rubric_sha256):
            raise ValueError("missing independently pinned label rubric")
        return canonical_digest({
            "domain": "gravitre.nexus-holdout-quality.v1",
            "label_rubric_sha256": label_rubric_sha256,
            **asdict(self),
        })


@dataclass(frozen=True, slots=True)
class BaselineComparison:
    baseline: str
    accuracy_lift: Fraction
    holm_adjusted_p: Fraction


@dataclass(frozen=True, slots=True)
class DecisionQualityVerdict:
    cases: int
    comparisons: tuple[BaselineComparison, ...]
    meets_decision_quality_gate: bool


def adjudicate_custodied_uplift(
    plan: FrozenCohort,
    cases: tuple[Case, ...],
    labels: tuple[Label, ...],
    *,
    thresholds: QualityThresholds,
    label_rubric_sha256: str,
    observed_source_sha: str,
    observed_runner_sha256: str,
    traces: tuple[Trace, ...],
    meter_entries: tuple[MeterEntry, ...],
    answers: Mapping[Invocation, tuple[str | None, float]],
    blind_key: bytes,
    trusted_custodians: tuple[Custodian, Custodian, Custodian],
    approval: CustodyReceipt,
    execution: CustodyReceipt,
    release: CustodyReceipt,
) -> DecisionQualityVerdict:
    """Adjudicate a preregistered lift over both baselines after signed label release.

    Derive the reveal from the same metered artifacts committed by the execution
    custodian, rather than trusting a caller-supplied opaque-to-arm mapping. Holm
    correction still runs on all blinded pairs. This gate does not adjudicate
    latency, cost, calibration, causal business impact, or release readiness.
    """
    if thresholds.digest(label_rubric_sha256) != plan.rubric_sha256:
        raise ValueError("decision-quality thresholds differ from the frozen rubric")
    run, reveal = assemble_blind_run(
        plan, cases, approved_manifest_digest=approval.subject,
        observed_source_sha=observed_source_sha, observed_runner_sha256=observed_runner_sha256,
        traces=traces, meter_entries=meter_entries, answers=answers, blind_key=blind_key,
    )
    # A missing model-only invocation is an incomplete control, not a
    # losing baseline. Its metered completion or abstention stays in the pair.
    if any(t.invocation.arm == "model-only" and not t.observed_attempt_ids for t in traces):
        raise ValueError("model-only baseline did not attempt every case")
    scores = quantify_custodied_run(
        plan, run, labels, trusted_custodians=trusted_custodians,
        approval=approval, execution=execution, release=release,
    )
    comparisons = []
    for (left, right), result in scores.items():
        a, b = reveal[left], reveal[right]
        if a == "decision-genome":
            comparisons.append(BaselineComparison(b, result.accuracy_delta, result.holm_adjusted_p))
        elif b == "decision-genome":
            comparisons.append(BaselineComparison(a, -result.accuracy_delta, result.holm_adjusted_p))
    if {row.baseline for row in comparisons} != {"current-nexus", "model-only"}:
        raise ValueError("missing governed baseline comparisons")
    min_lift = Fraction(thresholds.min_lift_basis_points, 10000)
    max_p = Fraction(thresholds.max_holm_p_basis_points, 10000)
    meets = len(cases) >= thresholds.min_cases and all(
        row.accuracy_lift >= min_lift and row.holm_adjusted_p <= max_p for row in comparisons
    )
    return DecisionQualityVerdict(len(cases), tuple(sorted(comparisons, key=lambda c: c.baseline)), meets)
