from dataclasses import replace
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tests.master_qa.nexus_sales_custody import Custodian, CustodyReceipt, quantify_custodied_run
from tests.master_qa.nexus_sales_reconciliation import committed_blind_digest, labels_digest
from tests.master_qa.test_nexus_sales_benchmark import LABELS
from tests.master_qa.test_nexus_sales_reconciliation import APPROVED, PLAN, _assemble


@pytest.fixture
def custody():
    run, reveal = _assemble()
    keys = tuple(Ed25519PrivateKey.generate() for _ in range(3))
    signers = tuple(Custodian(f"fixture-custodian-{i}", k.public_key().public_bytes_raw()) for i, k in enumerate(keys))
    approved_at = max(l.observed_at for l in LABELS) + timedelta(minutes=1)
    def sign(i, purpose, subject, predecessor=None, start=None):
        unsigned = CustodyReceipt(purpose, signers[i].identity, APPROVED, subject, predecessor,
                                  approved_at + timedelta(minutes=2 * i), start, b"")
        return replace(unsigned, signature=keys[i].sign(unsigned.payload()))
    a = sign(0, "approve", APPROVED)
    x = sign(1, "commit", committed_blind_digest(run), a.receipt_id(), approved_at + timedelta(minutes=1))
    z = sign(2, "release", labels_digest(LABELS), x.receipt_id())
    return dict(plan=PLAN, run=run, labels=LABELS, trusted_custodians=signers, approval=a, execution=x, release=z), reveal


def test_independent_signed_chain_only_returns_blinded_scores(custody):
    args, reveal = custody
    report = quantify_custodied_run(**args)
    assert len(report) == 3
    assert all(set(pair) <= reveal.keys() for pair in report)
    assert all(row.counts.both_correct + row.counts.left_only + row.counts.right_only +
               row.counts.neither_correct == len(args["run"].cases) for row in report.values())


@pytest.mark.parametrize("stage", ["approval", "execution", "release"])
def test_signatures_are_checked_for_each_stage(custody, stage):
    args, _ = custody
    args[stage] = replace(args[stage], signature=b"0" * 64)
    with pytest.raises(ValueError, match="custody signature"):
        quantify_custodied_run(**args)


@pytest.mark.parametrize("change", ["foreign-manifest", "different-runs", "swapped-key", "wrong-purpose", "wrong-labels"])
def test_replay_or_substitution_cannot_yield_a_scored_receipt(custody, change):
    args, _ = custody
    if change == "foreign-manifest":
        args["plan"] = replace(PLAN, run_id="another-run")
    elif change == "different-runs":
        args["release"] = replace(args["release"], predecessor="0" * 64)
    elif change == "swapped-key":
        a, b, c = args["trusted_custodians"]
        args["trusted_custodians"] = (a, replace(b, public_key=c.public_key), replace(c, public_key=b.public_key))
    elif change == "wrong-purpose":
        args["execution"] = replace(args["execution"], purpose="release")
    else:
        args["labels"] = (replace(LABELS[0], source_ref="different-record"), LABELS[1])
    with pytest.raises(ValueError, match="custody receipt|custody signature"):
        quantify_custodied_run(**args)


@pytest.mark.parametrize("field", ["identity", "public_key"])
def test_one_person_or_key_cannot_carry_two_roles(custody, field):
    args, _ = custody
    a, b, c = args["trusted_custodians"]
    args["trusted_custodians"] = (a, replace(b, **{field: getattr(a, field)}), c)
    with pytest.raises(ValueError, match="distinct pinned identities and keys"):
        quantify_custodied_run(**args)


@pytest.mark.parametrize("change", ["late-approval", "early-release", "unaware-clock", "late-label"])
def test_custody_requires_approval_then_execution_then_release(custody, change):
    args, _ = custody
    a, x, z = (args[k] for k in ("approval", "execution", "release"))
    if change == "late-approval":
        args["approval"] = replace(a, signed_at=x.execution_started_at)
    elif change == "early-release":
        args["release"] = replace(z, signed_at=x.signed_at)
    elif change == "unaware-clock":
        args["execution"] = replace(x, signed_at=x.signed_at.replace(tzinfo=None))
    else:
        args["labels"] = (replace(LABELS[0], observed_at=z.signed_at + timedelta(seconds=1)), LABELS[1])
    with pytest.raises(ValueError, match="custody ordering"):
        quantify_custodied_run(**args)
