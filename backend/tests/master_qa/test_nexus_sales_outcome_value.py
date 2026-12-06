from dataclasses import asdict, replace
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace
from unittest.mock import Mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from tests.master_qa import nexus_sales_outcome_value as module
from tests.master_qa.nexus_sales_benchmark import ARMS, Label
from tests.master_qa.nexus_sales_custody import Custodian, CustodyReceipt

from tests.master_qa.nexus_sales_reconciliation import (
    assemble_blind_run, canonical_digest, cases_digest, committed_blind_digest, labels_digest,
    Invocation, Trace, observed_answer_digest,
)
from tests.master_qa.test_nexus_sales_benchmark import CASE, CUTOFF
from tests.master_qa.test_nexus_sales_reconciliation import PLAN


def fixture(*, change=None, abstain=False, sparse=False, history=None, choice=None,
            entity_prefix="unseen", factual=None, control_abstains=False):
    cases = tuple(replace(CASE, case_id=f"later-{i}", entity_key=f"crm:contact:{entity_prefix}-{i}", facts=(
        replace(CASE.facts[0], source_ref=f"fact-later-{i}"),
    )) for i in range(6))
    measured_at = CASE.decision_at + timedelta(days=1)
    rows = tuple(module.LoggedAllocation(
        PLAN.scope, case.case_id, case.entity_key, f"decision-{entity_prefix}-{i}", "qualify" if i % 2 == 0 else "defer",
        CUTOFF + timedelta(hours=12), CUTOFF + timedelta(hours=13),
        (("qualify", 5000), ("defer", 5000)), f"write-{entity_prefix}-{i}", f"measurement-{entity_prefix}-{i}",
    ) for i, case in enumerate(cases))
    if change:
        rows = (change(rows[0]), *rows[1:])
    # The independent labels deliberately score both actions as reasonable;
    # independently measured improvement is a different endpoint.
    labels = tuple(Label(c.case_id, f"label-{i}", PLAN.independent_verifiers[0], measured_at,
                         c.allowed_options) for i, c in enumerate(cases))
    protocol = module.OutcomeValueProtocol(module.allocations_digest(rows), "qualified_leads", 1_000_000, 2000, 2)
    rubric = "a" * 64
    plan = replace(PLAN, rubric_sha256=protocol.rubric_digest(rubric), inputs_sha256=cases_digest(cases),
                   labels_sha256=labels_digest(labels))
    if history:
        plan = replace(plan, training_entities=history.training_entities, training_source_refs=history.training_source_refs)
    if factual:
        plan = replace(plan, arm_pins=tuple(
            (arm, module.factual_arm_pin(factual["base_configuration_sha256"],
                                        factual["approved_training_policy_sha256"]) if arm == "decision-genome" else pin)
            for arm, pin in plan.arm_pins
        ))
    manifest = canonical_digest(asdict(plan))
    traces, answers = [], {}
    for arm in sorted(ARMS):
        for i, case in enumerate(cases):
            option = "qualify" if arm == "decision-genome" or (sparse and i == 5) else "defer"
            if choice and arm == "decision-genome":
                option = choice(case)
            if sparse and arm == "decision-genome":
                option = "defer" if i % 2 == 0 else "qualify"
            if abstain and arm == "decision-genome" and not i:
                option = None
            if control_abstains and i == 0 and arm == "current-nexus":
                option = None
            invocation = Invocation(plan.run_id, plan.scope, case.case_id, arm)
            answer = (option, 1.0 if option else 0.0)
            answers[invocation] = answer
            pin = dict(plan.arm_pins)[arm]
            traces.append(Trace(invocation, pin, (), True, answer_sha256=observed_answer_digest(invocation, pin, answer)))
    seal_args = dict(approved_manifest_digest=manifest, observed_source_sha=plan.source_sha,
                     observed_runner_sha256=plan.runner_sha256, traces=tuple(traces), meter_entries=(),
                     answers=answers, blind_key=b"factual-outcome-fixture-only")
    if factual:
        run, reveal = module.assemble_factual_blind_run(plan=plan, cases=cases, **seal_args, **factual)
    else:
        run, reveal = assemble_blind_run(plan, cases, **seal_args)
    keys = [Ed25519PrivateKey.generate() for _ in range(3)]
    custodians = tuple(Custodian(f"role-{i}", key.public_key().public_bytes_raw()) for i, key in enumerate(keys))
    def sign(i, purpose, subject, predecessor=None, started=None):
        item = CustodyReceipt(purpose, custodians[i].identity, manifest, subject, predecessor,
                              measured_at + timedelta(seconds=2*i), started, b"")
        return replace(item, signature=keys[i].sign(item.payload()))
    approval = sign(0, "approve", manifest)
    execution = sign(1, "commit", committed_blind_digest(run), approval.receipt_id(),
                     measured_at + timedelta(seconds=1))
    release = sign(2, "release", labels_digest(labels), execution.receipt_id())
    args = dict(plan=plan, run=run, labels=labels, allocations=rows, protocol=protocol,
                blinded_rubric_sha256=rubric, trusted_custodians=custodians,
                approval=approval, execution=execution, release=release)
    assert set(reveal.values()) == ARMS
    return args, reveal


