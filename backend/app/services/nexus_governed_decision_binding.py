"""Inert proof of exact-scope attribution; no persistence or runtime callers.

Inputs are normalized, server-owned records from the governed and independent
verification paths, never request metadata. This module neither verifies the
source record itself nor grants dispatch, approval, or permission to learn.
"""
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TypeVar


@dataclass(frozen=True, slots=True)
class Boundary:
    tenant_id: str
    environment: str


@dataclass(frozen=True, slots=True)
class Scope:
    boundary: Boundary
    consumer: str
    policy_version: str
    segment_key: str


@dataclass(frozen=True, slots=True)
class SourceRecord:
    connector_id: str
    record_type: str
    record_id: str


@dataclass(frozen=True, slots=True)
class Step:
    run_id: str
    plan_id: str
    revision: int
    step_id: str


@dataclass(frozen=True, slots=True)
class VerifiedResult:
    boundary: Boundary
    evidence_id: str  # Canonical verified result, not projection/event envelope ID.
    actioned_event_id: str
    run_id: str
    source: SourceRecord
    independently_verified: bool
    verdict: str


@dataclass(frozen=True, slots=True)
class Actioned:
    boundary: Boundary
    event_id: str
    receipt_id: str
    authority: Step
    logical_action_id: str
    action_key: str
    source: SourceRecord


@dataclass(frozen=True, slots=True)
class Receipt:
    boundary: Boundary
    receipt_id: str
    authority: Step
    logical_action_id: str
    action_key: str
    source: SourceRecord
    decision_id: str
    dispatched_generation: int
    finalized_generation: int
    status: str
    verified_write: bool


@dataclass(frozen=True, slots=True)
class Decision:
    scope: Scope
    decision_id: str
    authority: Step
    selected_key: str
    eligible_keys: frozenset[str]


@dataclass(frozen=True, slots=True)
class Eligibility:
    scope: Scope
    permitted_keys: frozenset[str]
    consent: bool
    lifecycle_eligible: bool


@dataclass(frozen=True, slots=True)
class Attribution:
    scope: Scope
    decision_id: str
    receipt_id: str
    evidence_id: str
    selected_key: str
    verdict: str


T = TypeVar("T")


def _unique(rows: Iterable[T], matches: Callable[[T], bool]) -> T | None:
    found = None
    for row in rows:
        if not matches(row):
            continue
        if found is not None:
            return None
        found = row
    return found


def _keys(*values: str) -> bool:
    # Reject incomplete identifiers rather than inventing defaults or folding
    # case, trimming or broadening exact keys.
    return all(isinstance(value, str) and value and value.strip() == value for value in values)


def _positive_int(value: int) -> bool:
    return type(value) is int and value > 0


def resolve_attribution(
    result: VerifiedResult,
    *,
    actioned: Iterable[Actioned],
    receipts: Iterable[Receipt],
    decisions: Iterable[Decision],
    eligibility: Eligibility,
) -> Attribution | None:
    """Resolve a unique attribution in the caller's exact, server-read scope.

    A return value only identifies a candidate. Wiring requires durable dedup,
    environment-scoped writes *and* reads, and an authoritative storage adapter.
    """
    scope = eligibility.scope
    boundary = scope.boundary
    if (
        result.boundary != boundary
        or result.independently_verified is not True
        or result.verdict not in {"success", "failure"}
        or eligibility.consent is not True
        or eligibility.lifecycle_eligible is not True
        or not _keys(
            boundary.tenant_id, boundary.environment, scope.consumer,
            scope.policy_version, scope.segment_key, result.evidence_id,
            result.actioned_event_id, result.run_id, result.source.connector_id,
            result.source.record_type, result.source.record_id,
        )
    ):
        return None

    event = _unique(actioned, lambda row: row.event_id == result.actioned_event_id)
    if (
        event is None or event.boundary != boundary
        or event.authority.run_id != result.run_id or event.source != result.source
        or not _positive_int(event.authority.revision)
        or not _keys(
            event.receipt_id, event.authority.plan_id, event.authority.step_id,
            event.logical_action_id, event.action_key,
        )
    ):
        return None

    receipt = _unique(receipts, lambda row: row.receipt_id == event.receipt_id)
    if (
        receipt is None or receipt.boundary != boundary
        or receipt.authority != event.authority
        or receipt.logical_action_id != event.logical_action_id
        or receipt.action_key != event.action_key or receipt.source != event.source
        or receipt.status != "finalized" or receipt.verified_write is not True
        or not _positive_int(receipt.authority.revision)
        or not _positive_int(receipt.dispatched_generation)
        or not _positive_int(receipt.finalized_generation)
        or receipt.dispatched_generation != receipt.finalized_generation
        or not _keys(receipt.decision_id)
    ):
        return None

    decision = _unique(decisions, lambda row: row.decision_id == receipt.decision_id)
    if (
        decision is None or decision.scope != scope
        or decision.authority != event.authority
        or not _positive_int(decision.authority.revision)
        or not _keys(decision.selected_key)
        or decision.selected_key not in decision.eligible_keys
        or decision.selected_key not in eligibility.permitted_keys
    ):
        return None

    return Attribution(
        scope=scope, decision_id=decision.decision_id, receipt_id=receipt.receipt_id,
        evidence_id=result.evidence_id, selected_key=decision.selected_key, verdict=result.verdict,
    )
