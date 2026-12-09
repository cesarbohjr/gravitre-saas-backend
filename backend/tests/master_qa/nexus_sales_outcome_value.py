"""Offline factual-outcome comparison, separate from the blinded rubric score.

The estimator requires known randomized logging probabilities from an
independent, pre-frozen allocation export. It cannot be used on ordinary
deterministic CRM history by inventing propensities. No runtime caller,
learning publisher, provider request, or certification is added here.
"""
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from hmac import compare_digest
import re
from typing import Any

from tests.master_qa.nexus_sales_benchmark import BlindRun, Case, Label, _id, _time_is_known
from tests.master_qa.nexus_sales_custody import Custodian, CustodyReceipt, quantify_custodied_run
from tests.master_qa.nexus_sales_evidence import EvaluationScope, read_verified_outcome
from tests.master_qa.nexus_sales_reconciliation import (
    FrozenCohort, Invocation, MeterEntry, Trace, assemble_blind_run, canonical_digest,
    verify_frozen_cohort,
)

BASIS = 10_000
MICRO = 1_000_000


@dataclass(frozen=True, slots=True)
class LoggedAllocation:
    scope: EvaluationScope
    case_id: str
    entity_key: str
    decision_id: str
    # The executed option is the exact Core canonical action key, not an
    # independently inferred option label.
    action_key: str
    committed_at: datetime
    recorded_at: datetime
    distribution_bps: tuple[tuple[str, int], ...]
    receipt_id: str
    measured_id: str


@dataclass(frozen=True, slots=True)
class OutcomeValueProtocol:
    allocation_sha256: str
    metric_key: str
    improvement_microunits: int
    minimum_propensity_bps: int
    minimum_matched_cases: int

    def rubric_digest(self, blinded_rubric_sha256: str) -> str:
        if (not all(isinstance(s, str) and re.fullmatch(r"[0-9a-f]{64}", s)
                    for s in (self.allocation_sha256, blinded_rubric_sha256))
                or not _id(self.metric_key)
                or type(self.improvement_microunits) is not int or self.improvement_microunits <= 0
                or type(self.minimum_propensity_bps) is not int or not 0 < self.minimum_propensity_bps <= BASIS
                or type(self.minimum_matched_cases) is not int or self.minimum_matched_cases < 2):
            raise ValueError("invalid preregistered outcome value protocol")
        return canonical_digest({"domain": "nexus-factual-outcome-value-v1",
                                 "blinded_rubric_sha256": blinded_rubric_sha256, "protocol": asdict(self)})


@dataclass(frozen=True, slots=True)
class OutcomeValueEstimate:
    cases: int
    action_matches: int
    effective_sample_size: Fraction
    probability_of_improvement: Fraction


def allocations_digest(records: tuple[LoggedAllocation, ...]) -> str:
    return canonical_digest([asdict(record) for record in sorted(records, key=lambda row: row.case_id)])


def _verified_reward(cx: Any, scope: EvaluationScope, case: Case, allocation: LoggedAllocation,
                     protocol: OutcomeValueProtocol, visible_at: datetime) -> int:
    # Reuse Core's existing exact-scope, expiry, revocation and independently
    # measured outcome guard. Hold its locks through the executed-action join.
    measured = read_verified_outcome(
        cx, scope, receipt_id=allocation.receipt_id, measured_id=allocation.measured_id,
        decision_id=allocation.decision_id, visible_at=visible_at,
    )
    if measured is None or measured.entity_key != case.entity_key or measured.metric != protocol.metric_key:
        raise ValueError("missing governed independent outcome for the logged allocation")
    rows = cx.execute("""
        SELECT l.action_key, w.dispatch_committed_at
        FROM public.core_governed_decision_links l
        JOIN public.write_invoke_idempotency w
          ON w.id=l.receipt_id AND w.org_id=l.org_id AND w.invoke_action=l.action_key
        WHERE l.org_id=%s AND l.environment_id=%s AND l.environment COLLATE "C"=%s
          AND l.receipt_id=%s AND l.decision_id=%s
    """, (scope.org_id, scope.environment_id, scope.environment, allocation.receipt_id, allocation.decision_id)).fetchall()
    if len(rows) != 1:
        raise ValueError("unconfirmed governed action identity")
    action, dispatched_at = rows[0]
    if (action != allocation.action_key or not all(map(_time_is_known, (
            dispatched_at, measured.observed_at, measured.available_at)))
            or not case.decision_at <= dispatched_at <= measured.observed_at <= measured.available_at <= visible_at):
        raise ValueError("logged action or chronology did not match the receipt")
    if any(not isinstance(v, Decimal) or not v.is_finite() for v in (measured.before, measured.after)):
        raise ValueError("incomplete independently verified metric")
    # Fraction avoids truncating large NUMERIC values under Decimal context.
    delta = Fraction(measured.after) - Fraction(measured.before)
    return int(delta >= Fraction(protocol.improvement_microunits, MICRO))