def recorder(args, *, positive_action="qualify"):
    rows = {row.receipt_id: row for row in args["allocations"]}
    def execute(query, params):
        if "lock_nexus_learning_eligibility" in query:
            return SimpleNamespace(fetchone=lambda: (args["release"].signed_at + timedelta(days=1),))
        row = next((rows[p] for p in params if p in rows), None)
        if row is None:
            raise AssertionError("subject outside exact case")
        case = next(c for c in args["run"].cases if c.case_id == row.case_id)
        if "nexus_pending_verified_receipt_evidence" in query:
            # Record-outcome fields are produced by the independent fixture,
            # never by the recommendation, the labels, or a caller's reward.
            measured_at = case.decision_at + timedelta(hours=1)
            assert params[:2] == (row.scope.org_id, row.scope.environment_id)
            assert params[3:5] == (row.measured_id, row.decision_id)
            values = ("crm", "contact", case.entity_key.split(":")[-1], "qualified_leads", measured_at,
                      measured_at + timedelta(seconds=1), Decimal(0), Decimal(row.action_key == positive_action))
            # The isolated synthetic case identifiers must exactly match the normalized reader output.
            return SimpleNamespace(fetchone=lambda: values)
        assert params == (row.scope.org_id, row.scope.environment_id, row.scope.environment, row.receipt_id, row.decision_id)
        return SimpleNamespace(fetchall=lambda: [(row.action_key, case.decision_at + timedelta(minutes=1))])
    return Mock(autocommit=False, execute=Mock(side_effect=execute))


def test_same_blinded_labels_can_hide_a_factual_difference():
    args, reveal = fixture()
    report = module.evaluate_factual_outcome_value(recorder(args), **args)
    estimates = {reveal[blind]: value for blind, value in report.items()}
    assert set(estimates) == ARMS
    assert estimates["decision-genome"].probability_of_improvement == 1
    assert all(estimates[a].probability_of_improvement == 0 for a in ("model-only", "current-nexus"))
    assert all(v.cases == 6 and v.action_matches == 3 and v.effective_sample_size == Fraction(3)
               for v in estimates.values())


@pytest.mark.parametrize("change", [
    lambda row: replace(row, recorded_at=CASE.decision_at + timedelta(seconds=1)),
    lambda row: replace(row, scope=replace(row.scope, environment_id="other")),
    lambda row: replace(row, distribution_bps=(("qualify", 9000), ("defer", 1000))),
    lambda row: replace(row, distribution_bps=(("qualify", 10000),)),
    lambda row: replace(row, receipt_id="crm:historical-only"),
    lambda row: replace(row, measured_id="measurement-unseen-1"),
])
def test_rejects_late_cross_scope_unsupported_or_reused_allocations(change):
    args, _ = fixture(change=change)
    cx = recorder(args)
    with pytest.raises(ValueError, match="allocation"):
        module.evaluate_factual_outcome_value(cx, **args)
    cx.execute.assert_not_called()


def test_no_overlap_or_unmeasured_abstention_does_not_shrink_cohort():
    for kw in ({"abstain": True}, {"sparse": True}):
        args, _ = fixture(**kw)
        cx = recorder(args)
        with pytest.raises(ValueError, match="overlap|abstention"):
            module.evaluate_factual_outcome_value(cx, **args)
        cx.execute.assert_not_called()


def test_post_hoc_endpoint_threshold_cannot_change_conclusion():
    args, _ = fixture()
    protocol = replace(args["protocol"], improvement_microunits=5)
    with pytest.raises(ValueError, match="approved frozen protocol"):
        module.evaluate_factual_outcome_value(recorder(args), **(args | {"protocol": protocol}))


@pytest.mark.parametrize("invalid", ["revoked", "wrong action", "late measurement"])
def test_unverified_measurement_or_unbound_action_has_no_reward(invalid, monkeypatch):
    args, _ = fixture()
    cx = recorder(args)
    original = module.read_verified_outcome
    if invalid == "revoked":
        monkeypatch.setattr(module, "read_verified_outcome", lambda *_a, **_kw: None)
    elif invalid == "late measurement":
        monkeypatch.setattr(module, "read_verified_outcome", lambda *a, **kw: replace(
            original(*a, **kw), available_at=args["release"].signed_at + timedelta(seconds=1)))
    else:
        execute = cx.execute.side_effect
        cx.execute.side_effect = lambda sql, params: (
            SimpleNamespace(fetchall=lambda: [("unrelated-action", CASE.decision_at + timedelta(minutes=1))])
            if "core_governed_decision_links" in sql else execute(sql, params)
        )
    with pytest.raises(ValueError, match="outcome|receipt"):
        module.evaluate_factual_outcome_value(cx, **args)


