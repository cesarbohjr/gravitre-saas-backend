from dataclasses import asdict, replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.config import Settings
from app.services.model_selector import ModelSelector
from app.services.nexus_scoped_llm_reader import CapturedScopedLLMControl
from tests.master_qa.nexus_receipt_holdout import (
    OperatingLimits, ReceiptPolicyPin, RouteChoice, assemble_receipt_holdout, select_frozen_receipt_routes,
)
from tests.master_qa.nexus_sales_benchmark import ARMS
from tests.master_qa.nexus_sales_custody import Custodian, CustodyReceipt, quantify_custodied_run
from tests.master_qa.nexus_sales_reconciliation import (
    Invocation, MeterEntry, Trace, canonical_digest, committed_blind_digest, labels_digest, observed_answer_digest,
)
from tests.master_qa.test_nexus_sales_benchmark import LABELS
from tests.master_qa.test_nexus_sales_reconciliation import CASES, PLAN
from tests.services.test_nexus_receipt_calibration import ENV, ORG, SEGMENT, SCOPE, cohort, evidence


def frozen_control(**changes):
    return replace(CapturedScopedLLMControl(ORG, SCOPE, SEGMENT, PLAN.training_closed_at, ()), **changes)


@pytest_asyncio.fixture
async def comparison(monkeypatch):
    selector = ModelSelector(Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                                      domain_adaptive_learning_enabled=False))
    selector._router = SimpleNamespace(route_for_sensitivity=lambda *_: "standard-model",
                                       resolve_scoped_llm_tier=lambda _: "reasoning-model")
    mutable = AsyncMock(side_effect=AssertionError("historical holdout touched live state"))
    monkeypatch.setattr(selector, "select_scoped_llm_with_decision", mutable)
    rows = evidence()
    rpc = Mock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data=rows)))
    monkeypatch.setattr("app.services.model_selector.get_supabase_client", lambda *_: SimpleNamespace(rpc=rpc))
    frozen = replace(cohort(), cutoff=PLAN.training_closed_at, decision_at=CASES[0].decision_at,
                     control=frozen_control())
    scope = replace(PLAN.scope, org_id=ORG, environment_id=ENV, environment="synthetic")
    from app.services.nexus_scoped_llm_reader import LLMReadScope
    observed = await selector.review_scoped_llm_receipts(
        scope.org_id, {"department": "sales", "intent": "objective_review", "risk_level": "low"},
        LLMReadScope(ENV, "synthetic", "v2"), frozen,
    )
    pin = ReceiptPolicyPin("v2", "sales", frozen.train, frozen.holdout, observed["evidence_sha256"],
                           observed["observations"], "1" * 64, 20_000_000,
                           (("model-only", "standard-model"), ("current-nexus", "standard-model"),
                            ("decision-genome", "reasoning-model")), frozen.control)
    plan = replace(PLAN, scope=scope, training_source_refs=(*PLAN.training_source_refs, *pin.train_receipts),
                   arm_pins=tuple(sorted(pin.arm_pins().items())))
    identity = dict(approved_manifest_digest=canonical_digest(asdict(plan)), observed_source_sha=plan.source_sha,
                    observed_runner_sha256=plan.runner_sha256)
    return selector, plan, pin, identity, rpc, rows


def _observed(plan, choices):
    traces, meter, answers, attempt_models, attempt_outcomes = [], [], {}, {}, {}
    for index, (invocation, choice) in enumerate(choices.items()):
        attempts = (f"{index}-first", f"{index}-retry") if index == 0 else (f"{index}-first",)
        case = next(c for c in CASES if c.case_id == invocation.case_id)
        # Synthetic fixtures deliberately supply the same answer to all arms.
        answer = (case.allowed_options[0], 0.7)
        pin = dict(plan.arm_pins)[invocation.arm]
        traces.append(Trace(invocation, pin, attempts, True, (index + 1) * 1_000_000,
                            observed_answer_digest(invocation, pin, answer)))
        for attempt in attempts:
            meter.append(MeterEntry(invocation, attempt, f"meter-{attempt}", 20, 3))
            attempt_models[attempt] = choice.model
            attempt_outcomes[attempt] = "completed" if attempt == attempts[-1] else "retryable_failure"
        answers[invocation] = answer
    return dict(selections=choices, attempt_models=attempt_models, attempt_outcomes=attempt_outcomes, traces=tuple(traces),
                meter_entries=tuple(meter), answers=answers, blind_key=b"synthetic-custody-test-only")