def evaluate_factual_outcome_value(
    cx: Any,
    plan: FrozenCohort,
    run: BlindRun,
    labels: tuple[Label, ...],
    allocations: tuple[LoggedAllocation, ...],
    *,
    protocol: OutcomeValueProtocol,
    blinded_rubric_sha256: str,
    trusted_custodians: tuple[Custodian, Custodian, Custodian],
    approval: CustodyReceipt,
    execution: CustodyReceipt,
    release: CustodyReceipt,
) -> dict[str, OutcomeValueEstimate]:
    """Return blind, overlap-checked estimates, not a learning or release verdict."""
    if (getattr(cx, "autocommit", True) is not False
            or plan.rubric_sha256 != protocol.rubric_digest(blinded_rubric_sha256)
            or protocol.allocation_sha256 != allocations_digest(allocations)):
        raise ValueError("outcome value analysis differs from the approved frozen protocol")
    quantify_custodied_run(
        plan, run, labels, trusted_custodians=trusted_custodians,
        approval=approval, execution=execution, release=release,
    )
    by_case = {row.case_id: row for row in allocations}
    if (set(by_case) != {case.case_id for case in run.cases}
            or any(len({getattr(row, field) for row in allocations}) != len(allocations)
                   for field in ("case_id", "receipt_id", "measured_id", "decision_id"))):
        raise ValueError("allocation cohort incomplete or reuses evidence")
    # Reject non-overlap and altered inputs before touching source records.
    for case in run.cases:
        row = by_case[case.case_id]
        distribution = dict(row.distribution_bps)
        if (row.scope != plan.scope or row.entity_key != case.entity_key
                or not all(map(_id, (row.receipt_id, row.measured_id, row.decision_id)))
                or row.receipt_id in plan.training_source_refs or row.measured_id in plan.training_source_refs
                or row.decision_id in plan.training_source_refs
                or not all(map(_time_is_known, (row.committed_at, row.recorded_at)))
                or not plan.training_closed_at < row.committed_at <= row.recorded_at <= case.decision_at
                or len(distribution) != len(row.distribution_bps) or set(distribution) != set(case.allowed_options)
                or row.action_key not in distribution
                or any(type(p) is not int or p < protocol.minimum_propensity_bps or p > BASIS
                       for p in distribution.values())
                or sum(distribution.values()) != BASIS):
            raise ValueError("missing exact, chronological allocation or positivity support")

    weights: dict[str, list[tuple[str, Fraction]]] = {}
    for arm, predictions in run.predictions:
        if len(predictions) != len(run.cases) or any(
            p.option is None or p.option not in case.allowed_options
            for case, p in zip(run.cases, predictions, strict=True)
        ):
            # A no-action decision has no measured value in this design.
            # Never drop abstentions or assign them a favorable guessed reward.
            raise ValueError("counterfactual estimate requires an observed action policy; abstention is unresolved")
        matches = []
        for case, prediction in zip(run.cases, predictions, strict=True):
            row = by_case[case.case_id]
            if prediction.option == row.action_key:
                matches.append((case.case_id, Fraction(BASIS, dict(row.distribution_bps)[row.action_key])))
        total = sum(weight for _, weight in matches)
        squares = sum(weight**2 for _, weight in matches)
        if not matches or total**2 < protocol.minimum_matched_cases * squares:
            raise ValueError("insufficient effective action-overlap support")
        weights[arm] = matches

    rewards = {case.case_id: _verified_reward(cx, plan.scope, case, by_case[case.case_id], protocol, release.signed_at)
               for case in run.cases}
    estimates = {}
    for arm, matches in weights.items():
        total = sum(weight for _, weight in matches)
        estimates[arm] = OutcomeValueEstimate(
            len(run.cases), len(matches), total**2 / sum(weight**2 for _, weight in matches),
            sum(weight * rewards[case_id] for case_id, weight in matches) / total,
        )
    return estimates


