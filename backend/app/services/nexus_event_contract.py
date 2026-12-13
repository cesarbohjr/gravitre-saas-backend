"""Nexus N0/N1: the canonical, versioned contract over the existing domain-event outbox.

N0 (inventory): every event type that reaches ``domain_event_outbox`` is listed
here with its real producer and its consumers. Nothing new is added to the
runtime. ``domain_events`` stays the only journal, ``DomainEventRelay`` the
only dispatcher, and PostgreSQL the durable authority.

N1 (contract): each entry fixes the schema version, tenant scope, aggregate,
idempotency scope, criticality, privacy class (thin payloads: identifiers and
transitions only), and the exact payload keys. ``validate_event`` checks one
outbox row against it. The guarantee is **at least once** per handler, keyed on
``event_id`` or the aggregate. Nothing here claims exactly-once delivery.

Known N1 gaps, recorded rather than hidden (no schema change made here):
- ``environment`` is not carried on the row. Consumers read it from the
  aggregate.
- There is no correlation or causation id. ``aggregate_id`` plus
  ``idempotency_key`` are the only stable links.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

EVENT_TYPE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")  # same CHECK as the table


@dataclass(frozen=True)
class EventContract:
    event_type: str
    schema_version: int
    producer: str            # "trigger", "rpc" or "app"
    producer_ref: str        # migration or module that writes the row
    aggregate_type: str      # exact value, or a pattern with {placeholders}
    criticality: str         # "critical" (same transaction) or "best_effort"
    idempotency_scope: str   # how the key is formed
    payload_keys: frozenset[str]
    handlers: tuple[str, ...]           # handler names registered by the relay scheduler
    conditional_handlers: tuple[str, ...] = ()  # registered only behind a flag
    privacy: str = "identifiers_only"
    # Identifiers a pending, owner-approved proposal adds; accepted before and after it is applied.
    optional_payload_keys: frozenset[str] = frozenset()
    gaps: tuple[str, ...] = field(default=("environment_not_carried", "no_correlation_id"))


CONTRACTS: dict[str, EventContract] = {
    c.event_type: c
    for c in (
        EventContract(
            event_type="execution.outcome_finalized",
            schema_version=1,
            producer="trigger",
            producer_ref="supabase/migrations/20261012024141_domain_event_outbox.sql:emit_workflow_run_terminal_event",
            aggregate_type="workflow_run",
            criticality="critical",
            idempotency_scope="{run_id}:{status}",
            payload_keys=frozenset({"run_id", "workflow_id", "status", "previous_status", "completed_at"}),
            handlers=(),
            conditional_handlers=("outcome_learning.record_run_outcome",),  # OUTCOME_LEARNING_HANDLER_ENABLED
            # supabase/migrations/20261213140000_nexus_n1_outcome_event_environment_correlation.sql (review only, not applied)
            optional_payload_keys=frozenset({"environment", "environment_id", "correlation_id"}),
        ),
        EventContract(
            event_type="source.disconnected",
            schema_version=1,
            producer="trigger",
            producer_ref="supabase/migrations/20261012024141_domain_event_outbox.sql:emit_connector_disconnected_event",
            aggregate_type="connector",
            criticality="critical",
            idempotency_scope="{connector_id}:{removed_at_utc}",
            payload_keys=frozenset({"connector_id", "connector_type", "deleted_at", "hard_deleted"}),
            handlers=("source_lifecycle.purge_derived_data",),
        ),
        EventContract(
            event_type="execution.chat_notification_elected",
            schema_version=1,
            producer="rpc",
            producer_ref="supabase/migrations/20261210001000_chat_notification_election.sql:persist_workflow_run_outcome",
            aggregate_type="workflow_run",
            criticality="critical",
            idempotency_scope="{run_id}:completed",
            payload_keys=frozenset({"actor_id", "status"}),
            handlers=("chat_completion_inbox_v1",),
        ),
        EventContract(
            event_type="customer.message_received",
            schema_version=1,
            producer="app",
            producer_ref="app/services/customer_observation_feed.py:enqueue_customer_message",
            aggregate_type="{system}_{record_type}",
            criticality="best_effort",
            idempotency_scope="{system}:{record_type}:{record_id}",
            payload_keys=frozenset({"system", "record_type", "record_id", "connector_id"}),
            handlers=("entity_observations.observe_customer_message",),
        ),
    )
}

DELIVERY_GUARANTEE = "at_least_once_per_handler"


def contract_for(event_type: str) -> EventContract | None:
    return CONTRACTS.get(str(event_type or ""))


def _aggregate_ok(contract: EventContract, row: dict[str, Any]) -> bool:
    aggregate = str(row.get("aggregate_type") or "")
    if "{" not in contract.aggregate_type:
        return aggregate == contract.aggregate_type
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    try:
        return aggregate == contract.aggregate_type.format(**payload)
    except (KeyError, IndexError, ValueError):
        return False


def validate_event(row: dict[str, Any]) -> list[str]:
    """Problems with one outbox row against its contract; an empty list means it conforms."""
    if not isinstance(row, dict):
        return ["not_a_row"]
    event_type = str(row.get("event_type") or "")
    if not EVENT_TYPE_PATTERN.match(event_type):
        return ["event_type_malformed"]
    contract = contract_for(event_type)
    if contract is None:
        return ["event_type_unregistered"]
    problems: list[str] = []
    if not str(row.get("org_id") or "").strip():
        problems.append("tenant_missing")
    if int(row.get("schema_version") or 1) != contract.schema_version:
        problems.append("schema_version_mismatch")
    if not str(row.get("aggregate_id") or "").strip():
        problems.append("aggregate_id_missing")
    if not _aggregate_ok(contract, row):
        problems.append("aggregate_type_mismatch")
    if not str(row.get("idempotency_key") or "").strip():
        problems.append("idempotency_key_missing")
    if str(row.get("criticality") or contract.criticality) != contract.criticality:
        problems.append("criticality_mismatch")
    payload = row.get("payload")
    if not isinstance(payload, dict):
        problems.append("payload_not_object")
    else:
        extra = set(payload) - contract.payload_keys - contract.optional_payload_keys
        if extra:
            problems.append("payload_unexpected_keys")  # thin-payload rule: no content beyond identifiers
        if contract.payload_keys - set(payload):
            problems.append("payload_missing_keys")
    return problems


def inventory() -> list[dict[str, Any]]:
    """N0 view: one row per event type, for the ledger and reviewers."""
    return [
        {
            "eventType": c.event_type,
            "schemaVersion": c.schema_version,
            "producer": c.producer,
            "producerRef": c.producer_ref,
            "criticality": c.criticality,
            "handlers": list(c.handlers),
            "conditionalHandlers": list(c.conditional_handlers),
            "delivery": DELIVERY_GUARANTEE,
            "privacy": c.privacy,
            "gaps": list(c.gaps),
        }
        for c in CONTRACTS.values()
    ]