def _signed(plan, run, identity, *, labels=LABELS):
    keys = tuple(Ed25519PrivateKey.generate() for _ in range(3))
    custodians = tuple(Custodian(f"qa-role-{i}", k.public_key().public_bytes_raw()) for i, k in enumerate(keys))
    t = max(label.observed_at for label in labels) + timedelta(minutes=1)
    manifest = identity["approved_manifest_digest"]

    def sign(i, purpose, subject, predecessor=None, started=None):
        receipt = CustodyReceipt(purpose, custodians[i].identity, manifest, subject, predecessor,
                                 t + timedelta(minutes=2 * i), started, b"")
        return replace(receipt, signature=keys[i].sign(receipt.payload()))

    a = sign(0, "approve", manifest)
    e = sign(1, "commit", committed_blind_digest(run), a.receipt_id(), t + timedelta(minutes=1))
    z = sign(2, "release", labels_digest(labels), e.receipt_id())
    return dict(trusted_custodians=custodians, approval=a, execution=e, release=z)


@pytest.mark.asyncio
async def test_actual_receipt_selector_joins_independent_prelabel_custody(comparison):
    selector, plan, pin, identity, rpc, _ = comparison
    choices = await select_frozen_receipt_routes(selector, plan, CASES, pin, **identity)
    assert choices == {Invocation(plan.run_id, plan.scope, c.case_id, arm): RouteChoice(
                           model, "qualified_shadow_preference" if arm == "decision-genome" else "control",
                       ) for c in CASES for arm, model in pin.models}
    assert rpc.call_count == 1 + len(CASES)
    selector.select_scoped_llm_with_decision.assert_not_awaited()
    assert rpc.call_args.args[1]["p_holdout"] == sorted(pin.holdout_receipts)
    observed = _observed(plan, choices)
    run, reveal, latency = assemble_receipt_holdout(plan, CASES, pin, **identity, **observed)
    assert set(reveal.values()) == ARMS
    assert all(v.count == len(CASES) and 0 < v.p50_ns <= v.p95_ns for v in latency.values())
    signed = _signed(plan, run, identity)
    verdict = quantify_custodied_run(plan, run, LABELS, **signed)
    assert len(verdict) == 3 and all(item.accuracy_delta == 0 for item in verdict.values())

    # Timing or billing changes after the observer signs cannot be attached to
    # the original answer commitment, even if answers and all sums are unchanged.
    traces = observed["traces"]
    entries = observed["meter_entries"]
    for altered in (
        {"traces": (replace(traces[0], elapsed_ns=traces[0].elapsed_ns + 1), *traces[1:])},
        {"meter_entries": (replace(entries[0], receipt_id="different-meter-proof"), *entries[1:])},
    ):
        rewritten, _, _ = assemble_receipt_holdout(plan, CASES, pin, **identity, **(observed | altered))
        assert rewritten.predictions == run.predictions
        with pytest.raises(ValueError, match="not bound"):
            quantify_custodied_run(plan, rewritten, LABELS, **signed)


@pytest.mark.asyncio
@pytest.mark.parametrize("drift", ["counts", "same_counts_new_snapshot", "unavailable", "pin", "missing_inventory",
                                   "holdout_in_inventory"])
async def test_receipt_drift_cannot_silently_create_a_control_only_arm(comparison, drift):
    selector, plan, pin, identity, rpc, rows = comparison
    if drift == "counts":
        rows["counts"][1].update(wins=6, losses=24)  # Same count and winning model, different evidence.
    elif drift == "same_counts_new_snapshot":
        rows["receipt_observations_sha256"] = "b" * 64
    elif drift == "unavailable":
        rpc.return_value = SimpleNamespace(execute=lambda: SimpleNamespace(data=None))
    elif drift == "pin":
        pin = replace(pin, policy_version="different")
    elif drift == "missing_inventory":
        plan = replace(plan, training_source_refs=PLAN.training_source_refs)
        identity["approved_manifest_digest"] = canonical_digest(asdict(plan))
    elif drift == "holdout_in_inventory":
        plan = replace(plan, training_source_refs=(*plan.training_source_refs, pin.holdout_receipts[0]))
        identity["approved_manifest_digest"] = canonical_digest(asdict(plan))
    with pytest.raises(ValueError, match="differs"):
        await select_frozen_receipt_routes(selector, plan, CASES, pin, **identity)
    if drift in ("pin", "missing_inventory", "holdout_in_inventory"):
        assert rpc.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("drift", ["after_cutoff", "foreign_scope", "replaced_snapshot"])
