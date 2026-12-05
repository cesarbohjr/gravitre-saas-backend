from dataclasses import asdict, replace
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tests.master_qa.nexus_sales_benchmark import ARMS, Label
from tests.master_qa.nexus_sales_custody import Custodian, CustodyReceipt
from tests.master_qa.nexus_sales_reconciliation import (
    Invocation, MeterEntry, Trace, assemble_blind_run, canonical_digest, cases_digest,
    committed_blind_digest, labels_digest, observed_answer_digest,
)
from tests.master_qa.nexus_sales_uplift import QualityThresholds, adjudicate_custodied_uplift
from tests.master_qa.test_nexus_sales_benchmark import CASE
from tests.master_qa.test_nexus_sales_reconciliation import PLAN


def _fixture(*, n=12, model_ties=False, genome_loses=False):
    cases = tuple(replace(CASE, case_id=f"c-{i}", entity_key=f"e-{i}",
                          facts=(replace(CASE.facts[0], source_ref=f"fact-{i}"),))
                  for i in range(n))
    observed = CASE.decision_at + timedelta(days=1)
    labels = tuple(Label(c.case_id, f"outcome-{i}", PLAN.independent_verifiers[0], observed, ("qualify",))
                   for i, c in enumerate(cases))
    thresholds = QualityThresholds(12, 250, 500)
    rubric = "a" * 64
    plan = replace(PLAN, inputs_sha256=cases_digest(cases), labels_sha256=labels_digest(labels),
                   rubric_sha256=thresholds.digest(rubric))
    approved = canonical_digest(asdict(plan))
    args = dict(observed_source_sha=plan.source_sha, observed_runner_sha256=plan.runner_sha256,
                traces=[], meter_entries=[], answers={}, blind_key=b"synthetic-only-blind-key")
    pins = dict(plan.arm_pins)
    for case in cases:
        for arm in sorted(ARMS):
            invocation = Invocation(plan.run_id, plan.scope, case.case_id, arm)
            correct = (arm == "decision-genome" and not genome_loses) or (arm == "model-only" and model_ties)
            answer = ("qualify", 1.0) if correct else (None, 0.0)
            args["answers"][invocation] = answer
            attempts = ()
            if arm == "model-only":
                attempt = f"{case.case_id}-model-only-attempt"
                attempts = (attempt,)
                args["meter_entries"].append(MeterEntry(invocation, attempt, f"receipt-{attempt}", 10, 1))
            args["traces"].append(Trace(
                invocation, pins[arm], attempts, True,
                answer_sha256=observed_answer_digest(invocation, pins[arm], answer),
            ))
    args["traces"] = tuple(args["traces"])
    args["meter_entries"] = tuple(args["meter_entries"])
    run, _ = assemble_blind_run(plan, cases, approved_manifest_digest=approved, **args)
    keys = [Ed25519PrivateKey.generate() for _ in range(3)]
    identities = tuple(Custodian(f"fixture-role-{i}", key.public_key().public_bytes_raw())
                       for i, key in enumerate(keys))
    a_time = observed + timedelta(seconds=1)
    def sign(i, purpose, subject, predecessor=None, started=None):
        unsigned = CustodyReceipt(purpose, identities[i].identity, approved, subject, predecessor,
                                  a_time + timedelta(seconds=2*i), started, b"")
        return replace(unsigned, signature=keys[i].sign(unsigned.payload()))
    approval = sign(0, "approve", approved)
    execution = sign(1, "commit", committed_blind_digest(run), approval.receipt_id(),
                     a_time + timedelta(seconds=1))
    release = sign(2, "release", labels_digest(labels), execution.receipt_id())
    return dict(**args, plan=plan, cases=cases, labels=labels, thresholds=thresholds,
                label_rubric_sha256=rubric, trusted_custodians=identities,
                approval=approval, execution=execution, release=release)


@pytest.mark.parametrize(("settings", "expected"), [
    ({}, True), ({"n": 2}, False), ({"model_ties": True}, False),
    ({"model_ties": True, "genome_loses": True}, False),
])
def test_requires_adjusted_positive_lift_over_both_baselines(settings, expected):
    report = adjudicate_custodied_uplift(**_fixture(**settings))
    assert report.meets_decision_quality_gate is expected
    assert tuple(c.baseline for c in report.comparisons) == ("current-nexus", "model-only")
    if settings.get("genome_loses"):
        assert report.comparisons[1].accuracy_lift == -1


@pytest.mark.parametrize(("field", "value", "match"), [
    ("blind_key", b"different-opaque-arm-key", "custody receipt"),
    ("label_rubric_sha256", "b" * 64, "frozen rubric"),
    ("thresholds", QualityThresholds(2, 1, 500), "frozen rubric"),
    ("traces", (), "cover every arm and case"),
])
def test_rejects_changed_evidence_or_post_hoc_thresholds(field, value, match):
    with pytest.raises(ValueError, match=match):
        adjudicate_custodied_uplift(**(_fixture() | {field: value}))


def test_missing_model_only_control_is_not_counted_as_a_loss():
    args = _fixture()
    missing = next(t for t in args["traces"] if t.invocation.arm == "model-only")
    args["traces"] = tuple(replace(t, observed_attempt_ids=()) if t == missing else t
                           for t in args["traces"])
    args["meter_entries"] = tuple(m for m in args["meter_entries"] if m.invocation != missing.invocation)
    with pytest.raises(ValueError, match="baseline did not attempt"):
        adjudicate_custodied_uplift(**args)
