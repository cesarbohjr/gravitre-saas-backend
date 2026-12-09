"""Provider-free bridge from Core receipt calibration to existing Nexus custody.

This module neither collects labels nor calls models. An independent observer
owns model/answer/timing/usage evidence; synthetic observer data is not uplift.
"""
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
import re

from app.services.learning_strategy_keys import parse_segment_key
from app.services.model_selector import ModelSelector
from app.services.nexus_receipt_calibration import ShadowReceiptCohort, _ids
from app.services.nexus_scoped_llm_reader import CapturedScopedLLMControl, LLMReadScope
from tests.master_qa.nexus_sales_benchmark import ARMS, BlindRun, Case, _admit
from tests.master_qa.nexus_sales_reconciliation import (
    FrozenCohort, Invocation, LatencySummary, MeterEntry, Trace, assemble_blind_run,
    canonical_digest, summarize_frozen_latency, verify_frozen_cohort,
)

_SELECTION_KEYS = {
    "model-only": "model_only", "current-nexus": "baseline", "decision-genome": "candidate",
}
# Unavailable, revoked, mismatched or replayed evidence is not a valid fallback
# inside a frozen comparison. It invalidates the comparison as before.
_SAFE_RETAIN_REASONS = frozenset({
    "insufficient_baseline_support", "insufficient_challenger_support",
    "uncertain_gain", "policy_veto", "no_concrete_model_change",
})


@dataclass(frozen=True, slots=True)
class RouteChoice:
    model: str
    reason: str


@dataclass(frozen=True, slots=True)
class OperatingLimits:
    p95_ns: int
    max_terminal_failures: int
    max_cost_micros_per_correct: int

    def valid(self, hard_limit_ns: int) -> bool:
        return (type(self.p95_ns) is int and 0 < self.p95_ns <= hard_limit_ns
                and type(self.max_terminal_failures) is int and self.max_terminal_failures >= 0
                and type(self.max_cost_micros_per_correct) is int and self.max_cost_micros_per_correct >= 0)


@dataclass(frozen=True, slots=True)
class ReceiptPolicyPin:
    policy_version: str
    department: str
    train_receipts: tuple[str, ...]
    holdout_receipts: tuple[str, ...]  # Explicit exclusion list. Labels are never passed here.
    evidence_sha256: str
    evidence_count: int
    # Independent digest for the common prompt/runtime, timeout, cache and retry configuration.
    common_runtime_sha256: str
    max_elapsed_ns: int  # Shared, preregistered per-invocation latency ceiling.
    models: tuple[tuple[str, str], ...]
    control: CapturedScopedLLMControl
    retain_baseline: tuple[str, ...] = ()  # Predeclared safe non-switch dispositions.
    operating_limits: OperatingLimits | None = None

    def arm_pins(self) -> dict[str, str]:
        named = dict(self.models)
        if (type(self.control) is not CapturedScopedLLMControl
                or not self.control.eligible(
                    self.control.org_id, self.control.scope, self.control.segment_key, self.control.captured_at,
                )
                or len(self.models) != len(ARMS) or set(named) != ARMS
                or any(type(v) is not str or not v or v.strip() != v
                       for v in (self.policy_version, self.department, *named.values()))
                or any(type(h) is not str or re.fullmatch(r"[0-9a-f]{64}", h) is None
                       for h in (self.common_runtime_sha256, self.evidence_sha256))
                or not _ids(self.train_receipts) or not _ids(self.holdout_receipts)
                or not set(self.train_receipts).isdisjoint(self.holdout_receipts)
                or type(self.max_elapsed_ns) is not int or self.max_elapsed_ns <= 0
                or type(self.evidence_count) is not int or self.evidence_count != len(self.train_receipts)
                or (self.operating_limits is not None and (
                    type(self.operating_limits) is not OperatingLimits
                    or not self.operating_limits.valid(self.max_elapsed_ns)
                ))
                or type(self.retain_baseline) is not tuple
                or any(type(r) is not str or r not in _SAFE_RETAIN_REASONS for r in self.retain_baseline)
                or len(set(self.retain_baseline)) != len(self.retain_baseline)
                or (named["decision-genome"] == named["current-nexus"]
                    and not self.retain_baseline)):
            raise ValueError("receipt-policy comparison requires a valid shadow route contract")
        return {
            key: canonical_digest({
                "domain": "gravitre.nexus-receipt-holdout-arm.v1", "arm": key,
                "model": model, "common_runtime_sha256": self.common_runtime_sha256,
                "max_elapsed_ns": self.max_elapsed_ns,
                **({"operating_limits": asdict(self.operating_limits)} if self.operating_limits else {}),
                "department": self.department, "policy_version": self.policy_version,
                **({"chronological_control_sha256": self.control.fingerprint()} if key == "current-nexus" else {}),
                **({"training_receipts": sorted(self.train_receipts),
                    "excluded_receipts": sorted(self.holdout_receipts),
                    "evidence_sha256": self.evidence_sha256, "count": self.evidence_count,
                    **({"retain_baseline": sorted(self.retain_baseline)} if self.retain_baseline else {})}
                   if key == "decision-genome" else {}),
            })
            for key, model in named.items()
        }