async def test_control_snapshot_is_pinned_and_must_precede_holdout(comparison, drift):
    selector, plan, pin, identity, rpc, _ = comparison
    old_pins = plan.arm_pins
    if drift == "after_cutoff":
        control = frozen_control(captured_at=plan.training_closed_at + timedelta(microseconds=1))
    elif drift == "foreign_scope":
        control = frozen_control(org_id=ENV)
    else:
        control = frozen_control(rows=(("llm:fast", 1, 2, 1.0),))
    pin = replace(pin, control=control)
    if drift != "replaced_snapshot":
        plan = replace(plan, arm_pins=tuple(sorted(pin.arm_pins().items())))
        identity["approved_manifest_digest"] = canonical_digest(asdict(plan))
        assert old_pins != plan.arm_pins
    with pytest.raises(ValueError, match="differs"):
        await select_frozen_receipt_routes(selector, plan, CASES, pin, **identity)
    assert rpc.call_count == 1
    selector.select_scoped_llm_with_decision.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["alias", "missing", "overbudget", "untimed", "late"])
async def test_observer_rejects_wrong_model_or_incomplete_matched_run(comparison, change):
    selector, plan, pin, identity, _, _ = comparison
    choices = await select_frozen_receipt_routes(selector, plan, CASES, pin, **identity)
    observed = _observed(plan, choices)
    if change == "alias":
        first = next(iter(observed["attempt_models"]))
        observed["attempt_models"][first] = "fallback-model"
    elif change == "missing":
        observed["attempt_models"].pop(next(iter(observed["attempt_models"])))
    elif change == "overbudget":
        first, *rest = observed["meter_entries"]
        observed["meter_entries"] = (replace(first, cost_micros=11), *rest)
    elif change in ("untimed", "late"):
        first, *rest = observed["traces"]
        observed["traces"] = (replace(first, elapsed_ns=None if change == "untimed" else pin.max_elapsed_ns + 1), *rest)
    with pytest.raises(ValueError, match="attempt|budget|timing"):
        assemble_receipt_holdout(plan, CASES, pin, **identity, **observed)


@pytest.mark.asyncio
async def test_same_concrete_model_is_retained_only_under_the_signed_policy(comparison):
    selector, plan, pin, identity, _, _ = comparison
    selector._router.resolve_scoped_llm_tier = lambda _: "standard-model"
    with pytest.raises(ValueError, match="disposition"):
        await select_frozen_receipt_routes(selector, plan, CASES, pin, **identity)
    pin = replace(pin, retain_baseline=("no_concrete_model_change", "policy_veto"))
    plan = replace(plan, arm_pins=tuple(sorted(pin.arm_pins().items())))
    identity["approved_manifest_digest"] = canonical_digest(asdict(plan))
    choices = await select_frozen_receipt_routes(selector, plan, CASES, pin, **identity)
    assert {choice for k, choice in choices.items() if k.arm == "decision-genome"} == {
        RouteChoice("standard-model", "no_concrete_model_change")}
    observed = _observed(plan, choices)
    run, _, _ = assemble_receipt_holdout(plan, CASES, pin, **identity, **observed)
    signed = _signed(plan, run, identity)
    # Identical models, billing, timing and answers still cannot hide a change
    # to the frozen reason the candidate stayed on its control.
    altered = {key: replace(choice, reason="policy_veto") if key.arm == "decision-genome" else choice
               for key, choice in choices.items()}
    changed, _, _ = assemble_receipt_holdout(plan, CASES, pin, **identity, **(observed | {"selections": altered}))
    assert changed.predictions == run.predictions
    with pytest.raises(ValueError, match="not bound"):
        quantify_custodied_run(plan, changed, LABELS, **signed)


@pytest.mark.asyncio
async def test_route_impact_reports_all_cases_after_signed_label_release(comparison):
    from tests.master_qa.nexus_receipt_holdout_report import adjudicate_receipt_routes

    selector, plan, pin, identity, _, _ = comparison
    pin = replace(pin, retain_baseline=("policy_veto",))
    plan = replace(plan, arm_pins=tuple(sorted(pin.arm_pins().items())))
    identity["approved_manifest_digest"] = canonical_digest(asdict(plan))
    original = selector.review_scoped_llm_receipts

    async def review(org, task, scope, frozen):
        result = await original(org, task, scope, frozen)
        if frozen.decision_at == CASES[0].decision_at:
            return {**result, "candidate": result["baseline"], "reason": "policy_veto"}
        return result

    selector.review_scoped_llm_receipts = review
    choices = await select_frozen_receipt_routes(selector, plan, CASES, pin, **identity)
    source = _observed(plan, choices)
    answers = source["answers"]
    for key in answers:
        label = next(label for label in LABELS if label.case_id == key.case_id)
        answers[key] = ((label.correct_options[0], 0.8) if key.arm == "decision-genome" else (None, 0))
    source["traces"] = tuple(replace(trace, answer_sha256=observed_answer_digest(
        trace.invocation, trace.arm_pin, answers[trace.invocation],
    )) for trace in source["traces"])
    run, _, _ = assemble_receipt_holdout(plan, CASES, pin, **identity, **source)
    signed = _signed(plan, run, identity)
    result = adjudicate_receipt_routes(plan, CASES, pin, LABELS, **identity, **source, **signed)
    assert result.operating_limits_met is None
    for comparison_row in result.comparisons:
        assert comparison_row.cases == sum(row.cases for row in comparison_row.breakdown) == len(CASES)
        assert comparison_row.improved == len(CASES) and comparison_row.regressed == comparison_row.tied == 0
        assert {row.disposition: row.improved for row in comparison_row.breakdown} == {
            "policy_fallback": 1, "switched": 1, "same_model": 0,
        }
    from fractions import Fraction

    # Two perfect wins are not strong evidence; preserve the direction and
    # use the weaker matched comparison when both controls must be beaten.
    assert result.paired_both_baselines_p == Fraction(1, 4)
    first, second = result.comparisons
    assert first.paired_accuracy_delta == 1
    worse = replace(second, improved=0, regressed=1, tied=1)
    assert worse.paired_accuracy_delta == Fraction(-1, 2)
    assert replace(result, comparisons=(first, worse)).paired_both_baselines_p == 1
    assert replace(first, improved=0, tied=2).paired_improvement_p == 1
    # Nothing can be reported about impact when independent release is invalid.
    malicious = dict(signed, release=replace(signed["release"], signature=b"x" * 64))
    with pytest.raises(ValueError, match="signature"):
        adjudicate_receipt_routes(plan, CASES, pin, LABELS, **identity, **source, **malicious)