@dataclass(frozen=True, slots=True)
class FrozenFactualChoice:
    scope: EvaluationScope
    objective: str
    allowed_options: tuple[str, ...]
    trained_at: datetime
    incumbent: str
    preferred: str
    training_entities: frozenset[str]

    def propose(self, case: Case, *, scope: EvaluationScope, incumbent: str) -> str:
        """Suggest only within the trained stratum. The incumbent retains authority."""
        if (scope == self.scope and incumbent == self.incumbent
                and case.objective == self.objective and case.allowed_options == self.allowed_options
                and case.entity_key not in self.training_entities
                and _time_is_known(case.decision_at) and case.decision_at > self.trained_at):
            return self.preferred
        return incumbent


def factual_training_digest(plan: FrozenCohort, training: tuple[Case, ...], protocol: OutcomeValueProtocol,
                            incumbent: str, minimum_lift_bps: int) -> str:
    """Digest to be pinned by the offline cohort approver before training."""
    return canonical_digest({
        "domain": "nexus-factual-training-v1",
        "scope": asdict(plan.scope),
        "training_closed_at": plan.training_closed_at,
        "training_entities": tuple(sorted(plan.training_entities)),
        "training_source_refs": tuple(sorted(plan.training_source_refs)),
        "training_cases": [asdict(c) for c in sorted(training, key=lambda row: row.case_id)],
        "protocol": asdict(protocol), "incumbent": incumbent, "minimum_lift_bps": minimum_lift_bps,
    })


def learn_factual_choice(
    cx: Any, plan: FrozenCohort, training: tuple[Case, ...], allocations: tuple[LoggedAllocation, ...],
    *, protocol: OutcomeValueProtocol, incumbent: str, minimum_lift_bps: int,
    approved_training_policy_sha256: str,
) -> FrozenFactualChoice:
    """Learn one shadow-only choice using pre-cutoff factual outcomes, never holdout labels.

    Caller supplies the independently pre-frozen allocation export. There is
    no application ingress, profile mutation, auto-exploration or dispatch.
    """
    protocol.rubric_digest("0" * 64)
    if (getattr(cx, "autocommit", True) is not False or not training or not _time_is_known(plan.training_closed_at)
            or protocol.allocation_sha256 != allocations_digest(allocations)
            or approved_training_policy_sha256 != factual_training_digest(
                plan, training, protocol, incumbent, minimum_lift_bps)
            or type(minimum_lift_bps) is not int or not 0 < minimum_lift_bps <= BASIS):
        raise ValueError("unconfirmed factual training scope or policy")
    options = training[0].allowed_options
    objective = training[0].objective
    if (incumbent not in options or len(options) != len(set(options)) or not all(map(_id, options))
            or not _id(objective) or any(c.allowed_options != options or c.objective != objective for c in training)
            or len({c.case_id for c in training}) != len(training)
            or len({c.entity_key for c in training}) != len(training)):
        raise ValueError("training requires one exact distinct-entity decision stratum")
    by_case = {row.case_id: row for row in allocations}
    entities = frozenset(c.entity_key for c in training)
    complete_sources = frozenset(plan.training_source_refs)
    if (entities != frozenset(plan.training_entities) or set(by_case) != {c.case_id for c in training}
            or any(len({getattr(row, field) for row in allocations}) != len(allocations)
                   for field in ("case_id", "receipt_id", "measured_id", "decision_id"))):
        raise ValueError("training inventory or factual identity incomplete")

    evidence: dict[str, list[tuple[Fraction, int]]] = {key: [] for key in options}
    for case in training:
        row = by_case[case.case_id]
        distribution = dict(row.distribution_bps)
        if (row.scope != plan.scope or row.entity_key != case.entity_key
                or not {row.receipt_id, row.measured_id, row.decision_id} <= complete_sources
                or not all(map(_time_is_known, (row.committed_at, row.recorded_at, case.decision_at)))
                or not row.committed_at <= row.recorded_at <= case.decision_at < plan.training_closed_at
                or len(distribution) != len(row.distribution_bps) or set(distribution) != set(options)
                or row.action_key not in distribution
                or any(type(p) is not int or not protocol.minimum_propensity_bps <= p <= BASIS
                       for p in distribution.values())
                or sum(distribution.values()) != BASIS):
            raise ValueError("training allocation lacks timing, provenance or overlap")
        reward = _verified_reward(cx, plan.scope, case, row, protocol, plan.training_closed_at)
        evidence[row.action_key].append((Fraction(BASIS, distribution[row.action_key]), reward))

    means = {}
    for option, samples in evidence.items():
        total = sum(weight for weight, _ in samples)
        if not samples or total**2 < protocol.minimum_matched_cases * sum(weight**2 for weight, _ in samples):
            continue
        means[option] = sum(weight * reward for weight, reward in samples) / total
    preferred = incumbent
    if incumbent in means:
        lifted = [option for option in options if option in means
                  and means[option] >= means[incumbent] + Fraction(minimum_lift_bps, BASIS)]
        if lifted:
            preferred = max(lifted, key=means.__getitem__)
    return FrozenFactualChoice(plan.scope, objective, options, plan.training_closed_at, incumbent, preferred, entities)