async def select_frozen_receipt_routes(
    selector: ModelSelector, plan: FrozenCohort, cases: tuple[Case, ...], pin: ReceiptPolicyPin, *,
    approved_manifest_digest: str, observed_source_sha: str, observed_runner_sha256: str,
) -> dict[Invocation, RouteChoice]:
    """Observe real selector choices without answers, labels, model calls or writes."""
    pins = verify_frozen_cohort(plan, cases, approved_manifest_digest=approved_manifest_digest,
                                observed_source_sha=observed_source_sha,
                                observed_runner_sha256=observed_runner_sha256)
    _admit(cases, frozenset(plan.training_entities), plan.training_closed_at)
    if (plan.scope.environment != "synthetic" or pins != pin.arm_pins()
            or not set(pin.train_receipts) <= set(plan.training_source_refs)
            or not set(pin.holdout_receipts).isdisjoint(plan.training_source_refs)):
        raise ValueError("receipt policy or source inventory differs from the approved manifest")
    scope = LLMReadScope(plan.scope.environment_id, plan.scope.environment, pin.policy_version)
    classification = {"intent": "objective_review", "risk_level": "low", "department": pin.department}
    segment_key = parse_segment_key(classification)
    if not pin.control.eligible(plan.scope.org_id, scope, segment_key, plan.training_closed_at):
        raise ValueError("control snapshot differs from the approved scope or follows the training cutoff")
    models = dict(pin.models)
    selections = {}
    for case in cases:
        cohort = ShadowReceiptCohort(plan.training_closed_at, case.decision_at,
                                     pin.train_receipts, pin.holdout_receipts, pin.control)
        observed = await selector.review_scoped_llm_receipts(plan.scope.org_id, classification, scope, cohort)
        if observed["evidence_sha256"] != pin.evidence_sha256 or observed["observations"] != pin.evidence_count:
            raise ValueError("observed receipt evidence differs from the frozen comparison")
        for arm, key in _SELECTION_KEYS.items():
            choice = RouteChoice(observed[key]["llm_model"],
                                 observed["reason"] if arm == "decision-genome" else "control")
            if not _route_is_pinned(choice, arm, models, pin.retain_baseline):
                raise ValueError("observed model or disposition differs from the frozen comparison")
            selections[Invocation(plan.run_id, plan.scope, case.case_id, arm)] = choice
    return selections



def _route_is_pinned(choice: RouteChoice, arm: str, models: Mapping[str, str], retain: tuple[str, ...]) -> bool:
    if type(choice) is not RouteChoice:
        return False
    if arm != "decision-genome":
        return choice == RouteChoice(models[arm], "control")
    if choice.reason == "qualified_shadow_preference":
        return choice.model == models[arm] and choice.model != models["current-nexus"]
    return choice.reason in retain and choice.model == models["current-nexus"]

def validate_receipt_routes(
    plan: FrozenCohort, cases: tuple[Case, ...], pin: ReceiptPolicyPin, selections: Mapping[Invocation, RouteChoice],
) -> dict[Invocation, RouteChoice]:
    """Copy and validate the whole route plan before spending any attempts."""
    if plan.scope.environment != "synthetic" or dict(plan.arm_pins) != pin.arm_pins():
        raise ValueError("receipt policy differs from the approved manifest")
    named = dict(pin.models)
    required = {Invocation(plan.run_id, plan.scope, case.case_id, arm)
                for case in cases for arm in named}
    frozen = dict(selections)
    if (set(frozen) != required
            or any(not _route_is_pinned(c, k.arm, named, pin.retain_baseline) for k, c in frozen.items())):
        raise ValueError("model attempt route missing, unpinned or substituted")
    return frozen