@pytest.mark.asyncio
@pytest.mark.parametrize("condition", ["missing", "retry_after_success", "failed_answer", "signed_failed_abstention"])
async def test_attempt_reliability_is_accounted_for_in_the_signed_run(comparison, condition):
    selector, plan, pin, identity, _, _ = comparison
    choices = await select_frozen_receipt_routes(selector, plan, CASES, pin, **identity)
    observed = _observed(plan, choices)
    first, *rest = observed["traces"]
    beginning, final = first.observed_attempt_ids
    observations = observed["attempt_outcomes"]
    if condition == "missing":
        observations.pop(beginning)
    elif condition == "retry_after_success":
        observations[beginning] = "completed"
    elif condition == "failed_answer":
        observations[final] = "terminal_failure"
    else:
        observed["answers"][first.invocation] = (None, 0)
        observed["traces"] = (replace(first, answer_sha256=observed_answer_digest(
            first.invocation, first.arm_pin, (None, 0),
        )), *rest)
        run, _, _ = assemble_receipt_holdout(plan, CASES, pin, **identity, **observed)
        signed = _signed(plan, run, identity)
        observations[final] = "terminal_failure"
        changed, _, _ = assemble_receipt_holdout(plan, CASES, pin, **identity, **observed)
        assert changed.predictions == run.predictions
        with pytest.raises(ValueError, match="not bound"):
            quantify_custodied_run(plan, changed, LABELS, **signed)
        return
    with pytest.raises(ValueError, match="attempt outcome"):
        assemble_receipt_holdout(plan, CASES, pin, **identity, **observed)


@pytest.mark.asyncio
async def test_frozen_operating_limits_use_total_cost_and_do_not_imply_quality_lift(comparison):
    from tests.master_qa.nexus_receipt_holdout_report import adjudicate_receipt_routes

    selector, plan, pin, identity, _, _ = comparison
    pin = replace(pin, operating_limits=OperatingLimits(20_000_000, 0, 2))
    plan = replace(plan, arm_pins=tuple(sorted(pin.arm_pins().items())))
    identity["approved_manifest_digest"] = canonical_digest(asdict(plan))
    choices = await select_frozen_receipt_routes(selector, plan, CASES, pin, **identity)
    evidence = _observed(plan, choices)
    run, _, _ = assemble_receipt_holdout(plan, CASES, pin, **identity, **evidence)
    signed = _signed(plan, run, identity)
    report = adjudicate_receipt_routes(plan, CASES, pin, LABELS, **identity, **evidence, **signed)
    assert report.operating_limits_met is False  # Each attempt costs 3, even if correct.
    for row in report.comparisons:
        assert row.tied == len(CASES) and row.improved == row.regressed == 0
    assert sum(arm.retries for arm in report.arms) == 1
    assert sum(arm.tokens for arm in report.arms) == 20 * len(evidence["meter_entries"])
    assert all(arm.latency.p50_ns <= arm.latency.p95_ns <= arm.latency.p99_ns for arm in report.arms)
    retuned = replace(pin, operating_limits=OperatingLimits(20_000_000, 1, 100))
    with pytest.raises(ValueError, match="approved manifest"):
        adjudicate_receipt_routes(plan, CASES, retuned, LABELS, **identity, **evidence, **signed)
