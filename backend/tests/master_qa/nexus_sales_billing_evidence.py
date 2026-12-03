"""Metadata-only settlement qualification, intentionally unavailable to runtime ingress."""
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from tests.master_qa.nexus_sales_benchmark import _id, _time_is_known
from tests.master_qa.nexus_sales_evidence import EvaluationScope
from tests.master_qa.nexus_sales_reconciliation import Invocation, MeterEntry


class Source(str, Enum):
    CORE_MODEL_ESTIMATE = "core-model-estimate"
    GUARDRAIL_EVENT = "guardrail-event"
    PROVIDER_FINAL = "provider-final"


@dataclass(frozen=True, slots=True)
class ProviderNamespace:
    provider: str
    account_ref: str


@dataclass(frozen=True, slots=True)
class AttemptRef:
    invocation: Invocation
    attempt_id: str
    namespace: ProviderNamespace
    native_request_id: str | None
    attempted_at: datetime
    transport_state: str  # Retained for audit, never used to infer billing.


@dataclass(frozen=True, slots=True)
class EvidenceRow:
    attempt: AttemptRef
    evidence_id: str
    source: Source
    feed_key: str
    tokens: int | None
    cost_micros: int | None
    recorded_at: datetime
    explicitly_no_usage_or_charge: bool = False


@dataclass(frozen=True, slots=True)
class ApprovedFeed:
    scope: EvaluationScope
    namespace: ProviderNamespace
    feed_key: str


@dataclass(frozen=True, slots=True)
class Qualification:
    meter_entries: tuple[MeterEntry, ...]
    unresolved_attempt_ids: tuple[str, ...]


def qualify_settlement(
    attempts: tuple[AttemptRef, ...], rows: tuple[EvidenceRow, ...], *,
    approved_feeds: frozenset[ApprovedFeed], as_of: datetime,
) -> Qualification:
    """Convert only independently settled, exactly matched records into meter entries.

    Rows and approved feeds are provided by a separately authenticated offline
    export. This function does not establish feed identity, consent, or access.
    Core estimates and guardrail events remain diagnostic even when their
    numeric values appear to match. A budget comparison must reject unresolved
    attempts; these remain distinct from a confirmed zero receipt.
    """
    if not _time_is_known(as_of):
        raise ValueError("settlement requires a known cutoff")
    by_attempt = {item.attempt_id: item for item in attempts}
    if len(by_attempt) != len(attempts):
        raise ValueError("duplicate observed attempt")

    native_refs = set()
    for item in attempts:
        if (not _id(item.attempt_id) or not _id(item.namespace.provider) or not _id(item.namespace.account_ref)
                or not _time_is_known(item.attempted_at) or item.attempted_at > as_of):
            raise ValueError("invalid observation")
        if item.native_request_id is not None:
            native = (item.namespace, item.native_request_id)
            if not _id(item.native_request_id) or native in native_refs:
                raise ValueError("native provider attempt was replayed")
            native_refs.add(native)

    receipts = {}
    seen_ids = set()
    for row in rows:
        if by_attempt.get(row.attempt.attempt_id) != row.attempt:
            raise ValueError("evidence does not match the exact observed attempt")
        if row.source in (Source.CORE_MODEL_ESTIMATE, Source.GUARDRAIL_EVENT):
            continue
        if (row.source is not Source.PROVIDER_FINAL
                or ApprovedFeed(row.attempt.invocation.scope, row.attempt.namespace, row.feed_key) not in approved_feeds):
            raise ValueError("settlement feed not approved for this scope and provider account")
        if not _time_is_known(row.recorded_at) or row.recorded_at < row.attempt.attempted_at:
            raise ValueError("settlement has invalid chronology")
        if row.recorded_at > as_of or row.attempt.native_request_id is None:
            continue
        if (not _id(row.evidence_id) or row.evidence_id in seen_ids
                or row.attempt.attempt_id in receipts):
            raise ValueError("duplicate or conflicting final settlement")
        tokens, micros = row.tokens, row.cost_micros
        if (type(tokens) is not int or type(micros) is not int or min(tokens, micros) < 0
                or type(row.explicitly_no_usage_or_charge) is not bool
                or row.explicitly_no_usage_or_charge != (tokens == micros == 0)):
            raise ValueError("missing or inconsistent final usage")
        receipts[row.attempt.attempt_id] = MeterEntry(row.attempt.invocation, row.attempt.attempt_id,
                                                       row.evidence_id, tokens, micros)
        seen_ids.add(row.evidence_id)
    return Qualification(tuple(receipts[key] for key in sorted(receipts)),
                         tuple(sorted(set(by_attempt) - set(receipts))))
