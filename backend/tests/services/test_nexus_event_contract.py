"""Nexus N0/N1: every outbox producer and consumer is covered by one versioned contract.

These tests fail when a new event type, producer, payload key or handler
appears without a contract entry, so the inventory cannot drift silently.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services import domain_events
from app.services.nexus_event_contract import CONTRACTS, DELIVERY_GUARANTEE, inventory, validate_event

BACKEND = Path(__file__).resolve().parents[2]
MIGRATIONS = BACKEND.parent / "supabase" / "migrations"
INSERT = re.compile(r"INSERT INTO public\.domain_event_outbox(.*?);", re.S | re.I)
EVENT_LITERAL = re.compile(r"'([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+)'")
JSON_KEYS = re.compile(r"jsonb_build_object\((.*)\)", re.S)


def _sql_producers():
    found = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        for block in INSERT.findall(path.read_text()):
            events = [e for e in EVENT_LITERAL.findall(block) if e != "public.domain_event_outbox"]
            body = JSON_KEYS.search(block)
            keys = set(re.findall(r"'([a-z_]+)'\s*,", body.group(1))) if body else set()
            found.append((path.name, events, keys))
    return found


def test_every_sql_producer_is_a_registered_contract_with_the_exact_payload_keys():
    producers = _sql_producers()
    assert producers, "no SQL producers found; the scan is broken"
    for name, events, keys in producers:
        assert len(events) == 1, f"{name}: expected one event type literal, got {events}"
        contract = CONTRACTS.get(events[0])
        assert contract is not None, f"{name}: {events[0]} has no contract"
        assert contract.producer in {"trigger", "rpc"}
        required = set(contract.payload_keys)
        assert required <= keys <= required | set(contract.optional_payload_keys), (
            f"{name}: payload keys {sorted(keys)} != contract")


def test_application_producers_are_only_the_contracted_module():
    callers = sorted(
        str(p.relative_to(BACKEND)) for p in (BACKEND / "app").rglob("*.py")
        if "enqueue_domain_event(" in p.read_text() and p.name != "domain_events.py"
    )
    app_contracts = sorted({c.producer_ref.split(":")[0] for c in CONTRACTS.values() if c.producer == "app"})
    assert callers == app_contracts, "a new application producer needs a contract entry first"


@pytest.fixture
def _registry():
    domain_events.reset_domain_event_handlers_for_tests()
    yield
    domain_events.reset_domain_event_handlers_for_tests()


class _Settings:
    def __init__(self, enabled):
        self.outcome_learning_handler_enabled = enabled


@pytest.mark.parametrize("learning_on", [False, True])
def test_registered_handlers_match_the_contract_exactly(_registry, learning_on, monkeypatch):
    from app.services import outcome_learning_handler
    from app.services.customer_observation_feed import register_customer_observation_handlers
    from app.services.elected_chat_delivery import register_elected_chat_delivery
    from app.services.source_lifecycle import register_source_lifecycle_handlers

    monkeypatch.setattr(outcome_learning_handler, "handler_enabled", lambda settings: learning_on)
    register_source_lifecycle_handlers()
    register_customer_observation_handlers()
    register_elected_chat_delivery()
    outcome_learning_handler.register_outcome_learning_handlers(_Settings(learning_on))
    registered = {t: sorted(r.name for r in domain_events.handlers_for(t)) for t in domain_events.handled_event_types()}
    expected = {}
    for c in CONTRACTS.values():
        names = list(c.handlers) + (list(c.conditional_handlers) if learning_on else [])
        if names:
            expected[c.event_type] = sorted(names)
    assert registered == expected


def _row(event_type, **over):
    samples = {
        "execution.outcome_finalized": ("workflow_run", {"run_id": "r1", "workflow_id": "w1", "status": "completed",
                                                         "previous_status": "running", "completed_at": "t"}),
        "source.disconnected": ("connector", {"connector_id": "c1", "connector_type": "notion",
                                              "deleted_at": "t", "hard_deleted": False}),
        "execution.chat_notification_elected": ("workflow_run", {"actor_id": "u1", "status": "completed"}),
        "customer.message_received": ("hubspot_ticket", {"system": "hubspot", "record_type": "ticket",
                                                         "record_id": "9", "connector_id": "c1"}),
    }
    aggregate, payload = samples[event_type]
    row = {"org_id": "o1", "event_type": event_type, "schema_version": 1, "aggregate_type": aggregate,
           "aggregate_id": "a1", "idempotency_key": "k1", "criticality": CONTRACTS[event_type].criticality,
           "payload": dict(payload)}
    row.update(over)
    return row


@pytest.mark.parametrize("event_type", sorted(CONTRACTS))
def test_conforming_rows_validate(event_type):
    assert validate_event(_row(event_type)) == []


@pytest.mark.parametrize("over,problem", [
    ({"org_id": ""}, "tenant_missing"),
    ({"schema_version": 2}, "schema_version_mismatch"),
    ({"aggregate_id": ""}, "aggregate_id_missing"),
    ({"aggregate_type": "zendesk_ticket"}, "aggregate_type_mismatch"),
    ({"idempotency_key": " "}, "idempotency_key_missing"),
    ({"criticality": "critical"}, "criticality_mismatch"),
    ({"payload": []}, "payload_not_object"),
])
def test_contract_violations_are_named(over, problem):
    assert problem in validate_event(_row("customer.message_received", **over))


def test_payload_content_beyond_identifiers_is_rejected():
    row = _row("customer.message_received")
    row["payload"]["body"] = "raw customer text"
    assert "payload_unexpected_keys" in validate_event(row)
    del row["payload"]["body"], row["payload"]["record_id"]
    assert "payload_missing_keys" in validate_event(row)


def test_unknown_or_malformed_types_are_refused():
    assert validate_event({"event_type": "Bad Type"}) == ["event_type_malformed"]
    assert validate_event({"event_type": "nexus.unregistered"}) == ["event_type_unregistered"]
    assert validate_event("nope") == ["not_a_row"]


def test_inventory_never_claims_exactly_once_and_records_known_gaps():
    rows = inventory()
    assert {r["eventType"] for r in rows} == set(CONTRACTS)
    assert all(r["delivery"] == DELIVERY_GUARANTEE == "at_least_once_per_handler" for r in rows)
    assert all({"environment_not_carried", "no_correlation_id"} <= set(r["gaps"]) for r in rows)


def test_n1_proposal_keys_are_optional_for_outcome_events_only():
    from app.services.nexus_event_contract import CONTRACTS, validate_event

    base = {"run_id": "r", "workflow_id": None, "status": "completed", "previous_status": "running",
            "completed_at": None}
    row = {"event_type": "execution.outcome_finalized", "schema_version": 1, "aggregate_type": "workflow_run",
           "aggregate_id": "r", "idempotency_key": "r:completed", "org_id": "o", "criticality": "critical"}
    before = validate_event({**row, "payload": base})
    after = validate_event({**row, "payload": {**base, "environment": "production",
                                               "environment_id": "e", "correlation_id": "r"}})
    assert "payload_unexpected_keys" not in before and "payload_unexpected_keys" not in after
    assert not CONTRACTS["source.disconnected"].optional_payload_keys
    assert "payload_unexpected_keys" in validate_event({**row, "payload": {**base, "body": "x"}})
