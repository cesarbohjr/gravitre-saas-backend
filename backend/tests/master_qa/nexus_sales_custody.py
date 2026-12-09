"""Offline frozen holdout verification; no key management, data ingestion or rollout.

An independent operator must pin public keys and secure the underlying evidence
and time records outside the evaluator. Signatures authenticate attestations;
they do not prove real-world non-disclosure or clinical/causal benefit.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from tests.master_qa.nexus_sales_benchmark import BlindRun, Label
from tests.master_qa.nexus_sales_reconciliation import (
    FrozenCohort, PairedUncertainty, canonical_digest, committed_blind_digest,
    labels_digest, quantify_frozen_run,
)


@dataclass(frozen=True, slots=True)
class Custodian:
    identity: str
    public_key: bytes


@dataclass(frozen=True, slots=True)
class CustodyReceipt:
    purpose: str
    signer: str
    manifest: str
    subject: str
    predecessor: str | None
    signed_at: datetime
    execution_started_at: datetime | None
    signature: bytes

    def payload(self) -> bytes:
        # Sign only a canonical, domain-separated digest. The binary signature
        # is not serialized into the signed body.
        return canonical_digest({
            "domain": "gravitre.nexus-holdout-custody.v1",
            "purpose": self.purpose,
            "signer": self.signer,
            "manifest": self.manifest,
            "subject": self.subject,
            "predecessor": self.predecessor,
            "signed_at": self.signed_at,
            "execution_started_at": self.execution_started_at,
        }).encode("ascii")

    def receipt_id(self) -> str:
        return sha256(self.payload() + self.signature).hexdigest()


def _aware(value: datetime | None) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def quantify_custodied_run(
    plan: FrozenCohort,
    run: BlindRun,
    labels: tuple[Label, ...],
    *,
    trusted_custodians: tuple[Custodian, Custodian, Custodian],
    approval: CustodyReceipt,
    execution: CustodyReceipt,
    release: CustodyReceipt,
) -> dict[tuple[str, str], PairedUncertainty]:
    """Separate, externally pinned cohort approver, execution and label roles."""
    if (len(trusted_custodians) != 3
            or any(type(c.identity) is not str or not c.identity or c.identity.strip() != c.identity
                   or type(c.public_key) is not bytes or len(c.public_key) != 32 for c in trusted_custodians)
            or len({c.identity for c in trusted_custodians}) != 3
            or len({c.public_key for c in trusted_custodians}) != 3):
        raise ValueError("custody requires three distinct pinned identities and keys")
    if (not all(_aware(r.signed_at) for r in (approval, execution, release))
            or not _aware(execution.execution_started_at)
            or not approval.signed_at < execution.execution_started_at <= execution.signed_at < release.signed_at
            or approval.execution_started_at is not None or release.execution_started_at is not None
            or not _aware(plan.training_closed_at) or plan.training_closed_at > approval.signed_at
            or any(not _aware(label.observed_at) or label.observed_at > release.signed_at for label in labels)):
        raise ValueError("custody ordering is not valid")
    manifest = canonical_digest(asdict(plan))
    blinded = committed_blind_digest(run)
    expected = (
        ("approve", manifest),
        ("commit", blinded),
        ("release", labels_digest(labels)),
    )
    previous = None
    for receipt, custodian, (purpose, subject) in zip(
        (approval, execution, release), trusted_custodians, expected, strict=True,
    ):
        if (receipt.purpose, receipt.signer, receipt.manifest, receipt.subject, receipt.predecessor) != (
            purpose, custodian.identity, manifest, subject, previous,
        ):
            raise ValueError("custody receipt is not bound to this run and role")
        if type(receipt.signature) is not bytes or len(receipt.signature) != 64:
            raise ValueError("custody signature is invalid")
        try:
            Ed25519PublicKey.from_public_bytes(custodian.public_key).verify(receipt.signature, receipt.payload())
        except (InvalidSignature, ValueError) as exc:
            raise ValueError("custody signature is invalid") from exc
        previous = receipt.receipt_id()
    return quantify_frozen_run(plan, run, labels, approved_manifest_digest=manifest, prelabel_run_digest=blinded)