def factual_arm_pin(base_configuration_sha256: str, training_policy_sha256: str) -> str:
    """Commit the candidate runner's ordinary config and pre-label training recipe."""
    if not all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
               for value in (base_configuration_sha256, training_policy_sha256)):
        raise ValueError("invalid factual arm configuration")
    return canonical_digest({
        "domain": "gravitre.nexus-factual-arm.v1",
        "base_configuration_sha256": base_configuration_sha256,
        "training_policy_sha256": training_policy_sha256,
    })


def assemble_factual_blind_run(
    cx: Any,
    plan: FrozenCohort,
    cases: tuple[Case, ...],
    training: tuple[Case, ...],
    training_allocations: tuple[LoggedAllocation, ...],
    *,
    training_protocol: OutcomeValueProtocol,
    training_incumbent: str,
    minimum_lift_bps: int,
    base_configuration_sha256: str,
    approved_training_policy_sha256: str,
    approved_manifest_digest: str,
    observed_source_sha: str,
    observed_runner_sha256: str,
    traces: tuple[Trace, ...],
    meter_entries: tuple[MeterEntry, ...],
    answers: Mapping[Invocation, tuple[str | None, float]],
    blind_key: bytes,
) -> tuple[BlindRun, dict[str, str]]:
    """Seal an observed factual arm only if blinded choices reproduce training.

    This label-free assembly is for the deterministic outcome overlay, not a
    generic model reranker. The observed current Nexus choice is the per-case
    incumbent; its abstention and different choices cannot be overridden by a
    learned preference for a different incumbent. No evaluator labels are read.
    """
    pins = verify_frozen_cohort(plan, cases, approved_manifest_digest=approved_manifest_digest,
                                observed_source_sha=observed_source_sha,
                                observed_runner_sha256=observed_runner_sha256)
    expected_pin = factual_arm_pin(base_configuration_sha256, approved_training_policy_sha256)
    if not compare_digest(pins["decision-genome"], expected_pin):
        raise ValueError("factual training recipe is not pinned to the approved arm")

    run, reveal = assemble_blind_run(
        plan, cases, approved_manifest_digest=approved_manifest_digest, observed_source_sha=observed_source_sha,
        observed_runner_sha256=observed_runner_sha256, traces=traces, meter_entries=meter_entries,
        answers=answers, blind_key=blind_key,
    )
    choice = learn_factual_choice(
        cx, plan, training, training_allocations, protocol=training_protocol, incumbent=training_incumbent,
        minimum_lift_bps=minimum_lift_bps, approved_training_policy_sha256=approved_training_policy_sha256,
    )
    # Check the immutable assembled predictions, not a second read of the
    # caller's mapping. Never rewrite an answer to make the proof pass.
    predictions = {reveal[arm]: rows for arm, rows in run.predictions}
    for case, control, observed in zip(run.cases, predictions["current-nexus"],
                                       predictions["decision-genome"], strict=True):
        expected = (choice.propose(case, scope=plan.scope, incumbent=control.option)
                    if control.option is not None else None)
        if observed.option != expected:
            raise ValueError("observed factual choice does not follow verified training outcomes")
    return run, reveal