def assemble_receipt_holdout(
    plan: FrozenCohort, cases: tuple[Case, ...], pin: ReceiptPolicyPin, *,
    approved_manifest_digest: str, observed_source_sha: str, observed_runner_sha256: str,
    selections: Mapping[Invocation, RouteChoice], attempt_models: Mapping[str, str],
    attempt_outcomes: Mapping[str, str],
    traces: tuple[Trace, ...], meter_entries: tuple[MeterEntry, ...],
    answers: Mapping[Invocation, tuple[str | None, float]], blind_key: bytes,
    request_fingerprints: Mapping[str, str] | None = None,
) -> tuple[BlindRun, dict[str, str], dict[str, LatencySummary]]:
    """Seal exact model attempts and timing into the existing pre-label commitment."""
    selections = validate_receipt_routes(plan, cases, pin, selections)
    if (set(attempt_models) != {attempt for trace in traces for attempt in trace.observed_attempt_ids} or
            any(not trace.observed_attempt_ids or trace.invocation not in selections or
                any(attempt_models[attempt] != selections[trace.invocation].model
                    for attempt in trace.observed_attempt_ids)
                for trace in traces)):
        raise ValueError("model attempt missing, unpinned or substituted")
    if set(attempt_outcomes) != set(attempt_models):
        raise ValueError("attempt outcomes must cover every observed attempt")
    for trace in traces:
        # A retry is possible only after a retryable failure. An exhausted
        # retry may be terminal, but an unsuccessful terminal attempt cannot
        # produce a model answer. Unanswered successful calls can still abstain.
        *prior, final = (attempt_outcomes[a] for a in trace.observed_attempt_ids)
        if (any(status != "retryable_failure" for status in prior)
                or final not in {"completed", "terminal_failure", "retryable_failure"}
                or (final != "completed" and answers.get(trace.invocation) != (None, 0))):
            raise ValueError("invalid attempt outcome sequence or answer after failure")
    if request_fingerprints is not None:
        if set(request_fingerprints) != set(attempt_models) or any(
            type(h) is not str or re.fullmatch(r"[0-9a-f]{64}", h) is None
            for h in request_fingerprints.values()
        ):
            raise ValueError("invalid wire request fingerprints")
        by_case: dict[str, set[str]] = {}
        for trace in traces:
            by_case.setdefault(trace.invocation.case_id, set()).update(
                request_fingerprints[attempt] for attempt in trace.observed_attempt_ids
            )
        if any(len(hashes) != 1 for hashes in by_case.values()):
            raise ValueError("wire inputs or settings differ across arms or retries")
    evidence_args = dict(approved_manifest_digest=approved_manifest_digest, observed_source_sha=observed_source_sha,
                         observed_runner_sha256=observed_runner_sha256, traces=traces,
                         meter_entries=meter_entries, blind_key=blind_key)
    run, reveal = assemble_blind_run(plan, cases, answers=answers, **evidence_args)
    latency = summarize_frozen_latency(plan, cases, **evidence_args)
    if any(trace.elapsed_ns > pin.max_elapsed_ns for trace in traces):
        raise ValueError("whole-arm timing exceeds the common budget")
    evidence = canonical_digest({
        "domain": "gravitre.nexus-receipt-holdout-observer.v1",
        "manifest": approved_manifest_digest,
        "traces": [asdict(t) for t in sorted(traces, key=lambda row: (row.invocation.case_id, row.invocation.arm))],
        "meter": [asdict(m) for m in sorted(meter_entries, key=lambda row: row.attempt_id)],
        "attempt_models": dict(attempt_models),
        "attempt_outcomes": dict(attempt_outcomes),
        **({"request_fingerprints": dict(request_fingerprints)} if request_fingerprints is not None else {}),
        "routes": [{"invocation": asdict(key), **asdict(selections[key])}
                   for key in sorted(selections, key=lambda x: (x.case_id, x.arm))],
    })
    return replace(run, execution_evidence_sha256=evidence), reveal, latency