def test_verified_records_teach_a_later_choice_without_holdout_labels():
    args, _ = fixture()
    training = tuple(replace(case, decision_at=case.decision_at - timedelta(days=2)) for case in args["run"].cases)
    earlier = tuple(replace(row, committed_at=case.decision_at - timedelta(hours=1),
                            recorded_at=case.decision_at - timedelta(minutes=1))
                    for row, case in zip(args["allocations"], training, strict=True))
    plan = replace(
        args["plan"], training_entities=tuple(c.entity_key for c in training),
        training_source_refs=tuple(ref for r in earlier for ref in (r.receipt_id, r.measured_id, r.decision_id)),
    )
    protocol = replace(args["protocol"], allocation_sha256=module.allocations_digest(earlier))
    observed = (args | {"run": replace(args["run"], cases=training), "allocations": earlier})
    digest = module.factual_training_digest(plan, training, protocol, "defer", 1000)
    learner = module.learn_factual_choice(recorder(observed), plan, training, earlier, protocol=protocol,
                                          incumbent="defer", minimum_lift_bps=1000,
                                          approved_training_policy_sha256=digest)
    later = replace(CASE, entity_key="new-contact")
    assert learner.propose(later, scope=plan.scope, incumbent="defer") == "qualify"
    assert learner.propose(later, scope=replace(plan.scope, environment_id="different"), incumbent="defer") == "defer"
    assert learner.propose(training[0], scope=plan.scope, incumbent="defer") == "defer"
    assert learner.propose(replace(later, allowed_options=("qualify",)), scope=plan.scope, incumbent="defer") == "defer"
    assert learner.propose(replace(later, objective="different decision"), scope=plan.scope, incumbent="defer") == "defer"
    reversed_result = module.learn_factual_choice(
        recorder(observed, positive_action="defer"), plan, training, earlier, protocol=protocol,
        incumbent="defer", minimum_lift_bps=1000, approved_training_policy_sha256=digest,
    )
    assert reversed_result.propose(later, scope=plan.scope, incumbent="defer") == "defer"

    # Train before constructing the separate held-out evidence/labels.
    factual = dict(cx=recorder(observed), training=training, training_allocations=earlier,
                   training_protocol=protocol, training_incumbent="defer", minimum_lift_bps=1000,
                   base_configuration_sha256="2" * 64, approved_training_policy_sha256=digest)
    held, reveal = fixture(history=plan, entity_prefix="holdout", factual=factual,
                           choice=lambda case: learner.propose(case, scope=plan.scope, incumbent="defer"))
    # Even a fresh observed answer/meter digest can't make an unrelated choice count as learned.
    with pytest.raises(ValueError, match="does not follow verified training outcomes"):
        fixture(history=plan, entity_prefix="holdout", factual=factual, choice=lambda _case: "defer")
    with pytest.raises(ValueError, match="does not follow verified training outcomes"):
        fixture(history=plan, entity_prefix="holdout", factual=factual, control_abstains=True)
    with pytest.raises(ValueError, match="unconfirmed factual training"):
        fixture(history=plan, entity_prefix="holdout", factual=factual | {"minimum_lift_bps": 501})
    with pytest.raises(ValueError, match="does not follow verified training outcomes"):
        fixture(history=plan, entity_prefix="holdout",
                factual=factual | {"cx": recorder(observed, positive_action="defer")})
    report = module.evaluate_factual_outcome_value(recorder(held), **held)
    estimates = {reveal[blind]: value.probability_of_improvement for blind, value in report.items()}
    assert estimates == {"decision-genome": 1, "current-nexus": 0, "model-only": 0}

    # Sparse observations must not elevate an option even with fixture wins.
    bounded = replace(protocol, minimum_matched_cases=4)
    conservative = module.learn_factual_choice(
        recorder(observed), plan, training, earlier, protocol=bounded, incumbent="defer", minimum_lift_bps=1000,
        approved_training_policy_sha256=module.factual_training_digest(plan, training, bounded, "defer", 1000),
    )
    assert conservative.propose(later, scope=plan.scope, incumbent="defer") == "defer"
    with pytest.raises(ValueError, match="unconfirmed"):
        module.learn_factual_choice(
            recorder(observed), plan, training, earlier, protocol=protocol, incumbent="defer",
            minimum_lift_bps=500, approved_training_policy_sha256=digest,
        )
